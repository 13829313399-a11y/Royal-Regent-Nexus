<script setup lang="ts">
import { computed, inject, watch, nextTick, onBeforeUnmount, ref, shallowRef } from 'vue'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { RouterLink } from 'vue-router'
import { WAREHOUSE_HOME } from './navigation'
import { ArrowLeftRight, ArrowDownLeft, ArrowUpRight, Download, RefreshCw, X } from '@lucide/vue'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription } from 'reka-ui'
import { Button } from '@/components/ui/button'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { flowApi, type Flow, type Action, type Account, type Movement, type SpoolRequest } from '@/api/fabricSpoolFlow'
import { isAxiosError } from 'axios'
import { useAuthStore } from '@/stores/auth'
import { warehouseRequestId } from './requestIdentity'
import { inventorySearchKey } from './inventorySearch'
import SpoolFilter from './FabricSpoolFilter.vue'
import FabricSpoolLedger from './FabricSpoolLedger.vue'

const props = defineProps<{ factoryId: string }>()
const tabs = ['供应商往来', '领用方往来', '收发流水', '旧账查询'] as const
type LedgerTab = typeof tabs[number]
const tab = ref<LedgerTab>('供应商往来'), month = ref(''), limit = ref(40)
const isSupplier = computed(() => tab.value === '供应商往来')
const isRecipient = computed(() => tab.value === '领用方往来')
const isHistory = computed(() => tab.value === '收发流水')
const search = inject(inventorySearchKey, undefined)?.search ?? ref('')
const query = computed(() => search.value.trim().toLocaleLowerCase())
const vendors = ref<string[]>([]), recipients = ref<string[]>([]), statuses = ref<string[]>([])
const checked = ref<string[]>([]), traced = ref<string[]>([])
const flow = shallowRef<Flow>(), loading = ref(false), downloading = ref(false)
const notice = ref(''), failure = ref(''), error = ref(''), saving = ref(false)
const action = ref<Action>(), account = ref(''), day = ref(''), quantity = ref(''), note = ref('')
const isCollect = computed(() => action.value === 'COLLECT')
const reverseId = ref('')
const detail = shallowRef<Movement>()
const manual = computed(() => detail.value?.kind === 'COLLECT' || detail.value?.kind === 'SEND_BACK')
const reversal = computed(() => detail.value && flow.value?.entries.find(e =>
  e.original_id === detail.value?.id && e.kind === detail.value?.kind && e.quantity < 0 && e.kind !== 'STOCKTAKE'))
const caption = computed(() => (reverseId.value ? '冲销' : '') + (isCollect.value ? '收回空筒' : '退给供应商'))
const returnable = (r: Account) => Math.min(r.empty, r.due)
const canReturn = computed(() => flow.value?.suppliers.reduce((total, r) => total + returnable(r), 0) ?? 0)
const unique = (list: string[]) => [...new Set(list.filter(Boolean))]
const vendorOptions = computed(() => unique((flow.value?.suppliers ?? []).map(r => r.supplier)))
const recipientOptions = computed(() => unique((flow.value?.recipients ?? []).map(r => r.recipient ?? '')))
const vendorNames = computed(() => new Map(flow.value?.suppliers.map(r => [r.account, r.supplier])))
const supplierStatuses: Record<string, (row: Account) => boolean> = {
  '有空筒可退': row => returnable(row) > 0,
  '仓内有空筒': row => row.empty > 0,
  '有盘差待核对': row => row.empty > row.due || !!row.variance,
  '尚欠供应商': row => row.due > 0,
  '已结清': row => row.due === 0,
}
const recipientStatuses: Record<string, (row: Account) => boolean> = {
  '待收回': row => row.outside > 0,
  '已还清': row => row.outside === 0,
}
const accountStatuses = computed(() => isRecipient.value ? recipientStatuses : supplierStatuses)
const statusOptions = computed(() => isHistory.value
  ? unique((flow.value?.entries ?? []).map(e => e.label))
  : Object.keys(accountStatuses.value))
