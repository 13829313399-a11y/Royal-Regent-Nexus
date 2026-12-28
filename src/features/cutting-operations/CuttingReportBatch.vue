<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useId } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, routeLocationKey } from 'vue-router'
import { Button } from '@/components/ui/button'
import { cuttingApi, errorMessage, type MasterRecord } from './api'
import { batchReportingApi, type ReportBatch } from './batchReportingApi'
import { CUTTING_FACTORY } from './navigation'
import { businessDay } from './workspaceApi'
import { remaining, type BatchKind, type BatchItem } from './workbenchTasks'
import CuttingDetailDialog from './CuttingDetailDialog.vue'

const props = defineProps<{ kind: BatchKind; day: string; rows: BatchItem[]; execution?: string }>()
const emit = defineEmits<{ dismiss: []; handled: [count: number] }>()
const daily = props.kind === 'daily'
const title = daily ? '批量报产' : '批量交接'
const formId = 'batch-' + useId()
type Quantity = number | ''
type Draft = {
  source: BatchItem
  id: string
  checked: boolean
  exceptional: boolean
  exceptionReason: string
  sets: Quantity
  rejected: Quantity
  scrap: Quantity
  limit: number
  resourceId: string
}
const rows = ref<Draft[]>(props.rows.map(source => {
  const limit = 'task_id' in source ? remaining(source) : 0
  return { source, id: crypto.randomUUID(), checked: false, exceptional: false, exceptionReason: '', sets: daily ? '' : limit, rejected: 0, scrap: 0, limit, resourceId: '' }
}))
const selected = computed(() => rows.value.filter(row => row.checked))
const firstOutput = computed(() => selected.value.filter(row => !('task_id' in row.source)))
const total = computed(() => selected.value.reduce((sum, row) => sum + (row.sets || 0), 0))
const blank = computed(() => selected.value.filter(row => row.sets === '').length)
const canFill = (row: Draft) => row.checked && row.sets === '' && 'planned' in row.source && row.source.planned > 0
const editable = computed(() => rows.value.some(canFill))
const note = ref('')
const pending = shallowRef<ReportBatch>()
const saving = ref(false)
const locked = computed(() => saving.value || !!pending.value)
const error = ref('')
const notice = ref('')
const alert = ref<HTMLElement>()
const invalidField = ref('')
const touched = ref(false)
let alive = true

function showError(message: string, field?: string): undefined {
  error.value = message
  invalidField.value = field ? formId + '-' + field : ''
  void nextTick(() => (document.getElementById(invalidField.value) ?? alert.value)?.focus())
}
function canLeave() {
  if (locked.value) return false
  return !touched.value || window.confirm('有未提交的' + (daily ? '产量' : '交接数量') + '，确定放弃？')
}
if (inject(routeLocationKey, undefined)) {
  onBeforeRouteLeave(canLeave)
  onBeforeRouteUpdate(canLeave)
}
function preventLoss(event: BeforeUnloadEvent) {
  if (touched.value || locked.value) {
    event.preventDefault()
    event.returnValue = true
  }
}
function selectAll(event: Event) {
  error.value = ''
  const checked = (event.target as HTMLInputElement).checked
  for (const row of rows.value) row.checked = checked
}
function fill() {
  for (const row of rows.value) {
    if (canFill(row) && 'planned' in row.source) row.sets = row.source.planned
  }
  edit()
}
function edit(row?: Draft) {
  if (row) row.checked = true
  touched.value = true
  error.value = notice.value = ''
}
function warning(row: Draft) {
  if (!daily || !row.checked) return ''
  const source = row.source
  const reasons: string[] = []
  if (!('task_id' in source)) reasons.push('首次开工，领料未核定')
  else if (source.actual_review_pending || !source.actual_supply) reasons.push('领料或前置条件未核定')
  const previous = 'task_id' in source ? (source.reported_sets ?? source.completed) : 0
  const extra = previous + (row.sets || 0) - (source.target_sets ?? 0)
  if (extra > 0) reasons.push('超目标 ' + extra + ' 套')
  return reasons.join(' · ')
}
const exceptional = computed(() => selected.value.filter(warning))
const resources = shallowRef<MasterRecord[]>([])
const resourceIssue = ref('')
const loading = ref(false)
const resourceId = ref('')
async function loadResources() {
  if (loading.value) return
  loading.value = true
  resourceIssue.value = ''
  try {
    const choices: MasterRecord[] = []
    for (let page = 1; ; page++) {
      const list = await cuttingApi.list('resource', page)
      if (!alive) return
      choices.push(...list.data.filter(r => r.factory_id === CUTTING_FACTORY && r.kind === 'resource'
        && r.status === 'active' && 'execution' in r.data
        && (!props.execution || props.execution === r.data.execution)))
      if (!list.data.length || !list.page_size || page * list.page_size >= list.total) break
    }
    resources.value = choices
    resourceId.value = choices.length === 1 ? choices[0]!.id : ''
    if (!choices.length) resourceIssue.value = '暂无有效裁床资源，请先维护执行方。'
  } catch (e) {
    if (alive) resourceIssue.value = errorMessage(e)
  } finally { loading.value = false }
}
const resourceName = (r: MasterRecord) =>
  ('execution' in r.data && r.data.execution === 'outsourced' ? '外发' : '本厂') + ' · ' + r.data.name + (r.code ? ' · ' + r.code : '')
