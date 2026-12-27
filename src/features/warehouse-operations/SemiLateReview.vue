<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { http, getApiErrorMessage } from '@/lib/http'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'
type Basis = {
  confirmed?: boolean
  deduction?: boolean
  other_compensation?: boolean
  disputed?: boolean
  unconfirmed?: boolean
  unpriced?: boolean
}
type Status = {
  revision: number
  receipt_id: string
  status: string
  reversed: boolean
  can_review: boolean
  basis: Basis
  current_basis: Basis
  review?: { outcome: string; evidence: string; reason: string; actor: string; day: string }
}
type Cmd = {
  factory_id: 'huakang-c'
  original_id: string
  request_id: string
  expected_revision: number
  business_date: string
  confirmed: boolean
  outcome: 'REVIEWED' | 'FINANCE_PENDING'
  evidence: string
  reason: string
}
const props = defineProps<{ id: string; allow: boolean }>()
const emit = defineEmits<{ saved: [] }>()
const root = '/warehouse-operations/semi/late-review'
const scope = useSemiCommandScope<Cmd>('semi-late-review')
const status = ref<Status>(),
  error = ref(''),
  busy = ref(false),
  loading = ref(false),
  open = ref(false),
  outcome = ref<Cmd['outcome'] | ''>(''),
  evidence = ref(''),
  reason = ref(''),
  confirmed = ref(false),
  day = ref(shanghaiToday()),
  version = ref(0)
