<script setup lang="ts">
import { useTemplateRef } from 'vue'
import SemiDecisionDialog from './SemiDecisionDialog.vue'
import { computed, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { eligibleIssueStock } from './semiStockEntry'
import { receiptMicros } from './semiReceiptQuantity'
import { PackageCheck } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import {
  warehouseOperationsApi as api,
  type WarehouseOperationsWorkspace,
  type WarehouseBulkIssue,
  type WarehouseDocument,
} from '@/api/warehouseOperations'
import { remaining, hasUnissuedRemainder } from './operations'
import { semiVoucher, semiMatches, semiDocumentSearch } from './semiPresentation'
import { shanghaiToday } from './semiInventorySetup'
import { warehouseRequestId } from './requestIdentity'
import { getApiErrorMessage } from '@/lib/http'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
const props = defineProps<{ workspace: WarehouseOperationsWorkspace; search: string }>()
const emit = defineEmits<{ saved: [] }>()
const scope = useSemiCommandScope<WarehouseBulkIssue>('semi-request-group-huakang-c')
const rereadRequired = ref(false),
  rereading = ref(false),
  rereadNote = ref('')
const refreshed = ref<WarehouseOperationsWorkspace>()
const currentWorkspace = computed(() =>
  refreshed.value && refreshed.value.revision >= props.workspace.revision ? refreshed.value : props.workspace,
)
async function reread() {
  if (busy.value || rereading.value || pending.value) return
  const ticket = scope.readTicket()
  rereading.value = true
  try {
    const w = await api.workspace('semi')
    if (scope.validRead(ticket)) {
      refreshed.value = w
      rereadRequired.value = false
      error.value = ''
      rereadNote.value = '已重新读取原单及库存；保留本次填写，请核对最新余量后重新确认。未自动提交。'
    }
  } catch (e) {
    if (scope.validRead(ticket)) rereadNote.value = getApiErrorMessage(e) + '；未成功重新读取，不能提交。'
  } finally {
    if (scope.validRead(ticket)) rereading.value = false
  }
}

const requests = computed(() =>
  currentWorkspace.value.documents.filter(
    (r) => r.kind === 'REQUEST' && hasUnissuedRemainder(r) && !!r.data.production_no,
  ),
)
const groups = computed(() =>
  [...new Set(requests.value.map((r) => r.data.production_no))]
    .map((no) => ({ no, rows: requests.value.filter((r) => r.data.production_no === no) }))
    .filter((g) => g.rows.length > 1 && g.rows.some((r) => semiMatches(semiDocumentSearch(r), props.search))),
)
const order = ref(''),
  open = ref(false),
  date = ref(shanghaiToday()),
  reason = ref(''),
  error = ref(''),
  busy = ref(false)
const discardAsked = ref(false),
  initialDraft = ref('')
const lines = ref<{ original_id: string; batch_id: string; quantity: string; counterparty: string }[]>([])
const filledCount = computed(() => lines.value.filter((l) => l.batch_id || l.quantity.trim()).length)
const hiddenCount = computed(
  () =>
    lines.value.filter(
      (l) => !!req(l.original_id) && !semiMatches(semiDocumentSearch(req(l.original_id)!), props.search),
    ).length,
)
function lineLimit(l: (typeof lines.value)[number]) {
  const r = req(l.original_id),
    b = choices(r).find((x) => x.id === l.batch_id)
  if (!r || !b) return undefined
  const remain = remaining(r.data.quantity, r.issued_quantity)
  return Number(remain) <= Number(b.available_quantity) ? remain : b.available_quantity
}
function lineError(l: (typeof lines.value)[number]) {
  if (!l.batch_id && !l.quantity.trim()) return ''
  if (!l.batch_id) return '请选择该申请的合规库存批次。'
  if (receiptMicros(l.quantity, false) === undefined) return '请输入有效正数。'
  if (!choices(req(l.original_id)).some((b) => b.id === l.batch_id)) return '选中批次已不可发，请重新核对。'
  const r = req(l.original_id),
    limit = lineLimit(l)
  if (!r || !hasUnissuedRemainder(r) || r.data.counterparty !== l.counterparty)
    return '原申请已办完或领用方变化，请重新核对。'
  if (!r || limit === undefined || !(Number(l.quantity) > Number(limit))) return ''
  return `申请 ${semiVoucher(r.data.source_no) || '原号未明'} / ${r.data.source_line} · ${r.data.item_code} ${r.data.item_name}：本行最多可发 ${limit} ${r.data.unit}，本次填 ${l.quantity} ${r.data.unit}。`
}
const pending = computed(() => scope.pending.value?.payload)
const mayOperate = computed(() => props.workspace.permissions.operate && scope.ready.value)
const req = (id: string) => currentWorkspace.value.documents.find((r) => r.id === id)
function choices(row?: WarehouseDocument) {
  return row
    ? currentWorkspace.value.stock.filter(
        (b) =>
          Number(b.available_quantity) > 0 &&
          eligibleIssueStock(b,row),
      )
    : []
}
function begin(no: string) {
  rereadRequired.value = false
  rereadNote.value = ''
  refreshed.value = undefined
  if (!mayOperate.value || busy.value || pending.value) return
  order.value = no
  lines.value = requests.value
    .filter((r) => r.data.production_no === no)
    .map((r) => ({ original_id: r.id, batch_id: '', quantity: '', counterparty: r.data.counterparty }))
  date.value = shanghaiToday()
  reason.value = ''
  error.value = ''
  discardAsked.value = false
  initialDraft.value = draftKey()
  open.value = true
}
function resume() {
  if (!pending.value) return
  discardAsked.value = false
  const p = pending.value
  date.value = p.business_date
  reason.value = p.reason
  lines.value = p.items.map((i) => ({
    original_id: i.original_id || '',
    batch_id: i.batch_id,
    quantity: i.quantity,
    counterparty: i.counterparty,
  }))
  order.value = req(lines.value[0]?.original_id || '')?.data.production_no || '原申请待核'
  open.value = true
}
function draftKey() {
  return JSON.stringify([date.value, reason.value, lines.value])
}
const dirty = computed(() => initialDraft.value !== draftKey())
const missing = computed(() =>
  !filledCount.value ? '至少填写一笔实际发料' : lines.value.map(lineError).filter(Boolean).join('；'),
)
function close() {
  if (busy.value) return
  if (pending.value || !dirty.value) open.value = false
  else discardAsked.value = true
}
async function canLeave() {
  return (
    !busy.value &&
    (!open.value ||
      !!pending.value ||
      !dirty.value ||
      !!(await decisionPrompt.value?.ask('放弃这次发料？', '申请单尚未提交，离开将清除已选批次及填写的实发数量。')))
  )
}
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate(canLeave)
watch(
  [date, reason, lines],
  () => {
    if (!pending.value && !rereadRequired.value) error.value = ''
  },
  { deep: true },
)

watch(scope.identity, () => {
  rereadRequired.value = false
  rereading.value = false
  rereadNote.value = ''
  refreshed.value = undefined
  lines.value = []
  open.value = false
  busy.value = false
  error.value = ''
  order.value = ''
})
async function save() {
  if (!mayOperate.value || busy.value || (!pending.value && (rereadRequired.value || rereading.value))) return
  const filled = lines.value.filter((l) => l.batch_id || l.quantity.trim())
  if (
    !pending.value &&
    (!filled.length ||
      filled.some(
        (l) =>
          !l.batch_id ||
          receiptMicros(l.quantity, false) === undefined ||
          !choices(req(l.original_id)).some((b) => b.id === l.batch_id),
      ))
  ) {
    error.value = '至少选择一笔实发；选中批次必须填写有效数量，空白行不发。请核对批次归属。'
    return
  }
  if (!pending.value) {
    const invalid = filled.map(lineError).filter(Boolean)
    if (invalid.length) {
      error.value = '整批未发，请修正上方标红的申请行；其他行输入保留。'
      return
    }
  }
  const p = pending.value ?? {
    factory_id: 'huakang-c' as const,
    request_id: warehouseRequestId(),
    expected_revision: currentWorkspace.value.revision,
    business_date: date.value,
    reason: reason.value,
    counterparty: filled[0]?.counterparty || '',
    items: filled,
  }
  const ticket = scope.start('group', p)
  if (!ticket) return
  busy.value = true
  error.value = ''
  try {
    await api.bulkIssue('semi', p)
    if (scope.valid(ticket)) {
      scope.finish(ticket)
      open.value = false
      emit('saved')
    }
  } catch (e) {
    if (scope.valid(ticket)) {
      if (!uncertainSemiCommand(e)) scope.finish(ticket)
      error.value = uncertainSemiCommand(e) ? '尚未确认配套发料是否入账。请核对本单，用原内容重试。' : getApiErrorMessage(e)
      if (!uncertainSemiCommand(e) && (e as { response?: { status?: number } })?.response?.status === 409) {
        rereadRequired.value = true
        rereadNote.value = '本次未成功登记，请重新读取原单；不自动提交。'
      }
    }
  } finally {
    if (scope.validRead(ticket) || !scope.pending.value) busy.value = false
  }
}
const decisionPrompt = useTemplateRef<InstanceType<typeof SemiDecisionDialog>>('decisionPrompt')

function discardRequest() {
  discardAsked.value = false
  open.value = false
}
</script>
<template>
  <div v-if="(mayOperate && groups.length) || pending" class="semi-request-group">
    <label v-if="groups.length"
      >同生产单配套<select aria-label="配套生产单（含筛选外申请）" v-model="order">
        <option value="">请选择生产单</option>
        <option v-for="g in groups" :key="g.no" :value="g.no">{{ g.no }}（{{ g.rows.length }} 笔待发）</option>
      </select></label
    >
    <Button
      v-if="mayOperate && groups.length"
      variant="outline"
      :disabled="!order || !!pending || open"
      @click="begin(order)"
      >同单配套发料</Button
    >
    <p v-if="pending" role="status">
      原配套请求结果未明，不能新建或自动重发。<Button variant="outline" size="sm" @click="resume"
        >核对上次提交 / 重试</Button
      >
    </p>
    <WarehouseDetailDialog
      v-if="open"
      :title="'同单配套发料 · ' + order"
      :icon="PackageCheck"
      close-label="关闭配套发料"
      wide
      @close="close"
    >
      <form id="semi-request-group" @submit.prevent="save">
        <p>
          每行沿原申请核对待发，仅选择归属同一生产单的库存；归属未明或跨单批次不可默认借用。任一行被拒，整批不入账。未选批次且数量空白的申请不发，原申请余量不变。
        </p>
        <p role="status">
          同单 {{ lines.length }} 笔 · 已填写 {{ filledCount }} 笔 · 原筛选外
          {{ hiddenCount }} 笔（均可核对，不自动选中）
        </p>
        <fieldset :disabled="busy || !!pending">
          <label>实际业务日期<input type="date" v-model="date" required /></label>
          <div v-for="(line, i) in lines" :key="line.original_id" class="semi-group-line">
            <div>
              <strong
                >{{ semiVoucher(req(line.original_id)?.data.source_no) || '原申请待核' }} /
                {{ req(line.original_id)?.data.source_line }}</strong
              ><small
                >{{ req(line.original_id)?.data.item_code }} · {{ req(line.original_id)?.data.item_name
                }}<template v-if="req(line.original_id)?.data.part"> · {{ req(line.original_id)?.data.part }}</template>
                · {{ req(line.original_id)?.data.process_state }} · {{ line.counterparty }}</small
              ><small
                v-if="req(line.original_id) && !semiMatches(semiDocumentSearch(req(line.original_id)!), props.search)"
                >原筛选外申请</small
              ><small v-if="req(line.original_id)"
                >待发 {{ remaining(req(line.original_id)!.data.quantity, req(line.original_id)!.issued_quantity) }}
                {{ req(line.original_id)?.data.unit }}</small
              >
            </div>
            <label
              >合规库存<select v-model="line.batch_id" :aria-label="'配套批次' + (i + 1)">
                <option value="">不办理本行</option>
                <option v-for="b in choices(req(line.original_id))" :key="b.id" :value="b.id">
                  {{ b.item_code }} · {{ b.production_no || '生产单归属未明' }} / {{ b.location_label || b.location }} /
                  {{ b.lot }} / {{ semiVoucher(b.source_no) }} / 可发{{ b.available_quantity }} {{ b.unit }}
                </option></select
              ><small v-if="!choices(req(line.original_id)).length">暂无合规可发批次</small></label
            >
            <label
              >实际发出<input
                v-model="line.quantity"
                inputmode="decimal"
                :aria-label="'配套实发' + (i + 1)"
                :aria-invalid="!!lineError(line) && !pending"
              /><small v-if="lineLimit(line) !== undefined"
                >本行最多可发
                <span class="kit-quantity">{{ lineLimit(line) }} {{ req(line.original_id)?.data.unit }}</span></small
              ></label
            >
            <p v-if="!pending && lineError(line)" class="kit-line-error" role="alert">
              {{ lineError(line) }} 整批未发。
            </p>
          </div>
          <label>备注<input v-model="reason" /></label>
        </fieldset>
        <p v-if="error" role="alert">{{ error }}</p>
      </form>
      <template #actions
        ><template v-if="discardAsked"
          ><span class="kit-footer-note" role="alert">尚未实发，放弃填写不会扣库存或申请余量。</span
          ><Button variant="outline" @click="discardAsked = false">继续填写</Button
          ><Button @click="discardRequest">放弃本次填写</Button></template
        ><template v-else
          ><span v-if="!pending && missing" class="kit-footer-note" role="status">{{ missing }}</span
          ><span v-if="rereadNote" role="status">{{ rereadNote }}</span
          ><Button v-if="rereadRequired && !pending" variant="outline" :disabled="rereading || busy" @click="reread"
            >重新读取原单</Button
          ><Button variant="outline" @click="close" :disabled="busy || rereading">返回领料申请</Button
          ><Button
            form="semi-request-group"
            type="submit"
            :disabled="busy || !mayOperate || (!pending && (rereadRequired || rereading || !!missing))"
            >{{ pending ? '用原内容重试' : '确认配套实发' }}</Button
          ></template
        ></template
      >
    </WarehouseDetailDialog>
  </div>
  <SemiDecisionDialog ref="decisionPrompt" />
</template>
<style scoped>
.semi-request-group {
  display: flex;
  gap: 8px;
  align-items: end;
  flex-wrap: wrap;
  padding: 0;
  font-size: 13px;
}
.semi-request-group label {
  display: grid;
  gap: 5px;
  min-width: 0;
}
.semi-request-group select {
  height: 36px;
  max-width: 230px;
}
select,
input {
  min-width: 0;
  max-width: 100%;
  border: 1px solid var(--border);
  border-radius: 5px;
  padding: 7px;
  background: var(--card);
}
.semi-group-line {
  display: grid;
  grid-template-columns: minmax(150px, 1fr) minmax(130px, 1fr) minmax(70px, 110px);
  gap: 10px;
  border-bottom: 1px solid var(--border);
  padding: 10px 0;
}
.semi-group-line label {
  display: grid;
  gap: 4px;
  min-width: 0;
}
.semi-group-line > div {
  min-width: 0;
  overflow-wrap: anywhere;
}
.kit-quantity {
  display: inline-block;
  white-space: nowrap;
}
.kit-line-error {
  grid-column: 1/-1;
  margin: 0;
  color: #b91c1c !important;
  font-weight: 600;
}
.semi-group-line small {
  display: block;
  color: var(--muted-foreground);
  overflow-wrap: anywhere;
}
.kit-footer-note {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 12px;
  color: var(--muted-foreground);
}
fieldset {
  padding: 8px 0;
  border: 0;
}
@media (max-width: 760px) {
  .semi-request-group {
    padding-inline: 0;
    width: 100%;
  }
  .semi-group-line {
    grid-template-columns: 1fr;
  }
}
</style>