onMounted(() => {
  window.addEventListener('beforeunload', preventLoss)
  if (daily && rows.value.some(row => !('task_id' in row.source))) void loadResources()
})
onBeforeUnmount(() => {
  alive = false
  window.removeEventListener('beforeunload', preventLoss)
})

function command(): ReportBatch | undefined {
  if (props.day > businessDay()) return showError('请选择今天或之前的业务日期。')
  if (!selected.value.length || selected.value.length > 100) return showError('每批请选择 1 至 100 项任务。')
  const items: ReportBatch['rows'] = []
  for (const row of selected.value) {
    const { source, sets, rejected, scrap } = row
    const task = 'task_id' in source ? source : undefined
    const plan = task ? (daily ? task.plan_version : task.settlement_version) : source.version
    const issue = (message: string, field = 'sets') => showError(source.order_no + ' · ' + message, row.id + '-' + field)
    if (!source.version || !plan || (!daily && !task)) return issue('任务已变化，请重新打开批量窗口。')
    const resource = task ? undefined : resources.value.find(r => r.id === (row.resourceId || resourceId.value))
    if (!task && !resource) return showError('请选择首次开工的执行方。', 'resource')
    if (sets === '' || rejected === '' || scrap === '') {
      return issue(daily ? '请填写本次数量，无产出填 0。' : '请填写交接数量。', sets === '' ? 'sets' : rejected === '' ? 'rejected' : 'scrap')
    }
    for (const field of ['sets', 'rejected', 'scrap'] as const) {
      const qty = row[field]
      if (qty === '' || !Number.isInteger(qty) || qty < 0 || qty > 1000000000) return issue('请输入有效的非负整数。', field)
    }
    if (!task && !sets && !rejected && !scrap) return issue('首次开工请填写实际产量。')
    if (!daily && (!sets || sets > row.limit)) return issue('交接数量应为 1 至 ' + row.limit + ' 套。')
    if (!daily && row.exceptional && !row.exceptionReason.trim()) return issue('请填写异常原因。', 'exception')
    if (warning(row) && !note.value.trim()) return showError('请为标记的任务填写异常说明。', 'note')
    items.push({
      line_id: source.line_id, expected_version: source.version, document_id: row.id,
      ...(resource ? { initial_resource: { id: resource.id, version: resource.version } } : {}),
      entry: {
        task_id: task?.task_id ?? crypto.randomUUID(), plan_version: plan, day: props.day,
        kind: props.kind, mode: task?.mode ?? 'sets', sets, rejected, scrap, parts: [],
        evidence: '', exception_reason: warning(row) ? note.value.trim() : '',
        ...(!daily && row.exceptional ? { handover_exception: true, exception_reason: row.exceptionReason.trim() } : {}),
      },
    })
  }
  return { factory_id: CUTTING_FACTORY, operation_id: crypto.randomUUID(), kind: props.kind, rows: items }
}

