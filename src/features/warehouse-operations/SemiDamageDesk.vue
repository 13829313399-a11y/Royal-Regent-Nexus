<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, RouterLink } from 'vue-router'
import { ClipboardList } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { semiFeesApi as api, type FeeReport, type FeeCommand, type SemiDamage } from '@/api/semiFees'
import { getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'

const props = defineProps<{
  taskId?: string
  repairId?: string
  archiveVersion?: string
  month: string
  processorId?: string
  pendingOnly?: boolean
}>()
const emit = defineEmits<{ processor: [id: string] }>()
const root = '/modules/pmc-warehouse/semi-finished-warehouse'
const auth = useAuthStore()
const scope = useSemiCommandScope<FeeCommand>('semi-damage-pending-huakang-c')
const can = (name: string) => !!auth.can?.('semi_operations:' + name, 'huakang-c', 'pmc-warehouse')
const compareOnly = computed(() => !can('master') && !can('correct'))
const report = ref<FeeReport>()
const selected = computed(() => report.value?.tasks.find((t) => t.id === props.taskId))
const repairs = computed(
  () => report.value?.rows.filter((r) => r.kind === 'REWORK' && !r.reversed && r.task_id === props.taskId) || [],
)
const live = computed(() => !!report.value && !props.archiveVersion && !report.value.archive_status)
const canReport = computed(
  () =>
    live.value &&
    report.value?.permissions.compare &&
    selected.value?.kind === 'TASK' &&
    !selected.value.reversed &&
    !!selected.value.processor_id &&
    (!props.repairId || repairs.value.some((r) => r.id === props.repairId)),
)
const canReview = computed(() => live.value && !!report.value?.permissions.confirm)
const canDeduct = computed(() => canReview.value && !!report.value?.permissions.maintain)
const label: Record<SemiDamage['status'], string> = {
  PENDING: '待协商',
  DEDUCTION: '抵扣加工费',
  DIRECT_PAYMENT: '直接赔款交财务',
  REPLACEMENT: '赔料另收',
  WAIVED: '不索赔',
  CANCELLED: '已作废',
}
const taskRoute = (id?: string) => ({
  path: root + '/receipts',
  query: { factory: 'huakang-c', view: 'processing', processing_lane: 'tasks', task_focus: id },
})
const feeRoute = (id: string) => ({
  path: root + '/closing',
  query: { factory: 'huakang-c', view: 'reconciliation', reconcile_lane: 'fees', fee_task: id },
})
const repairRoute = (id: string) => ({
  path: root + '/exceptions',
  query: { factory: 'huakang-c', view: 'rework', rework_lane: 'history', record: id },
})
const party = ref('')
const search = ref('')
const state = ref('')
const all = computed(() =>
  (report.value?.incidents || []).filter(
    (r) => (!props.taskId || r.task_id === props.taskId) && (!props.repairId || r.repair_id === props.repairId),
  ),
)
const factories = computed(() => {
  const result = new Map<string, string>()
  for (const t of report.value?.tasks || [])
    if (t.processor_id && t.kind === 'TASK') result.set(t.processor_id, t.processor)
  for (const item of all.value) result.set(item.processor_id, item.processor)
  return Array.from(result)
})
const visible = computed(() => {
  const key = search.value.trim().toLocaleLowerCase()
  return all.value.filter(
    (r) =>
      (!party.value || r.processor_id === party.value) &&
      (!state.value || r.status === state.value) &&
      (!key ||
        [
          r.task_no,
          r.source_no,
          r.processor,
          r.item_code,
          r.item_name,
          r.repair_no,
          r.reason,
          r.decision?.source_no,
          r.decision?.reason,
        ]
          .join(' ')
          .toLocaleLowerCase()
          .includes(key)),
  )
})
function changeParty(id: string) {
  party.value = id
  emit('processor', id)
}
function clearFilters() {
  state.value = ''
  search.value = ''
  changeParty('')
}

let sequence = 0
const loading = ref(false),
  busy = ref(false),
  error = ref(''),
  notice = ref('')
const draft = ref<FeeCommand>()
const first = ref('')
const discard = ref(false)
const context = computed(() => JSON.stringify([props.taskId || '', props.repairId || '', props.archiveVersion || '']))
const pending = computed(() =>
  scope.pending.value?.context === context.value ? scope.pending.value.payload : undefined,
)
const pendingOther = computed(() => !pending.value && !!scope.pending.value)
const frozen = computed(() => busy.value || !!pending.value)
const current = computed(() => all.value.find((r) => r.id === draft.value?.target_id))
const registering = computed(() => draft.value?.action === 'DAMAGE_REPORT')
const outcome = computed(() => (draft.value?.action === 'DEDUCTION' ? 'DEDUCTION' : draft.value?.damage_outcome || ''))
const hasAmount = computed(() => outcome.value === 'DEDUCTION' || outcome.value === 'DIRECT_PAYMENT')
const actionLabel = computed(() =>
  registering.value
    ? '登记损坏'
    : outcome.value === 'CANCELLED'
      ? '作废登记'
      : outcome.value === 'DEDUCTION'
        ? '登记抵扣'
        : outcome.value === 'WAIVED'
          ? '确认不索赔'
          : '核实去向',
)
const minDate = computed(() =>
  registering.value
    ? repairs.value.find((r) => r.id === draft.value?.repair_id)?.business_date || selected.value?.business_date
    : current.value?.updated,
)
const issue = computed(() => {
  const d = draft.value
  if (!d || pending.value) return ''
  if (!d.business_date || d.business_date > shanghaiToday() || (minDate.value && d.business_date < minDate.value))
    return '请核对实际日期，应在原凭证日期至今天之间。'
  if (d.business_date.slice(0, 7) <= (report.value?.locked_through || '')) return '该日期已锁账，请按实际办理日期登记。'
  if (!registering.value && !outcome.value) return '请选择双方约定的去向。'
  if (
    hasAmount.value &&
    (!/^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(d.amount || '') || Number(d.amount) <= 0 || Number(d.amount) > 1e9)
  )
    return '请填双方约定的总额，精确到分。'
  if (d.action === 'DEDUCTION' && d.deduction_disposition !== 'AGREED_UNCOLLECTED') return '已收赔款不能再抵扣。'
  if (!d.source_no?.trim() || !d.reason.trim())
    return registering.value ? '请填损坏凭证号和现场情况。' : '请填写核实凭证号和处理依据。'
  return ''
})

async function load() {
  const n = ++sequence,
    ticket = scope.readTicket()
  loading.value = true
  error.value = ''
  report.value = undefined
  try {
    const result = await api.view(
      {
        processor_id: '',
        date_from: '',
        date_to: '',
        ...(props.archiveVersion
          ? { month: props.month, archive_version: props.archiveVersion }
          : props.taskId
            ? { task_id: props.taskId }
            : {}),
      },
      compareOnly.value,
    )
    if (n !== sequence || !scope.validRead(ticket)) return
    report.value = result
    if (props.taskId && selected.value?.kind !== 'TASK') error.value = '请核对外发加工原单。'
    else if (props.repairId && !repairs.value.some((r) => r.id === props.repairId))
      error.value = '本次返修凭证已失效或不属于该委外单。'
  } catch (e) {
    if (n === sequence && scope.validRead(ticket)) error.value = getApiErrorMessage(e)
  } finally {
    if (n === sequence) loading.value = false
  }
}
watch(
  [scope.identity, context, () => props.pendingOnly],
  () => {
    draft.value = undefined
    busy.value = false
    notice.value = ''
    discard.value = false
    party.value = props.taskId ? '' : props.processorId || ''
    state.value = props.pendingOnly ? 'PENDING' : ''
    search.value = ''
    void load()
  },
  { immediate: true, flush: 'sync' },
)

function begin(row?: SemiDamage) {
  const task = row?.task_id || selected.value?.id
  if (!task || !report.value || draft.value || scope.pending.value || busy.value || loading.value) return
  if (row ? !canReview.value || row.own_report || row.status !== 'PENDING' : !canReport.value) return
  draft.value = {
    factory_id: 'huakang-c',
    request_id: warehouseRequestId(),
    expected_revision: report.value.revision,
    action: row ? 'DAMAGE_REVIEW' : 'DAMAGE_REPORT',
    business_date: shanghaiToday(),
    task_id: task,
    processor_id: row?.processor_id || selected.value?.processor_id,
    target_id: row?.id,
    repair_id: row ? undefined : props.repairId,
    source_no: '',
    reason: '',
  }
  first.value = JSON.stringify(draft.value)
  error.value = ''
  notice.value = ''
  discard.value = false
}
function chooseOutcome(value: string) {
  const d = draft.value
  if (!d || frozen.value || registering.value) return
  d.action = value === 'DEDUCTION' ? 'DEDUCTION' : 'DAMAGE_REVIEW'
  d.damage_outcome = value === 'DEDUCTION' ? undefined : ((value || undefined) as FeeCommand['damage_outcome'])
  d.amount = undefined
  d.deduction_disposition = undefined
  d.source_no = value === 'CANCELLED' ? current.value?.source_no : ''
}
function leave() {
  if (busy.value) return false
  if (draft.value && !pending.value && JSON.stringify(draft.value) !== first.value) {
    discard.value = true
    return false
  }
  draft.value = undefined
  discard.value = false
  return true
}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate(leave)
function resume() {
  if (pending.value && !busy.value) {
    draft.value = { ...pending.value }
    discard.value = false
  }
}
async function submit() {
  const d = pending.value || draft.value
  if (!d || busy.value || issue.value || !live.value || pendingOther.value) return
  if (
    !pending.value &&
    (registering.value
      ? !canReport.value || selected.value?.id !== d.task_id
      : !canReview.value ||
        !current.value ||
        current.value.own_report ||
        current.value.task_id !== d.task_id ||
        current.value.status !== 'PENDING' ||
        (d.action === 'DEDUCTION' && !canDeduct.value))
  )
    return
  const ticket = scope.start(d.action, { ...d }, context.value)
  if (!ticket) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await api.submit(d)
    if (!scope.valid(ticket)) return
    scope.finish(ticket)
    draft.value = undefined
    notice.value =
      d.action === 'DAMAGE_REPORT'
        ? '损坏已登记，待协商。实物和应付未变。'
        : d.action === 'DEDUCTION'
          ? '赔偿已单列，随加工厂账单核对。原已确认应付不变。'
          : d.damage_outcome === 'REPLACEMENT'
            ? '赔料约定已登记，实物到仓后另凭单收货。'
            : d.damage_outcome === 'DIRECT_PAYMENT'
              ? '直接赔款已登记，交财务核实收款。加工应付未变。'
              : '核实结果已留存。'
    await load()
  } catch (e) {
    if (scope.valid(ticket)) {
      if (!uncertainSemiCommand(e)) scope.finish(ticket)
      error.value = uncertainSemiCommand(e) ? '还没确认是否保存成功。请核对原单或用原内容重试。' : getApiErrorMessage(e)
    }
  } finally {
    if (scope.validRead(ticket)) busy.value = false
  }
}

