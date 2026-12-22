<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ArrowUpRight, ClipboardCheck, History, RefreshCw } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { getApiErrorMessage } from '@/lib/http'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { fabricApprovalsApi, type FabricApproval, type FabricApprovalMode, type FabricApprovalStatus } from '@/api/fabricApprovals'
import { approvalLabels, approvalStatusLabels, fabricApprovalLink, fabricApprovalLog, fabricApprovalOrigin, fabricOverviewLink, withApprovalFilters } from './fabricApprovalLinks'
import FabricApprovalComparison from './FabricApprovalComparison.vue'
import { fabricQuantity, fabricReference, isFabricInternalReference } from './fabricDisplay'
import './fabric-approvals.css'

const props = defineProps<{ mode: FabricApprovalMode }>()
const route = useRoute(), router = useRouter()
const items = ref<FabricApproval[]>([]), canReview = ref(false)
const loading = ref(true), busy = ref(false), error = ref(''), notice = ref('')
function filterQuery(key: 'review_type' | 'review_status', value: string | undefined) {
  void router.replace({ path: route.path, query: { ...route.query, [key]: value } })
}
const category = computed({
  get: () => typeof route.query.review_type === 'string' && route.query.review_type in approvalLabels ? route.query.review_type : '',
  set: value => filterQuery('review_type', value || undefined),
})
const defaultStatus = computed(() => props.mode === 'review' ? 'PENDING' : '')
const state = computed({
  get: () => route.query.review_status === 'ALL' ? '' : typeof route.query.review_status === 'string'
    && route.query.review_status in approvalStatusLabels ? route.query.review_status as FabricApprovalStatus : defaultStatus.value,
  set: value => filterQuery('review_status', value === defaultStatus.value ? undefined : value || 'ALL'),
})
const reject = ref(false), reason = ref('')
let lastOpened = ''
const listHeading = ref<HTMLElement>()
let generation = 0

const search = ref('')
function lineReasons(item: FabricApproval) {
  return item.source === 'COUNT' ? [...new Set((item.impact.dependencies ?? [])
    .map(line => line.reason).filter((note): note is string => typeof note === 'string' && !!note.trim()))] : []
}
function matches(item: FabricApproval, keyword: string) {
  if (!keyword) return true
  return [item.target_id, item.record_id, item.reason, item.count_summary?.note, ...lineReasons(item),
    ...item.impact.changes?.flatMap(({ before }) => [before.item_code, before.item_name]) ?? [],
    ...item.impact.rolls?.flatMap(roll => [roll.item_code, roll.item_name]) ?? [],
    ...(item.impact.dependencies ?? []).flatMap(line => [line.source_no, line.item_name, line.item_code]),
    typeof item.decision_note === 'string' ? item.decision_note : '']
    .some(value => typeof value === 'string' && value.toLowerCase().includes(keyword))
}
const visible = computed(() => {
  const keyword = search.value.trim().toLowerCase()
  return items.value.filter(item => (!category.value || item.category === category.value)
    && (!state.value || item.status === state.value) && matches(item, keyword))
})
function countNote(item: FabricApproval) {
  return item.count_summary?.note || lineReasons(item)[0]
}
function countDifference(summary: NonNullable<FabricApproval['count_summary']>) {
  const parts = []
  if (summary.line_count > 1) parts.push(`共 ${summary.line_count} 批，${summary.difference_count} 批有差异`)
  if (summary.difference && summary.unit) {
    const lost = summary.difference.startsWith('-')
    const rate = Number(summary.percent)
    const rounded = Number(rate.toFixed(2))
    const label = rounded === 5 && rate !== 5 ? (rate < 5 ? '<5' : '>5')
      : rounded === 0 && rate > 0 ? '<0.01' : fabricQuantity(rounded)
    const percent = summary.percent == null ? '' : `（${label}%）`
    parts.push(`${summary.line_count > 1 ? '首个差异批次 ' : ''}账面 ${fabricQuantity(summary.book)} ${summary.unit} → 实盘 ${fabricQuantity(summary.actual)} ${summary.unit}`,
      `${lost ? '盘亏' : '盘盈'} ${fabricQuantity(summary.difference.replace('-', ''))} ${summary.unit}${percent}`)
  }
  if (summary.triggers.some(trigger => /成本|币种|计价/.test(trigger))) parts.push('差异金额待核对')
  else if (summary.amount_cny != null) parts.push(`差异合计 ${fabricQuantity(summary.amount_cny)} 元`)
  return parts.join(' · ')
}
const selected = computed(() => items.value.find(item => item.id === route.query.application))
const pending = computed(() => items.value.filter(item => item.status === 'PENDING').length)
const title = computed(() => props.mode === 'review' ? '待我审批' : props.mode === 'mine' ? '我提交的申请' : '布料仓审批记录')
const actionable = computed(() => props.mode === 'review' && canReview.value && selected.value?.status === 'PENDING')

