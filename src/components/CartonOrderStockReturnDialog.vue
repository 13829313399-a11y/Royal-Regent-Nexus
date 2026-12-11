<script setup lang="ts">
import CartonOrderStockFields from './CartonOrderStockFields.vue'
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { DialogRoot, DialogOverlay, DialogContent, DialogTitle, DialogDescription } from 'reka-ui'
import { Button } from '@/components/ui/button'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { formatBusinessDate } from '@/lib/dateTime'
import { createRandomUuid } from '@/lib/randomUuid'
import { cartonOrderStockReturnApi, type OrderStockReturnCommand, type OrderStockReturnLine, type OrderStockReturnPreview } from '@/api/cartonOrderStockReturn'

const props = defineProps<{ factoryId: string; orderNo: string; viewerKey?: string }>()
const emit = defineEmits<{ close: []; changed: [] }>()
const auth = useAuthStore()
type StockTarget = Pick<OrderStockReturnLine, 'order_line_id' | 'location_id'>
type Pending = { sourceId: string; action: 'RETURN'; kind: 'order'; body: OrderStockReturnCommand; display: OrderStockReturnLine[] }
const preview = ref<OrderStockReturnPreview | null>(null), loading = ref(false), busy = ref(false), error = ref(''), storageBlocked = ref(false)
const sourceReadable = ref(false), result = ref(false)
const quantities = reactive<Record<string, string>>({})
const reason = ref(''), date = ref('')
const pending = ref<Pending | null>(null)
const scope = computed(() => JSON.stringify([props.factoryId, props.orderNo, props.viewerKey, auth.currentUser?.id, auth.authorizationVersion, auth.authzMode, auth.currentUser?.identity?.effective_context_key, auth.currentUser?.identity?.employment_epoch]))
// Keep the previous actor and order key for a return submitted before a refresh.
const storageKey = computed(() => `carton-order-return:${JSON.stringify([auth.currentUser?.id, auth.currentUser?.identity?.employment_epoch, props.factoryId, props.orderNo, 'RETURN'])}`)
const canWrite = computed(() => ['read', 'order_write', 'inventory_write'].every(permission => ['carton', 'pmc-warehouse'].some(dept => auth.can(`carton_procurement:${permission}`, props.factoryId, dept))))
const permitted = computed(() => preview.value?.lines.some(line => Number(line.safe_quantity) > 0 && !line.blockers.length))
const locked = computed(() => busy.value || loading.value || !!pending.value || !!result.value || storageBlocked.value || !canWrite.value || !sourceReadable.value)
const shownLines = computed(() => pending.value?.display || preview.value?.lines || [])
const blockers = computed(() => [...new Set(preview.value?.blockers || [])])
const lineKey = (line: StockTarget) => JSON.stringify([line.order_line_id, line.location_id])
function validTarget(line: StockTarget) {
  return typeof line?.location_id === 'string' && !!line.location_id && typeof line.order_line_id === 'string' && !!line.order_line_id
}
const fieldRows = computed(() => shownLines.value.map(line => {
  const id = lineKey(line)
  return {
    id, label: `${line.packaging_type} · ${line.paper_quality} · ${line.specification} ${line.dimension_unit}`,
    location: line.location_label, available: Number(line.safe_quantity), unit: line.unit, quantity: quantities[id] || '',
    aria: `${props.orderNo} ${line.packaging_type} ${line.location_label} 本次数量`,
    warning: line.blockers.join('；'),
    disabled: line.blockers.length > 0,
  }
}))
const today = () => formatBusinessDate(new Date().toISOString())
const maxLines = 100
let generation = 0, sequence = 0, controller = new AbortController()
let returnDefaultsApplied = false

function readPending() {
  const raw = localStorage.getItem(storageKey.value)
  if (!raw) return
  const saved = JSON.parse(raw) as Pending
  const body = saved.body
  if (saved.sourceId !== props.orderNo || saved.action !== 'RETURN' || body?.factory_id !== props.factoryId
      || saved.kind !== 'order'
      || typeof body.request_id !== 'string' || !/^[A-Za-z0-9_-]{16,96}$/.test(body.request_id)
      || !Number.isInteger(body.expected_revision) || body.expected_revision < 1 || typeof body.reason !== 'string'
      || !Array.isArray(saved.display) || saved.display.length > maxLines) throw new Error('上次请求记录无法读取，请先核实原办理结果；原记录已保留。')
  if (body.action !== 'RETURN' || typeof body.source_fingerprint !== 'string' || !body.source_fingerprint
    || !Array.isArray(body.lines) || !body.lines.length || body.lines.length > maxLines
    || body.lines.some(line => !validTarget(line) || typeof line.quantity !== 'string' || !Number.isFinite(Number(line.quantity)) || Number(line.quantity) <= 0)) throw new Error('上次请求内容不完整，请先核实原办理结果；原记录已保留。')
  if (saved.display.length !== body.lines.length || saved.display.some(line => !validTarget(line)
    || [line.location_label, line.packaging_type, line.paper_quality, line.specification, line.unit, line.safe_quantity].some(value => typeof value !== 'string')
    || !Array.isArray(line.blockers) || line.blockers.some(message => typeof message !== 'string')
    || !body.lines.some(item => lineKey(item) === lineKey(line)))) throw new Error('上次请求的纸品摘要不完整，请先核实原办理结果；原记录已保留。')
  pending.value = saved
  reason.value = body.reason
  date.value = body.return_date
  body.lines.forEach(line => { quantities[lineKey(line)] = line.quantity })
}