function discardDraft() {
  draft.value = undefined
  discard.value = false
  error.value = ''
}
</script>
<template>
  <section class="damage" aria-label="损坏与赔偿">
    <div v-if="selected" class="damage-origin">
      <strong>{{ selected.source_no }} {{ selected.source_line ? ' / ' + selected.source_line : '' }}</strong>
      <span>{{ selected.processor }} · {{ selected.item_code }}</span>
      <RouterLink v-if="repairId" :to="repairRoute(repairId)">返回返修回仓 ↗</RouterLink>
      <RouterLink v-else :to="taskRoute(taskId)">返回加工原单 ↗</RouterLink>
      <RouterLink v-if="taskId" :to="feeRoute(taskId)">核对原单费用 ↗</RouterLink>
    </div>
    <div class="damage-controls">
      <label v-if="!taskId"
        >加工厂
        <select :value="party" @change="changeParty(($event.target as HTMLSelectElement).value)">
          <option value="">全部加工厂</option>
          <option v-for="[id, name] in factories" :key="id" :value="id">{{ name }}</option>
        </select>
      </label>
      <label
        >处理去向
        <select v-model="state">
          <option value="">全部去向</option>
          <option v-for="(name, id) in label" :key="id" :value="id">{{ name }}</option>
        </select>
      </label>
      <label class="damage-search"
        >查找
        <input v-model.trim="search" type="search" placeholder="委外单、凭证、产品或现场情况" />
      </label>
      <Button variant="ghost" :disabled="!(party || state || search)" @click="clearFilters">清空筛选</Button>
      <Button variant="outline" :disabled="loading || busy" @click="load">刷新</Button>
      <Button v-if="canReport" :disabled="!!scope.pending.value || !!draft || busy" @click="begin()">登记损坏</Button>
      <Button v-else-if="!taskId && live && report?.permissions.compare" variant="outline" as-child
        ><RouterLink :to="taskRoute()">从加工原单登记 ↗</RouterLink></Button
      >
    </div>
    <p v-if="notice" role="status" class="damage-note">{{ notice }}</p>
    <p v-if="error && !draft" role="alert" class="damage-error">{{ error }}</p>
    <p v-if="pending && !draft" role="status">
      上次提交结果未明。<Button size="sm" variant="outline" @click="resume">查看原提交 / 重试</Button>
    </p>
    <p v-if="pendingOther" role="status">另有提交结果待核实，请回原单办理。</p>
    <p v-if="loading" role="status">正在核对原单与赔偿凭证…</p>
    <p v-else-if="report?.archive_status === 'LEGACY_NO_SNAPSHOT'" role="status">历史锁账未保存损坏记录原件。</p>
    <div v-else-if="report && !error" class="damage-table" tabindex="0" role="region" aria-label="损坏处理记录">
      <table>
        <thead>
          <tr>
            <th>委外单 / 加工厂</th>
            <th>损坏凭证</th>
            <th>现场情况与原约定</th>
            <th>处理去向</th>
            <th>核实依据</th>
            <th v-if="!archiveVersion">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in visible" :key="r.id">
            <td data-label="委外单">
              <strong>{{ r.task_no }}</strong
              ><small>{{ r.processor }} · {{ r.item_code }}</small>
            </td>
            <td data-label="损坏凭证">
              {{ r.source_no }}<small>{{ r.business_date }} · {{ r.actor_name }}</small>
              <small v-if="r.repair_no">返修 {{ r.repair_no }}</small>
            </td>
            <td data-label="现场情况">{{ r.reason }}</td>
            <td data-label="处理去向">
              <span :class="{ 'is-pending': r.status === 'PENDING' }">{{ label[r.status] }}</span>
              <strong v-if="r.decision?.amount" class="amount">{{ r.decision.amount }} 元</strong>
            </td>
            <td data-label="核实依据">
              <template v-if="r.decision"
                >{{ r.decision.source_no }} · {{ r.decision.reason }}
                <small>{{ r.decision.business_date }} · {{ r.decision.actor_name }}</small></template
              ><span v-else>{{ r.own_report && canReview ? '待其他主管核实' : '待核实' }}</span>
            </td>
            <td v-if="!archiveVersion" data-label="操作">
              <div class="damage-steps">
                <Button
                  v-if="canReview && !r.own_report && r.status === 'PENDING'"
                  size="sm"
                  :disabled="busy || !!scope.pending.value || !!draft"
                  @click="begin(r)"
                  >核实去向</Button
                >
                <RouterLink v-if="!taskId" :to="taskRoute(r.task_id)">查看原单 ↗</RouterLink>
                <RouterLink v-if="!taskId && r.status === 'DEDUCTION'" :to="feeRoute(r.task_id)">核对抵扣 ↗</RouterLink>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="!visible.length" class="damage-empty">
        {{
          state || party || search ? '没有符合筛选的损坏记录。' : taskId ? '这张原单尚未登记损坏。' : '暂无损坏记录。'
        }}
      </p>
    </div>
    <WarehouseDetailDialog
      v-if="draft"
      :title="registering ? '登记损坏' : '核实赔偿去向'"
      :icon="ClipboardList"
      close-label="关闭损坏处理"
      @close="leave"
    >
      <form id="semi-damage-form" class="damage-form" @submit.prevent="submit">
        <div class="damage-source">
          <strong
            >{{ current?.task_no || selected?.source_no }} · {{ current?.processor || selected?.processor }}</strong
          >
          <p v-if="current">
            {{ current.source_no }} · {{ current.reason
            }}<span v-if="current.repair_no"> · 返修 {{ current.repair_no }}</span>
          </p>
          <p v-else>先留现场情况。未谈妥可继续协商，不扣款、不调整库存。</p>
        </div>
        <fieldset :disabled="frozen">
          <label
            >{{ registering ? '登记日期' : '核实日期'
            }}<input v-model="draft.business_date" type="date" :min="minDate" :max="shanghaiToday()" required
          /></label>
          <label v-if="!registering"
            >双方约定
            <select :value="outcome" required @change="chooseOutcome(($event.target as HTMLSelectElement).value)">
              <option value="">选择去向</option>
              <option v-if="canDeduct" value="DEDUCTION">抵扣加工费</option>
              <option value="DIRECT_PAYMENT">直接赔款，交财务</option>
              <option value="REPLACEMENT">实物赔料，另行收货</option>
              <option value="WAIVED">协商后不索赔</option>
              <option value="CANCELLED">登记有误，作废原记录</option>
            </select>
          </label>
          <label v-if="registering && repairs.length"
            >关联返修回仓（选填）
            <select v-model="draft.repair_id" :disabled="!!repairId">
              <option :value="undefined">在厂损坏 / 无返修单</option>
              <option v-for="r in repairs" :key="r.id" :value="r.id">
                {{ r.source_no }} · {{ r.business_date }} · {{ r.quantity }} {{ r.unit }}
              </option>
            </select>
          </label>
          <label
            >{{ registering ? '损坏凭证号' : outcome === 'CANCELLED' ? '原损坏凭证号' : '核实凭证号' }}
            <input v-model.trim="draft.source_no" maxlength="128" :readonly="outcome === 'CANCELLED'" required />
          </label>
          <label v-if="hasAmount"
            >{{ outcome === 'DEDUCTION' ? '约定抵扣总额（元）' : '约定直接赔款总额（元）' }}
            <input v-model.trim="draft.amount" maxlength="32" inputmode="decimal" required />
          </label>
          <label class="wide"
            >{{ registering ? '损坏情况和已有约定' : outcome === 'CANCELLED' ? '作废原因' : '处理依据' }}
            <textarea
              v-model.trim="draft.reason"
              rows="3"
              maxlength="1000"
              required
              :placeholder="
                registering
                  ? '记录受损物料、数量和情况，尚未谈妥可先留事实'
                  : outcome === 'REPLACEMENT'
                    ? '写清赔料品种、数量和交接约定'
                    : '填写本次核实的结果和依据'
              "
            />
          </label>
          <label v-if="outcome === 'DEDUCTION'" class="wide damage-check">
            <input
              v-model="draft.deduction_disposition"
              type="checkbox"
              true-value="AGREED_UNCOLLECTED"
              false-value="UNKNOWN"
              required
            />
            已核实双方约定抵扣，且未收赔款。本笔随下张适用账单核对。
          </label>
          <p v-if="outcome === 'DIRECT_PAYMENT'" class="wide">交财务办理。这里不记录实收，不再抵扣加工费。</p>
          <p v-else-if="outcome === 'REPLACEMENT'" class="wide">本次只留约定，实物到仓按凭证收一次。</p>
        </fieldset>
        <p v-if="error" role="alert" class="damage-error">{{ error }}</p>
      </form>
      <template #actions>
        <template v-if="discard">
          <span class="form-note" role="alert">尚未保存，确定放弃本次填写？</span>
          <Button variant="outline" @click="discard = false">继续填写</Button>
          <Button variant="destructive" @click="discardDraft">放弃填写</Button>
        </template>
        <template v-else>
          <span v-if="issue" role="status" class="form-note">{{ issue }}</span>
          <Button variant="outline" :disabled="busy" @click="leave">返回</Button>
          <Button
            form="semi-damage-form"
            type="submit"
            :variant="['CANCELLED', 'DEDUCTION', 'WAIVED'].includes(outcome) ? 'destructive' : 'default'"
            :disabled="busy || !!issue || !live"
            >{{ pending ? '用原内容重试' : actionLabel }}</Button
          >
        </template>
      </template>
    </WarehouseDetailDialog>
  </section>