const matches = (...values: (string | undefined)[]) => values.some(v => v?.toLocaleLowerCase().includes(query.value))
const includes = (filter: string[], name?: string) => !filter.length || (!!name && filter.includes(name))
function statusMatches(row: Account) {
  return !statuses.value.length || statuses.value.some(label => accountStatuses.value[label]?.(row))
}
const matchedAccounts = computed(() => {
  const keys = new Set<string>()
  if (query.value) for (const entry of flow.value?.entries ?? []) {
    if (matches(entry.item_code, entry.source_no, entry.id, entry.original_id, entry.supplier, entry.recipient)) {
      keys.add(entry.supplier_account)
      if (entry.recipient_account) keys.add(entry.recipient_account)
    }
  }
  return keys
})
const rows = computed(() => (isRecipient.value ? flow.value?.recipients : flow.value?.suppliers)?.filter(row =>
  includes(vendors.value, row.supplier) &&
  includes(recipients.value, row.recipient) && statusMatches(row) &&
  (!query.value || matches(row.recipient, row.supplier) || matchedAccounts.value.has(row.account))) ?? [])
const entries = computed(() => flow.value?.entries.filter(row => {
  const name = vendorNames.value.get(row.supplier_account) || row.supplier
  return row.business_date.startsWith(month.value) &&
    (!traced.value.length || traced.value.includes(row.supplier_account) || traced.value.includes(row.recipient_account ?? '')) &&
    includes(vendors.value, name) && includes(recipients.value, row.recipient) && includes(statuses.value, row.label) &&
    (!query.value || matches(name, row.supplier, row.recipient, row.item_code, row.source_no, row.id, row.original_id, row.label, row.note, row.actor))
}) ?? [])
const hasFilters = computed(() => !!(vendors.value.length || recipients.value.length || statuses.value.length || month.value || traced.value.length || query.value))
const selectedRows = computed(() => rows.value.filter(row => checked.value.includes(row.account)))
const allChecked = computed(() => !!rows.value.length && selectedRows.value.length === rows.value.length)
const subtotal = computed(() => selectedRows.value.reduce((sum, r) =>
  sum + (isSupplier.value ? r.due : r.outside), 0))
const selectedReturnable = computed(() => selectedRows.value.reduce((sum, r) => sum + returnable(r), 0))
function toggleAll() {
  checked.value = allChecked.value ? [] : rows.value.map(r => r.account)
}
watch(rows, list => {
  const visible = new Set(list.map(r => r.account))
  checked.value = checked.value.filter(key => visible.has(key))
})
watch(entries, () => { limit.value = 40 })
function clearFilters() {
  vendors.value = []
  recipients.value = []
  statuses.value = []
  month.value = ''
  traced.value = []
  checked.value = []
}
function reset() {
  clearFilters()
  search.value = ''
}
function selectTab(next: LedgerTab, keys: string[] = []) {
  if (next === tab.value && !keys.length) return
  clearFilters()
  tab.value = next
  traced.value = keys
  limit.value = 40
  if (keys.length) search.value = ''
}
const candidates = computed(() => (isCollect.value ? flow.value?.recipients : flow.value?.suppliers)?.filter(row => reverseId.value ? row.account === account.value : available(row) > 0) ?? [])
const selected = computed(() => candidates.value.find(row => row.account === account.value))
const max = computed(() => selected.value ? available(selected.value) : 0)
const invalid = computed(() => !/^[1-9]\d*$/.test(quantity.value) || (reverseId.value ? !note.value.trim() : Number(quantity.value) > max.value))
const format = (num: number) => num.toLocaleString('zh-CN')
const available = (row: Account) => isCollect.value ? row.outside : returnable(row)
const storageKey = 'fabric-empty:' + props.factoryId + ':' + useAuthStore().currentUser?.id
const pending = shallowRef<SpoolRequest>()
const readyRows = computed(() => selectedRows.value.filter(r => (isRecipient.value ? r.outside : returnable(r)) > 0))
const handoffLabel = computed(() => isRecipient.value ? '收回空筒' : '退给供应商')
const canStart = computed(() => !loading.value && !pending.value && (selectedRows.value.length
  ? readyRows.value.length > 0 : isRecipient.value ? !!flow.value?.totals.outside : canReturn.value > 0))
