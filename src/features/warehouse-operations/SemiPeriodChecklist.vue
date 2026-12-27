<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { RouterLink } from 'vue-router'
import { Button } from '@/components/ui/button'
import { semiClosingApi as api, type PeriodReport, type PeriodCheck } from '@/api/semiClosing'
import { useAuthStore } from '@/stores/auth'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
import { warehouseRequestId } from './requestIdentity'
import { getApiErrorMessage } from '@/lib/http'
import { periodCheckLink as link } from './semiPeriodLinks'
import SemiAssigneeSelect from './SemiAssigneeSelect.vue'
import { countStatusLabels } from './semiInventorySetup'
import { semiVoucher } from './semiPresentation'
import { semiOperationLabel } from './operations'
import type { WarehouseOperationKind } from '@/api/warehouseOperations'

const props = defineProps<{ report: PeriodReport; supervisor?: boolean; refreshFailed?: boolean }>()
const emit = defineEmits<{ refresh: [] }>()
const countLabel = (state: string) =>
  Object.hasOwn(countStatusLabels, state) ? countStatusLabels[state as keyof typeof countStatusLabels] : '请查原盘点单'
const checks = computed(() => props.report.checks || [])
const base = '/modules/pmc-warehouse/semi-finished-warehouse'
type Command = {
  month: string
  check_id: string
  target_id: string
  expected_version: string
  reason: string
  request_id: string
}
const auth = useAuthStore(),
  scope = useSemiCommandScope<Command>('semi-period-assignment-pending')
const active = ref<PeriodCheck>(),
  target = ref(''),
  reason = ref(''),
  error = ref(''),
  busy = ref(false)
const pending = computed(() => scope.pending.value?.payload)
let epoch = 0
function clear() {
  epoch++
  active.value = undefined
  target.value = reason.value = error.value = ''
  busy.value = false
}
watch([() => props.report.month, () => auth.currentUser?.id, () => auth.authorizationVersion], clear)
onBeforeUnmount(() => epoch++)
function open(x: PeriodCheck) {
  if (
    pending.value &&
    (pending.value.check_id !== x.id || pending.value.month !== (x.origin_month || props.report.month))
  )
    return
  clear()
  active.value = x
  if (pending.value) {
    target.value = pending.value.target_id
    reason.value = pending.value.reason
  }
}
function findPeople(q: string) {
  const x = active.value
  return x ? api.assignees(x.origin_month || props.report.month, x.id, q) : Promise.resolve([])
}