async function send(recover = false) {
  if (saving.value || (recover && !pending.value)) return
  error.value = notice.value = ''
  const retry = !!pending.value
  const body = pending.value ?? command()
  if (!body) return
  pending.value = body
  saving.value = true
  try {
    const response = recover ? await batchReportingApi.recover(body) : await batchReportingApi.submit(body)
    if (!alive) return
    pending.value = undefined
    if ('state' in response && response.state === 'abandoned') {
      notice.value = '已核实本批未执行，可修改后重新提交。'
      return
    }
    touched.value = false
    emit('handled', 'state' in response ? response.result.count : response.count)
  } catch (e) {
    if (!alive) return
    const status = (e as { response?: { status?: number } })?.response?.status
    if (!retry && status && status >= 400 && status < 500 && status !== 408) pending.value = undefined
    if (status === 401 || status === 403) window.dispatchEvent(new Event('cutting-authorization-recheck'))
    const detail = errorMessage(e)
    const index = /^第\s*(\d+)\s*行/.exec(detail)?.[1]
    const invalid = !pending.value && index ? selected.value[Number(index) - 1] : undefined
    if (invalid) showError(invalid.source.order_no + ' · ' + detail, invalid.id + '-sets')
    else showError(pending.value ? '提交结果待核对，请核对原批次或重试原批次。' : detail)
  } finally { saving.value = false }
}
</script>
<template>
  <CuttingDetailDialog :title="title" :subtitle="'业务日期 ' + day + ' · ' + (daily ? '按套填报' : '交接下道')"
    :busy="locked" @close="canLeave() && emit('dismiss')">
    <fieldset class="batch" :disabled="locked" :aria-busy="saving" :aria-describedby="error ? formId + '-error' : undefined">
      <div class="actions">
        <label><input type="checkbox" aria-label="全选任务" :checked="!!rows.length && rows.length === selected.length"
          :indeterminate="!!selected.length && selected.length < rows.length" @change="selectAll">全选 {{ rows.length }} 项</label>
        <Button v-if="daily" type="button" size="sm" variant="outline" :disabled="!editable" @click="fill">按计划填入空项</Button>
        <span v-if="rows.length > 100" class="hint">每批最多 100 项</span>
      </div>
      <template v-if="firstOutput.length">
        <label v-if="resources.length" class="common">
          首次开工执行方
          <select :id="formId + '-resource'" v-model="resourceId" @change="edit()">
            <option value="">请选择执行方</option>
            <option v-for="r in resources" :key="r.id" :value="r.id">{{ resourceName(r) }}</option>
          </select>
        </label>
        <p v-else-if="loading" role="status">正在读取裁床资源…</p>
        <div v-else-if="resourceIssue" class="actions" role="alert">
          <span>{{ resourceIssue }}</span>
          <Button type="button" size="sm" variant="outline" @click="loadResources">重新读取执行方</Button>
        </div>
      </template>
      <label v-if="exceptional.length" class="common">异常说明 · {{ exceptional.length }} 项
        <input :id="formId + '-note'" v-model="note" maxlength="500" required placeholder="只用于下方标记的任务" @input="edit()">
      </label>
      <div class="list" :class="{ handover: !daily }">
        <div class="line heading" aria-hidden="true">
          <span>订单 / 货号</span>
          <span>{{ daily ? '当日计划' : '待交接' }}</span>
          <span>{{ daily ? '本次套数' : '交接套数' }}</span>
          <template v-if="daily"><span>不良套数</span><span>报废套数</span></template>
        </div>
        <fieldset v-for="row in rows" :key="row.id" class="line item" :class="{ checked: row.checked }"
          :aria-invalid="!!error && invalidField.startsWith(formId + '-' + row.id + '-')"
          :aria-label="row.source.order_no + ' · ' + ('task_id' in row.source ? row.source.task_name : row.source.item_no)">
          <label class="order">
            <input v-model="row.checked" type="checkbox" :aria-label="'选择 ' + row.source.order_no" @change="error = ''">
            <span>
              <strong>{{ row.source.order_no }}</strong> · {{ row.source.item_no }}
              <small v-if="'task_id' in row.source">{{ row.source.historical?'历史任务 · ':'' }}{{ row.source.task_name }} · {{ row.source.resource_name }}</small>
              <small v-else>{{ row.source.product_name }} · 未排期</small>
            </span>
          </label>
          <div class="reference">
            <span v-if="!daily || ('task_id' in row.source && row.source.planned)" class="mobile">{{ daily ? '当日计划' : '待交接' }}&nbsp;</span>
            <template v-if="!daily">{{ row.limit }} 套</template>
            <template v-else-if="'task_id' in row.source && row.source.planned">{{ row.source.planned }} 套</template>
            <template v-else>无计划</template>
          </div>
          <label class="quantity">
            <span class="mobile">{{ daily ? '本次套数' : '交接套数' }}</span>
            <input :id="formId + '-' + row.id + '-sets'" v-model.number="row.sets" name="sets"
              :aria-label="row.source.order_no + (daily ? ' 本次套数' : ' 交接套数')" type="number" inputmode="numeric"
              :min="daily ? 0 : 1" :max="daily ? 1000000000 : row.limit" step="1" :required="row.checked" @input="edit(row)">
          </label>
          <template v-if="daily">
            <label class="quantity">
              <span class="mobile">不良套数</span>
              <input :id="formId + '-' + row.id + '-rejected'" v-model.number="row.rejected" name="rejected"
                :aria-label="row.source.order_no + ' 不良套数'" type="number" inputmode="numeric" min="0" max="1000000000"
                step="1" :required="row.checked" @input="edit(row)">
            </label>
            <label class="quantity">
              <span class="mobile">报废套数</span>
              <input :id="formId + '-' + row.id + '-scrap'" v-model.number="row.scrap" name="scrap"
                :aria-label="row.source.order_no + ' 报废套数'" type="number" inputmode="numeric" min="0" max="1000000000"
                step="1" :required="row.checked" @input="edit(row)">
            </label>
            <div v-if="row.checked && !('task_id' in row.source) && resources.length > 1 && (firstOutput.length > 1 || row.resourceId)" class="override">
              <select v-model="row.resourceId" :aria-label="row.source.order_no + ' 执行方'" @change="edit(row)">
                <option value="">沿用统一执行方</option>
                <option v-for="r in resources" :key="r.id" :value="r.id">{{ resourceName(r) }}</option>
              </select>
            </div>
            <small v-if="warning(row)" class="warning">需说明 · {{ warning(row) }}</small>
            <small v-else-if="row.checked && 'task_id' in row.source && row.source.actual_supply && day < row.source.actual_supply
              && (row.sets || row.rejected || row.scrap)" class="hint">提前报产 · 核定供数日 {{ row.source.actual_supply }}</small>
          </template>
          <div v-else-if="row.checked" class="row-exception">
            <label><input type="checkbox" name="handover_exception" v-model="row.exceptional"
              :aria-label="row.source.order_no + ' 异常交接'" @change="edit(row)">异常交接</label>
            <input v-if="row.exceptional" v-model="row.exceptionReason" :id="formId + '-' + row.id + '-exception'"
              name="exception_reason" :aria-label="row.source.order_no + ' 异常原因'" placeholder="异常原因" required maxlength="500" @input="edit(row)">
          </div>
        </fieldset>
      </div>
      <p v-if="!rows.length" role="status">当前没有可{{ title }}的任务。</p>
    </fieldset>
    <template #footer>
      <p v-if="error" :id="formId + '-error'" ref="alert" role="alert" tabindex="-1" class="message">{{ error }}</p>
      <p v-else-if="notice" role="status" class="message">{{ notice }}</p>
      <p class="total" role="status">已选 {{ selected.length }} 项
        <strong v-if="selected.length"> · {{ blank ? '待填 ' + blank + ' 项' : total + ' 套' }}</strong>
      </p>
      <template v-if="pending && !saving">
        <Button type="button" variant="outline" @click="send(true)">核对结果并停止未执行操作</Button>
        <Button type="button" @click="send()">重试原批次</Button>
      </template>
      <template v-else>
        <Button type="button" variant="outline" :disabled="locked" @click="canLeave() && emit('dismiss')">取消</Button>
        <Button type="button" :disabled="locked || !selected.length || !!(firstOutput.length && !resources.length)" @click="send()">
          {{ saving ? '正在核对…' : daily ? '确认提交报产' : '确认交接' }}
        </Button>
      </template>
    </template>
  </CuttingDetailDialog>
