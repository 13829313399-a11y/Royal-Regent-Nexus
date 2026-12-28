<script setup lang="ts">
import './semi-dashboard.css'
import { externalOutputProgress } from './semiProcessingChoices'
import { associatedOpening } from './semiReceiptFacts'
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import {
  PackageCheck,
  PackageOpen,
  Truck,
  TriangleAlert,
  Wrench,
  PackageX,
  Boxes,
  ClipboardCheck,
  ChevronRight,
  CalendarCheck2,
  ClipboardList,
  Link2,
  ScrollText,
} from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import WarehouseDashboard from '@/features/warehouse-foundation/WarehouseDashboard.vue'
import {
  warehouseOperationsApi,
  type WarehouseOperationsWorkspace,
  type WarehouseDocument,
} from '@/api/warehouseOperations'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'
import {
  receiptNeedsLink,
  hasUnissuedRemainder,
  pendingHandoffQuantity,
  hasProcessingFollowup,
  sumQuantities,
  remaining,
} from './operations'
import { semiBusinessRoute } from './semiWorkspaceHelpers'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { semiSearchKey, semiVoucher } from './semiPresentation'
import { semiClosingApi, type PeriodCheck } from '@/api/semiClosing'
import { shanghaiToday } from './semiInventorySetup'
import { periodCheckLink } from './semiPeriodLinks'

const route = useRoute()
const auth = useAuthStore()
const workspace = ref<WarehouseOperationsWorkspace>()
const error = ref('')
const loading = ref(false)
const updatedAt = ref('')
let generation = 0
let checkEpoch = 0
const checkMonth = ref(shanghaiToday().slice(0, 7)),
  checkReport = ref<{ month: string; checks: PeriodCheck[] }>(),
  checkError = ref(''),
  showAllChecks = ref(false)
async function loadChecks() {
  const ticket = ++checkEpoch,
    id = auth.currentUser?.id,
    m = checkMonth.value,
    version = auth.authorizationVersion
  checkReport.value = undefined
  checkError.value = ''
  if (!m || !id) return
  try {
    const r = await semiClosingApi.todos(m)
    if (
      ticket === checkEpoch &&
      id === auth.currentUser?.id &&
      version === auth.authorizationVersion &&
      m === checkMonth.value
    )
      checkReport.value = r
  } catch (e) {
    if (ticket === checkEpoch) checkError.value = getApiErrorMessage(e)
  }
}
watch(checkMonth, () => void loadChecks())

function link(section: string, view: string, query: Record<string, string> = {}) {
  return {
    path: `${WAREHOUSE_HOME}/semi-finished-warehouse/${section}`,
    query: { factory: WAREHOUSE_FACTORY, view, ...query },
  }
}

