<script setup lang="ts">
import '@/features/carton-procurement/layout.css'
import CartonFilterBar from '@/components/CartonFilterBar.vue'
import CartonSelectionSummary from './CartonSelectionSummary.vue'
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { cartonProcurementApi, type CartonInventoryBalanceResponse } from '@/api/cartonProcurement'
import { cartonStocktakeApi, type StocktakeDetail, type StocktakeHeader, type StocktakeAction, type StocktakeStatus, type StocktakePolicy } from '@/api/cartonStocktake'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string; readOnly?: boolean; initialPositionKeys?: string[]; initialDocumentId?: string; search?: string }>()
const emit = defineEmits<{ close: []; posted: []; 'update:search': [value: string] }>()
const auth = useAuthStore()
const balances = ref<CartonInventoryBalanceResponse[]>([])
const documents = ref<StocktakeHeader[]>([])
const doc = ref<StocktakeDetail | null>(null)
const localQuery = ref(''), documentStatus = ref<StocktakeStatus | ''>('')
const inventoryQuery = computed({ get: () => props.search ?? localQuery.value, set: (value: string) => { if (props.search === undefined) localQuery.value = value; else emit('update:search', value) } })
const documentFrom = ref(''), documentTo = ref(''), documentSort = ref('DESC')
const customer = ref(''), location = ref(''), chosen = ref<string[]>([])
const paper = ref(''), unit = ref('')
const papers = computed(() => [...new Set(balances.value.map(row => row.packaging_type))].sort())
const units = computed(() => [...new Set(balances.value.map(row => row.unit))].sort())
const busy = ref(false), error = ref(''), message = ref(''), dirty = ref(false), acknowledged = ref(false)
const pendingWrite = ref('')
const openingSelection = ref(!props.initialDocumentId && Boolean(props.initialPositionKeys?.length))
const navigationBlockMessage = computed(() => pendingWrite.value
  ? `${pendingWrite.value}，请等待完成后再切换页面。`
  : openingSelection.value ? '正在根据已选库存生成盘点单，请等待完成后再切换页面。'
    : dirty.value ? '库存盘点单有未保存的实盘数量或差异原因，请先“保存草稿”，或点“返回库存台账”确认放弃填写。' : '')
const navigationBlocked = computed(() => Boolean(navigationBlockMessage.value))
defineExpose({ navigationBlocked, navigationBlockMessage })
import { CARTON_REASON_PRESETS } from '@/features/carton-procurement/reasonPresets'
const stocktakeDiffPresets = CARTON_REASON_PRESETS.stocktakeDiff
const counts = ref<Record<string, { actual: string; reason: string }>>({})
const reviewReason = ref(''), offset = ref(0)
const postedConclusion = ref('')
const cancelReason = ref('取消本次盘点')
const serviceReady = ref(false)
const policy = ref<StocktakePolicy | null>(null), policyAmount = ref(''), policyPercent = ref(''), policyReason = ref('')
const canManagePolicy = computed(() => supervisor.value && ['carton', 'pmc-warehouse'].some(dept => auth.can('carton_procurement:master_manage', props.factoryId, dept)))
function acceptPolicy(value: StocktakePolicy) { policy.value = value; policyAmount.value = value.amount_threshold; policyPercent.value = String(Number(value.ratio_threshold) * 100) }
async function savePolicy() {
  const current = policy.value
  if (!current || !canManagePolicy.value) return
  await run(async () => {
    acceptPolicy(await cartonStocktakeApi.updatePolicy({ factory_id: props.factoryId, expected_revision: current.revision,
      amount_threshold: policyAmount.value, ratio_threshold: String(Number(policyPercent.value) / 100), reason: policyReason.value.trim() }))
    policyReason.value = ''; message.value = '本厂区盘点门槛已更新，入账时按最新规则校验。'
  }, '正在保存盘点门槛设置')
}
let active = true
const statusNames = { DRAFT: '待盘点', SUBMITTED: '待确认入账', POSTED: '已入账', CANCELLED: '已取消' }
const actionNames: Record<string, string> = { STOCKTAKE_CREATED: '生成盘点单', STOCKTAKE_SAVE: '保存草稿', STOCKTAKE_CONFIRM: '确认提交并入账', STOCKTAKE_SUBMIT: '提交主管确认', STOCKTAKE_APPROVE: '复核入账', STOCKTAKE_RETURN: '退回重盘', STOCKTAKE_CANCEL: '取消盘点', STOCKTAKE_DIFFERENCES_REVIEWED: '保存差异复核结论' }
const canWrite = computed(() => !props.readOnly && ['carton', 'pmc-warehouse'].some(dept => auth.can('carton_procurement:inventory_write', props.factoryId, dept)))
const canReviewPosted = computed(() => !props.readOnly && ['order_adjust', 'exception_manage'].every(permission =>
  ['carton', 'pmc-warehouse'].some(dept => auth.can(`carton_procurement:${permission}`, props.factoryId, dept))))