</template>
<style scoped>
.batch { display: grid; gap: 12px; font-variant-numeric: tabular-nums; }
.actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 16px; }
.actions label { min-height: 36px; cursor: pointer; }
.common { display: grid; grid-template-columns: 10em minmax(0, 1fr); align-items: center; }
.list { border: 1px solid var(--border); border-radius: var(--radius); }
.line {
  display: grid; grid-template-columns: minmax(0, 1fr) 12% repeat(3, 14%);
  align-items: center; gap: 6px 12px; padding: 10px 14px;
}
.handover .line { grid-template-columns: minmax(0, 1fr) 18% 24%; }
.row-exception { grid-column:1/-1; display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
.row-exception label { display:flex; align-items:center; gap:6px; cursor:pointer; font-size:13px; }
.row-exception input[name="exception_reason"] { flex:1 1 180px; }
.heading {
  position: sticky; top: 0; z-index: 1; padding-block: 8px; font-size: 13px; font-weight: 600;
  background: var(--muted); color: var(--muted-foreground); border-radius: var(--radius) var(--radius) 0 0;
}
.heading span:not(:first-child), .quantity input, .reference { text-align: center; }
.item { border-top: 1px solid var(--border); }
.item:last-child { border-radius: 0 0 var(--radius) var(--radius); }
.checked { background: color-mix(in srgb, var(--accent) 50%, var(--card)); }
.item[aria-invalid=true] { box-shadow: inset 3px 0 var(--destructive); }
.order { cursor: pointer; gap: 10px; overflow-wrap: anywhere; }
.order small, .hint { display: block; color: var(--muted-foreground); font-size: 13px; }
.reference { font-weight: 600; font-size: 14px; }
.warning, .item .hint, .override { grid-column: 1/-1; margin-inline-start: 26px; }
.warning { font-size: 13px; color: #884500; font-weight: 600; }
.message { flex-basis: 100%; max-height: 20dvh; overflow: auto; }
.message[role=alert] { padding: 6px 10px; }
.total { margin-right: auto; font-variant-numeric: tabular-nums; }
.total strong { color: var(--primary); }
.mobile { display: none; }
@media (max-width: 740px) {
  .batch { gap: 8px; }
  .common { display: flex; }
  .heading { display: none; }
  .item, .handover .item { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; padding: 10px; }
  .item:first-of-type { border-top: 0; }
  .order { grid-column: 1/3; }
  .handover .order { grid-column: 1/-1; }
  .handover .quantity { grid-column: 2/-1; }
  .quantity, .reference { font-size: 13px; }
  .quantity input { padding: 6px 3px; }
  .reference { text-align: end; }
  .mobile { display: inline; }
  .warning, .item .hint, .override { margin-inline-start: 0; }
}
</style>