type DashboardLine = {
  id: string
  title: string
  source: string
  party: string
  quantity: string
  to: ReturnType<typeof link>
}
const filter = inject(semiSearchKey, ref(''))
const dashboardRoot = ref<HTMLElement>()
const rememberedKey = 'semi-dashboard-return-huakang-c'
function remember(panel: string, line = '', event?: MouseEvent) {
  const root = dashboardRoot.value
  if (!root) return
  const lists = [...root.querySelectorAll<HTMLElement>('[data-todo-panel] .semi-overview-list')]
  const positions = Object.fromEntries(
    lists.map((el) => [el.closest<HTMLElement>('[data-todo-panel]')?.dataset.todoPanel || '', el.scrollTop]),
  )
  try {
    sessionStorage.setItem(
      rememberedKey,
      JSON.stringify({
        owner: auth.currentUser?.id,
        authorization: auth.authorizationVersion,
        generation: getAuthenticationGeneration(),
        factory: route.query.factory,
        filter: filter.value,
        positions,
        panel,
        line,
        focus: document.activeElement === event?.currentTarget,
      }),
    )
  } catch {}
}
async function restoreRemembered() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(rememberedKey) || 'null')
    if (!saved) return
    sessionStorage.removeItem(rememberedKey)
    if (
      saved.owner !== auth.currentUser?.id ||
      saved.authorization !== auth.authorizationVersion ||
      saved.generation !== getAuthenticationGeneration() ||
      saved.factory !== route.query.factory
    )
      return
    filter.value = saved.filter || ''
    await nextTick()
    const root = dashboardRoot.value
    for (const el of root?.querySelectorAll<HTMLElement>('[data-todo-panel] .semi-overview-list') ?? [])
      el.scrollTop = Number(
        saved.positions?.[el.closest<HTMLElement>('[data-todo-panel]')?.dataset.todoPanel || ''] || 0,
      )
    if (saved.focus) {
      const anchor = [...(root?.querySelectorAll<HTMLElement>('[data-todo-focus]') ?? [])].find(
        (el) => el.dataset.todoFocus === saved.panel + '/' + saved.line,
      )
      anchor?.focus({ preventScroll: true })
    }
  } catch {}
}
function visibleLines(lines: DashboardLine[]) {
  const terms = filter.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
  return lines.filter((line) =>
    terms.every((term) =>
      [line.title, line.source, line.party, line.quantity].join(' ').toLocaleLowerCase().includes(term),
    ),
  )
}
const pendingReceiptLinks = computed(() => workspace.value?.documents.filter(receiptNeedsLink) || [])
function pendingReceiptLabel(r: WarehouseDocument) {
  return [
    semiVoucher(r.data.source_no) || '未另填纸单',
    r.data.source_line
      ? (r.data.receipt_line_kind === 'SYSTEM_SEQUENCE' ? '系统明细 ' : '行 ') + r.data.source_line
      : r.business_date,
    r.data.item_code,
    r.data.item_name,
  ]
    .filter(Boolean)
    .join(' · ')
}
const summary = computed(() => workspace.value?.semi_summary)
const changedPlans = computed(() => workspace.value?.order_progress?.filter(r => r.previous_plan !== undefined).length || 0)
const unissued = computed(
  () => summary.value?.open_requests ?? workspace.value?.documents.filter(hasUnissuedRemainder).length,
)
const reviewOpen = ref(false)
const reviewSections = computed(() => {
  const pending = summary.value?.reviews
  if (!pending || !workspace.value?.permissions.correct) return []
  return [
    {
      title: '加工、领料与返修',
      count: pending.operations,
      to: link('exceptions', 'differences', { review_lane: 'operations' }),
    },
    {
      title: '收货归属更正',
      count: pending.attributions,
      to: link('exceptions', 'differences', { review_lane: 'attributions' }),
    },
    { title: '盘点待过账', count: pending.counts, to: link('inventory', 'stocktake', { count_status: 'PENDING' }) },
    {
      title: '期初承接待复核',
      count: pending.openings,
      to: link('inventory', 'opening', { opening_lane: 'carry', carry_status: 'DRAFT' }),
    },
  ]
})
const reviewCount = computed(() => reviewSections.value.reduce((sum, r) => sum + r.count, 0))
const requiredCount = computed(() => checkReport.value?.checks.filter((r) => r.level === 'REQUIRED').length)
const followupCount = computed(() => checkReport.value?.checks.filter((r) => r.level === 'FOLLOWUP').length)
const showLinks = ref(false)
const panels = computed(() => {
  const w = workspace.value
  const docs = new Map((w?.documents ?? []).map((row) => [row.id, row]))
  function docLine(
    row: WarehouseDocument,
    quantity: string,
    to: ReturnType<typeof link> | undefined = semiBusinessRoute(row, docs),
  ): DashboardLine {
    return {
      id: row.id,
      title: [row.data.item_name, row.data.item_code, row.data.part].filter(Boolean).join(' · '),
      source: [
        semiVoucher(row.data.source_no),
        row.data.source_line && '行 ' + row.data.source_line,
        row.data.production_no,
      ]
        .filter(Boolean)
        .join(' / '),
      party: row.data.counterparty || row.data.processor_name || '',
      quantity,
      to: to ?? link('receipts', 'processing', { record: row.id }),
    }
  }
  const releases = (field: 'pending_receipt' | 'extra_received') =>
    w?.order_progress?.flatMap((row) => {
      const source = docs.get(row.release_id)
      const opening =
        source && field === 'pending_receipt' ? associatedOpening(row, source, w?.documents ?? []) : undefined
      return source && Number(row[field]) > 0
        ? [
            docLine(
              source,
              opening
                ? '有关联期初 ' +
                    opening.quantity +
                    ' ' +
                    source.data.unit +
                    '；历史收货待核，系统实收 ' +
                    row.received +
                    ' ' +
                    source.data.unit +
                    '；本工序在库 ' +
                    sumQuantities(
                      row.stock
                        .filter(
                          (b) =>
                            b.item_code === source.data.item_code &&
                            b.process_state === source.data.process_state &&
                            b.unit === source.data.unit,
                        )
                        .map((b) => b.quantity),
                    ) +
                    ' ' +
                    source.data.unit +
                    '；名义差额 ' +
                    row[field] +
                    ' ' +
                    source.data.unit +
                    '（未证实欠交）'
                : row[field] + ' ' + source.data.unit,
              link('receipts', 'pending', {
                release: source.id,
                ...(field === 'extra_received' ? { receipt_progress: 'extra' } : {}),
              }),
            ),
          ]
        : []
    })
  const sent = (kind: string) =>
    w?.documents
      .filter((row) => row.kind === kind && pendingHandoffQuantity(row))
      .map((row) => docLine(row, pendingHandoffQuantity(row) + ' ' + row.data.unit))
  const processingGroups = new Map<string, WarehouseDocument[]>()
  for (const row of w?.documents.filter(hasProcessingFollowup) ?? []) {
    const id = row.data.task_id || row.id
    const list = processingGroups.get(id)
    if (list) list.push(row)
    else processingGroups.set(id, [row])
  }
  // A delivery may still await counting after the planned output is met (legitimate extra delivery).
  for (const a of w?.documents ?? []) {
    if (
      a.kind === 'PROCESS_ARRIVAL' &&
      !a.reversed &&
      Number(remaining(a.data.quantity, a.received_quantity)) > 0 &&
      a.data.task_id &&
      !processingGroups.has(a.data.task_id)
    ) {
      const task = docs.get(a.data.task_id)
      if (task && !task.reversed && !task.closed)
        processingGroups.set(
          task.id,
          (w?.documents ?? []).filter((r) => r.kind === 'PROCESS_SEND' && !r.reversed && r.data.task_id === task.id),
        )
    }
  }
  const hasTaskToContinue = [...processingGroups.keys()].some((id) => docs.get(id)?.data.task_origin === 'EXTERNAL')
  const processing =
    w &&
    [...processingGroups].map(([id, rows]) => {
      const task = docs.get(id)
      const head = task ?? rows[0]!
      const quantities = new Map<string, string[]>()
      for (const row of rows) {
        const value = pendingHandoffQuantity(row)
        if (value) quantities.set(row.data.unit, [...(quantities.get(row.data.unit) ?? []), value])
      }
      const input =
        [...quantities].map(([unit, values]) => sumQuantities(values) + ' ' + unit).join('、') || '0（投入已核清）'
      const output =
        rows.find((row) => Number(row.task_pending_output_quantity) > 0)?.task_pending_output_quantity ?? '0'
      const outside = task?.data.task_origin === 'EXTERNAL'
      const progress = outside ? externalOutputProgress(task, w.documents) : undefined
      const unit = task?.data.unit ?? ''
      const outputLabel = progress
        ? '已点 ' +
          (task?.received_quantity || '0') +
          ' ' +
          unit +
          '；已到未点 ' +
          progress.arrived +
          ' ' +
          unit +
          '；尚未送到 ' +
          progress.notArrived +
          ' ' +
          unit +
          (Number(progress.excess) > 0 ? '；超计划 ' + progress.excess + ' ' + unit : '')
        : '待回 ' + output + ' ' + unit
      return docLine(
        head,
        '待核 ' +
          input +
          '；' +
          (task?.output_only_closed
            ? '产出已结差' +
              (task.input_due_date
                ? ' · 余料应退 ' +
                  task.input_due_date +
                  (task.input_due_date < shanghaiToday()
                    ? '（已逾期）'
                    : task.input_due_date === shanghaiToday()
                      ? '（今天到期）'
                      : '')
                : '')
            : outputLabel),
        task
          ? link(
              'receipts',
              'processing',
              outside
                ? { processing_lane: 'tasks', task_focus: task.id }
                : { processing_lane: 'tasks', record: task.id },
            )
          : semiBusinessRoute(head, docs),
      )
    })
  const defects = w?.stock
    .filter((row) => row.batch_bucket === 'DEFECT_PENDING' && Number(row.quantity) > 0)
    .map((row) => ({
      id: row.id,
      title: row.item_name + ' · ' + row.item_code,
      source: [semiVoucher(row.source_no), row.lot, row.location_label].filter(Boolean).join(' / '),
      party: row.counterparty,
      quantity: row.quantity + ' ' + row.unit,
      to: link('exceptions', 'rework', { batch: row.id }),
    }))
  return [
    {
      title: releases('pending_receipt')?.some((r) => r.quantity.includes('历史收货待核'))
        ? '待收货 / 历史待核'
        : '待收货',
      action: '查看放产',
      icon: PackageOpen,
      rows: releases('pending_receipt'),
      unit: '项',
      empty: '放产明细已收齐',
      to: link('receipts', 'pending'),
    },
    {
      title: '加工在外',
      action: '续办加工',
      icon: Truck,
      rows: processing,
      unit: '任务',
      empty: '待核销投入及待回产出已结清或结案',
      to: link(
        'receipts',
        'processing',
        hasTaskToContinue ? { processing_lane: 'tasks', task_pending: '1' } : { followup: 'pending' },
      ),
    },
    {
      title: '包装待签收',
      action: '查看交接',
      icon: PackageCheck,
      rows: sent('PACK_SEND'),
      unit: '笔',
      empty: '包装交接均已结清',
      to: link('inventory', 'packaging', { followup: 'pending' }),
    },
    {
      title: '实收超计划',
      action: '核对超收',
      icon: TriangleAlert,
      rows: releases('extra_received'),
      unit: '项',
      empty: '当前实收均在计划内',
      attention: true,
      to: link('receipts', 'pending', { receipt_progress: 'extra' }),
    },
    {
      title: '待处理不良',
      action: '查看不良批',
      icon: PackageX,
      rows: defects,
      unit: '批',
      empty: '仓内没有待处理不良',
      attention: true,
      to: link('exceptions', 'rework'),
    },
    {
      title: '返修在外',
      action: '查看送修',
      icon: Wrench,
      rows: sent('REWORK_SEND'),
      unit: '笔',
      empty: '送修交接均已结清',
      to: link('exceptions', 'rework', { rework_lane: 'sends', followup: 'pending' }),
    },
  ]
})

