<script setup lang="ts">
import { computed, ref, watch, nextTick } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, RouterLink, useRoute } from 'vue-router'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { ClipboardCheck } from '@lucide/vue'
import { http, getApiErrorMessage } from '@/lib/http'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'
import type { WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
const route = useRoute()
const props = defineProps<{ search?: string; workspace: WarehouseOperationsWorkspace }>()
const emit = defineEmits<{ saved: []; 'clear-search': [] }>()
import SemiReviewFocus from './SemiReviewFocus.vue'
import SemiReviewFacts from './SemiReviewFacts.vue'
import { semiMatches } from './semiPresentation'
import { borrowHint } from './semiStockEntry'
import { outstandingIssue, searchReview, reviewAmount, type ReviewFacts } from './semiReviewFacts'
type Row = { id: string; actor_name: string; business_date: string; data: ReviewFacts }
type Cmd = {
  request_id: string
  factory_id: 'huakang-c'
  original_id: string
  expected_revision: number
  business_date: string
  confirmed: boolean
  reason?: string
  approve?: boolean
}
const root = '/warehouse-operations/semi/flow-reviews'
const scope = useSemiCommandScope<Cmd>('semi-flow-review-action')
const rows = ref<Row[]>([]),
  rev = ref(0),
  busy = ref(false),
  error = ref(''),
  message = ref('')
const lastHandled = ref<{ id: string; paper: string; reason?: string }>()
const handledRow = computed(() => lastHandled.value && rows.value.find((r) => r.id === lastHandled.value?.id))
const focused = computed(() => route.query.review !== undefined)
const focusRow = computed(() => rows.value.find((r) => r.id === route.query.review))
function initialStatus() {
  return route.query.review_status === 'READY' && props.workspace.permissions.operate ? 'READY' : 'PENDING'
}
const statusFilter = ref(initialStatus()),
  kindFilter = ref('')
watch(
  () => route.query.review_status,
  () => {
    statusFilter.value = initialStatus()
  },
)
const readyCount = computed(() => rows.value.filter((r) => outstandingIssue(r.data) && !r.data.stale).length)
function showReady() {
  statusFilter.value = 'READY'
  kindFilter.value = ''
  emit('clear-search')
}
const availableKinds = computed(() => [...new Set(rows.value.map((r) => r.data.review_kind))])
function clearFilters() {
  kindFilter.value = statusFilter.value = ''
  emit('clear-search')
}
const visibleRows = computed(() =>
  rows.value.filter((r) => {
    const d = r.data
    if (focused.value) return focusRow.value === r && semiMatches(searchReview(d), props.search || '')
    if (
      statusFilter.value === 'READY'
        ? !outstandingIssue(d) || d.stale
        : statusFilter.value && d.status !== statusFilter.value
    )
      return false
    if (kindFilter.value && d.review_kind !== kindFilter.value) return false
    return semiMatches(searchReview(d), props.search || '')
  }),
)
const active = ref<Row>(),
  openedRevision = ref(0),
  action = ref<'decision' | 'execute'>('decision'),
  approve = ref(true),
  reason = ref(''),
  day = ref(shanghaiToday()),
  confirmed = ref(false)
const irreversible = computed(
  () =>
    action.value === 'decision' &&
    approve.value &&
    ['CORRECTION', 'REWORK_DISPOSAL', 'TASK_CLOSE', 'REWORK_CLOSE', 'REQUEST_CLOSE', 'REALLOCATE'].includes(
      active.value?.data.review_kind || '',
    ),
)
const discard = ref(false)
const recheck = ref(''),
  successNote = ref(''),
  loading = ref(false),
  readIssue = ref('')
const disabled = computed(
  () =>
    busy.value ||
    (!pending.value &&
      (!active.value ||
        loading.value ||
        !!readIssue.value ||
        !!recheck.value ||
        invalidDay.value ||
        (active.value.data.stale && approve.value) ||
        (irreversible.value && !confirmed.value) ||
        (action.value === 'decision' && !reason.value.trim()))),
)
watch(day, () => {
  confirmed.value = false
})
function close() {
  if (busy.value) return false
  if (!pending.value && active.value && (reason.value || confirmed.value || day.value !== shanghaiToday())) {
    discard.value = true
    return false
  }
  active.value = undefined
  return true
}
onBeforeRouteLeave(close)
onBeforeRouteUpdate(close)

const pending = computed(() => scope.pending.value)
const label = (k: string) =>
  (
    ({
      REQUEST_CLOSE: '关闭未发余量',
      BORROW: '同料借用',
      SUPPLEMENT: '损坏补料',
      REALLOCATE: '原料分摊调整',
      TASK: '加工方案',
      TASK_CLOSE: '加工结差',
      REWORK_CLOSE: '返修停止追收',
      CORRECTION: '加工/返修冲销',
      REWORK_DISPOSAL: '不良报废',
    }) as Record<string, string>
  )[k] || k
const warehouseBase = '/modules/pmc-warehouse/semi-finished-warehouse/'
function dest(r: Row) {
  const d = r.data
  const query = { factory: 'huakang-c' }
  if (d.review_kind === 'TASK') {
    if (d.result_id)
      return {
        path: warehouseBase + 'receipts',
        query: {
          ...query,
          view: 'processing',
          processing_lane: 'tasks',
          ...(d.plan?.task_origin === 'EXTERNAL' ? { task_focus: d.result_id } : { record: d.result_id }),
        },
      }
    return {
      path: warehouseBase + 'receipts',
      query: { ...query, view: 'pending', release: d.plan?.release_id || d.original_id },
    }
  }
  if (d.review_kind === 'REWORK_DISPOSAL')
    return { path: warehouseBase + 'exceptions', query: { ...query, view: 'rework', batch: d.original_id } }
  const issue = ['BORROW', 'REQUEST_CLOSE'].includes(d.review_kind)
  const repair =
    d.review_kind.startsWith('REWORK') ||
    (d.review_kind === 'CORRECTION' &&
      props.workspace.documents.some((v) => v.id === d.original_id && v.kind.startsWith('REWORK')))
  return {
    path: warehouseBase + (issue ? 'inventory' : repair ? 'exceptions' : 'receipts'),
    query: { ...query, view: issue ? 'pending-issues' : repair ? 'rework' : 'processing', record: d.original_id },
  }
}
function linkLabel(d: ReviewFacts) {
  if (d.review_kind === 'TASK') return d.result_id ? '查看加工任务' : d.plan?.release_id ? '查看原料放产' : ''
  return d.original_id ? '查看原单' : ''
}
const minimumDay = computed(() =>
  action.value === 'execute'
    ? active.value?.data.approval?.business_date || active.value?.business_date
    : active.value?.business_date,
)
const invalidDay = computed(() => !day.value || day.value < (minimumDay.value || '') || day.value > shanghaiToday())
const status = (k: string) =>
  (({ PENDING: '待主管审批', APPROVED: '已批准', EXECUTED: '已实发', REJECTED: '已驳回' }) as Record<string, string>)[
    k
  ] || k
let seq = 0
async function load() {
  if (!scope.ready.value) return false
  const t = ++seq,
    who = scope.readTicket()
  loading.value = true
  try {
    const result = await http.get(root, { params: { factory_id: 'huakang-c' } })
    if (t !== seq || !scope.validRead(who)) return false
    rows.value = result.data.requests
    rev.value = result.data.revision
    readIssue.value = ''
    await nextTick()
    const id = String(route.query.review || '')
    if (id && !active.value) document.getElementById('review-' + id)?.scrollIntoView?.({ block: 'center' })
    return true
  } catch (e) {
    if (t === seq && scope.validRead(who)) readIssue.value = getApiErrorMessage(e)
    return false
  } finally {
    if (t === seq) loading.value = false
  }
}
async function recheckOriginal() {
  const original = active.value
  if (!original || pending.value) return
  confirmed.value = false
  recheck.value = '正在核对原申请…'
  if (!(await load())) {
    if (active.value === original) recheck.value = '原申请未读到，请重新读取后核对。'
    return
  }
  if (active.value !== original) return
  const latest = rows.value.find((row) => row.id === original.id)
  if (
    !latest ||
    latest.data.review_kind !== original.data.review_kind ||
    latest.data.original_id !== original.data.original_id
  ) {
    recheck.value = '原申请已不可用，请返回清单核对。'
    return
  }
  active.value = latest
  openedRevision.value = rev.value
  const expected = action.value === 'execute' ? outstandingIssue(latest.data) : latest.data.status === 'PENDING'
  if (!expected) {
    error.value = ''
    recheck.value = '当前申请' + status(latest.data.status) + '，无需重复办理。'
    return
  }
  recheck.value = ''
  if (error.value === '账本已变化，请重新读取原单') error.value = ''
  successNote.value = latest.data.stale ? '' : '已重新读取同一张申请，请核对后再确认。'
}
watch(
  scope.identity,
  () => {
    seq++
    statusFilter.value = initialStatus()
    kindFilter.value = ''
    active.value = undefined
    rows.value = []
    lastHandled.value = undefined
    message.value = error.value = recheck.value = readIssue.value = successNote.value = ''
    loading.value = false
    reason.value = ''
    confirmed.value = discard.value = busy.value = false
    if (scope.ready.value) void load()
  },
  { immediate: true, flush: 'sync' },
)
watch(
  () => props.workspace.revision,
  () => {
    void load()
  },
)
function open(r: Row, a: 'decision' | 'execute', ok = true) {
  if (pending.value || busy.value || loading.value || readIssue.value) return
  discard.value = false
  recheck.value = successNote.value = ''
  active.value = r
  openedRevision.value = rev.value
  action.value = a
  approve.value = ok
  reason.value = ''
  day.value = shanghaiToday()
  confirmed.value = false
  error.value = ''
}
async function save() {
  if (disabled.value || !scope.ready.value) return
  const old = pending.value
  const cmd = old?.payload ?? {
    factory_id: 'huakang-c',
    request_id: warehouseRequestId(),
    original_id: active.value!.id,
    business_date: day.value,
    expected_revision: openedRevision.value,
    confirmed: true,
    ...(action.value === 'decision' ? { approve: approve.value, reason: reason.value } : {}),
  }
  const verb = old?.action || action.value
  if (
    (verb === 'decision' && !props.workspace.permissions.correct) ||
    (verb === 'execute' && !props.workspace.permissions.operate)
  )
    return
  const ticket = scope.start(verb, cmd, cmd.original_id)
  if (!ticket) return
  busy.value = true
  error.value = successNote.value = ''
  try {
    await http.post(root + '/' + verb, cmd)
    if (scope.valid(ticket)) {
      scope.finish(ticket)
      const item =
        rows.value.find((r) => r.id === cmd.original_id) ||
        (active.value?.id === cmd.original_id ? active.value : undefined)
      const kind = item?.data.review_kind || ''
      const dispatch = ['BORROW', 'SUPPLEMENT'].includes(kind)
      const paper = [item?.data.source_no, item?.data.source_line].filter(Boolean).join(' / ')
      lastHandled.value = {
        id: cmd.original_id,
        paper: [label(kind), paper, item?.data.item_name].filter(Boolean).join(' · '),
        reason: verb === 'decision' && !cmd.approve ? cmd.reason : '',
      }
      active.value = undefined
      message.value =
        verb === 'execute'
          ? '已按批准数量登记实际发料。'
          : cmd.approve
            ? dispatch
              ? '已批准，待仓管实际发料。库存尚未扣减。'
              : kind === 'TASK'
                ? '已批准，加工任务已建立，尚未发料。'
                : kind === 'CORRECTION'
                  ? '已批准，原单已冲销。'
                  : kind === 'REQUEST_CLOSE'
                    ? '已批准，未发余量已关闭，已发数和库存不变。'
                    : '已批准，可在已批准记录核对办理结果。'
            : '已驳回，申请人可查看原因。'
      emit('saved')
      await load()
    }
  } catch (e) {
    if (scope.valid(ticket)) {
      if (uncertainSemiCommand(e)) {
        error.value = '还没确认是否办成，已保留本单。请用原内容重试。'
      } else {
        scope.finish(ticket)
        error.value = getApiErrorMessage(e)
        confirmed.value = false
        if ((e as { response?: { status?: number } }).response?.status === 409 && active.value) await recheckOriginal()
        else await load()
      }
    }
  } finally {
    if (scope.validRead(ticket) || !scope.pending.value) busy.value = false
  }
}

function discardDecision() {
  active.value = undefined
  discard.value = false
}
</script>
<template>
  <section class="flow-reviews" aria-label="业务审批">
    <div class="review-tools">
      <SemiReviewFocus
        v-if="focused && !readIssue"
        :loading="loading"
        :exists="!!focusRow"
        :matches="!!visibleRows.length"
        :search="search"
        @all="clearFilters"
        @clear-search="emit('clear-search')"
      />
      <div v-if="!focused" class="flow-review-filters">
        <label
          >审批状态<select v-model="statusFilter">
            <option value="">全部状态</option>
            <option value="PENDING">待审批</option>
            <option v-if="workspace.permissions.operate" value="READY">借料与补料待发</option>
            <option value="APPROVED">已批准</option>
            <option value="EXECUTED">已实发</option>
            <option value="REJECTED">已驳回</option>
          </select></label
        >
        <label
          >申请类型<select v-model="kindFilter">
            <option value="">全部类型</option>
            <option v-for="kind in availableKinds" :key="kind" :value="kind">{{ label(kind) }}</option>
          </select></label
        >
        <Button variant="ghost" :disabled="!statusFilter && !kindFilter && !search" @click="clearFilters"
          >清空筛选</Button
        >
        <span>{{ visibleRows.length }} 笔</span>
        <Button
          v-if="workspace.permissions.operate && readyCount && statusFilter !== 'READY'"
          type="button"
          variant="outline"
          @click="showReady"
          >借料与补料待发 {{ readyCount }} 笔</Button
        >
      </div>
      <Button variant="outline" :disabled="busy || loading" @click="load">刷新</Button>
    </div>
    <div v-if="message" class="review-receipt" role="status">
      <div>
        <strong v-if="lastHandled">{{ lastHandled.paper }}</strong> {{ message
        }}<span v-if="lastHandled?.reason">驳回原因 · {{ lastHandled.reason }}</span>
      </div>
      <RouterLink
        v-if="lastHandled && route.query.review !== lastHandled.id"
        :to="{
          path: warehouseBase + 'exceptions',
          query: { factory: 'huakang-c', view: 'differences', review_lane: 'operations', review: lastHandled.id },
        }"
        @click="emit('clear-search')"
        >查看本次申请</RouterLink
      >
      <RouterLink
        v-if="handledRow?.data.review_kind === 'TASK' && handledRow.data.result_id && !readIssue"
        :to="dest(handledRow)"
        >查看加工任务</RouterLink
      >
    </div>
    <p v-if="readIssue && !active" role="alert">{{ readIssue }}，请刷新后再办理。</p>
    <p v-if="error && !active" role="alert">{{ error }}</p>
    <p v-if="pending" role="status">
      还没确认是否办成，已保留本单。<Button size="sm" @click="save">按原内容重试</Button>
    </p>
    <p v-if="!focused && !visibleRows.length && !loading && !readIssue" class="review-empty">
      {{
        statusFilter === 'PENDING'
          ? '暂无符合条件的待审批申请。'
          : statusFilter === 'READY'
            ? '暂无符合条件的已批准待发申请。'
            : '没有符合条件的申请。'
      }}
    </p>
    <article
      v-for="r in visibleRows"
      :key="r.id"
      :id="'review-' + r.id"
      :class="{ highlight: route.query.review === r.id }"
    >
      <div class="review-subject">
        <strong
          >{{ label(r.data.review_kind) }} · {{ r.data.source_no || '原单' }} / {{ r.data.source_line }} ·
          {{
            outstandingIssue(r.data) ? (r.data.stale ? '原批准待重核' : '已批准待发料') : status(r.data.status)
          }}</strong
        >
        <p>
          {{ r.data.requester }} · {{ r.business_date
          }}<template v-if="!r.data.plan">
            · {{ r.data.item_name }}<template v-if="r.data.quantity"> · {{ reviewAmount(r.data) }}</template
            ><template v-if="r.data.counterparty"> · {{ r.data.counterparty }}</template></template
          >
        </p>
        <p v-if="r.data.source_order">原生产单 {{ r.data.source_order }} → 实际领用生产单 {{ r.data.target_order }}</p>
        <p v-for="(a, i) in r.data.before_allocations || []" :key="a.send_id">
          {{ a.source_no || '原发凭证' }} / {{ a.source_line }} · 原耗 {{ a.consumed_quantity }} →
          {{ r.data.after_allocations?.[i]?.consumed_quantity }} {{ a.unit }}；产出分配 {{ a.output_quantity }} 不变
        </p>
        <p v-if="r.data.close_scope && !r.data.close_facts">
          结差范围 {{ r.data.close_scope === 'OUTPUT_ONLY' ? '只结产出、余料继续追' : '整单结差' }}
        </p>
        <p v-if="r.data.review_kind === 'REQUEST_CLOSE'">
          申请 {{ r.data.requested_quantity }} {{ r.data.unit }}，已发 {{ r.data.issued_quantity }}
          {{ r.data.unit }}，仅关闭剩余 {{ r.data.quantity }} {{ r.data.unit }}。
        </p>
        <p v-if="r.data.status === 'PENDING' && ['BORROW', 'SUPPLEMENT'].includes(r.data.review_kind)">
          批准后由仓管实际发料，按实发扣库存。
        </p>
        <p v-if="r.data.review_kind === 'REWORK_DISPOSAL'">批准即扣减本批实物。</p>
        <p>申请依据　{{ r.data.reason }}</p>
        <RouterLink v-if="linkLabel(r.data)" :to="dest(r)">{{ linkLabel(r.data) }} ↗</RouterLink>
      </div>
      <div class="review-evidence">
        <SemiReviewFacts :data="r.data" />
      </div>
      <div v-if="workspace.permissions.correct && r.data.status === 'PENDING'" class="review-actions">
        <span v-if="r.data.requester_id === scope.owner.value">请其他主管审批</span
        ><Button
          v-else
          size="sm"
          :disabled="busy || loading || !!readIssue || !!pending || r.data.stale"
          @click="open(r, 'decision')"
          >批准</Button
        >
        <Button
          size="sm"
          variant="destructive"
          :disabled="busy || loading || !!readIssue || !!pending"
          @click="open(r, 'decision', false)"
          >驳回</Button
        >
      </div>
      <Button
        v-if="workspace.permissions.operate && outstandingIssue(r.data)"
        size="sm"
        :disabled="busy || loading || !!readIssue || !!pending || r.data.stale"
        @click="open(r, 'execute')"
        >实际发料</Button
      >
    </article>
  </section>
  <WarehouseDetailDialog
    v-if="active"
    :title="action === 'execute' ? '按原批准实际发料' : approve ? '主管批准' : '主管驳回'"
    :icon="ClipboardCheck"
    close-label="关闭审批"
    @close="close"
  >
    <form id="semi-flow-decision" @submit.prevent="save">
      <p>
        {{ label(active.data.review_kind) }} · {{ active.data.source_no }} / {{ active.data.source_line }} ·
        {{ reviewAmount(active.data) }}
      </p>
      <p v-if="!active.data.plan">
        {{ [active.data.item_code, active.data.item_name, active.data.counterparty].filter(Boolean).join(' · ') }}
      </p>
      <p v-if="active.data.source_order">
        原生产单 {{ active.data.source_order }} → 实际领用生产单 {{ active.data.target_order }}
      </p>
      <p v-if="active.data.borrow_window">{{ borrowHint(active.data.borrow_window, active.data.unit) }}</p>
      <SemiReviewFacts :data="active.data" :approving="approve && action === 'decision' && !active.data.stale" />
      <p v-for="(a, i) in active.data.before_allocations || []" :key="a.send_id">
        {{ a.source_no }} / {{ a.source_line }} · 原耗 {{ a.consumed_quantity }} →
        {{ active.data.after_allocations?.[i]?.consumed_quantity }} {{ a.unit }}；产出分配 {{ a.output_quantity }} 不变
      </p>
      <p>申请人 {{ active.data.requester }} · {{ active.data.reason }}</p>
      <p v-if="active.data.review_kind === 'REQUEST_CLOSE'">
        已发 {{ active.data.issued_quantity }} {{ active.data.unit }}，关闭后不再按此申请发料，不改已发数和库存。
      </p>
      <label
        >实际业务日期<input
          type="date"
          v-model="day"
          :min="minimumDay"
          :max="shanghaiToday()"
          required
          :disabled="busy || !!pending"
      /></label>
      <p v-if="invalidDay" role="status">请填写 {{ minimumDay }} 至今天的实际业务日期。</p>
      <label v-if="action === 'decision'"
        >{{ approve ? '核对依据及原因' : '驳回原因（申请人可见）'
        }}<input required maxlength="1000" v-model.trim="reason" :disabled="busy || !!pending" /></label
      ><label v-if="irreversible" class="review-check"
        ><input type="checkbox" v-model="confirmed" :disabled="busy || !!pending" />已核实原单及本次影响</label
      >
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="readIssue" role="alert">{{ readIssue }}</p>
      <p v-if="recheck || successNote" role="status">{{ recheck || successNote }}</p>
      <Button
        v-if="readIssue && !pending"
        type="button"
        variant="outline"
        :disabled="busy || loading"
        @click="recheckOriginal"
        >重新读取原申请</Button
      >
    </form>
    <template #actions>
      <template v-if="discard"
        ><span class="flex-1 text-sm">审批内容尚未提交。</span
        ><Button variant="outline" @click="discard = false">继续填写</Button
        ><Button variant="destructive" @click="discardDecision">放弃填写</Button></template
      >
      <template v-else
        ><Button variant="outline" :disabled="busy" @click="close">取消</Button>
        <Button
          type="submit"
          :variant="irreversible || !approve ? 'destructive' : 'default'"
          form="semi-flow-decision"
          :disabled="disabled"
          >{{
            pending ? '用原内容重试' : action === 'execute' ? '确认实际发出' : approve ? '确认批准' : '确认驳回'
          }}</Button
        ></template
      ></template
    >
  </WarehouseDetailDialog>
