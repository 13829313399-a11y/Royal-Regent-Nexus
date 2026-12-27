<script setup lang="ts">
import { useTemplateRef } from 'vue'
import SemiDecisionDialog from './SemiDecisionDialog.vue'
import { computed, ref, watch, onBeforeUnmount, nextTick } from 'vue'
import { RouterLink, useRoute, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import StatusPill from '@/components/common/StatusPill.vue'
import { Button } from '@/components/ui/button'
import { http, getApiErrorMessage } from '@/lib/http'
import { semiMasterApi, type SemiCatalog } from '@/api/semiMaster'
import { ClipboardList } from '@lucide/vue'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import SemiCatalogField from './SemiCatalogField.vue'
import SemiOpeningItem from './SemiOpeningItem.vue'
import SemiLocationPicker from './SemiLocationPicker.vue'
import { remaining, sumQuantities } from './operations'
import { semiSearchKey, semiMatches } from './semiPresentation'
import { inject } from 'vue'

import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
type Fact = {
  source_no: string
  source_line: string
  source_date: string
  item_code: string
  item_name: string
  process_state: string
  unit: string
  lot: string
  quantity: string
  consumed: string
  returned: string
}
type Form = Fact & {
  id: string
  kind: string
  cutoff: string
  production_no: string
  part: string
  location_id: string
  partner_id: string
  counterparty: string
  received: string
  issued: string
  defective: string
  due_date: string | null
  inputs: Fact[]
  fee_status: string
  fee_amount: string
  task_id: string
  evidence: string
  expected_revision: number
}
type Row = Form & {
  revision: number
  status: string
  owner: string
  owner_id: number
  original_ids?: string[]
  decision_reason?: string
  reviewer?: string
}
type Cmd = Record<string, unknown> & { request_id: string }
const props = defineProps<{ refreshKey?: number }>()
const routeState = useRoute(),
  targetId = computed(() => (typeof routeState.query.carry === 'string' ? routeState.query.carry : '')),
  listRef = ref<HTMLElement>()
const base = '/warehouse-operations/semi/inventory-setup/carry'
const kinds: Record<string, string> = {
  STOCK: '仓内正常实物',
  DEFECT: '仓内待处理不良',
  PROCESS: '加工在外',
  REWORK: '返修在外',
  PACK: '包装待签',
  FEE: '历史加工费',
}
const fact = (): Fact => ({
  source_no: '',
  source_line: '1',
  source_date: shanghaiToday(),
  item_code: '',
  item_name: '',
  process_state: '',
  unit: '',
  lot: '',
  quantity: '',
  consumed: '0',
  returned: '0',
})
const fresh = (): Form => ({
  ...fact(),
  id: '',
  expected_revision: 0,
  kind: 'STOCK',
  cutoff: shanghaiToday(),
  production_no: '',
  part: '',
  location_id: '',
  partner_id: '',
  counterparty: '',
  received: '0',
  issued: '0',
  defective: '0',
  due_date: null,
  inputs: [],
  fee_status: 'FINANCE_PENDING',
  fee_amount: '',
  task_id: '',
  evidence: '',
})
const form = ref<Form>(fresh()),
  edit = ref(false),
  busy = ref(false),
  error = ref(''),
  message = ref(''),
  catalog = ref<SemiCatalog>(),
  decision = ref<Row>(),
  reason = ref(''),
  approve = ref(true)
const initialDraft = ref(''),
  discardAsked = ref(false)
const dirty = computed(
  () => (edit.value && JSON.stringify(form.value) !== initialDraft.value) || (!!decision.value && !!reason.value),
)
function closeWork() {
  discardAsked.value = false
  edit.value = false
  decision.value = undefined
}
function leaveWork() {
  if (busy.value || pending.value) return false
  if (dirty.value) {
    discardAsked.value = true
    return false
  }
  closeWork()
  return true
}
async function canLeave() {
  return (
    !busy.value &&
    (!dirty.value || !!(await decisionPrompt.value?.ask('离开期初核对？', '尚未保存的原单明细和核对结果将丢失。')))
  )
}
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate(canLeave)
watch(
  [form, reason],
  () => {
    if (!busy.value && !pending.value) error.value = ''
  },
  { deep: true },
)
const data = ref<{
  rows: Row[]
  approval_issues?: Record<string, string>
  locked_months?: string[]
  tasks: { id: string; source_no: string; item: string; source_line?: string; unit?: string; partner?: string }[]
  permissions: { operate: boolean; correct: boolean }
  cutoff_state?: import('@/api/semiInventorySetup').OpeningCutoffState
}>()
const scope = useSemiCommandScope<Cmd>('semi-f3-opening-carry')

const pending = computed(() => scope.pending.value)
const fixedCutoff = computed(() => data.value?.cutoff_state?.cutoff || '')
const mixed = computed(() => data.value?.cutoff_state?.status === 'CONFLICT')
const search = inject(semiSearchKey, ref(''))
const filter = ref(''),
  kindFilter = ref('')
watch(
  () => [routeState.query.carry_status, targetId.value],
  () => {
    const status = routeState.query.carry_status
    filter.value = typeof status === 'string' && ['POSTED', 'DRAFT', 'REJECTED'].includes(status) ? status : ''
    kindFilter.value = ''
  },
  { immediate: true },
)
const visibleRows = computed(() => {
  const rs = data.value?.rows || []
  const rows = rs.filter(
    (r) =>
      (!filter.value || r.status === filter.value) &&
      (!kindFilter.value || r.kind === kindFilter.value) &&
      semiMatches(
        [
          r.source_no,
          r.source_line,
          r.production_no,
          r.item_code,
          r.item_name,
          r.part,
          r.lot,
          r.process_state,
          r.counterparty,
          r.owner,
          r.reviewer,
          carryPlace(r),
          r.evidence,
          r.decision_reason,
        ].join(' '),
        search.value,
      ),
  )
  const target = targetId.value && rows.find((r) => r.id === targetId.value)
  rows.sort((a, b) => Number(b.status === 'DRAFT') - Number(a.status === 'DRAFT'))
  return target ? [target, ...rows.filter((r) => r.id !== target.id)] : rows
})
const lockedThrough = computed(() => data.value?.locked_months?.at(-1) || '')
const protectedDay = (day: string) => !!day && day.slice(0, 7) <= lockedThrough.value
const locked = computed(() => protectedDay(fixedCutoff.value))
const approvalIssue = (r: Row) => data.value?.approval_issues?.[r.id] || ''
const feeTask = (id: string) => data.value?.tasks?.find((t) => t.id === id)
const feeStatus: Record<string, string> = { SETTLED: '历史已结', UNCONFIRMED: '原报未结', FINANCE_PENDING: '财务待核' }
const amountTitle = (kind: string) =>
  kind === 'PROCESS'
    ? '原计划产量'
    : kind === 'FEE'
      ? '原费用对应数量'
      : kind === 'STOCK' || kind === 'DEFECT'
        ? '截止实物数量'
        : '原实发数量'
const details = computed(() => decision.value || form.value)
const quantityPattern = /^\d+(?:\.\d{1,6})?$/
function balance(total: string, ...used: string[]) {
  if (![total, ...used].every((v) => v && v.length <= 36 && quantityPattern.test(v))) return '待核'
  const amount = remaining(total, sumQuantities(used))
  return amount.startsWith('-') ? '超出原量' : amount
}
function carryStatus(r: Form) {
  if (r.kind === 'PROCESS') return '欠回 ' + balance(r.quantity, r.received) + ' ' + r.unit
  if (r.kind === 'REWORK') return '未回 ' + balance(r.quantity, r.received, r.defective) + ' ' + r.unit
  if (r.kind === 'PACK') return '待签 ' + balance(r.quantity, r.received, r.returned) + ' ' + r.unit
  if (r.kind === 'FEE') return feeStatus[r.fee_status]
  return locs.value.find((l) => l.id === r.location_id)?.label
}
function carryPlace(r: Form) {
  if (r.kind === 'STOCK' || r.kind === 'DEFECT') return carryStatus(r)
  if (r.kind === 'FEE') return feeTask(r.task_id)?.partner
  return r.counterparty || catalog.value?.records.find((p) => p.kind === 'PARTNER' && p.id === r.partner_id)?.name
}
async function changeKind(kind: string) {
  const old = form.value
  if (old.kind === kind) return
  const sameItem = old.kind !== 'FEE' && kind !== 'FEE'
  if (
    old.inputs.length &&
    !(await decisionPrompt.value?.ask(
      '切换承接类别？',
      '切换后将清除这次填写的原发明细。',
      '清除明细并切换',
      '保留原类别',
    ))
  )
    return
  if (old !== form.value || busy.value) return
  form.value = {
    ...fresh(),
    kind,
    id: old.id,
    cutoff: old.cutoff,
    expected_revision: old.expected_revision,
    source_no: old.source_no,
    source_date: old.source_date,
    source_line: old.source_line,
    evidence: old.evidence,
    ...(sameItem
      ? {
          item_name: old.item_name,
          item_code: old.item_code,
          process_state: old.process_state,
          unit: old.unit,
          lot: old.lot,
          quantity: old.quantity,
          part: old.part,
          production_no: old.production_no,
        }
      : {}),
  }
  if (kind === 'PROCESS') addInput()
}
function chooseKind(e: Event) {
  const field = e.target as HTMLSelectElement
  void changeKind(field.value)
  field.value = form.value.kind
}
function addInput() {
  form.value.inputs.push({
    ...fact(),
    source_date: form.value.source_date,
    source_line: String(form.value.inputs.length + 1),
  })
}
function clearFilters() {
  filter.value = ''
  kindFilter.value = ''
  search.value = ''
}
const editing = computed(() => edit.value || !!decision.value)
const reading = ref(false)
const working = computed(() => busy.value || reading.value)
const mayCreate = computed(() => !!data.value?.permissions?.operate && !pending.value && !locked.value)
defineExpose({ open, editing, working, mayCreate, cutoffState: computed(() => data.value?.cutoff_state) })

function focusTarget() {
  if (!targetId.value) return
  const el = Array.from(listRef.value?.querySelectorAll<HTMLElement>('[data-carry-id]') || []).find(
    (x) => x.dataset.carryId === targetId.value,
  )
  if (el) {
    el.scrollIntoView?.({ block: 'center' })
    el.focus({ preventScroll: true })
  }
}
watch(targetId, () => void nextTick(focusTarget))
watch(
  () => props.refreshKey,
  () => void load(),
)
const locs = computed(() => catalog.value?.locations || [])
const contacts = computed(
  () =>
    catalog.value?.records?.filter(
      (r) =>
        r.kind === 'PARTNER' &&
        (form.value.kind === 'PACK' ? r.partner_type === 'PACKAGING' : r.partner_type !== 'PACKAGING'),
    ) || [],
)
const parties = computed(
  () => catalog.value?.records?.filter((r) => r.kind === 'PARTNER' && r.partner_type === 'EXTERNAL_PROCESSOR') || [],
)
let generation = 0
async function load() {
  const token = ++generation
  const t = scope.readTicket()
  reading.value = true
  try {
    const [r, c] = await Promise.all([http.get(base, { params: { factory_id: 'huakang-c' } }), semiMasterApi.catalog()])
    if (token === generation && scope.validRead(t)) {
      if (!editing.value) error.value = ''
      data.value = r.data
      catalog.value = c
      void nextTick(focusTarget)
    }
  } catch (e) {
    if (token === generation && scope.validRead(t)) {
      data.value = undefined
      catalog.value = undefined
      error.value = getApiErrorMessage(e)
    }
  } finally {
    if (token === generation) reading.value = false
  }
}
watch(
  scope.identity,
  () => {
    generation++
    data.value = undefined
    catalog.value = undefined
    form.value = fresh()
    edit.value = false
    decision.value = undefined
    busy.value = false
    error.value = ''
    message.value = ''
    void load()
  },
  { flush: 'sync', immediate: true },
)
onBeforeUnmount(() => generation++)
function open(r?: Row) {
  if (pending.value || busy.value || mixed.value || locked.value || ((edit.value || decision.value) && !leaveWork()))
    return
  form.value = fresh()
  if (!r && fixedCutoff.value) {
    form.value.cutoff = fixedCutoff.value
    form.value.source_date = fixedCutoff.value
  }
  if (r) {
    for (const k of Object.keys(form.value) as (keyof Form)[]) {
      if (k in r) Object.assign(form.value, { [k]: JSON.parse(JSON.stringify(r[k])) })
    }
    form.value.expected_revision = r.revision
  }
  decision.value = undefined
  message.value = ''
  edit.value = true
  initialDraft.value = JSON.stringify(form.value)
  discardAsked.value = false
  error.value = ''
}
function chooseDecision(r: Row, yes: boolean) {
  if (protectedDay(r.cutoff) || (yes && approvalIssue(r))) return
  if ((edit.value || decision.value) && !leaveWork()) return
  decision.value = r
  approve.value = yes
  reason.value = ''
  edit.value = false
  error.value = ''
}
async function send() {
  const old = pending.value
  let path = old?.action || (!decision.value ? 'save' : 'decision')
  const payload = old?.payload || {
    factory_id: 'huakang-c',
    request_id: warehouseRequestId(),
    ...(path === 'save'
      ? { ...form.value, due_date: form.value.due_date || null }
      : {
          id: decision.value?.id,
          expected_revision: decision.value?.revision,
          approve: approve.value,
          reason: reason.value,
        }),
  }
  if (
    busy.value ||
    (!old &&
      (protectedDay(details.value.cutoff) ||
        (!decision.value && mixed.value) ||
        (decision.value && approve.value && approvalIssue(decision.value))))
  )
    return
  const t = scope.start(path, payload)
  if (!t) return
  busy.value = true
  error.value = ''
  try {
    const r = await http.post(base + (path === 'decision' ? '/decision' : ''), payload)
    if (scope.valid(t)) {
      scope.finish(t)
      edit.value = false
      decision.value = undefined
      message.value =
        r.data.status === 'POSTED'
          ? '已复核承接，可沿原单继续办理。'
          : r.data.status === 'REJECTED'
            ? '已驳回，未入账。'
            : '已保存待复核草稿，未入账。'
      await load()
    }
  } catch (e) {
    if (scope.valid(t)) {
      if (!uncertainSemiCommand(e)) {
        scope.finish(t)
        await load()
      }
      error.value = uncertainSemiCommand(e) ? '结果未明，请用原内容核对重试。' : getApiErrorMessage(e)
    }
  } finally {
    if (scope.validRead(t)) busy.value = false
  }
}
function route(r: Row, id: string, i: number) {
  const root = '/modules/pmc-warehouse/semi-finished-warehouse'
  return {
    path:
      root +
      (r.kind === 'PROCESS'
        ? '/receipts'
        : r.kind === 'REWORK'
          ? '/exceptions'
          : r.kind === 'PACK'
            ? '/inventory'
            : r.kind === 'FEE'
              ? '/closing'
              : '/inventory'),
    query: {
      factory: 'huakang-c',
      view:
        r.kind === 'PROCESS'
          ? 'processing'
          : r.kind === 'REWORK'
            ? 'rework'
            : r.kind === 'PACK'
              ? 'packaging'
              : r.kind === 'FEE'
                ? 'reconciliation'
                : 'movements',
      ...(r.kind === 'PROCESS'
        ? { processing_lane: i ? 'sends' : 'tasks' }
        : r.kind === 'REWORK'
          ? { rework_lane: 'sends' }
          : {}),
      ...(r.kind === 'FEE'
        ? { reconcile_lane: 'fees', fee_task: r.task_id, month: r.cutoff.slice(0, 7) }
        : { record: id }),
    },
  }
}
const decisionPrompt = useTemplateRef<InstanceType<typeof SemiDecisionDialog>>('decisionPrompt')
</script>
<template>
  <section class="semi-setup-card semi-flat-records carry-card" aria-label="期初未完业务承接">
    <SemiDecisionDialog ref="decisionPrompt" />
    <div class="semi-setup-toolbar">
      <label class="semi-count-query"
        >查找原单<input
          class="rounded-md border px-2 h-9"
          v-model="search"
          aria-label="查找期初原单"
          type="search"
          placeholder="原凭证 / 产品 / 生产单 / 仓位"
      /></label>
      <label
        >复核状态<select v-model="filter">
          <option value="">全部状态</option>
          <option value="DRAFT">待复核</option>
          <option value="POSTED">已承接</option>
          <option value="REJECTED">已驳回</option>
        </select></label
      >
      <label
        >承接类别<select v-model="kindFilter">
          <option value="">全部类别</option>
          <option v-for="(label, key) in kinds" :key="key" :value="key">{{ label }}</option>
        </select></label
      >
      <Button variant="ghost" :disabled="!(filter || kindFilter || search)" @click="clearFilters">清空筛选</Button>
      <span v-if="!reading">{{ visibleRows.length }} 笔</span>
      <slot name="tools" />
    </div>
    <p v-if="locked" class="semi-setup-feedback" role="status">
      截至 {{ lockedThrough }} 已锁账，本期只供查阅。需调整时请核对原月结记录。
    </p>
    <p v-if="targetId && data && !data.rows.some((r) => r.id === targetId)" role="alert">
      该开账原记录不存在或当前无权查看。
    </p>
    <p class="semi-setup-feedback" v-if="message" role="status">{{ message }}</p>
    <p v-if="error && !editing" class="fabric-row-error" role="alert">{{ error }}</p>
    <div v-if="pending && !editing">
      <p>还没确认是否办成，已保留本单。</p>
      <Button :disabled="busy" @click="send">用原内容重试</Button>
    </div>
    <WarehouseDetailDialog
      v-if="editing"
      :title="decision ? (approve ? '复核承接' : '驳回承接') : form.id ? '续填开账原单' : '登记开账原单'"
      :description="
        decision
          ? [decision.source_no, decision.source_line, kinds[decision.kind]].join(' · ')
          : '按原凭证登记截止余额。保存草稿后，由主管复核入账。'
      "
      :icon="ClipboardList"
      :wide="!decision"
      close-label="关闭期初办理"
      @close="leaveWork"
    >
      <div v-if="pending && !busy" role="status" class="carry-note">上次提交还没确认。请先核对本单，再用原内容重试。</div>
      <form v-if="!decision" id="carry-action" class="carry-form" @submit.prevent="send">
        <fieldset :disabled="busy || !!pending" class="carry-form-grid carry-wide">
          <label
            >承接类别<select :value="form.kind" @change="chooseKind">
              <option v-for="(name, k) in kinds" :key="k" :value="k">{{ name }}</option>
            </select></label
          >
          <label
            >统一截止日<input
              v-model="form.cutoff"
              type="date"
              required
              :max="shanghaiToday()"
              :readonly="!!fixedCutoff && form.cutoff === fixedCutoff" /></label
          ><label>原凭证日期<input v-model="form.source_date" type="date" required :max="form.cutoff" /></label>
          <label>原凭证号<input v-model.trim="form.source_no" required maxlength="128" /></label
          ><label>凭证行号<input v-model.trim="form.source_line" required maxlength="128" /></label>
          <template v-if="form.kind !== 'FEE'">
            <SemiOpeningItem :model-value="form" :records="catalog?.records || []" />

            <label>原生产单<input v-model.trim="form.production_no" /></label>
          </template>
          <label
            >{{ amountTitle(form.kind) }}<input v-model.trim="form.quantity" inputmode="decimal" maxlength="32"
          /></label>
          <label v-if="['STOCK', 'DEFECT'].includes(form.kind)"
            >实物仓位<SemiLocationPicker
              v-model="form.location_id"
              :locations="locs"
              label="实物仓位"
              :required="false"
          /></label>
          <template v-if="form.kind === 'PROCESS'">
            <label
              >原加工厂<select v-model="form.partner_id">
                <option value="">请选择</option>
                <option v-for="p in parties" :key="p.id" :value="p.id">
                  {{ p.code }} {{ p.name }}{{ p.status === 'INACTIVE' ? '（历史停用）' : '' }}
                </option>
              </select></label
            >
            <label>历史已收<input v-model.trim="form.received" inputmode="decimal" /></label
            ><label>其中已领<input v-model.trim="form.issued" inputmode="decimal" /></label>
            <label>预计回期<input v-model="form.due_date" type="date" /></label>
            <div class="carry-wide carry-input-header">
              <strong>原发投入</strong><span>每笔按原料的原单位核销</span
              ><Button size="sm" type="button" variant="outline" :disabled="form.inputs.length >= 100" @click="addInput"
                >加原发行</Button
              >
            </div>
            <div v-for="(f, i) in form.inputs" :key="i" class="carry-form-grid carry-wide carry-input">
              <label>原发凭证号<input v-model.trim="f.source_no" required maxlength="128" /></label>
              <label>原发行号<input v-model.trim="f.source_line" required maxlength="128" /></label>
              <label>原发日期<input v-model="f.source_date" type="date" required :max="form.cutoff" /></label>
              <SemiOpeningItem :model-value="f" :records="catalog?.records || []" raw />
              <label>历史发出<input v-model.trim="f.quantity" inputmode="decimal" maxlength="32" /></label>
              <label>已耗用<input v-model.trim="f.consumed" inputmode="decimal" maxlength="32" /></label>
              <label>已退料<input v-model.trim="f.returned" inputmode="decimal" maxlength="32" /></label>
              <div class="carry-input-header">
                <span>余 {{ balance(f.quantity, f.consumed, f.returned) }} {{ f.unit }}</span
                ><Button type="button" variant="outline" @click="form.inputs.splice(i, 1)">移除</Button>
              </div>
            </div>
          </template>
          <template v-if="form.kind === 'REWORK' || form.kind === 'PACK'"
            ><label
              >原实际交接方<SemiCatalogField
                v-model="form.counterparty"
                :records="contacts"
                label="原实际交接方"
                allow-paper /></label
            ><label>{{ form.kind === 'PACK' ? '历史已签' : '历史良回' }}<input v-model.trim="form.received" /></label
            ><label
              >{{ form.kind === 'PACK' ? '签后不良退回' : '历史仍不良回仓'
              }}<input v-model.trim="form.defective" /></label
            ><label v-if="form.kind === 'PACK'">历史未签实退<input v-model.trim="form.returned" /></label
          ></template>
          <template v-if="form.kind === 'FEE'"
            ><label
              >已复核加工原单<select v-model="form.task_id">
                <option value="">请选择</option>
                <option v-for="t in data?.tasks || []" :key="t.id" :value="t.id">
                  {{ [t.source_no, t.source_line, t.partner, t.item, t.unit].filter(Boolean).join(' · ') }}
                </option>
              </select></label
            ><label
              >财务状态<select v-model="form.fee_status">
                <option value="FINANCE_PENDING">财务待核（不得确认）</option>
                <option value="UNCONFIRMED">已核原报未结（不自动确认）</option>
                <option value="SETTLED">历史已结（仅留原证）</option>
              </select></label
            ><label
              >已核原报总额（元）<input
                v-model.trim="form.fee_amount"
                inputmode="decimal"
                placeholder="未核价请留空" /></label
          ></template>
          <p class="carry-wide carry-balance" v-if="['REWORK', 'PACK', 'PROCESS'].includes(form.kind)" role="status">
            {{ carryStatus(form) }} · 历史已办部分不再收发
          </p>
          <label class="carry-wide"
            >原表核对依据<textarea
              v-model.trim="form.evidence"
              rows="2"
              maxlength="2000"
              placeholder="缺少依据可保存草稿，补齐后才能入账"
            />
          </label>
        </fieldset>
      </form>
      <form v-else id="carry-action" class="carry-form" @submit.prevent="send">
        <section class="carry-wide carry-facts">
          <p>截止 {{ decision.cutoff }} · {{ decision.owner }} 核实 · 原凭证日期 {{ decision.source_date }}</p>
          <p v-if="decision.kind !== 'FEE'">
            {{
              [
                decision.item_code,
                decision.item_name,
                decision.process_state,
                decision.part,
                decision.lot,
                decision.production_no,
              ]
                .filter(Boolean)
                .join(' · ')
            }}
          </p>
          <p v-else>
            {{
              [
                feeTask(decision.task_id)?.source_no,
                feeTask(decision.task_id)?.item,
                feeTask(decision.task_id)?.partner,
              ]
                .filter(Boolean)
                .join(' · ')
            }}
          </p>
          <strong
            >{{ amountTitle(decision.kind) }} {{ decision.quantity || '待补' }}
            {{ decision.unit || feeTask(decision.task_id)?.unit }} · {{ carryStatus(decision) }}</strong
          >
          <p v-if="decision.kind === 'FEE'">
            {{ decision.fee_amount ? '原报总额 ' + decision.fee_amount + ' 元' : '原报金额未核实' }}
          </p>
          <template v-if="decision.kind === 'PROCESS'">
            <p>
              {{ parties.find((p) => p.id === decision?.partner_id)?.name }} · 历史已收
              {{ decision.received }}，其中已领 {{ decision.issued }} {{ decision.unit }}
            </p>
            <p v-for="(f, i) in decision.inputs" :key="i">
              {{ f.source_no }} / {{ f.source_line }} · {{ f.item_name }} {{ f.process_state }} · 原发
              {{ f.quantity }}，耗 {{ f.consumed }}，退 {{ f.returned }}，余
              {{ balance(f.quantity, f.consumed, f.returned) }} {{ f.unit }}
            </p>
          </template>
          <p v-if="decision.kind === 'PACK'">
            {{ decision.counterparty }} · 已签 {{ decision.received }}，未签退回 {{ decision.returned }}，签后不良
            {{ decision.defective }} {{ decision.unit }}
          </p>
          <p v-if="decision.kind === 'REWORK'">
            {{ decision.counterparty }} · 良回 {{ decision.received }}，不良回 {{ decision.defective }}
            {{ decision.unit }}
          </p>
          <p>依据 {{ decision.evidence || '待补' }}</p>
          <p>{{ approve ? '仅承接截止余额，历史收发不重记，费用另行核对。' : '驳回后保留原记录，不入账。' }}</p>
        </section>
        <label class="carry-wide"
          >{{ approve ? '主管核对结论' : '驳回原因'
          }}<textarea v-model.trim="reason" maxlength="2000" required rows="2" :disabled="!!pending" />
        </label>
      </form>
      <p v-if="error" role="alert" class="fabric-row-error carry-note">{{ error }}</p>
      <p v-if="protectedDay(details.cutoff)" class="carry-note" role="alert">
        该截止日受 {{ lockedThrough }} 锁账保护，无法更改。
      </p>
      <template #actions>
        <template v-if="discardAsked"
          ><span role="alert">尚未保存，确认放弃这次填写？</span
          ><Button type="button" variant="outline" @click="discardAsked = false">继续填写</Button
          ><Button variant="destructive" type="button" @click="closeWork">放弃本次填写</Button></template
        >
        <template v-else-if="pending && !busy"><Button @click="send">用原内容重试</Button></template>
        <template v-else>
          <Button variant="outline" :disabled="busy" @click="leaveWork()">取消</Button>
          <Button
            type="submit"
            form="carry-action"
            :variant="decision && !approve ? 'destructive' : 'default'"
            :disabled="busy || protectedDay(details.cutoff) || (!!decision && !reason.trim())"
            >{{ decision ? (approve ? '确认承接' : '确认驳回') : '保存待复核' }}</Button
          >
        </template>
      </template>
    </WarehouseDetailDialog>
    <div v-if="data && visibleRows.length" ref="listRef" class="semi-setup-table">
      <table>
        <thead>
          <tr>
            <th>原凭证 / 日期</th>
            <th>承接类别 / 仓位或交接方</th>
            <th>产品 / 加工状态</th>
            <th class="carry-amount">数量 / 截止余额</th>
            <th>状态 / 经办人</th>
            <th class="carry-actions">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="r in visibleRows"
            :key="r.id"
            :data-carry-id="r.id"
            :class="{ 'carry-focused': targetId === r.id }"
            tabindex="-1"
          >
            <td data-label="原凭证 / 日期">
              <strong
                >{{ r.source_no }}<template v-if="r.source_line"> / {{ r.source_line }}</template></strong
              >
              <small>{{ r.source_date }}</small>
              <small v-if="targetId === r.id" class="current-note">当前定位的原单</small>
              <small v-if="!fixedCutoff || r.cutoff !== fixedCutoff" class="different-cutoff"
                >截止 {{ r.cutoff
                }}<template v-if="r.status === 'DRAFT' && fixedCutoff">
                  与统一截止日不一致，请原经办续填核实或主管驳回。</template
                ></small
              >
            </td>
            <td data-label="承接类别 / 仓位或交接方">
              {{ kinds[r.kind] }}<small>{{ carryPlace(r) || '待补' }}</small>
            </td>
            <td data-label="产品 / 加工状态">
              <strong>{{ r.item_name || feeTask(r.task_id)?.item || '待补产品' }}</strong>
              <small>{{ [r.item_code, r.part, r.process_state].filter(Boolean).join(' · ') }}</small>
              <small v-if="r.kind === 'FEE'">{{ feeTask(r.task_id)?.source_no }}</small>
            </td>
            <td data-label="数量 / 截止余额" class="carry-amount">
              <strong v-if="['PROCESS', 'REWORK', 'PACK'].includes(r.kind)">{{ carryStatus(r) }}</strong>
              <strong v-else-if="r.kind === 'FEE'">{{ r.fee_amount ? r.fee_amount + ' 元' : carryStatus(r) }}</strong>
              <strong v-else>{{ r.quantity || '待补' }} {{ r.unit }}</strong>
              <small v-if="r.kind === 'PROCESS'"
                >计划 {{ r.quantity }} · 已收 {{ r.received }} · 已领 {{ r.issued }}</small
              >
              <small v-else-if="r.kind === 'PACK' || r.kind === 'REWORK'">原发 {{ r.quantity }} {{ r.unit }}</small>
              <small v-else-if="r.kind === 'FEE'"
                >{{ r.quantity || '待补' }} {{ r.unit || feeTask(r.task_id)?.unit
                }}<template v-if="r.fee_amount"> · {{ carryStatus(r) }}</template></small
              >
            </td>
            <td data-label="状态 / 经办人">
              <StatusPill
                :label="r.status === 'POSTED' ? '已复核承接' : r.status === 'REJECTED' ? '已驳回' : '待复核'"
                :tone="r.status === 'POSTED' ? 'teal' : r.status === 'REJECTED' ? 'slate' : 'amber'"
              />
              <small
                >{{ r.owner }}<template v-if="r.reviewer"> · {{ r.reviewer }}复核</template></small
              >
              <small v-if="r.status === 'REJECTED' || approvalIssue(r)" class="different-cutoff">{{
                r.status === 'REJECTED' ? r.decision_reason : approvalIssue(r)
              }}</small>
            </td>
            <td data-label="操作" class="carry-actions">
              <div>
                <span v-if="r.status === 'DRAFT' && protectedDay(r.cutoff)">已锁账</span
                ><template v-else-if="r.status === 'DRAFT'"
                  ><Button
                    v-if="data.permissions?.operate && String(r.owner_id) === String(scope.owner.value)"
                    size="sm"
                    variant="outline"
                    @click="open(r)"
                    >续填</Button
                  >
                  <Button
                    v-if="data.permissions?.correct"
                    :disabled="mixed || !!approvalIssue(r) || (!!fixedCutoff && r.cutoff !== fixedCutoff)"
                    size="sm"
                    @click="chooseDecision(r, true)"
                    >复核</Button
                  >
                  <Button
                    v-if="data.permissions?.correct"
                    size="sm"
                    variant="destructive"
                    @click="chooseDecision(r, false)"
                    >驳回</Button
                  ></template
                ><template v-else-if="r.status === 'POSTED'"
                  ><RouterLink
                    v-for="(id, i) in r.original_ids || []"
                    :key="id"
                    :to="route(r, id, i)"
                    class="semi-source-link"
                    >{{ i ? '原发行' : '原单' }} ↗
                  </RouterLink></template
                >
              </div>
              <details>
                <summary :aria-label="r.source_no + ' 行 ' + r.source_line + ' 核对依据'">核对依据</summary>
                <div>
                  <p>截止 {{ r.cutoff }}</p>
                  <p v-if="r.production_no">生产单 {{ r.production_no }}</p>
                  <p v-if="r.lot">批号 {{ r.lot }}</p>
                  <p>核实 · {{ r.evidence || '缺少依据，待核实' }}</p>
                  <p v-if="r.status === 'POSTED' && r.decision_reason">复核 · {{ r.decision_reason }}</p>
                </div>
              </details>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else class="semi-setup-empty">{{ reading ? '正在读取期初原单…' : '暂无符合条件的期初原单。' }}</p>
  </section>
</template>
<style scoped>
.carry-form {
  padding: 18px 22px;
}
.carry-form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 180px), 1fr));
  align-items: start;
  gap: 13px;
  border: 0;
  min-width: 0;
}
.carry-form :deep(label) {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
  font-size: 14px;
}
.carry-form :deep(input),
.carry-form :deep(select),
.carry-form :deep(textarea) {
  border: 1px solid var(--input);
  border-radius: 6px;
  min-height: 36px;
  padding: 6px 9px;
  background: var(--background);
  width: 100%;
  min-width: 0;
}
.carry-form :deep(input[readonly]) {
  background: var(--muted);
  color: var(--muted-foreground);
}
.carry-wide {
  grid-column: 1/-1;
}
.carry-input {
  border-top: 1px solid var(--border);
  padding-top: 12px;
}
.carry-focused {
  outline: 2px solid var(--primary);
  outline-offset: -2px;
  background: var(--accent);
}
.carry-card small,
.carry-facts {
  overflow-wrap: anywhere;
}
.carry-input-header {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  align-self: end;
}
.carry-input-header button {
  margin-left: auto;
}
.carry-note {
  padding: 12px 22px;
}
.carry-facts,
.carry-balance {
  background: var(--muted);
  border-radius: 8px;
  padding: 12px 14px;
  font-size: 14px;
  line-height: 1.65;
}
.carry-facts {
  display: grid;
  gap: 6px;
  margin-bottom: 16px;
}
.carry-input-header span,
.carry-form small,
.semi-setup-toolbar span {
  font-size: 13px;
  color: var(--muted-foreground);
}