async function load(reset = false) {
  const ticket = ++generation
  if (reset) {
    showLinks.value = false
    showAllChecks.value = false
    reviewOpen.value = false
    workspace.value = undefined
    updatedAt.value = ''
    filter.value = ''
    checkReport.value = undefined
    checkEpoch++
  }
  error.value = ''
  if (route.query.factory !== WAREHOUSE_FACTORY) {
    loading.value = false
    return
  }
  void loadChecks()
  loading.value = true
  try {
    const result = await warehouseOperationsApi.workspace('semi', false, true)
    if (ticket !== generation) return
    workspace.value = result
    if (reset) void restoreRemembered()
    updatedAt.value = new Intl.DateTimeFormat('zh-CN', {
      timeZone: 'Asia/Shanghai',
      hour: '2-digit',
      minute: '2-digit',
    }).format(new Date())
  } catch (failure) {
    if (ticket !== generation) return
    workspace.value = undefined
    updatedAt.value = ''
    error.value = getApiErrorMessage(failure)
  } finally {
    if (ticket === generation) loading.value = false
  }
}

function refreshWhenVisible() {
  if (!reviewOpen.value && !loading.value && document.visibilityState === 'visible') void load()
}
watch([() => route.query.factory, () => auth.currentUser?.id, () => auth.authorizationVersion], () => load(true), {
  immediate: true,
})
let timer: number | undefined
onMounted(() => {
  window.addEventListener('focus', refreshWhenVisible)
  document.addEventListener('visibilitychange', refreshWhenVisible)
  timer = window.setInterval(refreshWhenVisible, 60_000)
})
onBeforeUnmount(() => {
  generation++
  checkEpoch++
  window.clearInterval(timer)
  window.removeEventListener('focus', refreshWhenVisible)
  document.removeEventListener('visibilitychange', refreshWhenVisible)
})
</script>