const drafts = ref<{ account: string; quantity: string }[]>([])
const batch = computed(() => drafts.value.length > 0)
const batchRows = computed(() => {
  const parties = new Map((isCollect.value ? flow.value?.recipients : flow.value?.suppliers)?.map(r => [r.account, r]))
  return drafts.value.map(draft => {
    const party = parties.get(draft.account)
    const limit = party ? available(party) : 0
    const name = party ? [party.recipient, party.supplier].filter(Boolean).join(' · ') : '往来对象已变更'
    const valid = /^[1-9]\d*$/.test(draft.quantity) && Number(draft.quantity) <= Math.min(limit, 1_000_000_000)
    return { draft, party, name, limit, valid }
  })
})
const actualTotal = computed(() => batchRows.value.reduce((sum, r) => sum + (r.valid ? Number(r.draft.quantity) : 0), 0))
const blocked = computed(() => saving.value || loading.value || !flow.value?.can_operate ||
  (!pending.value && (!day.value || (batch.value ? batchRows.value.some(r => !r.valid) : invalid.value || !selected.value))))
function startHandoff() {
  if (!canStart.value || !(isRecipient.value || isSupplier.value)) return
  begin(isRecipient.value ? 'COLLECT' : 'SEND_BACK', undefined, undefined, readyRows.value)
}
let opener: HTMLElement | null = null
let live = true
onBeforeUnmount(() => { live = false })
async function reload() {
  if (loading.value) return
  loading.value = true
  failure.value = ''
  try {
    const result = await flowApi.load(props.factoryId)
    if (!live) return
    flow.value = result
    if (!pending.value && result.can_operate) {
      let raw: string | null
      try { raw = sessionStorage.getItem(storageKey) } catch { return }
      if (raw) {
        let saved: SpoolRequest
        try { saved = JSON.parse(raw) as SpoolRequest }
        catch { sessionStorage.removeItem(storageKey); return }
        if (saved.factory_id === props.factoryId && result.entries.some(r => r.id === 'EMPTY-' + saved.request_id)) {
          sessionStorage.removeItem(storageKey)
          notice.value = '上次交接已登记，请在收发流水核对。'
        } else if (saved.factory_id === props.factoryId && saved.request_id) {
          pending.value = saved
          begin(saved.action)
        }
      }
    }
  } catch (e) { failure.value = getApiErrorMessage(e) }
  finally { loading.value = false }
}
function reverse(entry: Movement) {
  if (!entry.reversible || pending.value) return
  const collect = entry.kind === 'COLLECT'
  const row = collect ? flow.value?.recipients.find(r => r.account === entry.recipient_account) :
    flow.value?.suppliers.find(r => r.account === entry.supplier_account)
  if (row) begin(collect ? 'COLLECT' : 'SEND_BACK', row, entry)
}
function begin(mode: Action, row?: Account, entry?: Movement, selection: Account[] = []) {
  if (!flow.value?.can_operate) return
  opener = document.activeElement as HTMLElement
  const old = pending.value
  const single = old && !('lines' in old) ? old : undefined
  drafts.value = old && 'lines' in old
    ? old.lines.map(line => ({ account: line.account, quantity: String(line.quantity) }))
    : selection.map(r => ({ account: r.account, quantity: '' }))
  reverseId.value = single?.reverse_id ?? entry?.id ?? ''
  action.value = old?.action ?? mode
  account.value = single?.account ?? row?.account ?? (candidates.value.length === 1 ? candidates.value[0]!.account : '')
  day.value = old?.business_date ?? flow.value.business_date
  quantity.value = single ? String(single.quantity) : entry ? String(entry.quantity) : ''
  note.value = old?.note ?? ''
  error.value = notice.value = ''
}
function dismiss() {
  if (saving.value) return
  action.value = undefined
  void nextTick(() => opener?.focus())
}
async function submit() {
  if (blocked.value || !flow.value || !action.value) return
  saving.value = true
  error.value = ''
  const common = { action: action.value, business_date: day.value, request_id: warehouseRequestId(),
    factory_id: props.factoryId, revision: flow.value.revision, note: note.value.trim() }
  const body: SpoolRequest = pending.value ?? (batch.value
    ? { ...common, lines: drafts.value.map(d => ({ account: d.account, quantity: Number(d.quantity) })) }
    : { ...common, account: account.value, reverse_id: reverseId.value, quantity: Number(quantity.value) })
  try {
    try { sessionStorage.setItem(storageKey, JSON.stringify(body)) }
    catch { error.value = '浏览器无法保存防重记录，请允许会话存储后再试。'; return }
    pending.value = body
    await flowApi.save(body)
    sessionStorage.removeItem(storageKey)
    pending.value = undefined
    const total = 'lines' in body ? body.lines.reduce((sum, line) => sum + line.quantity, 0) : body.quantity
    notice.value = '已' + caption.value + ' ' + format(total) + ' 筒'
    if ('lines' in body) checked.value = []
    saving.value = false
    dismiss()
    await reload()
  } catch (e) {
    if (isAxiosError(e) && [400,403,404,409,422].includes(e.response?.status ?? 0)) {
      pending.value = undefined
      sessionStorage.removeItem(storageKey)
      if (e.response?.status === 409 || e.response?.status === 403) {
        await reload()
        if (!flow.value?.can_operate || (reverseId.value && !flow.value?.entries.some(r => r.id === reverseId.value && r.reversible && flow.value?.can_correct))) {
          saving.value = false
          dismiss()
          failure.value = getApiErrorMessage(e)
          return
        }
      }
    }
    error.value = getApiErrorMessage(e)
  } finally { saving.value = false }
}
async function download() {
  if (!flow.value || downloading.value) return
  downloading.value = true
  try {
    const blob = await flowApi.download(props.factoryId, flow.value.revision)
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = '华康C布料仓-线筒收发.xlsx'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  } catch (e) { failure.value = await getApiErrorMessageAsync(e) }
  finally { downloading.value = false }
}
void reload()
</script>