function syncQuantities(lines: OrderStockReturnLine[]) {
  const previous = { ...quantities }
  Object.keys(quantities).forEach(key => delete quantities[key])
  for (const line of lines) {
    if (line.blockers.length || Number(line.safe_quantity) <= 0) continue
    const key = lineKey(line)
    const value = returnDefaultsApplied ? previous[key] : line.safe_quantity
    if (value !== undefined && Number(value) <= Number(line.safe_quantity)) quantities[key] = value
  }
  returnDefaultsApplied = true
}

async function load() {
  if (busy.value || !canWrite.value || storageBlocked.value || result.value) return
  const token = generation, read = ++sequence
  loading.value = true; error.value = ''; preview.value = null; sourceReadable.value = false
  try {
    const data = await cartonOrderStockReturnApi.preview(props.factoryId, props.orderNo, controller.signal)
    if (token !== generation || read !== sequence) return
    if (data.order_no !== props.orderNo) throw new Error('返回的订单来源不一致，请刷新核实。')
    preview.value = data; sourceReadable.value = true
    if (!pending.value) syncQuantities(data.lines)
  } catch (cause) { if (token === generation && read === sequence) error.value = getApiErrorMessage(cause) }
  finally { if (token === generation && read === sequence) loading.value = false }
}
watch(() => `${scope.value}:${canWrite.value}`, () => {
  generation++; sequence++; controller.abort(); controller = new AbortController()
  returnDefaultsApplied = false
  preview.value = null; sourceReadable.value = false; pending.value = null; result.value = false; error.value = ''; busy.value = false; loading.value = false; storageBlocked.value = false
  Object.keys(quantities).forEach(key => delete quantities[key]); reason.value = ''; date.value = today()
  if (!canWrite.value) return
  try { readPending() } catch (cause) { storageBlocked.value = true; error.value = getApiErrorMessage(cause); return }
  void load()
}, { immediate: true })
function close() { if (!busy.value) emit('close') }
async function submit() {
  if (busy.value || result.value || !canWrite.value || !sourceReadable.value || storageBlocked.value) return
  error.value = ''
  const recovering = pending.value !== null
  if (!pending.value) {
    if (loading.value || !preview.value || !permitted.value) return
    if (reason.value.trim().length < 4) { error.value = '请填写至少四字原因。'; return }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date.value) || date.value > today()) { error.value = '请填写有效日期；实际退货日期不能晚于今天。'; return }
    const invalid = preview.value.lines.some(line => {
      const text = (quantities[lineKey(line)] || '').trim(), value = Number(text)
      return text !== '' && (!/^\d+(?:\.\d{1,4})?$/.test(text) || !Number.isFinite(value) || value < 0 || value > Number(line.safe_quantity)
        || value > 0 && line.blockers.length > 0)
    })
    if (invalid) { error.value = '请核对数量、可办理上限和来源。'; return }
    const selected = preview.value.lines.filter(line => Number(quantities[lineKey(line)] || 0) > 0)
    if (!selected.length) { error.value = '请至少填写一条纸品的本次数量。'; return }
    if (selected.length > maxLines) { error.value = `一次最多登记 ${maxLines} 行，请将其余行改为 0 后分次办理。`; return }
    const saved: Pending = {
      sourceId: props.orderNo, kind: 'order', action: 'RETURN', display: selected,
      body: {
        factory_id: props.factoryId, request_id: createRandomUuid(), expected_revision: preview.value.revision,
        source_fingerprint: preview.value.source_fingerprint, reason: reason.value.trim(), action: 'RETURN', return_date: date.value,
        lines: selected.map(line => ({ order_line_id: line.order_line_id, location_id: line.location_id, quantity: quantities[lineKey(line)]!.trim() })),
      },
    }
    try { localStorage.setItem(storageKey.value, JSON.stringify(saved)); pending.value = saved }
    catch { storageBlocked.value = true; error.value = '无法保存本次请求，尚未提交；请核实浏览器存储后再打开。'; return }
  }
  const token = generation, key = storageKey.value, sent = pending.value!
  busy.value = true
  try {
    await cartonOrderStockReturnApi.submit(sent.sourceId, sent.body, controller.signal)
    if (token !== generation || key !== storageKey.value) return
    result.value = true; pending.value = null
    try { localStorage.removeItem(key) } catch { /* The saved idempotent request remains safe to verify again. */ }
    emit('changed')
  } catch (cause) {
    if (token !== generation || key !== storageKey.value) return
    const status = (cause as { response?: { status?: number } }).response?.status, message = getApiErrorMessage(cause)
    if (!recovering && status && [400, 409, 422].includes(status) && !/提交标识|请求标识|请求内容|原请求|已用于/.test(message)) {
      try { localStorage.removeItem(key); pending.value = null } catch { storageBlocked.value = true }
      preview.value = null; sourceReadable.value = false
      error.value = `${message}，请重新核对可办理数量。`
    } else {
      if (status === 401 || status === 403 || status === 404) { preview.value = null; sourceReadable.value = false }
      error.value = `${message}；结果尚未确认，已保留原请求，请核对原结果或使用下方按钮重试。`
    }
  } finally { if (token === generation) busy.value = false }
}
onBeforeUnmount(() => { generation++; controller.abort() })
</script>

