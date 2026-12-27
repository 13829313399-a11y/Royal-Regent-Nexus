<script setup lang="ts">
import { computed, onMounted, ref, watch, nextTick } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { Button } from '@/components/ui/button'
import { http, getApiErrorMessage } from '@/lib/http'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'
import { semiMatches, semiVoucher } from './semiPresentation'
import { ClipboardList } from '@lucide/vue'
import type { SemiMasterRecord } from '@/api/semiMaster'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import SemiCatalogField from './SemiCatalogField.vue'
import SemiDecisionDialog from './SemiDecisionDialog.vue'
import { operationLabels } from './operations'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
type Kind = 'PROCESS_OUT' | 'REWORK_OUT' | 'PACK_WAIT' | 'UNSETTLED_FEE'
type Row = {
  fee_restricted?: boolean
  evidence_id: string
  kind: Kind
  source_no: string
  source_line: string
  source_date: string
  cutoff: string
  quantity: string
  unit: string
  reason: string
  status: 'PENDING_VERIFY' | 'VOID'
  original_id: string
  original_kind: string
  actor_name: string
  void_reason?: string
  verification?: string
  verification_notes?: string[]
  current_verification?: string
  current_verification_notes?: string[]
}
type Draft = {
  factory_id: 'huakang-c'
  request_id: string
  kind: Kind
  source_no: string
  source_line: string
  source_date: string
  cutoff: string
  quantity: string
  unit: string
  reason: string
  original_id: string
}
const props = defineProps<{ refreshKey?: number }>()
const route = useRoute()
const focused = computed(() => (typeof route.query.clue === 'string' ? route.query.clue : ''))
const table = ref<HTMLElement>()
function focusClue() {
  if (!focused.value) return
  const row = Array.from(table.value?.querySelectorAll<HTMLElement>('[data-clue]') || []).find(
    (r) => r.dataset.clue === focused.value,
  )
  row?.scrollIntoView?.({ block: 'center' })
  row?.focus({ preventScroll: true })
}
watch(focused, () => {
  clearFilters()
  void nextTick(focusClue)
})
watch(
  () => props.refreshKey,
  () => void load(),
)
const endpoint = '/warehouse-operations/semi/inventory-setup/unfinished'
const labels: Record<Kind, string> = {
  PROCESS_OUT: '加工在外',
  REWORK_OUT: '返修在外',
  PACK_WAIT: '包装待签',
  UNSETTLED_FEE: '未结费用（参考）',
}
type VoidDraft = { factory_id: 'huakang-c'; request_id: string; evidence_id: string; reason: string }
const scope = useSemiCommandScope<Draft | VoidDraft>('semi-unfinished-pending-huakang-c')
const rows = ref<Row[]>([]),
  docs = ref<WarehouseDocument[]>([]),
  correct = ref(false),
  error = ref(''),
  busy = ref(false)
const draft = ref<Draft>(),
  frozen = ref<Draft>(),
  voidTarget = ref<Row>(),
  voidReason = ref(''),
  voidRequest = ref('')
const filter = ref<Kind | ''>(''),
  search = ref(''),
  state = ref(''),
  loading = ref(true)
const lockedThrough = ref(''),
  defaultCutoff = ref(''),
  message = ref('')