<template>
  <section class="core-book" aria-label="线筒借还">
    <header class="core-bar">
      <div><h2>线筒借还</h2><p>供应商送线到仓库，仓库发给领用方。用完后，仓库收回空筒再退给供应商。</p></div>
      <div class="core-buttons">
        <Button size="sm" variant="ghost" :disabled="loading || saving" @click="reload"><RefreshCw :size="15" />刷新</Button>
        <Button as-child size="sm" variant="outline">
          <RouterLink :to="{ path: WAREHOUSE_HOME + '/fabric-warehouse/closing', query: { factory: factoryId, view: 'spool-monthly' } }">
            线筒月报 <ArrowUpRight :size="15" aria-hidden="true" />
          </RouterLink>
        </Button>
        <Button size="sm" variant="outline" :disabled="!flow || downloading || loading" @click="download"><Download :size="15" />导出全账</Button>
      </div>
    </header>
    <p v-if="failure" role="alert">{{ failure }}</p>
    <p v-if="notice" class="core-ok" role="status">{{ notice }}</p>
    <p v-if="!flow && loading" role="status">正在核对线筒余额…</p>
    <p v-if="pending && !saving && !action" role="status">上次交接待确认。<button class="core-link" @click="begin(pending.action)">核对原记录</button></p>
    <template v-if="flow">
      <div class="core-balance" aria-label="全账余额，单位筒">
        <div class="core-due">
          <span>全仓尚欠供应商</span>
          <strong>{{ format(flow.totals.due) }} <small>筒</small></strong>
          <p>其中现在可退 {{ format(canReturn) }} 筒</p>
        </div>
        <div>
          <span>仓内带线筒</span>
          <strong>{{ format(flow.totals.full) }} <small>筒</small></strong>
          <p>收线时自动记账</p>
        </div>
        <div>
          <span>领用方待交回</span>
          <strong>{{ format(flow.totals.outside) }} <small>筒</small></strong>
          <p>发线时自动记账</p>
        </div>
        <div>
          <span>仓内空筒</span>
          <strong>{{ format(flow.totals.empty) }} <small>筒</small></strong>
          <p>按实际交接数量登记</p>
        </div>
      </div>
      <p v-if="flow.totals.variance">仓内带线已含盘差 {{ flow.totals.variance > 0 ? '+' : '' }}{{ format(flow.totals.variance) }} 筒。盘差不调整供应商应退数，请按供应商核对。</p>
      <nav aria-label="线筒账簿">
        <button v-for="label in tabs" :key="label" :aria-pressed="tab === label" @click="selectTab(label)">{{ label }}</button>
      </nav>
      <div v-if="tab !== '旧账查询'" class="core-tools">
        <div class="core-buttons core-filters" role="group" aria-label="筛选线筒记录">
          <SpoolFilter v-model="vendors" label="供应商" :options="vendorOptions" />
          <SpoolFilter v-if="isRecipient || isHistory" v-model="recipients" label="领用方" :options="recipientOptions" />
          <SpoolFilter v-model="statuses" :label="isHistory ? '业务类型' : '状态'" :options="statusOptions" />
          <input v-if="isHistory" type="month" aria-label="流水月份" v-model="month" />
          <Button v-if="hasFilters" variant="ghost" size="sm" @click="reset">重置筛选</Button>
        </div>
        <div v-if="isHistory" class="core-handoff">
          <span>共 {{ entries.length }} 笔</span>
          <button v-if="traced.length" class="core-link" @click="traced=[]">已限定 {{ traced.length }} 条往来 · 取消限定</button>
        </div>
        <div v-if="(isSupplier || isRecipient) && (flow.can_operate || selectedRows.length)" class="core-handoff" role="group" aria-label="空筒交接">
          <template v-if="selectedRows.length">
            <div class="core-tally" role="status">
              <strong>已选 {{ selectedRows.length }} 条</strong>
              <span>{{ isSupplier ? '尚欠供应商' : '待收回' }} <b>{{ format(subtotal) }} 筒</b></span>
              <span v-if="isSupplier">可退空筒 <b>{{ format(selectedReturnable) }} 筒</b></span>
              <span v-if="readyRows.length < selectedRows.length">{{ selectedRows.length - readyRows.length }} 条无可交接余额，仅查流水</span>
            </div>
            <button type="button" class="core-link" @click="checked=[]">取消选择</button>
            <Button size="sm" variant="outline" @click="selectTab('收发流水', selectedRows.map(r=>r.account))">查看所选流水</Button>
          </template>
          <Button v-if="flow.can_operate" size="sm" :disabled="!canStart" @click="startHandoff">
            <ArrowDownLeft v-if="isRecipient" :size="15" /><ArrowUpRight v-else :size="15" />{{ handoffLabel }}<span v-if="selectedRows.length">（{{ readyRows.length }}）</span>
          </Button>
        </div>
      </div>
      <FabricSpoolLedger v-if="tab === '旧账查询'" :query="query" :factory-id="factoryId" :can-operate="false" />
      <template v-else-if="isHistory">
        <div v-if="entries.length" class="core-moves">
          <div v-for="entry in entries.slice(0,limit)" :key="entry.id" class="core-move">
            <span>{{ entry.business_date }}</span><b>{{ entry.label }}</b>
            <span>{{ entry.recipient || entry.supplier }}<small v-if="entry.recipient">供应商 · {{ entry.supplier }}</small></span>
            <span>{{ entry.id.startsWith('EMPTY-') && entry.source_no ? '交接批次 · ' + entry.source_no.slice(0,8) : entry.source_no || entry.note || (entry.item_code ? entry.id : '手工交接') }}<small v-if="entry.item_code">{{ entry.item_code }}</small></span>
            <strong>{{ format(entry.quantity) }} 筒</strong>
            <div class="core-buttons">
              <Button v-if="flow.can_operate && flow.can_correct && entry.reversible" size="sm" variant="outline"
                :disabled="loading || !!pending" @click="reverse(entry)">冲销</Button>
              <Button size="sm" variant="ghost" aria-haspopup="dialog" @click="detail = entry">明细</Button>
            </div>
          </div>
        </div>
        <p v-else class="core-empty">没有符合条件的收发流水。</p>
        <Button v-if="entries.length > limit" variant="outline" @click="limit+=40">查看更多</Button>
      </template>
      <template v-else>
        <div v-if="rows.length" class="core-list" :class="{ 'core-vendor':isSupplier }">
          <div class="core-line core-head">
            <label class="core-check-all">
              <input type="checkbox" aria-label="全选筛选结果" title="全选筛选结果" :checked="allChecked"
                :indeterminate="selectedRows.length > 0 && !allChecked" @change="toggleAll" />
              <span>{{ isRecipient?'领用方 / 供应商':'供应商' }}（{{ rows.length }}）</span>
            </label>
            <template v-if="isRecipient"><span>净发线（筒）</span><span>已交回空筒</span><span>还需收回</span></template>
            <template v-else><span>净收线（筒）</span><span>仓内带线</span><span>领用方待还</span><span>仓内空筒</span><span>已退空筒</span><span>尚欠供应商</span></template>
          </div>
          <div v-for="r in rows" :key="r.account" class="core-line">
            <div class="core-object"><input v-model="checked" type="checkbox" :value="r.account" :aria-label="'选择' + (r.recipient ? r.recipient + ' · ' : '') + r.supplier" /><div><b>{{ r.recipient || r.supplier }}</b><small v-if="isSupplier && r.empty > r.due">多出 {{ format(r.empty - r.due) }} 筒，请核对盘差</small><small v-if="isSupplier && r.variance">带线盘差 {{ r.variance }} 筒</small><small v-if="r.recipient">供应商 · {{ r.supplier }}</small></div></div>
            <template v-if="isRecipient"><span data-label="净发线（筒）">{{ format(r.issued) }}</span><span data-label="已收空筒">{{ format(r.collected) }}</span><strong data-label="待收回">{{ format(r.outside) }}</strong></template>
            <template v-else>
              <span data-label="净收线（筒）">{{ format(r.received) }}</span>
              <span data-label="仓内带线">{{ format(r.full) }}</span>
              <span data-label="领用方待还">{{ format(r.outside) }}</span>
              <span data-label="仓内空筒">{{ format(r.empty) }}<small v-if="r.empty > r.due">可退 {{ format(returnable(r)) }} 筒</small></span>
              <span data-label="已退空筒">{{ format(r.sent_back) }}</span>
              <strong data-label="尚欠供应商">{{ format(r.due) }}</strong>
            </template>
          </div>
        </div>
        <div v-else class="core-empty">
          <b>{{ hasFilters ? '没有匹配的往来对象' : isRecipient ? '暂无发线记录' : '暂无收线记录' }}</b>
          <p v-if="!hasFilters">在基础资料的线类物料中开启回收，新收的线按实收、实发自动记筒。</p>
        </div>
      </template>
    </template>
    <WarehouseDetailDialog v-if="detail" :title="detail.label + '明细'" :description="'业务日期 ' + detail.business_date"
      :icon="ArrowLeftRight" close-label="关闭流水明细" @close="detail = undefined">
      <section class="fabric-detail-overview" aria-label="线筒往来">
        <div class="fabric-detail-identity">
          <h3>{{ detail.recipient ? '领用方 · ' + detail.recipient : detail.supplier }}</h3>
          <p>{{ detail.recipient ? '供应商 · ' + detail.supplier : '供应商' }}</p>
        </div>
        <dl class="fabric-detail-metrics">
          <div><dt>本笔数量</dt><dd><strong>{{ format(detail.quantity) }}</strong> 筒</dd></div>
          <div v-if="detail.balance != null"><dt>本笔后尚欠供应商</dt><dd><strong>{{ format(detail.balance) }}</strong> 筒</dd></div>
        </dl>
      </section>
      <section class="fabric-detail-section">
        <h3>登记信息</h3>
        <dl class="fabric-detail-fields">
          <div><dt>经办人</dt><dd>{{ detail.actor || '未记录' }}</dd></div>
          <div><dt>登记时间</dt><dd>{{ formatBusinessDateTime(detail.occurred_at) }}</dd></div>
          <div class="wide"><dt>{{ detail.quantity < 0 && detail.kind !== 'STOCKTAKE' ? '冲销原因' : '备注' }}</dt><dd>{{ detail.note || '未填写' }}</dd></div>
        </dl>
      </section>
      <section class="fabric-detail-section">
        <h3>来源与凭证</h3>
        <dl class="fabric-detail-fields">
          <div><dt>记账方式</dt><dd>{{ manual ? '手工交接' : '随业务单据自动记账' }}</dd></div>
          <div v-if="detail.item_code"><dt>物料编号</dt><dd>{{ detail.item_code }}</dd></div>
          <div v-if="detail.source_no" class="wide"><dt>{{ manual ? '交接批次' : '来源凭证' }}</dt><dd>{{ detail.source_no }}</dd></div>
          <div class="wide"><dt>流水编号</dt><dd>{{ detail.id }}</dd></div>
          <div v-if="detail.original_id" class="wide"><dt>关联原单</dt><dd>{{ detail.original_id }}</dd></div>
          <div v-if="reversal" class="wide"><dt>已冲销 · {{ reversal.business_date }} · {{ reversal.actor }}</dt><dd>{{ reversal.note }}（{{ reversal.id }}）</dd></div>
        </dl>
      </section>
    </WarehouseDetailDialog>
    <DialogRoot :open="!!action" @update:open="v=>{if(!v)dismiss()}">
      <DialogPortal><DialogOverlay class="warehouse-guide-overlay" />
        <DialogContent v-if="flow && action" class="core-form" :class="{ 'core-batch': batch }" @escape-key-down="e=>{if(saving)e.preventDefault()}" @interact-outside="e=>{if(saving)e.preventDefault()}">
          <header class="core-bar"><DialogTitle>{{ caption }}</DialogTitle><Button size="sm" variant="ghost" aria-label="关闭" :disabled="saving" @click="dismiss"><X :size="18"/></Button></header>
          <DialogDescription v-if="reverseId">整笔冲销原交接 {{ reverseId }}。原记录保留，冲销后可重新登记。</DialogDescription>
          <DialogDescription v-else-if="batch">逐行填写实际{{ isCollect ? '收回' : '退供' }}筒数，确认后 {{ batchRows.length }} 笔一起登记。</DialogDescription>
          <DialogDescription v-else>{{ isCollect ? '收到领用方交回的空筒后登记。' : '空筒实际交给供应商后登记。' }}仅记录筒数，不改变线料库存。</DialogDescription>
          <form @submit.prevent="submit">
            <fieldset v-if="batch" class="core-sheet" :disabled="saving || !!pending">
              <label>交接日期<input v-model="day" type="date" required :max="flow.business_date" /></label>
              <label>备注（选填）<input v-model="note" maxlength="500" placeholder="交接单号或补充说明" /></label>
              <div class="core-drafts">
                <div class="core-draft core-draft-head">
                  <span>{{ isCollect ? '领用方 / 供应商' : '供应商' }}</span>
                  <span>{{ isCollect ? '待收回' : '可退供' }}</span>
                  <span>{{ isCollect ? '本次收回' : '本次退供' }}（筒）</span>
                </div>
                <div v-for="line in batchRows" :key="line.draft.account" class="core-draft">
                  <div><b>{{ line.party?.recipient || line.party?.supplier || line.name }}</b>
                    <small v-if="line.party?.recipient">{{ line.party.supplier }}</small>
                  </div>
                  <span>{{ format(line.limit) }} 筒</span>
                  <input v-model="line.draft.quantity" :aria-label="line.name + ' 本次筒数'" inputmode="numeric" placeholder="填实数"
                    :aria-invalid="!!line.draft.quantity && !line.valid" autocomplete="off" required />
                  <p v-if="!line.limit || (line.draft.quantity && !line.valid)" role="alert">{{ line.limit ? '请填 1 至 ' + format(Math.min(line.limit, 1000000000)) + ' 的整数' : '余额已变化，请返回重新勾选' }}</p>
                </div>
              </div>
              <div role="status" class="core-sum">已填 {{ batchRows.filter(r => r.valid).length }} / {{ batchRows.length }} 笔　合计 <b>{{ format(actualTotal) }} 筒</b></div>
            </fieldset>
            <fieldset v-else :disabled="saving || !!pending">
              <label>{{ isCollect ? '领用方 / 供应商' : '供应商' }}
                <select v-model="account" :disabled="!!reverseId" required><option value="">请选择往来对象</option>
                  <option v-for="r in candidates" :key="r.account" :value="r.account">{{ r.recipient ? r.recipient + ' · ' : '' }}{{ r.supplier }}{{ reverseId ? '' : ' · ' + available(r) + ' 筒' }}</option>
                </select>
              </label>
              <label>{{ reverseId ? '冲销日期' : '交接日期' }}<input v-model="day" type="date" required :max="flow.business_date" /></label>
              <label>{{ reverseId ? '原交接数量' : isCollect ? '本次收回' : '本次退供' }}（筒）<input v-model="quantity" :readonly="!!reverseId" aria-label="本次筒数" inputmode="numeric" autocomplete="off" placeholder="填写实际筒数" required /></label>
              <p v-if="selected && !reverseId" role="status">{{ isCollect?'待收回':'可退供' }} {{ max }} 筒<span v-if="quantity && !invalid"> · 登记后剩余 {{ max - Number(quantity) }} 筒</span></p>
              <label>{{ reverseId ? '冲销原因' : '备注（选填）' }}<input v-model="note" :required="!!reverseId" maxlength="500" :placeholder="reverseId ? '填写冲销原因' : '交接单号或补充说明'"  /></label>
            </fieldset>
            <p v-if="!batch && !reverseId && quantity && invalid && !pending" role="alert">请填写不超过可交接数量的正整数。</p>
            <p v-if="error" role="alert">{{ error }}</p>
            <p v-if="pending && !saving">上次提交结果待确认，请按原记录重试。</p>
            <footer class="core-buttons"><Button type="button" variant="outline" :disabled="saving" @click="dismiss">取消</Button>
              <Button type="submit" :disabled="blocked">{{ saving ? '登记中…' : pending ? '重试原记录' : '确认' + caption }}</Button></footer>
          </form>
        </DialogContent>
      </DialogPortal>
    </DialogRoot>
  </section>
</template>

<style scoped src="./fabricSpoolFlow.css"></style>