.carry-actions div {
  display: flex;
  gap: 6px;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
}
.carry-actions summary {
  cursor: pointer;
  color: var(--primary);
  font-size: 13px;
  padding-block: 3px;
  min-height: 24px;
}
.carry-card .carry-actions details[open] div {
  display: block;
  text-align: left;
  color: var(--muted-foreground);
  font-size: 13px;
  line-height: 1.6;
}
.carry-card td .different-cutoff {
  color: #92400e;
}
.carry-card td .current-note {
  color: var(--primary);
}
@media (min-width: 761px) {
  .carry-card .semi-setup-table :is(.carry-amount, .carry-actions) {
    text-align: right;
  }
  .carry-card .semi-setup-table table {
    table-layout: fixed;
    min-width: 58rem;
  }
  .carry-card th:nth-child(2) {
    width: 19%;
  }
  .carry-card th:nth-child(4) {
    width: 18%;
  }
  .carry-card th:nth-child(5) {
    width: 19%;
  }
  .carry-card th:last-child {
    width: 10.5rem;
  }
  .carry-card .semi-setup-table td {
    padding-block: 8px;
  }
}

@media (max-width: 760px) {
  .carry-actions div {
    justify-content: flex-start;
  }
  .carry-card .semi-setup-table {
    overflow: visible;
  }
  .carry-card table,
  .carry-card tbody,
  .carry-card td {
    display: block;
    min-width: 0;
    width: 100%;
    white-space: normal;
  }
  .carry-card thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .carry-card tr {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    border: 1px solid var(--border);
    border-radius: 8px;
    margin: 8px 0;
    padding: 10px;
    gap: 10px;
  }
  .carry-card .semi-setup-table tr td {
    border: 0;
    padding: 0;
    overflow-wrap: anywhere;
  }
  .carry-card td::before {
    content: attr(data-label);
    font-size: 12px;
    color: var(--muted-foreground);
    display: block;
    margin-bottom: 3px;
  }
  .carry-card td.carry-actions:has(details[open]) {
    grid-column: 1/-1;
  }
  .carry-card .carry-actions details[open] div {
    padding: 8px;
    background: var(--muted);
    border-radius: 6px;
  }
}
</style>