const pending = computed(() => scope.pending.value)
const ownPending = computed(() => (pending.value?.context === props.id ? pending.value : undefined))
function flags(b?: Basis) {
  return (
    [
      b?.confirmed && '已有确认应付',
      (b?.deduction || b?.other_compensation) && '已有赔偿',
      b?.unconfirmed && '有未确认费用',
      b?.disputed && '有争议暂挂',
      b?.unpriced && '有待核价',
    ]
      .filter(Boolean)
      .join('；') || '无上述费用状态'
  )
}
const label = computed(
  () =>
    (
      ({
        NOT_REQUIRED: '普通补回，原额内无需重复复核',
        PENDING: '已入库，待主管核对',
        REVIEWED: '主管复核已结束（非付款）',
        FINANCE_PENDING: '主管已核对，待财务处理（不可由仓库结清）',
      }) as Record<string, string>
    )[status.value?.status || ''] || '读取原补回',
)
let serial = 0
async function load() {
  if (!scope.ready.value) return
  const n = ++serial,
    t = scope.readTicket()
  loading.value = true
  try {
    const r = await http.get(root + '/' + encodeURIComponent(props.id), { params: { factory_id: 'huakang-c' } })
    if (n === serial && scope.validRead(t)) status.value = r.data
  } catch (e) {
    if (n === serial && scope.validRead(t)) error.value = getApiErrorMessage(e)
  } finally {
    if (n === serial) loading.value = false
  }
}
let lastContext = ''
watch(
  () => [props.id, scope.identity.value],
  () => {
    const context = props.id + '/' + scope.owner.value
    if (context !== lastContext) {
      status.value = undefined
      open.value = false
      error.value = ''
      outcome.value = ''
      reason.value = evidence.value = ''
      confirmed.value = false
      lastContext = context
    }
    busy.value = false
    if (scope.ready.value) void load()
  },
  { immediate: true },
)
function begin() {
  if (!status.value || pending.value) return
  version.value = status.value.revision
  day.value = shanghaiToday()
  open.value = true
  confirmed.value = false
  error.value = ''
}
async function save() {
  if (busy.value || !scope.ready.value || !props.allow) return
  const p =
    ownPending.value?.payload ??
    (outcome.value && confirmed.value && evidence.value.trim() && reason.value.trim()
      ? {
          factory_id: 'huakang-c' as const,
          original_id: props.id,
          request_id: warehouseRequestId(),
          expected_revision: version.value,
          business_date: day.value,
          confirmed: true,
          outcome: outcome.value,
          evidence: evidence.value.trim(),
          reason: reason.value.trim(),
        }
      : undefined)
  if (!p) return
  const t = scope.start('late-review', p, props.id)
  if (!t) return
  busy.value = true
  error.value = ''
  try {
    await http.post(root, p)
    if (scope.valid(t)) {
      scope.finish(t)
      open.value = false
      await load()
      emit('saved')
    }
  } catch (e) {
    if (scope.valid(t)) {
      if (!uncertainSemiCommand(e)) {
        scope.finish(t)
        confirmed.value = false
        error.value = getApiErrorMessage(e) + '；原填写保留，请刷新复核范围后重新确认。'
      } else error.value = '还没确认是否办成，已保留本单。请用原内容重试。'
    }
  } finally {
    if (scope.validRead(t) || !scope.pending.value) busy.value = false
  }
}
function refresh() {
  void load().then(() => {
    if (status.value) {
      version.value = status.value.revision
      confirmed.value = false
    }
  })
}
</script>
<template>
  <section class="late-review" aria-label="原补回复核">
    <strong>{{ label }}</strong>
    <p v-if="status?.reversed">原补回已冲销</p>
    <p v-if="status">
      补回登记时：{{ flags(status.basis) }}。当前核对：{{
        flags(status.current_basis)
      }}。原实物、签版、赔偿和费用不自动调整。<template v-if="status.status !== 'NOT_REQUIRED'"
        >涉及赔偿或已确认费用，不允许仓库直接冲销。</template
      >
    </p>
    <p v-if="status?.review">
      复核依据 {{ status.review.evidence }} · {{ status.review.reason }} · {{ status.review.actor }} ·
      {{ status.review.day }}
    </p>
    <p v-if="error" role="alert">{{ error }}</p>
    <Button v-if="ownPending && allow" size="sm" @click="save" :disabled="busy">按原内容重试</Button>
    <p v-else-if="pending">请先回原补回凭证核对未明请求。</p>
    <Button
      v-else-if="status?.status === 'PENDING' && !status.reversed && status.can_review && allow && !open"
      size="sm"
      @click="begin"
      >主管核对本次补回</Button
    >
    <form v-if="open && !ownPending && status?.status === 'PENDING'" @submit.prevent="save">
      <label>实际复核日<input type="date" v-model="day" required :disabled="busy" /></label>
      <label
        >复核结论<select v-model="outcome" required :disabled="busy">
          <option value="">请选择</option>
          <option value="REVIEWED">核对完成，保留原账</option>
          <option value="FINANCE_PENDING">已核对，仍待财务处理</option>
        </select></label
      >
      <label>原依据编号<input v-model.trim="evidence" required maxlength="128" :disabled="busy" /></label>
      <label>核对结论及原因<textarea v-model.trim="reason" required maxlength="1000" :disabled="busy" /></label>
      <label class="check"
        ><input type="checkbox" v-model="confirmed" :disabled="busy" />确认只追加复核记录，不改数量、费用或旧签</label
      >
      <div>
        <Button type="button" size="sm" variant="outline" :disabled="busy || loading" @click="refresh"
          >刷新核对（保留填写）</Button
        >
        <Button type="submit" size="sm" :disabled="busy || !confirmed || !outcome || !reason || !evidence"
          >保存复核结论</Button
        >
      </div>
    </form>
  </section>
</template>
<style scoped>
.late-review {
  margin: 12px 24px;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  display: grid;
  gap: 8px;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.late-review form {
  display: grid;
  gap: 8px;
}
.late-review label {
  display: grid;
  gap: 4px;
}
.late-review label.check {
  display: flex;
  align-items: flex-start;
}
.late-review input:not([type='checkbox']),
.late-review select,
.late-review textarea {
  padding: 6px;
  border: 1px solid var(--border);
  border-radius: 5px;
  width: 100%;
}
</style>
