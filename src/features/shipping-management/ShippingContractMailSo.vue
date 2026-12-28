<script setup lang="ts">
import { computed, nextTick, onDeactivated, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { Mail, Search } from '@lucide/vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { listShippingMailSoCandidates, type ShippingMailSoCandidate } from '@/api/shippingMail'
import { mailContractKey, sameMailContract, type MailSoLink } from './contractMailSo'
import { firstEmptyMailRow, mailCargoAction, mailCargoReplaceCount, previewMailCargo, type CargoPreview, type MailCargoImport } from './contractMailCargo'
import ShippingMailCargoPreview from './ShippingMailCargoPreview.vue'
import { getApiErrorMessage } from '@/lib/http'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'

type Row = { contract: string; filingCode?: string }
const props = defineProps<{
  factoryId: string
  lines: readonly Row[]
  truck?: boolean
  disabled?: boolean
}>()
const emit = defineEmits<{ 'apply-many': [links: MailSoLink[]]; 'import-lines': [data: MailCargoImport] }>()

const trigger = ref<HTMLButtonElement>()
const open = ref(false)
const loading = ref(false)
const failed = ref(false)
const candidates = shallowRef<ShippingMailSoCandidate[]>([])
const selected = shallowRef<ShippingMailSoCandidate[]>([])
const selectedSet = computed(() => new Set(selected.value))
const single = computed(() => selected.value.length === 1 ? selected.value[0] : undefined)
const onlySelected = ref(false)
const preview = shallowRef<CargoPreview>()
const previewBusy = ref(false)
const previewError = ref('')
// A zero selection means append. All other options use the visible row numbers.
const rowNumber = ref(0)
const index = computed(() => rowNumber.value ? rowNumber.value - 1 : props.lines.length)
const line = computed(() => props.lines[index.value])
const contract = computed(() => line.value?.contract ?? '')
const action = computed(() => preview.value && mailCargoAction(line.value, preview.value.lines[0]!))
const replaceCount = computed(() => preview.value
  ? mailCargoReplaceCount(props.lines, index.value, preview.value.lines) : 0)
const syncCount = computed(() => preview.value ? props.lines.filter((row, i) =>
  (i < index.value || i >= index.value + replaceCount.value) && preview.value!.contracts.has(mailContractKey(row.contract))).length : 0)
const query = ref('')
const page = ref(1)
const pageSize = 20
const key = computed(() => mailContractKey(contract.value))
const targets = computed(() => props.lines.filter(row => sameMailContract(row.contract, contract.value)))
const matches = (mail: ShippingMailSoCandidate) => sameMailContract(mail.contract_no, contract.value)
const links = computed(() => selected.value.map(mail => ({ contract: mail.contract_no, so: mail.so_number })))
const conflict = computed(() => {
  const numbers = new Map<string, string>()
  for (const { contract, so } of links.value) {
    const id = mailContractKey(contract)
    if (!id) continue
    if (numbers.has(id) && numbers.get(id) !== so.trim()) return contract
    numbers.set(id, so.trim())
  }
  return ''
})
const soOnlyAllowed = computed(() => {
  if (!key.value || !selected.value.length || conflict.value) return false
  if (single.value) return true
  const existing = new Set(props.lines.map(row => mailContractKey(row.contract)).filter(Boolean))
  return links.value.every(link => existing.has(mailContractKey(link.contract)))
})
const statusLabels: Record<string, string> = {
  pending: '待确认', confirmed: '已确认', needs_ocr: '待识别', needs_review: '待核对',
}
const filtered = computed(() => {
  const needle = query.value.trim().normalize('NFKC').toUpperCase()
  const same: ShippingMailSoCandidate[] = []
  const others: ShippingMailSoCandidate[] = []
  for (const mail of candidates.value) {
    if (onlySelected.value && !selectedSet.value.has(mail)) continue
    if (needle && ![mail.contract_no, mail.so_number, mail.subject, mail.filename]
      .some(value => value?.normalize('NFKC').toUpperCase().includes(needle))) continue
    if (matches(mail)) same.push(mail)
    else others.push(mail)
  }
  return same.concat(others)
})
const pageCount = computed(() => Math.ceil(filtered.value.length / pageSize))
const visible = computed(() => filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const pageSelected = computed(() => visible.value.filter(mail => selectedSet.value.has(mail)).length)

function toggle(mail: ShippingMailSoCandidate) {
  selected.value = selectedSet.value.has(mail) ? selected.value.filter(row => row !== mail) : [...selected.value, mail]
}
function togglePage() {
  const shown = new Set(visible.value)
  selected.value = pageSelected.value === shown.size
    ? selected.value.filter(mail => !shown.has(mail))
    : [...selected.value, ...visible.value.filter(mail => !selectedSet.value.has(mail))]
}

let request: AbortController | undefined
let detailsRequest: AbortController | undefined
let session = 0

function clearPreview() {
  detailsRequest?.abort()
  preview.value = undefined
  previewBusy.value = false
  previewError.value = ''
}

function close() {
  request?.abort()
  clearPreview()
  window.removeEventListener('auth-session-boundary-changed', close)
  open.value = false
  candidates.value = []
  selected.value = []
  onlySelected.value = false
}
function dismiss() {
  close()
  void nextTick(() => trigger.value?.focus({ preventScroll: true }))
}
async function load() {
  request?.abort()
  const controller = new AbortController()
  request = controller
  failed.value = false
  loading.value = true
  try {
    const rows = await listShippingMailSoCandidates(props.factoryId, controller.signal)
    if (!controller.signal.aborted) candidates.value = rows.filter(mail => mail.so_number?.trim())
  } catch {
    if (!controller.signal.aborted) failed.value = true
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}
function show() {
  if (props.disabled) return
  rowNumber.value = firstEmptyMailRow(props.lines) + 1
  session = getAuthenticationGeneration()
  window.addEventListener('auth-session-boundary-changed', close)
  page.value = 1
  query.value = ''
  open.value = true
  void load()
}
function currentSelection() {
  if (!open.value || props.disabled || session !== getAuthenticationGeneration() || (rowNumber.value && !line.value)
    || !selected.value.length) return
  return selected.value
}
async function showDetails() {
  const mails = currentSelection()
  if (!mails || previewBusy.value || conflict.value) return
  clearPreview()
  const controller = new AbortController()
  detailsRequest = controller
  previewBusy.value = true
  try {
    const result = await previewMailCargo(props.factoryId, mails, contract.value, !!props.truck, controller.signal)
    if (!controller.signal.aborted && currentSelection() === mails) preview.value = result
  } catch (error) {
    if (!controller.signal.aborted) {
      previewError.value = getApiErrorMessage(error)
      controller.abort()
    }
  } finally {
    if (detailsRequest === controller) previewBusy.value = false
  }
}
function apply() {
  if (!currentSelection() || previewBusy.value || conflict.value) return
  if (preview.value && preview.value.lines.length) {
    emit('import-lines', { sourceFactoryId: props.factoryId, lines: preview.value.lines, targetIndex: index.value, replaceCount: replaceCount.value })
  } else if (!preview.value && soOnlyAllowed.value) {
    emit('apply-many', single.value ? [{ contract: contract.value, so: single.value.so_number.trim() }] : links.value)
  } else return
  dismiss()
}
watch(selected, () => {
  clearPreview()
  if (!selected.value.length) onlySelected.value = false
}, { flush: 'sync' })
watch([query, onlySelected], () => { page.value = 1 })
watch(pageCount, count => { page.value = Math.min(page.value, Math.max(count, 1)) })
watch([() => props.factoryId, () => props.lines, () => props.lines.length], close, { flush: 'sync' })
watch([rowNumber, line, key], ([next], [previous]) => {
  if (next === previous) return close() // The targeted row changed outside the dialog.
  clearPreview()
  page.value = 1
}, { flush: 'sync' })
onDeactivated(close)
onScopeDispose(close)
</script>

<template>
  <button ref="trigger" type="button" :disabled="disabled" aria-haspopup="dialog"
    class="inline-flex h-7 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-xs font-semibold text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-400 disabled:opacity-50"
    @click="show">
    <Mail class="size-3.5" aria-hidden="true" />选邮件
  </button>
  <Dialog v-if="open" :open="open" @update:open="dismiss">
    <DialogContent class="max-h-[88dvh] gap-3 bg-white p-4 text-xs sm:rounded-2xl sm:p-5" :class="preview ? 'max-w-6xl' : 'max-w-3xl'">
      <DialogTitle class="text-base text-emerald-950">{{ preview ? '核对邮件明细' : '选择邮件' }}</DialogTitle>
      <DialogDescription class="break-words pr-6 text-xs text-slate-600">
        <template v-if="rowNumber">第 {{ rowNumber }} 行<span v-if="key"> · 合同 <strong class="text-emerald-900">{{ contract }}</strong> 共 {{ targets.length }} 行</span></template>
        <template v-else>追加到表尾</template>
        <template v-if="!preview"> · 可多选，明细按勾选顺序导入。</template>
        <template v-else> · {{ single ? single.subject || single.filename : `已选 ${selected.length} 条邮件记录` }}</template>
      </DialogDescription>
      <ShippingMailCargoPreview v-if="preview" :preview="preview" :multiple="selected.length > 1" />
      <template v-else>
        <div class="flex flex-wrap items-center gap-2">
          <label class="flex max-w-full items-center gap-2 text-slate-700">导入位置
            <select v-model.number="rowNumber" aria-label="导入位置" :disabled="previewBusy"
              class="h-9 w-44 min-w-0 rounded-lg border border-emerald-200 bg-white px-2 text-emerald-950 focus-visible:ring-2 focus-visible:ring-emerald-400">
              <option :value="0">追加到表尾</option>
              <option v-for="(row, i) in lines" :key="i" :value="i + 1">
                第 {{ i + 1 }} 行{{ row.contract ? ' · ' + row.contract : '' }}{{ row.filingCode ? ' · ' + row.filingCode : '' }}
              </option>
            </select>
          </label>
          <label class="flex h-9 min-w-40 flex-1 items-center gap-2 rounded-lg border border-slate-200 px-3 text-slate-500 focus-within:border-emerald-500">
            <Search class="size-4 shrink-0" aria-hidden="true" />
            <input v-model="query" type="search" aria-label="搜索本厂邮件" placeholder="搜索合同号、SO、邮件主题或文件名"
              class="h-full min-w-0 flex-1 bg-transparent text-slate-900 outline-none">
          </label>
          <button type="button" :aria-pressed="onlySelected" :disabled="!selected.length"
            class="h-9 rounded-lg border border-emerald-200 px-3 text-emerald-800 hover:bg-emerald-50 aria-pressed:bg-emerald-100 disabled:opacity-50"
            @click="onlySelected = !onlySelected; query = ''">{{ onlySelected ? '显示全部' : '只看已选' }} ({{ selected.length }})</button>
          <button type="button" :disabled="!selected.length" class="px-1 py-2 text-slate-600 hover:underline disabled:opacity-50" @click="selected = []">清空选择</button>
        </div>
        <p v-if="loading" role="status" class="py-6 text-center text-slate-500">正在读取本厂邮件…</p>
        <p v-else-if="failed" role="alert" class="py-6 text-center text-rose-700">
          读取本厂邮件失败。<button type="button" class="ml-1 underline" @click="load">重试</button>
        </p>
        <p v-else-if="!filtered.length" role="status" class="py-6 text-center text-slate-500">
          {{ query ? '没有匹配的邮件，请更换关键词。' : '本厂暂无识别出 SO 的邮件。' }}
        </p>
        <div v-else :key="page + ':' + query" class="min-h-0 overflow-y-auto rounded-lg border border-emerald-100">
          <div class="sticky top-0 z-10 flex items-center gap-2 bg-emerald-50 px-3 py-2 font-semibold text-emerald-900">
            <input :key="onlySelected ? selected.length : 'all'" type="checkbox" aria-label="全选本页" title="全选本页" class="size-4 shrink-0 cursor-pointer accent-emerald-700"
              :checked="pageSelected === visible.length" :indeterminate="pageSelected > 0 && pageSelected < visible.length" @change="togglePage">
            <div class="grid min-w-0 flex-1 grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)] gap-3">
              <span>邮件</span><span>邮件合同号</span><span>SO 号码</span>
            </div>
          </div>
          <label v-for="mail in visible" :key="JSON.stringify([mail.batch_id, mail.id, mail.contract_no, mail.so_number])"
            class="flex cursor-pointer items-center gap-2 border-t border-slate-100 px-3 py-2 hover:bg-emerald-50/60"
            :class="{ 'bg-emerald-50': selectedSet.has(mail) }">
            <input type="checkbox" name="mail-so" :checked="selectedSet.has(mail)" class="size-4 shrink-0 accent-emerald-700" @change="toggle(mail)">
            <span class="grid min-w-0 flex-1 grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)] items-center gap-3">
              <span class="min-w-0">
                <span class="block truncate font-medium text-slate-900" :title="mail.subject || mail.filename">{{ mail.subject || mail.filename }}</span>
                <span class="mt-1 flex flex-wrap items-center gap-x-2 text-[11px] text-slate-500">
                  <span :class="mail.status === 'confirmed' ? 'text-emerald-700' : 'text-amber-700'">{{ statusLabels[mail.status] || '待核对' }}</span>
                  <span>{{ (mail.created_at || '').slice(0, 10) }}</span>
                </span>
              </span>
              <span class="break-all text-slate-700">{{ mail.contract_no || '未识别' }}<span v-if="matches(mail)" class="block text-[10px] text-emerald-700">同合同</span></span>
              <strong class="break-all tabular-nums text-emerald-950">{{ mail.so_number }}</strong>
            </span>
          </label>
        </div>
        <div v-if="pageCount > 1" class="flex items-center justify-end gap-3 text-[11px] text-slate-600">
          <span>共 {{ filtered.length }} 条</span>
          <button type="button" :disabled="page === 1" class="text-emerald-800 disabled:text-slate-400" @click="page--">上一页</button>
          <span>{{ page }} / {{ pageCount }}</span>
          <button type="button" :disabled="page === pageCount" class="text-emerald-800 disabled:text-slate-400" @click="page++">下一页</button>
        </div>
      </template>
      <p v-if="previewError" role="alert" class="text-rose-700">{{ previewError }}</p>
      <footer v-if="preview" class="flex shrink-0 flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
        <div class="mr-auto text-slate-700">
          <template v-if="action === 'append'">在表尾新增 {{ preview.lines.length }} 行，保留原有货物。</template>
          <template v-else-if="action === 'insert'">在第 {{ rowNumber }} 行前新增 {{ preview.lines.length }} 行，保留原有货物。</template>
          <template v-else>
            <span v-if="action === 'fill'">第 {{ rowNumber }} 行保留已填货物，更新 SO，补填空白的合同、洋行、PO、目的国和品牌</span>
            <span v-else>将替换第 <strong>{{ rowNumber }}</strong> 行</span><span v-if="replaceCount > 1">，使用后续 {{ replaceCount - 1 }} 个空行</span><span v-if="preview.lines.length > replaceCount">，新增 {{ preview.lines.length - replaceCount }} 行</span>。
          </template>
          <span v-if="syncCount">另有 {{ syncCount }} 行同合同明细只更新 SO。</span>
        </div>
        <button type="button" class="h-8 rounded-lg border border-slate-200 px-3 text-slate-700 hover:bg-slate-50" @click="clearPreview">返回选邮件</button>
        <button type="button" class="h-8 rounded-lg bg-emerald-700 px-4 font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
          :disabled="disabled || !preview.lines.length" @click="apply">确认导入 {{ preview.lines.length }} 行</button>
      </footer>
      <footer v-else class="flex shrink-0 flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
        <div aria-live="polite" class="mr-auto min-w-0 flex-1 break-all text-slate-600">
          <p v-if="conflict" role="alert" class="text-rose-700">合同 {{ conflict }} 选了不同 SO，请只保留一个号码。</p>
          <template v-else-if="single">
            <p v-if="!single.contract_no || (key && !matches(single))" class="mb-1 font-medium text-amber-800">{{ single.contract_no ? '邮件合同号与当前合同不同' : '邮件未识别到合同号' }}，请核对。</p>
            <strong class="text-emerald-900">SO {{ single.so_number }}</strong>
          </template>
          <template v-else-if="selected.length">
            <span v-if="soOnlyAllowed">仅导入 SO 时，按各自合同更新已填行。</span>
            <span v-else>预览后可一起导入所选合同的明细。</span>
          </template>
          <span v-else-if="key">同合同邮件优先显示</span>
        </div>
        <button type="button" class="h-8 rounded-lg px-3 text-slate-700 hover:bg-slate-50" @click="dismiss">取消</button>
        <button v-if="key" type="button" class="h-8 rounded-lg border border-emerald-200 px-3 text-emerald-800 hover:bg-emerald-50 disabled:opacity-50"
          :disabled="disabled || !soOnlyAllowed || previewBusy" @click="apply">仅导入 SO</button>
        <button type="button" class="h-8 rounded-lg bg-emerald-700 px-4 font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
          :disabled="disabled || !selected.length || !!conflict || previewBusy" @click="showDetails">{{ previewBusy ? '读取中…' : '预览明细' }}</button>
      </footer>
    </DialogContent>
  </Dialog>
</template>