</template>
<style scoped>
.flow-reviews {
  margin: 0;
  padding: 16px var(--semi-gutter);
}
.flow-reviews .highlight {
  outline: 2px solid var(--primary);
}
.flow-reviews article {
  display: grid;
  grid-template-columns: minmax(0, 0.88fr) minmax(0, 1.25fr) auto;
  align-items: center;
  gap: 12px 24px;
  border-top: 1px solid var(--border);
  padding-block: 14px;
}
.review-tools,
.review-receipt,
.review-actions,
.flow-review-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 14px;
}
.review-receipt {
  font-size: 14px;
  background: color-mix(in srgb, var(--primary) 7%, var(--background));
  border-left: 3px solid var(--primary);
  padding: 12px;
  margin-bottom: 12px;
  overflow-wrap: anywhere;
}
.review-receipt div {
  flex: 1 1 23rem;
}
.review-receipt strong {
  margin-inline-end: 8px;
}
.review-receipt span {
  display: block;
  margin-top: 4px;
}
.review-subject,
.review-evidence {
  min-width: 0;
  overflow-wrap: anywhere;
}
.review-subject strong {
  font-size: 15px;
}
.review-actions {
  gap: 10px 18px;
}
.review-actions > span {
  max-width: 9em;
  font-size: 13px;
  color: var(--muted-foreground);
}
.review-tools {
  margin: 0 0 14px;
  align-items: flex-end;
}
.review-tools > :first-child {
  flex: 1 1 auto;
}
.review-tools > :last-child {
  margin-left: auto;
}
.flow-reviews p {
  font-size: 13px;
  margin: 5px 0;
  overflow-wrap: anywhere;
}
form {
  display: grid;
  gap: 12px;
}
form label {
  display: grid;
  gap: 5px;
}
form input:not([type='checkbox']) {
  border: 1px solid var(--border);
  padding: 8px;
  border-radius: 6px;
  width: 100%;
}
form .review-check {
  display: flex;
  gap: 8px;
  align-items: center;
}
form .review-check input {
  width: auto;
  flex: none;
}
a {
  color: var(--primary);
  text-decoration: underline;
}
.flow-review-filters {
  align-items: flex-end;
}
.flow-review-filters label {
  display: grid;
  gap: 4px;
  font-size: 13px;
  color: var(--muted-foreground);
}
.flow-review-filters select {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding-inline: 10px;
  color: var(--foreground);
  background: var(--card);
  min-height: 36px;
  min-width: 0;
  width: 100%;
}
.flow-review-filters span {
  font-size: 13px;
  align-self: end;
  line-height: 36px;
  color: var(--muted-foreground);
}
.review-empty {
  text-align: center;
  padding: 40px 12px;
  color: var(--muted-foreground);
}
@media (min-width: 761px) {
  .flow-review-filters label {
    min-width: 145px;
  }
}
@media (max-width: 900px) {
  .flow-reviews article {
    grid-template-columns: minmax(0, 1fr);
    gap: 8px;
  }
  .review-actions {
    justify-content: flex-start;
  }
  .flow-reviews article > button {
    justify-self: start;
  }
  .review-evidence:empty {
    display: none;
  }
}
@media (max-width: 600px) {
  .flow-review-filters {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    width: 100%;
  }
  .flow-review-filters button:last-child:not(:first-child) {
    grid-column: 1/-1;
    grid-row: 4;
  }
  .review-tools:not(:has(.semi-review-focus)) {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .review-tools:not(:has(.semi-review-focus)) > .flow-review-filters {
    display: contents;
  }
  .review-tools:not(:has(.semi-review-focus)) > :last-child {
    grid-column: 2;
    grid-row: 2;
  }
  .review-tools:not(:has(.semi-review-focus)) .flow-review-filters > span {
    grid-column: 1;
    grid-row: 3;
    line-height: 24px;
  }
}
</style>