<template>
  <DialogRoot :open="true" @update:open="!$event && close()">
    <DialogOverlay class="fixed inset-0 z-[75] bg-slate-950/45" />
    <DialogContent class="fixed left-1/2 top-1/2 z-[76] flex max-h-[90dvh] w-[calc(100%-2rem)] max-w-5xl -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-2xl border bg-white shadow-xl" @escape-key-down="busy && $event.preventDefault()" @interact-outside="busy && $event.preventDefault()">
      <header class="flex shrink-0 items-start justify-between gap-3 border-b p-4">
        <div><DialogTitle class="text-lg font-semibold text-slate-950">订单退货</DialogTitle><DialogDescription class="mt-1 text-xs text-slate-600">{{ orderNo }} · 按纸品和仓位核对本次退货数量</DialogDescription></div>
        <Button variant="outline" size="sm" :disabled="busy" @click="close">关闭</Button>
      </header>
      <form class="flex min-h-0 flex-1 flex-col" @submit.prevent="submit">
        <div class="min-h-0 space-y-4 overflow-y-auto p-4">
          <p v-if="!canWrite" role="alert" class="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">此操作需要本厂订单和库存权限，请联系负责人核实。</p>
          <p v-if="error" role="alert" class="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
          <div v-if="result" role="status" class="space-y-2 rounded-lg border border-teal-200 bg-teal-50 p-4 text-sm text-teal-900">
            <p>已登记实际退货。原需求数量保留，请在“月结对账 → 退货签收与退款”继续核对供应商签收及退款。</p>
          </div>
          <template v-else-if="canWrite">
            <p class="rounded-lg bg-slate-50 p-3 text-xs leading-6 text-slate-600">默认填各仓位可退数量。只退一部分就改数量，不退的填 0。原需求和已收记录保留，月结按实际退货日期登记。</p>
            <p v-if="pending" role="status" class="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">上次办理结果待核对，本次内容已冻结。重试沿用原请求，不重复扣库存。</p>
            <div v-if="!pending || !sourceReadable" class="flex flex-wrap items-center justify-between gap-2"><span class="text-xs text-slate-500">{{ loading ? '正在核对原收料与仓位…' : '仅列出有完整来源依据的可办理数量；来源不清须先核实。' }}</span><Button type="button" variant="outline" size="sm" :disabled="loading || busy || storageBlocked" @click="load">重新核对来源</Button></div>
            <ul v-if="blockers.length && !pending" role="alert" class="space-y-1 rounded-lg bg-amber-50 p-3 text-xs text-amber-900"><li v-for="message in blockers" :key="message">{{ message }}</li></ul>
            <template v-if="sourceReadable">
            <CartonOrderStockFields :replenishment="false" v-model:date="date" date-label="实际退货日期" :max-date="today()" :disabled="locked" :lines="fieldRows" @quantity="(id, value) => quantities[id] = value" />
            <label class="block text-xs font-semibold text-slate-700">办理原因 *<textarea v-model="reason" :disabled="locked" aria-label="办理原因" required minlength="4" maxlength="500" rows="2" class="mt-1 w-full rounded-lg border border-slate-200 bg-white p-3" placeholder="请填写至少四字的实际原因" /></label>
            </template>
          </template>
        </div>
        <footer class="flex shrink-0 flex-wrap justify-end gap-2 border-t bg-white p-4"><Button type="button" variant="outline" :disabled="busy" @click="close">{{ result ? '返回订单' : '取消' }}</Button><Button v-if="!result" type="submit" :disabled="busy || loading || !canWrite || !sourceReadable || storageBlocked || !pending && !permitted">{{ busy ? '正在办理…' : pending ? '核对原结果 / 重试' : '确认实际退货' }}</Button></footer>
      </form>
    </DialogContent>
  </DialogRoot>
</template>