<template>
  <div ref="dashboardRoot">
    <WarehouseDashboard
      class="semi-dashboard"
      subtitle="华康 C · 半成品仓"
      :loading="loading"
      :updated-at="updatedAt"
      :error="error"
      @refresh="load()"
    >
      <template #primary>
        <RouterLink
          v-if="summary"
          :to="link('inventory', 'stock')"
          class="semi-balance"
          title="按原单位汇总在仓实物，含受限及不良库存"
        >
          <Boxes :size="16" aria-hidden="true" />在仓实物
          <strong v-for="row in summary.balances" :key="row.unit">{{ row.quantity }} {{ row.unit }}</strong>
          <span v-if="!summary.balances.length">暂无结存</span>
        </RouterLink>
        <Button v-if="reviewSections.length" variant="outline" @click="reviewOpen = true">
          <ClipboardCheck :size="16" aria-hidden="true" />待审批
          <span :class="{ 'semi-count-alert': reviewCount > 0 }">{{ reviewCount }}</span>
        </Button>
        <Button v-if="changedPlans" variant="outline" as-child>
          <RouterLink :to="link('receipts','pending',{receipt_progress:'changed'})">计划变更 {{ changedPlans }} 项<ChevronRight :size="15" aria-hidden="true" /></RouterLink>
        </Button>
      </template>
      <template #todos>
        <div v-if="filter" class="semi-dashboard-filter" role="status">
          筛选待办 · {{ filter }}（数量为全部待办）<Button variant="outline" size="sm" @click="filter = ''"
            >清空筛选</Button
          >
        </div>
        <div v-if="workspace" class="semi-shortcuts">
          <RouterLink :to="link('inventory', 'pending-issues', { request_status: 'pending' })"
            ><ClipboardList :size="16" aria-hidden="true" />领料待发 <b>{{ unissued }} 行</b></RouterLink
          >
          <RouterLink
            v-if="workspace.permissions.operate && summary?.ready_to_issue"
            :to="link('exceptions', 'differences', { review_lane: 'operations', review_status: 'READY' })"
          >
            <PackageCheck :size="16" aria-hidden="true" />借料与补料待发 <b>{{ summary.ready_to_issue }} 笔</b>
          </RouterLink>
          <button
            v-if="pendingReceiptLinks.length"
            type="button"
            :aria-expanded="showLinks"
            @click="showLinks = !showLinks"
          >
            <Link2 :size="16" aria-hidden="true" />无单入库待关联 <b>{{ pendingReceiptLinks.length }} 笔</b>
            <ChevronRight class="twist" :size="14" aria-hidden="true" />
          </button>
          <RouterLink
            v-if="summary?.pending_damage"
            :to="link('closing', 'reconciliation', { reconcile_lane: 'damage', fee_status: 'pending' })"
          >
            <TriangleAlert :size="16" aria-hidden="true" />损坏待协商 <b>{{ summary.pending_damage }} 笔</b>
          </RouterLink>
          <RouterLink
            v-if="summary?.fee_disputes"
            :to="link('closing', 'reconciliation', { reconcile_lane: 'fees', fee_status: 'disputed' })"
          >
            <ScrollText :size="16" aria-hidden="true" />费用待协商 <b>{{ summary.fee_disputes }} 笔</b>
          </RouterLink>
          <button
            type="button"
            class="semi-check-total"
            :aria-expanded="showAllChecks"
            @click="showAllChecks = !showAllChecks"
          >
            <CalendarCheck2 :size="16" aria-hidden="true" />{{
              workspace?.permissions.correct ? '全部月结待办' : '我的月结待办'
            }}
            · 截至 {{ checkMonth || '本月' }}
            <template v-if="checkReport"
              ><span :class="{ 'warning-count': requiredCount }">必须解决 {{ requiredCount }}</span
              >继续跟进 {{ followupCount }}</template
            >
            <span v-else>{{ checkError ? '暂不可用' : checkMonth ? '读取中…' : '选择月份' }}</span
            ><ChevronRight class="twist" :size="14" aria-hidden="true" />
          </button>
        </div>
        <section v-if="showLinks && pendingReceiptLinks.length" class="semi-pending-list" aria-label="无单入库待关联">
          <RouterLink
            v-for="r in pendingReceiptLinks.slice(0, 5)"
            :key="r.id"
            :to="link('receipts', 'history', { receipt_pending: '1', record: r.id })"
            :aria-label="'核对待关联入库：' + pendingReceiptLabel(r)"
            >{{ pendingReceiptLabel(r) }} <ChevronRight :size="14" aria-hidden="true"
          /></RouterLink>
          <RouterLink :to="link('receipts', 'history', { receipt_pending: '1' })"
            >查看待关联 <ChevronRight :size="14" aria-hidden="true"
          /></RouterLink>
        </section>
        <section v-if="showAllChecks" class="semi-pending-list" aria-label="月结交办">
          <div class="semi-check-month">
            <label>核对月份<input type="month" v-model="checkMonth" aria-label="月结待办月份" /></label>
            <RouterLink v-if="checkMonth" :to="link('closing', 'records', { month: checkMonth })"
              >查看月结记录 <ChevronRight :size="14" aria-hidden="true"
            /></RouterLink>
          </div>
          <p v-if="checkError" role="alert">{{ checkError }}</p>
          <template v-if="checkReport">
            <p v-if="!checkReport.checks.length">截至所选月份没有待办。</p>
            <p v-else class="semi-check-scope">含往期未完成事项。每笔显示来源月份，进入月结记录可单独核对所选月份。</p>
            <div v-for="x in checkReport.checks" :key="x.origin_month + x.id" class="semi-check-row">
              <span
                ><strong :class="{ 'warning-count': x.level === 'REQUIRED' }">{{
                  x.level === 'REQUIRED' ? '必须解决' : '继续跟进'
                }}</strong>
                · {{ x.origin_month || checkMonth }} · {{ x.title }} · {{ x.assignee }}</span
              >
              <RouterLink
                v-if="x.count_no || ['opening', 'monthly'].includes(x.destination || '')"
                :to="periodCheckLink(x, checkMonth)"
                >{{
                  x.count_no ? '查看盘点单' : x.destination === 'opening' ? '核对期初原单' : '核对月报'
                }}
                ↗</RouterLink
              >
              <RouterLink v-else-if="x.refs[0]" :to="periodCheckLink(x, checkMonth, x.refs[0])">查看原单 ↗</RouterLink>
              <RouterLink v-else :to="periodCheckLink(x, checkMonth)">核对原月 ↗</RouterLink>
              <RouterLink v-if="x.refs[1]" :to="periodCheckLink(x, checkMonth, x.refs[1])">另一原凭证 ↗</RouterLink>
            </div>
          </template>
        </section>
        <article
          v-for="panel in panels"
          :key="panel.title"
          class="semi-overview-panel"
          :data-todo-panel="panel.title"
          :class="{ attention: panel.attention && panel.rows?.length }"
        >
          <RouterLink
            :to="panel.to"
            class="semi-overview-card"
            :class="{ quiet: panel.rows?.length === 0 }"
            :data-todo-focus="panel.title + '/'"
            @click="remember(panel.title, '', $event)"
          >
            <span class="semi-overview-title"
              ><component :is="panel.icon" :size="18" aria-hidden="true" />{{ panel.title }}</span
            >
            <strong
              >{{ panel.rows?.length ?? '—' }}<small v-if="panel.rows">{{ panel.unit }}</small></strong
            >
            <span class="semi-overview-all">查看全部 <ChevronRight :size="14" aria-hidden="true" /></span>
          </RouterLink>
          <span v-if="!panel.rows?.length" class="semi-overview-hint">{{
            panel.rows === undefined ? (loading ? '正在读取…' : '进度暂不可用') : panel.empty
          }}</span>
          <ul v-if="panel.rows?.length" class="semi-overview-list" :aria-label="panel.title + '明细'" tabindex="0">
            <li v-for="line in visibleLines(panel.rows)" :key="line.id">
              <div>
                <strong>{{ line.title }}</strong
                ><small>{{ line.source }}</small
                ><small v-if="line.party">{{ line.party }}</small>
              </div>
              <span class="semi-overview-quantity"
                ><span v-for="(part, i) in line.quantity.split('；')" :key="i" class="semi-quantity-piece">{{
                  part
                }}</span></span
              >
              <RouterLink
                :to="line.to"
                :aria-label="'查看原单 ' + line.source"
                :data-todo-focus="panel.title + '/' + line.id"
                @click="remember(panel.title, line.id, $event)"
                >{{ panel.action }}<ChevronRight :size="14" aria-hidden="true"
              /></RouterLink>
            </li>
            <li v-if="!visibleLines(panel.rows).length" class="semi-overview-hint">没有匹配明细，请清空筛选。</li>
          </ul>
        </article>
      </template>
      <slot />
    </WarehouseDashboard>
    <WarehouseDetailDialog
      v-if="reviewOpen && reviewSections.length"
      title="待审批"
      :icon="ClipboardCheck"
      close-label="关闭待审批"
      @close="reviewOpen = false"
    >
      <div class="semi-approval-links">
        <RouterLink v-for="r in reviewSections" :key="r.title" :to="r.to" @click="reviewOpen = false">
          {{ r.title }}<strong>{{ r.count }} 笔</strong><ChevronRight :size="16" aria-hidden="true" />
        </RouterLink>
      </div>
    </WarehouseDetailDialog>
  </div>
</template>