</template>
<style scoped>
.damage {
  min-width: 0;
  font-size: 13px;
  padding: 0 var(--semi-gutter, 20px) 18px;
}
.damage-origin,
.damage-controls,
.damage-steps {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
}
.damage-origin {
  padding: 10px 0 4px;
  overflow-wrap: anywhere;
}
.damage-origin a,
.damage-steps a {
  color: var(--primary);
  font-weight: 600;
  text-underline-offset: 3px;
}
.damage a:hover {
  text-decoration: underline;
}
.damage-controls {
  align-items: end;
  padding: 12px 0;
}
.damage-controls label,
.damage-form label {
  display: grid;
  gap: 5px;
  min-width: 0;
  color: var(--foreground);
}
.damage-controls label {
  flex: 0 1 180px;
}
.damage-controls .damage-search {
  flex: 1 1 224px;
}
.damage-controls :is(input, select),
.damage-form :is(input:not([type='checkbox']), select, textarea) {
  font: inherit;
  border: 1px solid var(--input);
  border-radius: 7px;
  min-height: 36px;
  width: 100%;
  padding: 6px 9px;
  min-width: 0;
  background: var(--background);
  color: var(--foreground);
}
.damage-form :is(input[readonly], select:disabled) {
  background: var(--muted);
}
.damage-table {
  overflow: auto;
  max-width: 100%;
  min-width: 0;
}
.damage-table table {
  width: 100%;
  text-align: left;
  border-collapse: collapse;
}
.damage-table :is(th, td) {
  padding: 11px;
  border-bottom: 1px solid var(--border);
  overflow-wrap: anywhere;
  vertical-align: top;
  line-height: 1.5;
}
.damage-table th {
  color: var(--muted-foreground);
  background: var(--muted);
  font-weight: 500;
  white-space: nowrap;
}
.damage-table td:nth-child(3),
.damage-table td:nth-child(5) {
  max-width: 230px;
}
.damage-table small,
.amount {
  display: block;
  margin-top: 3px;
}
.damage-table small,
.damage-empty,
.form-note {
  color: var(--muted-foreground);
  font-size: 12px;
}
.damage-empty {
  padding: 34px 12px;
  text-align: center;
  font-size: 14px;
}
.amount {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.damage-error {
  color: var(--destructive);
}
.is-pending {
  color: var(--primary);
  font-weight: 600;
}
.damage-source,
.damage-note {
  background: var(--muted);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 12px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}
.damage-form {
  font-size: 14px;
}
.damage-form fieldset {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.damage-form .wide {
  grid-column: 1/-1;
}
.damage-form .damage-check {
  display: flex;
  gap: 8px;
  align-items: baseline;
}
.damage-check input {
  accent-color: var(--primary);
}
.form-note {
  flex: 1;
  min-width: 0;
}
.damage :focus-visible,
.damage-form :focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
@media (max-width: 800px) {
  .damage-table table {
    display: block;
    width: 100%;
    min-width: 0;
  }
  .damage-table thead {
    position: absolute;
    width: 1px;
    height: 1px;
    clip-path: inset(50%);
    overflow: hidden;
  }
  .damage-table tbody {
    display: grid;
    gap: 10px;
  }
  .damage-table tr {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px;
    gap: 8px;
  }
  .damage-table td {
    min-width: 0;
    border: 0;
    padding: 0;
  }
  .damage-table td::before {
    display: block;
    font-size: 12px;
    color: var(--muted-foreground);
    content: attr(data-label);
  }
  .damage-table td:nth-child(3),
  .damage-table td:nth-child(5),
  .damage-table td:last-child {
    grid-column: 1/-1;
    max-width: none;
  }
  .damage-table td:last-child:has(.damage-steps:empty) {
    display: none;
  }
  .damage-controls label {
    flex: 1 1 130px;
  }
}
@media (max-width: 580px) {
  .damage-form fieldset {
    grid-template-columns: minmax(0, 1fr);
  }
  .form-note {
    flex-basis: 100%;
  }
}
</style>