function originLabel(item: FabricApproval) {
  const batch = item.impact.changes?.[0]?.before
  const roll = item.impact.rolls?.[0]
  return fabricReference(item.target_id, item.count_summary?.item_name || batch?.item_name || roll?.item_name || (item.source === 'COUNT' ? '盘点单' : approvalLabels[item.category]))
}

async function load() {
  const ticket = ++generation
  loading.value = true
  error.value = ''
  try {
    const result = await fabricApprovalsApi.list(props.mode)
    if (ticket !== generation) return
    items.value = result.items
    canReview.value = result.can_review
  } catch (failure) {
    if (ticket === generation) error.value = getApiErrorMessage(failure)
  } finally {
    if (ticket === generation) loading.value = false
  }
}

watch(() => props.mode, () => {
  search.value = ''
  items.value = []
  notice.value = ''
  void load()
}, { immediate: true })
watch(() => route.query.application, () => { reject.value = false; reason.value = ''; notice.value = '' })

function localDate(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Shanghai', dateStyle: 'short', timeStyle: 'short',
  }).format(date)
}

function closeDetail() {
  lastOpened = selected.value?.id ?? ''
  if (!busy.value) void router.replace(withApprovalFilters(fabricApprovalLink(props.mode), route.query))
}

function restoreListFocus(event: Event) {
  if (!lastOpened) return
  const target = document.querySelector<HTMLElement>(`[data-application="${CSS.escape(lastOpened)}"]`) ?? listHeading.value
  if (!target?.isConnected) return
  event.preventDefault()
  target.focus()
}

async function decide(action: 'APPROVE' | 'RETURN') {
  if (!selected.value || !actionable.value || busy.value || (action === 'RETURN' && !reason.value.trim())) return
  const id = selected.value.id
  busy.value = true
  notice.value = ''
  try {
    const result = await fabricApprovalsApi.decide(id, action, reason.value.trim())
    notice.value = result.status === 'APPROVED' ? '已批准，变更已入账。'
      : result.status === 'RETURNED' ? '已驳回，原单及库存保持原样。'
      : '原单或依赖发生变化，请打开原单重新核对。'
  } catch (failure) {
    notice.value = getApiErrorMessage(failure)
  } finally {
    await load()
    reject.value = false
    await nextTick()
    busy.value = false
  }
}
</script>