const supervisor = computed(() => canWrite.value && ['carton', 'pmc-warehouse'].some(dept => auth.can('carton_procurement:order_adjust', props.factoryId, dept)))
const own = computed(() => doc.value?.created_by === auth.currentUser?.id)
const requiresSupervisor = computed(() => !!doc.value?.review_assessment?.requires_supervisor)
const editable = computed(() => doc.value?.status === 'DRAFT' && own.value && canWrite.value && !doc.value?.reconciliation_error)
const canApprove = computed(() => canWrite.value && !doc.value?.reconciliation_error && (!requiresSupervisor.value || supervisor.value))
const customers = computed(() => [...new Map(balances.value.map(row => [row.customer_code, row.customer_name])).entries()])
const locations = computed(() => [...new Set(balances.value.map(row => row.latest_location))].sort())
const filtered = computed(() => balances.value.filter(row => (!paper.value || row.packaging_type === paper.value) && (!unit.value || row.unit === unit.value) && (!customer.value || row.customer_code === customer.value) && (!location.value || (row.latest_location || '__empty') === location.value) && [row.customer_name, row.contract_no, row.item_no, row.packaging_type, row.paper_quality, row.specification].join(' ').toLowerCase().includes(inventoryQuery.value.trim().toLowerCase())))
const selectedVisible = computed(() => filtered.value.length > 0 && filtered.value.every(row => chosen.value.includes((row.position_key || row.latest_movement_id))))
function selectVisible(checked: boolean) {
  const ids = filtered.value.map(row => (row.position_key || row.latest_movement_id))
  chosen.value = checked ? [...new Set([...chosen.value, ...ids])] : chosen.value.filter(id => !ids.includes(id))
}
function changed() { dirty.value = true; acknowledged.value = false }
function accept(result: StocktakeDetail, preserve = false) {
  const previous = counts.value
  doc.value = result
  counts.value = Object.fromEntries(result.lines.map(line => [line.id, preserve && previous[line.id] ? previous[line.id] : { actual: line.actual_quantity === null ? '' : String(line.actual_quantity), reason: line.reason }]))
  dirty.value = preserve
  acknowledged.value = false
  reviewReason.value = ''
  postedConclusion.value = ''
  cancelReason.value = '取消本次盘点'
}
async function run(action: () => Promise<void>, writing = '') {
  if (busy.value) return
  busy.value = true; pendingWrite.value = writing; error.value = ''; message.value = ''
  try { await action() } catch (err) { if (active) { error.value = getApiErrorMessage(err); acknowledged.value = false } }
  finally { busy.value = false; pendingWrite.value = '' }
}
async function load() {
  await run(async () => {
    const result = await Promise.allSettled([cartonProcurementApi.listInventoryBalances(props.factoryId), cartonStocktakeApi.list(props.factoryId, offset.value, documentStatus.value, { date_from: documentFrom.value, date_to: documentTo.value, sort: documentSort.value })])
    if (!active) return
    if (result[0].status === 'fulfilled') balances.value = result[0].value
    serviceReady.value = result[1].status === 'fulfilled'
    if (result[1].status === 'fulfilled') documents.value = result[1].value
    else {
      documents.value = []
      const failure = result[1].reason as { response?: { status?: number } }
      if (failure?.response?.status === 404) { error.value = '盘点服务尚未启用，请联系管理员启用后再生成盘点单。'; return }
      throw result[1].reason
    }
    if (result[0].status === 'rejected') throw result[0].reason
  })
}
function leave() {
  if (pendingWrite.value || openingSelection.value) return false
  return !dirty.value || window.confirm('当前实盘填写尚未保存，确定放弃填写并离开吗？')
}
async function open(id: string) {
  if (!leave()) return
  await run(async () => {
    const result = await cartonStocktakeApi.detail(props.factoryId, id)
    if (!active) return
    if (result.id !== id || result.factory_id !== props.factoryId) throw new Error('返回的盘点单与当前厂区或原单不符。')
    accept(result)
  })
}
async function refresh() {
  if (!doc.value) return
  const id = doc.value.id
  await run(async () => {
    const result = await cartonStocktakeApi.detail(props.factoryId, id)
    if (!active) return
    accept(result, result.status === 'DRAFT' && dirty.value)
    message.value = '账面已刷新，填写值已保留供比较。请重新核对实盘、仓位和差异原因，再确认截止口径。'
  })
}
async function create() {
  if (!serviceReady.value || !canWrite.value || !chosen.value.length || chosen.value.length > 500) return
  await run(async () => accept(await cartonStocktakeApi.create(props.factoryId, chosen.value)), '正在生成盘点单')
}
async function initialize() {
  if (props.initialDocumentId) {
    await open(props.initialDocumentId)
    return
  }
  await load()
  if (!active) return
  if (!error.value) await run(async () => {
    const result = await cartonStocktakeApi.policy(props.factoryId)
    if (active) acceptPolicy(result)
  })
  if (!active) return
  const initial = [...new Set(props.initialPositionKeys ?? [])]
  if (initial.length) {
    chosen.value = initial
    const available = new Set(balances.value.map(row => row.position_key || row.latest_movement_id))
    if (!error.value && initial.every(key => available.has(key))) await create()
    else if (!error.value) error.value = '所选库存已变化，请返回台账刷新后重新选择。'
  }
  openingSelection.value = false
}
function difference(id: string, book: string | null) {
  if (book === null) return '—'
  const actual = counts.value[id]?.actual.trim() ?? ''
  return actual === '' || !Number.isFinite(Number(actual)) ? '未盘点' : Number((Number(actual) - Number(book)).toFixed(4)).toLocaleString('zh-CN', { maximumFractionDigits: 4 })
}
async function act(action: StocktakeAction) {
  const current = doc.value
  if (!current || busy.value) return
  if (['CONFIRM', 'SUBMIT'].includes(action) && current.status === 'DRAFT' && !acknowledged.value) return
  if (action === 'CONFIRM' && !window.confirm('确认实盘数量和差异原因无误并提交入账？系统将按本单差额调整库存，入账后不能修改盘点单。')) return
  await run(async () => {
    const result = await cartonStocktakeApi.act(current.id, {
      factory_id: props.factoryId, expected_revision: current.revision, action,
      posting_confirmed: action === 'CONFIRM', ledger_token: current.ledger_token, cutoff_acknowledged: acknowledged.value, reason: action === 'CANCEL' ? cancelReason.value : reviewReason.value,
      lines: current.lines.map(line => ({ id: line.id, actual_quantity: counts.value[line.id]?.actual.trim() || null, reason: counts.value[line.id]?.reason.trim() || '' })),
    })
    accept(result)
    message.value = action === 'SAVE' ? '草稿已保存。' : `盘点单${statusNames[result.status]}。`
    if (result.status === 'POSTED') emit('posted')
  }, ({ SAVE: '正在保存盘点草稿', CONFIRM: '正在确认盘点并入账', SUBMIT: '正在提交盘点单',
    APPROVE: '正在复核盘点并入账', RETURN: '正在退回盘点单', CANCEL: '正在取消盘点单' } as const)[action])
}
async function back() { if (leave()) { doc.value = null; dirty.value = false; chosen.value = []; await load() } }
async function reviewPosted() {
  const current = doc.value
  const conclusion = postedConclusion.value.trim()
  if (!current || !current.pending_review_count || !canReviewPosted.value || !conclusion) return
  await run(async () => {
    const result = await cartonStocktakeApi.reviewPosted(current.id, {
      factory_id: props.factoryId, expected_revision: current.revision, conclusion,
    })
    if (!active) return
    accept(result)
    message.value = '已保存盘点差异复核结论。'
    emit('posted')
  }, '正在保存盘点差异复核结论')
}
async function page(step: number) { offset.value = Math.max(0, offset.value + step * 100); await load() }
function beforeUnload(event: BeforeUnloadEvent) {
  if (navigationBlocked.value) { event.preventDefault(); event.returnValue = '' }
}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate((to, from) => {
  if (to.query.tab !== from.query.tab || to.query.factory !== from.query.factory) return leave()
})
onMounted(() => { void initialize(); window.addEventListener('beforeunload', beforeUnload) })
onBeforeUnmount(() => { active = false; window.removeEventListener('beforeunload', beforeUnload) })
</script>