async function submit() {
  const x = active.value
  if (!x || busy.value || props.refreshFailed || !props.supervisor || !target.value || !reason.value.trim()) return
  const ticket = ++epoch,
    identity = scope.readTicket(),
    m = x.origin_month || props.report.month
  busy.value = true
  error.value = ''
  try {
    let cmd = pending.value
    if (!cmd) {
      const r = await api.records(m)
      if (ticket !== epoch) return
      if (!scope.validRead(identity)) {
        error.value = '身份或权限正在重新核验。本次未发交办，请在原单核实后重新确认。'
        busy.value = false
        return
      }
      const current = r.checks?.find((z) => z.id === x.id && z.assignable)
      if (!current) {
        error.value = '原期事项已处理，请重新检查。'
        return
      }
      if (current.assignee_id !== x.assignee_id) {
        error.value = '负责人已发生变化，请刷新检查后再交办。'
        return
      }
      cmd = {
        month: m,
        check_id: x.id,
        target_id: target.value,
        reason: reason.value.trim(),
        expected_version: r.verification_version,
        request_id: warehouseRequestId(),
      }
    }
    const token = scope.start('PERIOD_CHECK_ASSIGN', cmd, m + '|' + x.id)
    if (!token) {
      error.value = '身份或权限尚未核验，本次未发交办；请核实后重试。'
      busy.value = false
      return
    }
    try {
      await api.assign(cmd)
      if (scope.valid(token) && ticket === epoch) {
        scope.finish(token)
        clear()
        emit('refresh')
      }
    } catch (e) {
      if (scope.valid(token) && ticket === epoch) {
        if (!uncertainSemiCommand(e)) scope.finish(token)
        error.value = pending.value ? '原交办结果未明，只按原内容重试。' : getApiErrorMessage(e)
      }
    }
  } catch (e) {
    if (ticket === epoch && scope.validRead(identity)) error.value = getApiErrorMessage(e)
  } finally {
    if (ticket === epoch && scope.validRead(identity)) busy.value = false
  }
}
</script>
<template>
  <div class="checklist" aria-label="月结必办与跟进">
    <p v-if="pending" role="status">
      有未确认交办请求：{{ pending.month }} ·
      {{ checks.find((x) => x.id === pending?.check_id)?.title || '原期交办' }}。仅可重试该笔原内容。
    </p>
    <section v-for="level in ['REQUIRED', 'FOLLOWUP']" :key="level">
      <h4>
        {{ level === 'REQUIRED' ? '必须解决' : '继续跟进（不影响数量月结）' }} ·
        {{ checks.filter((x) => x.level === level).length }}
      </h4>
      <p v-if="!checks.some((x) => x.level === level)">暂无本范围待办。</p>
      <article v-for="x in checks.filter((x) => x.level === level)" :key="x.origin_month + x.id">
        <strong>{{ x.title }}</strong> <small>{{ x.origin_month || report.month }} · {{ x.assignee }}</small>
        <p>{{ x.reason }}</p>
        <RouterLink
          v-if="x.destination === 'opening' || x.count_no || x.destination === 'monthly'"
          :to="link(x, report.month)"
          >{{ x.action }} ↗</RouterLink
        >
        <RouterLink v-for="r in x.refs" :key="r.id" :to="link(x, report.month, r)"
          >{{ semiVoucher(r.voucher) || semiOperationLabel(r.kind as WarehouseOperationKind) || x.action }} ·
          {{ r.day }} ↗</RouterLink
        >
        <span v-if="!x.refs?.length && !x.count_no && !['monthly', 'opening'].includes(x.destination)">{{
          x.action
        }}</span>
        <Button
          v-if="supervisor && x.assignable"
          size="sm"
          variant="outline"
          :disabled="refreshFailed || busy || (!!pending && pending.check_id !== x.id)"
          @click="open(x)"
          >{{ x.assignee_id ? '改派' : '交办' }}</Button
        >
        <p v-if="x.assignment_reason">交办依据：{{ x.assignment_reason }}</p>
        <div
          v-if="supervisor && x.assignable && active?.id === x.id && active.origin_month === x.origin_month"
          class="assignment"
        >
          <p>原期 {{ x.origin_month }} · {{ x.title }}</p>
          <SemiAssigneeSelect
            v-model="target"
            label="接收人"
            :lookup="findPeople"
            :exclude="x.assignee_id"
            :retry="!!pending"
            :disabled="busy"
          />

          <label>交办原因<input v-model.trim="reason" :disabled="busy || !!pending" /></label>
          <p v-if="error" role="alert">{{ error }}</p>
          <Button size="sm" variant="outline" :disabled="busy || !!pending" @click="clear">取消</Button
          ><Button size="sm" :disabled="refreshFailed || busy || !target || !reason.trim()" @click="submit">{{
            pending ? '用原内容重试' : '确认交办'
          }}</Button>
        </div>
      </article>
    </section>
    <section v-if="report.deferred_counts?.length">
      <h4>延期去向（非数量过账）</h4>
      <article v-for="d in report.deferred_counts" :key="d.count_no + d.from_month">
        {{ d.count_no }} · {{ d.from_month }} → {{ d.to_month }} · {{ d.reason }} · {{ d.actor_name }}
        <p>当前 {{ d.latest_date }} · {{ countLabel(d.latest_status) }}</p>
        <RouterLink
          :to="{
            path: base + '/inventory',
            query: { factory: 'huakang-c', view: 'stocktake', count: d.count_no, return_month: report.month },
          }"
          >查看原盘点单 ↗</RouterLink
        >
      </article>
    </section>
  </div>
</template>
<style scoped>
.checklist {
  display: grid;
  gap: 10px;
  min-width: 0;
}
.checklist section {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
  min-width: 0;
}
.checklist h4 {
  font-weight: 650;
  margin: 0 0 7px;
}
.checklist article {
  padding: 8px 0;
  border-top: 1px solid var(--border);
  overflow-wrap: anywhere;
}
.checklist p {
  margin: 4px 0;
  font-size: 13px;
}
.checklist small {
  color: var(--muted-foreground);
}
.checklist a {
  color: var(--primary);
  text-decoration: underline;
  display: inline-block;
  margin-right: 10px;
  margin-bottom: 5px;
}
.assignment {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: end;
  border: 1px solid var(--border);
  padding: 8px;
  border-radius: 6px;
}
.assignment label {
  display: grid;
  gap: 4px;
}
.assignment input,
.assignment select {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px;
  max-width: 100%;
}
</style>