const units = ref<SemiMasterRecord[]>([])
const confirmation = ref<InstanceType<typeof SemiDecisionDialog>>()
function clearFilters() {
  filter.value = ''
  search.value = ''
  state.value = ''
}
function protectedDay(day: string) {
  return !!day && day.slice(0, 7) <= lockedThrough.value
}
const invalid = computed(() => {
  const row = draft.value
  if (!row || frozen.value) return ''
  if (protectedDay(row.cutoff)) return '截至 ' + lockedThrough.value + ' 已锁账，不能补录至该日。'
  if (row.source_date > row.cutoff || row.cutoff > shanghaiToday())
    return '原单日期不能晚于截止日，截止日不能晚于今天。'
  if (!row.source_no.trim() || !row.source_line.trim() || !row.source_date || !row.cutoff)
    return '请填写原单号、行号、原单日期和截止日。'
  if (
    row.quantity &&
    (!/^\d+(\.\d{1,6})?$/.test(row.quantity) || Number(row.quantity) <= 0 || Number(row.quantity) >= 1e12)
  )
    return '请填写小于一万亿的正数，最多六位小数。'
  if (!row.quantity || !row.unit || !row.reason.trim()) return '请补齐原清册数值、单位和待核说明。'
  return ''
})
const frozenVoid = ref<VoidDraft>()
const editKey = 'semi-unfinished-edit-huakang-c'
type Edit = { owner: string; draft?: Draft; voidId?: string; voidReason?: string; voidRequest?: string }
let editingRestore = false
function readEdit(): Edit | undefined {
  try {
    const value = JSON.parse(sessionStorage.getItem(editKey) || 'null')
    return value?.owner ? value : undefined
  } catch {
    return undefined
  }
}
function clearEdit() {
  try {
    sessionStorage.removeItem(editKey)
  } catch {}
}
function discardForeignEdit() {
  const owner = scope.owner.value,
    edit = readEdit()
  // This component may not be mounted while accounts change. Check the
  // persisted owner on the first mount as well as subsequent identity changes;
  // an unconfirmed/logged-out session must not erase a same-account draft.
  if (owner && edit && edit.owner !== owner) clearEdit()
}
watch(scope.owner, discardForeignEdit, { immediate: true, flush: 'sync' })
function saveEdit() {
  if (editingRestore || !scope.ready.value || !scope.owner.value || scope.pending.value) return
  if (draft.value || voidTarget.value) {
    try {
      sessionStorage.setItem(
        editKey,
        JSON.stringify({
          owner: scope.owner.value,
          draft: draft.value,
          voidId: voidTarget.value?.evidence_id,
          voidReason: voidReason.value,
          voidRequest: voidRequest.value,
        }),
      )
    } catch {}
  }
}
watch([draft, voidTarget, voidReason, voidRequest], saveEdit, { deep: true })
const editing = computed(() => !!draft.value || !!voidTarget.value)
async function cancelEdit() {
  const before = draft.value || voidTarget.value
  if (
    (draft.value?.source_no ||
      draft.value?.quantity ||
      draft.value?.original_id ||
      draft.value?.reason ||
      voidReason.value) &&
    !(await confirmation.value?.ask('放弃本次填写？', '尚未保存的内容会丢失，原来的线索和账目不变。'))
  )
    return
  if (before !== (draft.value || voidTarget.value)) return
  if (busy.value || frozen.value || frozenVoid.value) return
  draft.value = undefined
  voidTarget.value = undefined
  voidReason.value = ''
  clearEdit()
}
let loadEpoch = 0
function restore() {
  discardForeignEdit()
  const saved = scope.pending.value
  if (!correct.value) return
  if (!saved) {
    const edit = readEdit()
    if (!edit || edit.owner !== scope.owner.value) return
    editingRestore = true
    if (edit.draft) draft.value = { ...edit.draft }
    if (edit.voidId) {
      voidTarget.value = rows.value.find((r) => r.evidence_id === edit.voidId && r.status === 'PENDING_VERIFY')
      voidReason.value = edit.voidReason || ''
      voidRequest.value = edit.voidRequest || ''
    }
    editingRestore = false
    return
  }
  if (saved.action === 'save' && 'kind' in saved.payload) {
    draft.value = { ...saved.payload }
    frozen.value = saved.payload
  }
  if (saved.action === 'void' && 'evidence_id' in saved.payload) {
    const command = saved.payload
    voidTarget.value = rows.value.find((r) => r.evidence_id === command.evidence_id)
    if (voidTarget.value) {
      voidReason.value = command.reason
      voidRequest.value = command.request_id
      frozenVoid.value = command
    }
  }
  error.value = '原提交结果未明，请核对原件或用原内容重试。'
}
const visible = computed(() =>
  rows.value.filter(
    (r) =>
      (!filter.value || r.kind === filter.value) &&
      (!state.value || r.status === state.value) &&
      semiMatches(
        [r.source_no, r.source_line, r.reason, r.void_reason, r.actor_name, r.unit, r.source_date]
          .filter(Boolean)
          .join(' '),
        search.value,
      ),
  ),
)
const choices = computed(() =>
  docs.value.filter(
    (r) =>
      !r.reversed &&
      draft.value &&
      {
        PROCESS_OUT: ['TASK', 'PROCESS_SEND'],
        REWORK_OUT: ['REWORK_SEND'],
        PACK_WAIT: ['PACK_SEND'],
        UNSETTLED_FEE: ['TASK', 'PROCESS_RETURN'],
      }[draft.value.kind].includes(r.kind),
  ),
)
function setKind() {
  const item = draft.value
  if (!item) return
  item.original_id = ''
  if (item.kind === 'UNSETTLED_FEE') {
    item.unit = '元'
    item.quantity = ''
  } else if (item.unit === '元') {
    item.unit = ''
    item.quantity = ''
  }
}
function fillFromOriginal() {
  const item = draft.value
  const original = choices.value.find((r) => r.id === item?.original_id)
  if (!item || !original) return
  if (!item.source_no) {
    item.source_no = semiVoucher(original.data.source_no)
    if (item.source_line === '1' && original.data.source_line) item.source_line = original.data.source_line
    item.source_date = original.business_date
  }
  if (!item.unit && item.kind !== 'UNSETTLED_FEE') item.unit = original.data.unit
}
async function load() {
  const ticket = scope.readTicket(),
    epoch = ++loadEpoch
  loading.value = true
  try {
    const result = (await http.get(endpoint, { params: { factory_id: 'huakang-c' } })).data
    if (!scope.validRead(ticket) || epoch !== loadEpoch) return
    if (!Array.isArray(result?.rows) || !result?.permissions) throw new Error('未完清册响应不完整，请刷新核对')
    rows.value = result.rows
    correct.value = result.permissions.correct === true
    lockedThrough.value = result.locked_months?.at(-1) || ''
    units.value = result.unit_options || []
    defaultCutoff.value = result.cutoff_state?.cutoff || ''
    if (!correct.value) {
      draft.value = undefined
      voidTarget.value = undefined
      frozen.value = undefined
      frozenVoid.value = undefined
    }
    const resultDocs = Array.isArray(result.original_options) ? result.original_options : []
    if (scope.validRead(ticket) && epoch === loadEpoch) {
      docs.value = resultDocs
      error.value = ''
      if (!draft.value && !voidTarget.value) restore()
      void nextTick(focusClue)
    }
  } catch (e) {
    if (scope.validRead(ticket) && epoch === loadEpoch) {
      correct.value = false
      rows.value = []
      docs.value = []
      units.value = []
      error.value = getApiErrorMessage(e)
    }
  } finally {
    if (epoch === loadEpoch) loading.value = false
  }
}
watch(scope.identity, () => {
  loadEpoch++
  editingRestore = true
  rows.value = []
  docs.value = []
  clearFilters()
  message.value = ''
  units.value = []
  lockedThrough.value = defaultCutoff.value = ''
  correct.value = false
  busy.value = false
  draft.value = undefined
  voidTarget.value = undefined
  frozen.value = undefined
  frozenVoid.value = undefined
  error.value = ''
  discardForeignEdit()
  editingRestore = false
  if (scope.ready.value) void load()
})
onMounted(load)
function begin() {
  if (!correct.value || scope.pending.value || busy.value || editing.value) return
  draft.value = {
    factory_id: 'huakang-c',
    request_id: warehouseRequestId(),
    kind: 'PROCESS_OUT',
    source_no: '',
    source_line: '1',
    source_date: defaultCutoff.value || shanghaiToday(),
    cutoff: defaultCutoff.value || shanghaiToday(),
    quantity: '',
    unit: '',
    reason: '',
    original_id: '',
  }
  frozen.value = undefined
}
async function save() {
  if (!draft.value || !correct.value || busy.value || invalid.value) return
  const payload = frozen.value || { ...draft.value }
  const ticket = scope.start('save', payload)
  if (!ticket) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    await http.post(endpoint, payload)
    if (scope.valid(ticket)) {
      scope.finish(ticket)
      draft.value = undefined
      frozen.value = undefined
      clearEdit()
      clearFilters()
      message.value = '已登记 ' + payload.source_no + ' 的待核线索，库存和费用不变。'
      await load()
    }
  } catch (e) {
    if (scope.valid(ticket)) {
      frozen.value = uncertainSemiCommand(e) ? payload : undefined
      if (!frozen.value) scope.finish(ticket)
      error.value = frozen.value ? '结果未明，请用原内容重试。' : getApiErrorMessage(e)
    }
  } finally {
    if (scope.valid(ticket) || !scope.pending.value) busy.value = false
  }
}
function startVoid(row: Row) {
  if (!correct.value || scope.pending.value || busy.value || editing.value || protectedDay(row.cutoff)) return
  voidTarget.value = row
  voidReason.value = ''
  voidRequest.value = warehouseRequestId()
  frozenVoid.value = undefined
}
async function revoke() {
  if (
    !voidTarget.value ||
    !voidReason.value.trim() ||
    busy.value ||
    !correct.value ||
    (!frozenVoid.value && protectedDay(voidTarget.value.cutoff))
  )
    return
  const payload = frozenVoid.value || {
    factory_id: 'huakang-c' as const,
    request_id: voidRequest.value,
    evidence_id: voidTarget.value.evidence_id,
    reason: voidReason.value.trim(),
  }
  const ticket = scope.start('void', payload)
  if (!ticket) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    await http.post(endpoint + '/void', payload)
    if (scope.valid(ticket)) {
      scope.finish(ticket)
      message.value = '线索 ' + voidTarget.value.source_no + ' 已作废，原登记保留。'
      voidTarget.value = undefined
      frozenVoid.value = undefined
      clearEdit()
      await load()
    }
  } catch (e) {
    if (scope.valid(ticket)) {
      frozenVoid.value = uncertainSemiCommand(e) ? payload : undefined
      if (!frozenVoid.value) scope.finish(ticket)
      error.value = frozenVoid.value ? '结果未明，请用原内容重试。' : getApiErrorMessage(e)
    }
  } finally {
    if (scope.valid(ticket) || !scope.pending.value) busy.value = false
  }
}
function link(row: Row) {
  const section = row.kind === 'PACK_WAIT' ? 'inventory' : row.kind === 'REWORK_OUT' ? 'exceptions' : 'receipts'
  const view = row.kind === 'PACK_WAIT' ? 'packaging' : row.kind === 'REWORK_OUT' ? 'rework' : 'processing'
  return {
    path: '/modules/pmc-warehouse/semi-finished-warehouse/' + section,
    query: { factory: 'huakang-c', view, record: row.original_id },
  }
}
const working = computed(() => loading.value || busy.value || !!scope.pending.value)
defineExpose({ begin, editing, working, mayCreate: computed(() => correct.value && !scope.pending.value) })
</script>
<template>
  <section class="semi-setup-card semi-flat-records unfinished" aria-label="未完业务清册">
    <SemiDecisionDialog ref="confirmation" />
    <p v-if="focused && !loading && !rows.some((r) => r.evidence_id === focused)" class="semi-setup-feedback">
      未找到对应的待核线索。
    </p>
    <div class="semi-setup-toolbar">
      <label class="semi-count-query"
        >查找线索<input v-model="search" type="search" aria-label="查找线索" placeholder="原单号 / 登记人 / 待核说明"
      /></label>
      <label
        >类型<select v-model="filter" aria-label="未完清册类型">
          <option value="">全部类型</option>
          <option v-for="(text, key) in labels" :key="key" :value="key">{{ text }}</option>
        </select></label
      >
      <label
        >状态<select v-model="state" aria-label="线索状态">
          <option value="">全部状态</option>
          <option value="PENDING_VERIFY">待核</option>
          <option value="VOID">已作废</option>
        </select></label
      >
      <Button variant="ghost" :disabled="!(filter || state || search)" @click="clearFilters">清空筛选</Button>
      <span v-if="!loading" class="semi-count-total">{{ visible.length }} 笔</span>
    </div>
    <p v-if="error && !editing" role="alert" class="fabric-row-error semi-setup-feedback">{{ error }}</p>
    <p v-if="message && !editing" role="status" class="fabric-message semi-setup-feedback">{{ message }}</p>
    <p v-if="loading" role="status" class="semi-setup-empty">正在读取待核线索…</p>
    <div v-else-if="visible.length" ref="table" class="semi-setup-table clue-table">
      <table>
        <thead>
          <tr>
            <th>原单 / 原单日期</th>
            <th>线索类型</th>
            <th>截止日</th>
            <th>清册参考数</th>
            <th>状态 / 依据</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="r in visible"
            :key="r.evidence_id"
            :data-clue="r.evidence_id"
            tabindex="-1"
            :class="{ 'clue-focus': focused === r.evidence_id }"
          >
            <td data-label="原单 / 原单日期">
              <strong>{{ r.source_no }} / {{ r.source_line }}</strong
              ><small>{{ r.source_date }}</small>
            </td>
            <td data-label="线索类型">{{ labels[r.kind] }}</td>
            <td data-label="截止日">{{ r.cutoff }}</td>
            <td data-label="清册参考数">{{ r.fee_restricted ? '金额受限' : r.quantity + ' ' + r.unit }}</td>
            <td data-label="状态 / 依据" class="clue-status">
              <strong>{{
                r.status === 'VOID'
                  ? '已作废'
                  : r.current_verification === 'MISMATCH' && r.original_id
                    ? '待核差异'
                    : '待核'
              }}</strong>
              · {{ r.actor_name }}
              <small v-if="!r.fee_restricted">{{ r.reason }}</small>
              <small v-if="r.void_reason">作废原因 {{ r.void_reason }}</small>
              <small v-for="note in r.original_id ? r.current_verification_notes : []" :key="note">{{ note }}</small>
            </td>
            <td data-label="操作" class="clue-actions">
              <RouterLink v-if="r.original_id" :to="link(r)" class="semi-source-link">查看原业务</RouterLink>
              <span v-else-if="!correct">待补原业务</span>
              <template v-if="correct && r.status === 'PENDING_VERIFY'">
                <span v-if="protectedDay(r.cutoff)">已锁账</span>
                <Button
                  v-else
                  :disabled="!!scope.pending.value || editing || busy"
                  size="sm"
                  variant="outline"
                  class="text-destructive"
                  @click="startVoid(r)"
                  >作废线索</Button
                >
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="!error" class="semi-setup-empty">
      {{ filter || search || state ? '没有符合条件的线索。' : '暂无待核线索。' }}
    </p>

    <WarehouseDetailDialog
      v-if="draft || voidTarget"
      :title="draft ? '登记待核线索' : '作废待核线索'"
      :icon="ClipboardList"
      :wide="!!draft"
      close-label="关闭待核线索"
      @close="cancelEdit"
    >
      <p v-if="error" role="alert" class="fabric-row-error">{{ error }}</p>
      <form v-if="draft" id="semi-clue-form" @submit.prevent="save">
        <fieldset class="unfinished-form" :disabled="busy || !!frozen">
          <label
            >线索类型<select v-model="draft.kind" aria-label="线索类型" @change="setKind">
              <option v-for="(text, key) in labels" :value="key" :key="key">{{ text }}</option>
            </select></label
          >
          <label class="clue-original"
            >关联原业务（选填）<select v-model="draft.original_id" aria-label="清册原业务" @change="fillFromOriginal">
              <option value="">未查实，暂不关联</option>
              <option
                v-for="r in choices"
                :key="r.id"
                :value="r.id"
                :disabled="!!draft.cutoff && r.business_date > draft.cutoff"
              >
                {{ operationLabels[r.kind] }} · {{ semiVoucher(r.data.source_no) || r.business_date }} /
                {{ r.data.source_line || '未登记行号' }} · {{ r.data.item_code }} {{ r.data.quantity }} {{ r.data.unit
                }}{{ r.business_date > draft.cutoff ? ' · 晚于截止日' : '' }}
              </option>
            </select></label
          >
          <label>原单号<input v-model.trim="draft.source_no" required maxlength="128" aria-label="清册原单号" /></label>
          <label
            >原单行<input v-model.trim="draft.source_line" required maxlength="128" aria-label="清册原单行"
          /></label>
          <label
            >原单日期<input
              type="date"
              v-model="draft.source_date"
              :max="draft.cutoff || shanghaiToday()"
              required
              aria-label="清册原单日期"
          /></label>
          <label
            >截止日<input type="date" v-model="draft.cutoff" required :max="shanghaiToday()" aria-label="清册截止日"
          /></label>
          <label
            >{{ draft.kind === 'UNSETTLED_FEE' ? '清册参考金额' : '待核数量'
            }}<input
              v-model.trim="draft.quantity"
              required
              maxlength="32"
              inputmode="decimal"
              aria-label="清册待核数量"
          /></label>
          <label
            >原清册单位
            <input
              v-if="draft.kind === 'UNSETTLED_FEE'"
              v-model.trim="draft.unit"
              maxlength="32"
              required
              aria-label="清册原单位"
            />
            <SemiCatalogField
              v-else
              v-model="draft.unit"
              label="清册原单位"
              :records="units"
              allow-paper
              required
              :max-length="32"
            />
          </label>
          <label class="unfinished-wide"
            >原件依据 / 待核说明<textarea
              v-model.trim="draft.reason"
              required
              rows="2"
              maxlength="1000"
              aria-label="清册依据"
            />
          </label>
          <p class="unfinished-wide">登记后只留待核线索。补齐凭证并复核后，沿原业务办理。</p>
        </fieldset>
      </form>
      <div v-else-if="voidTarget" class="unfinished-form">
        <div class="unfinished-wide">
          <strong>{{ voidTarget.source_no }} / {{ voidTarget.source_line }} · {{ labels[voidTarget.kind] }}</strong>
          <p>
            截至 {{ voidTarget.cutoff }} · {{ voidTarget.quantity }} {{ voidTarget.unit }} · {{ voidTarget.reason }}
          </p>
          <p>仅作废该线索，原登记保留，库存和费用不变。</p>
        </div>
        <label class="unfinished-wide"
          >作废原因<textarea
            v-model.trim="voidReason"
            rows="2"
            maxlength="1000"
            aria-label="清册作废原因"
            :disabled="busy || !!frozenVoid"
          />
        </label>
      </div>
      <template #actions>
        <p v-if="invalid" class="clue-message" role="status">{{ invalid }}</p>
        <Button variant="outline" :disabled="busy || !!frozen || !!frozenVoid" @click="cancelEdit">取消</Button>
        <Button v-if="draft" type="submit" form="semi-clue-form" :disabled="busy || !correct || !!invalid">{{
          frozen ? '用原内容重试' : '保存待核线索'
        }}</Button>
        <Button
          v-else-if="voidTarget"
          variant="destructive"
          :disabled="busy || !correct || !voidReason.trim()"
          @click="revoke"
          >{{ frozenVoid ? '用原内容重试' : '确认作废' }}</Button
        >
      </template>
    </WarehouseDetailDialog>
  </section>