<template>
  <section class="space-y-4 rounded-xl border border-teal-200 bg-white p-5 shadow-sm" aria-label="库存盘点工作台">
    <header class="flex flex-wrap items-center justify-between gap-3">
      <div><h2 class="text-lg font-bold text-slate-950">库存盘点<span v-if="doc" class="ml-3 rounded-full bg-teal-50 px-3 py-1 text-xs text-teal-700">{{ statusNames[doc.status] }}</span></h2><p class="mt-1 text-xs text-slate-500">选择库存 → 填写实盘 → 确认提交 → 差额入账</p></div>
      <div class="flex gap-2"><button v-if="doc" :disabled="busy" class="secondary" @click="back">盘点单列表</button><button :disabled="!!pendingWrite || openingSelection" class="secondary" @click="leave() && emit('close')">返回库存台账</button></div>
    </header>
    <p v-if="error" role="alert" class="rounded-lg bg-red-50 p-3 text-sm text-red-700">{{ error }}<button v-if="doc" :disabled="busy" class="ml-3 underline" @click="refresh">刷新并重新核对</button></p>
    <p v-if="message" role="status" class="rounded-lg bg-teal-50 p-3 text-sm text-teal-800">{{ message }}</p>
    <p v-if="busy" role="status" class="text-sm text-slate-500">{{ pendingWrite ? `${pendingWrite}…` : openingSelection ? '正在核对所选库存并生成盘点单…' : '正在读取盘点资料…' }}</p>
    <div v-if="policy" class="rounded-lg bg-slate-50 p-3 text-xs leading-6 text-slate-600">
      零差异可直接确认；非零差异入账后保留待抽查记录。差异绝对金额合计达到 {{ policy.amount_threshold }} 元，或任一仓位差异达到账面数量的 {{ Number(policy.ratio_threshold) * 100 }}%，须有主管调整权限；缺成本、非人民币或零账面盘盈也须主管核对。
      <details v-if="canManagePolicy && !doc" class="mt-2"><summary class="cursor-pointer">本厂区盘点门槛设置</summary>
        <div class="mt-2 flex flex-wrap items-end gap-3"><label>金额门槛（元）<input v-model="policyAmount" :disabled="busy" inputmode="decimal" aria-label="盘点金额门槛" class="ml-2 w-28"></label><label>数量比例（%）<input v-model="policyPercent" :disabled="busy" inputmode="decimal" aria-label="盘点比例门槛" class="ml-2 w-24"></label><label>修改原因<input v-model="policyReason" :disabled="busy" aria-label="盘点规则修改原因" class="ml-2 w-64" maxlength="1000"></label><button class="secondary" :disabled="busy || policyReason.trim().length < 4" @click="savePolicy">保存门槛</button></div>
      </details>
    </div>
    <template v-if="!doc && !openingSelection">
      <CartonFilterBar label="盘点库存筛选" :active-more="[unit]">
        <label>客户 <select v-model="customer" aria-label="盘点客户"><option value="">全部客户</option><option v-for="[code, name] in customers" :key="code" :value="code">{{ name }}</option></select></label>
        <label>仓位 <select v-model="location" aria-label="盘点仓位"><option value="">全部仓位</option><option v-for="place in locations" :key="place" :value="place || '__empty'">{{ place || '未设置仓位' }}</option></select></label>
        <label>纸品 <select v-model="paper" aria-label="盘点纸品类型"><option value="">全部纸品</option><option v-for="name in papers" :key="name">{{ name }}</option></select></label>
        <label v-if="props.search === undefined">关键字<input v-if="props.search === undefined" v-model="inventoryQuery" aria-label="盘点库存搜索" placeholder="合同 / 货号 / 纸品" class="h-9 rounded border px-3"></label>
        <template #more>
          <label>单位 <select v-model="unit" aria-label="盘点库存单位"><option value="">全部单位</option><option v-for="name in units" :key="name">{{ name }}</option></select></label>
        </template>
        <template #actions>
          <button type="button" @click="customer = ''; location = ''; inventoryQuery = ''; paper = ''; unit = ''">清空筛选</button>
        </template>
        <template v-if="canWrite" #toolbar>
          <button class="carton-button-primary" :disabled="busy || !serviceReady || !chosen.length || chosen.length > 500" @click="create">生成盘点单</button>
        </template>
        <template v-if="canWrite" #footer><span class="ml-auto text-xs text-slate-500">已选 {{ chosen.length }} 条 / 最多 500 条</span></template>
      </CartonFilterBar>
      <CartonSelectionSummary v-if="canWrite" :rows="balances.filter(row => chosen.includes(row.position_key || row.latest_movement_id)).map(row => ({ id: row.position_key || row.latest_movement_id, label: `${row.customer_name} · ${row.contract_no} · ${row.item_no} · ${row.latest_location}` }))" :visible-ids="filtered.map(row => row.position_key || row.latest_movement_id)" @clear="chosen = []" @remove="chosen = chosen.filter(id => id !== $event)" />
      <div class="rounded-lg border border-slate-200 carton-table-wrap"><table class="min-w-[900px] carton-table-fit"><colgroup><col style="width:44px"><col style="width:8%"><col style="width:22%"><col style="width:18%"><col><col style="width:13%"><col style="width:110px"></colgroup><thead><tr><th><input v-if="canWrite" type="checkbox" aria-label="全选盘点筛选结果" :checked="selectedVisible" :indeterminate="!selectedVisible && filtered.some(row => chosen.includes(row.position_key || row.latest_movement_id))" @change="selectVisible(($event.target as HTMLInputElement).checked)"></th><th>客户</th><th>合同号</th><th>货号</th><th>纸品 / 纸质 / 规格</th><th>仓位</th><th class="text-right">账面数量</th></tr></thead><tbody>
        <tr v-for="row in filtered" :key="(row.position_key || row.latest_movement_id)"><td data-label="选择"><input v-if="canWrite" v-model="chosen" type="checkbox" :value="(row.position_key || row.latest_movement_id)" :aria-label="`盘点 ${row.contract_no} ${row.item_no} ${row.packaging_type}`"></td><td data-label="客户">{{ row.customer_name }}</td><td data-label="合同号">{{ row.contract_no }}</td><td data-label="货号">{{ row.item_no }}</td><td data-label="纸品 / 纸质 / 规格">{{ row.packaging_type }} · {{ row.paper_quality }} · {{ row.specification }}</td><td data-label="仓位">{{ row.latest_location || '未设置' }}</td><td data-label="账面数量" class="text-right font-semibold">{{ Number(row.balance).toLocaleString() }} {{ row.unit }}</td></tr>
        <tr v-if="!filtered.length"><td colspan="7" class="text-center text-slate-400">没有符合条件的库存</td></tr>
      </tbody></table></div>
      <div class="border-t pt-4"><div class="mb-2 flex flex-wrap items-center justify-between gap-3"><div class="flex items-center gap-3"><h3 class="font-bold">盘点记录</h3><button type="button" class="secondary" :disabled="busy" @click="documentStatus = 'SUBMITTED'; offset = 0; load()">待确认入账</button></div></div><CartonFilterBar label="盘点记录筛选" :active-more="[documentSort !== 'DESC']">
        <label class="block text-xs">状态 <select v-model="documentStatus" :disabled="busy" aria-label="盘点记录状态" @change="offset = 0; load()"><option value="">全部状态</option><option v-for="(label, value) in statusNames" :key="value" :value="value">{{ label }}</option></select></label>
        <label>盘点创建日期从<input v-model="documentFrom" :disabled="busy" aria-label="盘点创建起始日期" type="date" class="ml-2" @change="offset = 0; load()"></label>
        <label>至<input v-model="documentTo" :disabled="busy" aria-label="盘点创建结束日期" type="date" class="ml-2" @change="offset = 0; load()"></label>
        <template #more>
          <label >排序<select v-model="documentSort" :disabled="busy" aria-label="盘点记录排序" @change="offset = 0; load()"><option value="DESC">最近创建优先</option><option value="ASC">最早创建优先</option></select></label>
        </template>
        <template #actions>
          <button type="button" :disabled="busy" @click="documentSort = 'DESC'; documentStatus = ''; documentFrom = ''; documentTo = ''; offset = 0; load()">清空筛选</button>
        </template>
      </CartonFilterBar><p class="my-2 text-xs text-slate-500">同一库存同时只能有一张进行中的盘点单，可打开草稿继续填写。</p>
        <div class="overflow-auto rounded-lg border border-slate-200 carton-table-wrap"><table class="stocktake-records min-w-[850px] carton-table-fit"><colgroup><col><col style="width:180px"><col style="width:100px"><col style="width:180px"><col style="width:120px"></colgroup><thead><tr><th>盘点单号</th><th>创建人 / 时间</th><th>状态</th><th>确认人 / 时间</th><th class="text-right">操作</th></tr></thead><tbody><tr v-for="item in documents" :key="item.id"><td data-label="盘点单号" class="font-mono text-xs">{{ item.id }}</td><td data-label="创建人 / 时间">{{ item.created_by_name }}<small>{{ item.created_at.replace('T', ' ').slice(0, 19) }}</small></td><td data-label="状态">{{ statusNames[item.status] }}</td><td data-label="确认人 / 时间">{{ item.reviewed_by_name || '—' }}<small>{{ item.reviewed_at.replace('T', ' ').slice(0, 19) }}</small></td><td data-label="操作" class="text-right"><button class="secondary whitespace-nowrap" :disabled="busy" @click="open(item.id)">{{ item.status === 'SUBMITTED' ? '查看 / 确认' : '查看 / 处理' }}</button></td></tr><tr v-if="!documents.length"><td colspan="5" class="text-center text-slate-400">暂无盘点记录</td></tr></tbody></table></div>
        <div class="mt-3 flex justify-end gap-2"><button class="secondary" :disabled="busy || offset === 0" @click="page(-1)">上一页</button><button class="secondary" :disabled="busy || documents.length < 100" @click="page(1)">下一页</button></div>
      </div>
    </template>
    <template v-else-if="doc">
      <div class="rounded-lg bg-slate-50 p-3 text-xs leading-6 text-slate-600"><div class="font-mono">{{ doc.id }}</div><div>创建人 {{ doc.created_by_name }} · {{ doc.created_at.replace('T', ' ').slice(0, 19) }}</div><div v-if="doc.submitted_at">提交人 {{ doc.submitted_by_name }} · 盘点截止 {{ doc.submitted_at.replace('T', ' ').slice(0, 19) }}</div><div v-if="doc.reviewed_at">确认人 {{ doc.reviewed_by_name }} · {{ doc.reviewed_at.replace('T', ' ').slice(0, 19) }}</div><div v-if="doc.note" class="text-amber-700">退回 / 取消说明：{{ doc.note }}</div></div>
      <div v-if="doc.status === 'DRAFT'" class="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm leading-6 text-amber-900">账面截止：{{ doc.cutoff_at.replace('T', ' ').slice(0, 19) }}。请以此时点核对实物；期间有收发货或调仓，先刷新并重新核对。空白表示未盘，实际没有库存请填 0。<button class="ml-2 underline" :disabled="busy" @click="refresh">刷新账面</button></div>
      <p v-if="doc.reconciliation_error" role="alert" class="rounded-lg bg-red-50 p-3 text-sm text-red-700">{{ doc.reconciliation_error }}</p>
      <section v-if="doc.pending_review_count" class="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950" aria-label="盘点差异复核">
        <p role="status">本单已入账，还有 {{ doc.pending_review_count }} 条差异待抽查。</p>
        <form v-if="canReviewPosted" class="flex flex-wrap items-end gap-2" @submit.prevent="reviewPosted">
          <label class="min-w-0 flex-1 basis-64">主管复核结论
            <textarea v-model="postedConclusion" class="mt-1 block min-h-16 w-full rounded-lg border border-amber-200 bg-white px-3 py-2" maxlength="4000" required :disabled="busy"></textarea>
          </label>
          <button type="submit" class="primary" :disabled="busy || !postedConclusion.trim()">保存复核结论</button>
        </form>
      </section>
      <p v-if="doc.review_assessment?.requires_supervisor && ['DRAFT', 'SUBMITTED'].includes(doc.status)" class="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">已保存结果需要主管确认：{{ doc.review_assessment.triggers.join('；') }}。{{ dirty ? '当前有未保存填写，最终以入账时校验为准。' : '具备本厂主管调整权限的人员可确认入账，包括本单创建人或提交人。' }}</p>
      <p v-if="doc.status === 'DRAFT' && doc.basis_changed" role="alert" class="rounded-lg bg-amber-50 p-3 text-sm font-semibold text-amber-800">上次填写后有收发货或仓位变化，原实盘数字仅供参考。请对照上次账面重新核对，不能直接沿用旧数字提交。</p>
      <p v-if="doc.status !== 'DRAFT'" class="text-sm text-slate-600">按已确认的盘点差额入账；旧待确认单保留提交后的正常收发货。盘盈按当前平均库存成本计价；无可用成本时标记缺价，核价后才能关账。</p>
      <div class="overflow-auto carton-table-wrap"><table class="min-w-[1080px] carton-table-fit"><thead><tr><th>客户 / 合同</th><th>货号 / 纸品</th><th>纸质 / 规格</th><th>仓位</th><th>建单账面</th><th>{{ doc.status === 'DRAFT' ? '当前账面' : '盘点账面' }}</th><th>实盘数量</th><th>差异</th><th>差异原因</th></tr></thead><tbody>
        <tr v-for="line in doc.lines" :key="line.id"><td data-label="客户 / 合同">{{ line.customer_name }}<small>{{ line.contract_no }}</small></td><td data-label="货号 / 纸品">{{ line.item_no }}<small>{{ line.packaging_type }}</small></td><td data-label="纸质 / 规格">{{ line.paper_quality }}<small>{{ line.specification }}</small></td><td data-label="仓位">{{ line.latest_location || '未设置' }}<small v-if="line.location_changed" class="text-red-600">仓位已变化</small></td><td data-label="建单账面">{{ Number(line.initial_quantity) }} {{ line.unit }}<small v-if="doc.status === 'DRAFT' && doc.basis_changed">上次账面 {{ Number(line.count_book_quantity) }}</small></td><td data-label="盘点账面">{{ doc.status === 'DRAFT' && line.current_quantity === null ? '—' : Number(doc.status === 'DRAFT' ? line.current_quantity : line.count_book_quantity) }} {{ line.unit }}</td>
          <td data-label="实盘数量"><input v-if="editable && counts[line.id]" v-model="counts[line.id]!.actual" :disabled="busy" inputmode="decimal" class="w-28" :aria-label="`实盘数量 ${line.id}`" placeholder="未盘点" @input="changed"><span v-else>{{ line.actual_quantity === null ? '未盘点' : Number(line.actual_quantity) }}</span></td>
          <td data-label="差异" class="font-semibold text-teal-700">{{ doc.status === 'DRAFT' ? difference(line.id, line.current_quantity) : Number(line.difference) }}<small v-if="doc.status === 'SUBMITTED' && line.current_quantity !== null">当前 {{ Number(line.current_quantity) }} {{ line.unit }}<br>确认后 {{ Number((Number(line.current_quantity) + Number(line.difference)).toFixed(4)) }} {{ line.unit }}</small></td><td data-label="差异原因"><div v-if="editable && counts[line.id]" class="space-y-1"><input v-model="counts[line.id]!.reason" :disabled="busy" class="w-44" :aria-label="`差异原因 ${line.id}`" placeholder="选填，可点下方快捷理由" maxlength="1000" @input="changed"><div class="flex flex-wrap gap-1"><button v-for="opt in stocktakeDiffPresets" :key="opt" type="button" :disabled="busy" class="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[10px] text-slate-600 hover:border-teal-300 hover:text-teal-700" @click="counts[line.id]!.reason = counts[line.id]!.reason.trim() === opt ? '' : opt; changed()">{{ opt }}</button></div></div><span v-else>{{ line.reason || '—' }}</span></td>
        </tr>
      </tbody></table></div>
      <footer class="space-y-3 rounded-lg bg-slate-50 p-4">
        <label v-if="editable" class="flex items-start gap-2 text-sm"><input v-model="acknowledged" :disabled="busy" type="checkbox" class="mt-1">我已逐项核对实盘数量与上方账面截止时点一致，并核对期间收发货。</label>
        <div class="flex flex-wrap items-center gap-2"><template v-if="editable"><button class="secondary" :disabled="busy" @click="act('SAVE')">保存草稿</button><button class="secondary" :disabled="busy || !acknowledged" @click="act('SUBMIT')">提交主管确认</button><button v-if="supervisor || !requiresSupervisor || dirty" class="primary" :disabled="busy || !acknowledged" @click="act('CONFIRM')">确认提交并入账</button></template>
          <template v-if="doc.status === 'SUBMITTED' && canApprove"><button class="primary" :disabled="busy" @click="act('CONFIRM')">确认差额入账</button></template>
          <p v-if="doc.status === 'SUBMITTED' && !canApprove" class="text-sm text-slate-500">{{ !canWrite ? '当前账号没有库存操作权限，请主管或仓管员登录处理。' : requiresSupervisor && !supervisor ? '请本厂具备主管调整权限的人员确认差额入账。' : '请先处理上方库存核对错误，再确认入账。' }}</p>
          <template v-if="['DRAFT', 'SUBMITTED'].includes(doc.status) && canWrite && (own || supervisor)">
            <template v-if="doc.status === 'SUBMITTED' && supervisor"><input v-model="reviewReason" :disabled="busy" aria-label="盘点退回原因" placeholder="请说明哪些项目需要重盘" class="w-64" maxlength="1000"><button class="secondary" :disabled="busy || !reviewReason.trim()" @click="act('RETURN')">退回重盘</button></template>
            <label class="ml-auto text-xs">取消原因（可修改）<input v-model="cancelReason" :disabled="busy" aria-label="盘点取消原因" class="ml-2 w-48" maxlength="1000"></label><button class="secondary" :disabled="busy || !cancelReason.trim()" @click="act('CANCEL')">取消盘点</button>
          </template>
        </div>
      </footer>
      <details v-if="doc.review_conclusions?.length" class="text-xs text-slate-600">
        <summary class="cursor-pointer font-semibold">盘点差异复核记录（{{ doc.review_conclusions.length }}）</summary>
        <p v-for="entry in doc.review_conclusions" :key="entry.id" class="mt-2">{{ entry.at.replace('T', ' ').slice(0, 19) }} · {{ entry.actor }} · {{ entry.conclusion }}</p>
      </details>
      <details class="text-xs text-slate-500"><summary class="cursor-pointer">操作记录（{{ doc.events.length }}）</summary><p v-for="(event, index) in doc.events" :key="index" class="mt-2">{{ event.at.replace('T', ' ').slice(0, 19) }} · {{ event.actor }} · {{ actionNames[event.action] || event.action }}<span v-if="event.detail.review_assessment?.requires_supervisor && event.detail.review_assessment.same_actor_confirmation && event.detail.review_assessment.supervisor_authorized"> · 主管本人复核</span> {{ event.detail.reason }}</p></details>
    </template>
  </section>
</template>

<style scoped>
table { width: 100%; text-align: left; font-size: 12px; border-collapse: collapse; }
th { background: #f8fafc; color: #64748b; font-size: 11px; white-space: nowrap; }
tbody tr:hover { background: #f8fafc; }
.stocktake-records td { vertical-align: middle; }
th, td { padding: 12px; border-bottom: 1px solid #f1f5f9; }
small { display: block; margin-top: 4px; color: #64748b; }
label { font-size: 12px; color: #475569; }
input:not([type=checkbox]), select { border: 1px solid #e2e8f0; border-radius: 8px; padding: 8px; background: white; font-size: 12px; }
input[type=checkbox] { accent-color: #0f766e; width: 16px; height: 16px; }
button.primary, button.secondary { border-radius: 8px; padding: 9px 12px; font-size: 12px; font-weight: 600; }
.primary { background: #0f766e; color: white; }
.secondary { border: 1px solid #e2e8f0; background: white; color: #475569; }
button:disabled { opacity: .4; cursor: not-allowed; }
</style>