<template>
  <section class="fabric-approval-workspace" :aria-label="title">
    <RouterLink class="fabric-approval-back" :to="fabricOverviewLink"><ArrowLeft :size="17" aria-hidden="true" />返回仓库看板</RouterLink>
    <header class="fabric-approval-head">
      <div>
        <div class="fabric-approval-title"><ClipboardCheck :size="19" aria-hidden="true" /><h1 ref="listHeading" tabindex="-1">{{ title }}</h1></div>
        <p>华康 C · 布料仓 · {{ mode === 'review' ? '核对原单与变更内容，确认后入账。' : mode === 'mine' ? '追踪提交的申请，查看审批结果和办理依据。' : '追溯高风险操作的审核依据和入账结果。' }}</p>
      </div>
      <div v-if="mode === 'review' || mode === 'mine'" class="fabric-approval-total">
        <span>{{ mode === 'review' ? '待核对' : '审核中' }}</span>
        <strong>{{ loading && !items.length ? '—' : pending }}</strong>
        <span>笔</span>
      </div>
    </header>

    <div class="fabric-approval-panel">
      <div class="fabric-approval-tools">
        <label class="approval-search">查找申请<input v-model="search" type="search" placeholder="单号、物料、备注或驳回原因" /></label>
        <label>审批类型<select v-model="category"><option value="">全部类型</option><option v-for="(label, key) in approvalLabels" :key="key" :value="key">{{ label }}</option></select></label>
        <label>办理状态<select v-model="state"><option value="">全部状态</option><option v-for="(label, key) in approvalStatusLabels" :key="key" :value="key">{{ label }}</option></select></label>
        <Button variant="outline" size="sm" type="button" :disabled="loading || busy" @click="load"><RefreshCw :size="15" aria-hidden="true" />刷新</Button>
      </div>
      <p v-if="route.query.submitted && selected?.status === 'PENDING'" class="fabric-approval-notice" role="status">已提交待主管审核</p>
      <p v-if="error" class="fabric-approval-error" role="alert">{{ error }}</p>
      <p v-else-if="loading && !items.length" class="fabric-approval-empty" role="status">正在读取审批记录…</p>
      <p v-else-if="route.query.application && !selected" class="fabric-approval-error" role="alert">当前列表未找到此审批记录，请核对厂区和访问范围。</p>
      <div v-if="visible.length" class="fabric-approval-list">
        <div class="fabric-approval-list-header" aria-hidden="true"><span>申请事项</span><span>发起人 / 时间</span><span>办理状态</span><span>操作</span></div>
        <ul aria-label="审批记录">
          <li v-for="item in visible" :key="item.id">
            <div class="fabric-approval-row-title">
              <span>{{ approvalLabels[item.category] }}</span>
              <strong :title="isFabricInternalReference(item.target_id) ? item.target_id : undefined">{{ originLabel(item) }}</strong>
              <small v-if="item.count_summary">{{ countDifference(item.count_summary) }}</small>
              <small v-if="countNote(item)" class="approval-note" :title="countNote(item)">{{ item.count_summary?.note ? '原单备注' : '差异原因' }}　{{ countNote(item) }}</small>
              <small v-if="!countNote(item) || (item.reason !== '核对盘点实物差异' && item.reason !== countNote(item))">{{ item.reason }}</small>
              <small v-if="item.status === 'RETURNED' && typeof item.decision_note === 'string' && item.decision_note" class="approval-note" :title="item.decision_note">驳回原因　{{ item.decision_note }}</small>
            </div>
            <div class="fabric-approval-row-actor"><strong>{{ item.submitted_by }}</strong><small>{{ localDate(item.submitted_at) }}</small></div>
            <span class="fabric-approval-status" :data-status="item.status">{{ approvalStatusLabels[item.status] }}</span>
            <Button variant="outline" size="sm" as-child><RouterLink :to="withApprovalFilters(item.source === 'COUNT' && mode === 'review' && item.status === 'PENDING' ? fabricApprovalOrigin(item, mode) : fabricApprovalLink(mode, item.id), route.query)" :data-application="item.id">{{ mode === 'review' && item.status === 'PENDING' ? '打开审批' : '查看申请' }}<ArrowUpRight :size="14" aria-hidden="true" /></RouterLink></Button>
          </li>
        </ul>
      </div>
      <p v-else-if="!error && !loading" class="fabric-approval-empty" role="status">{{ search.trim() ? '没有匹配的申请，请调整关键词或筛选条件。' : mode === 'review' && !pending && state === 'PENDING' ? '当前没有待审批的布料仓申请。' : '没有符合条件的审批记录。' }}</p>
    </div>

    <WarehouseDetailDialog v-if="selected" :key="selected.id" wide :icon="ClipboardCheck"
      :title="approvalLabels[selected.category]" :description="`华康 C · ${selected.business_date} · ${selected.submitted_by}`"
      close-label="关闭审批详情" @close="closeDetail" @close-auto-focus="restoreListFocus">
      <template #status><span class="fabric-approval-status" :data-status="selected.status">{{ approvalStatusLabels[selected.status] }}</span></template>
      <div class="fabric-approval-detail">
        <div class="fabric-approval-document">
          <div><small>原单 / 批次</small><strong :title="selected.target_id">{{ originLabel(selected) }}</strong></div>
          <Button variant="outline" size="sm" as-child><RouterLink :to="withApprovalFilters(fabricApprovalOrigin(selected, mode), route.query)">打开原单 <ArrowUpRight :size="15" aria-hidden="true" /></RouterLink></Button>
        </div>
        <p v-if="route.query.submitted && selected.status === 'PENDING'" class="fabric-approval-notice" role="status">已提交待主管审核</p>
        <p v-if="selected.count_summary?.note">原单备注　{{ selected.count_summary.note }}</p>
        <FabricApprovalComparison :approval="selected" :mode="mode" />
        <section class="fabric-approval-trail">
          <h3>审批记录</h3>
          <p><strong>{{ selected.submitted_by }}</strong> · {{ selected.direct ? '直接办理' : '提出申请' }} · {{ localDate(selected.submitted_at) }}</p>
          <p>{{ selected.reason }}</p>
          <template v-if="selected.decided_by">
            <p><strong>{{ selected.decided_by }}</strong> · {{ approvalStatusLabels[selected.status] }} · {{ localDate(selected.decided_at) }}</p>
            <p v-if="selected.decision_note">{{ typeof selected.decision_note === 'string' ? selected.decision_note : '原单校验发生变化' }}</p>
          </template>
          <RouterLink v-if="selected.status === 'APPROVED'" class="fabric-approval-back" :to="fabricApprovalLog(selected.id)"><History :size="16" aria-hidden="true" />查看对应操作日志</RouterLink>
        </section>
        <p v-if="notice" class="fabric-approval-notice" role="status">{{ notice }}</p>
      </div>
      <template v-if="actionable" #actions>
        <div v-if="reject" class="fabric-approval-rejection">
          <label>驳回原因<textarea v-model="reason" rows="2" maxlength="500" :disabled="busy" placeholder="填写需要申请人补正的事项" /></label>
          <Button variant="outline" :disabled="busy" @click="reject = false">取消驳回</Button>
          <Button variant="destructive" :disabled="busy || !reason.trim()" @click="decide('RETURN')">确认驳回</Button>
        </div>
        <template v-else>
          <Button variant="outline" :disabled="busy" @click="reject = true">驳回</Button>
          <Button :disabled="busy" @click="decide('APPROVE')">{{ busy ? '正在办理…' : '批准并生效' }}</Button>
        </template>
      </template>
    </WarehouseDetailDialog>
  </section>
</template>