</template>
<style scoped>
.clue-focus {
  outline: 2px solid var(--primary);
  outline-offset: -2px;
}
.clue-actions,
.clue-table th:last-child {
  text-align: right;
}
.clue-actions > * + * {
  margin-left: 10px;
}
.clue-status {
  width: 31%;
}
.unfinished input[type='search'] {
  padding-inline: 10px;
  border: 1px solid var(--input);
  border-radius: var(--radius);
}
.unfinished-form {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  padding-block: 4px;
  font-size: 14px;
  min-width: 0;
}
.unfinished-form label {
  display: grid;
  gap: 5px;
  min-width: 0;
}
.unfinished-form :deep(:is(input, select, textarea)) {
  min-width: 0;
  width: 100%;
  border: 1px solid var(--input);
  border-radius: var(--radius);
  padding: 8px;
  background: var(--card);
}
.unfinished-form p,
.clue-message {
  color: var(--muted-foreground);
  font-size: 13px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}
.clue-message {
  margin-right: auto;
}
.clue-original {
  grid-column: span 2;
}
.unfinished-wide {
  grid-column: 1/-1;
  overflow-wrap: anywhere;
}
@media (max-width: 850px) {
  .unfinished-form {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  }
  .clue-original {
    grid-column: 1/-1;
  }
  .clue-table table,
  .clue-table tbody {
    display: block;
    min-width: 0;
  }
  .clue-table thead {
    position: absolute;
    display: block;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .clue-table tr {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 9px;
    padding: 12px 0;
    border-bottom: 1px solid var(--border);
  }
  .clue-table td {
    display: block;
    padding: 0;
    min-width: 0;
    border: 0;
  }
  .clue-table td:is(.clue-actions, .clue-status) {
    grid-column: 1/-1;
    width: auto;
  }
  .clue-table td:not(.clue-actions)::before {
    content: attr(data-label);
    display: block;
    color: var(--muted-foreground);
    font-size: 12px;
  }
}
@media (max-width: 540px) {
  .unfinished-form {
    grid-template-columns: minmax(0, 1fr);
  }
  .clue-message {
    width: 100%;
  }
}
</style>
