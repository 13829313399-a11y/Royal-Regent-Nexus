<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, toRaw, watch } from 'vue'
import { useRoute, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { isAxiosError } from 'axios'
import { ClipboardList } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import StatusPill from '@/components/common/StatusPill.vue'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { getApiErrorMessage } from '@/lib/http'
import { semiInventorySetupApi as api, type SemiCount, type SemiCountAction, type SemiCountCommand, type SemiInventorySetup } from '@/api/semiInventorySetup'
import type { WarehouseBatch } from '@/api/warehouseOperations'
import { remaining } from './operations'
import { bucketName, safeInventoryText as safe, shanghaiToday } from './semiInventorySetup'
import { warehouseRequestId } from './requestIdentity'
import './semi-inventory-setup.css'

const today = shanghaiToday()
const route = useRoute()
const state = ref<SemiInventorySetup>(), current = ref<SemiCount>()
const error = ref(''), formError = ref(''), message = ref(''), loading = ref(false), busy = ref(false)
const warehouse = ref(''), location = ref(''), process = ref(''), bucket = ref(''), search = ref(''), withZero = ref(false)
const page = ref(0), selected = ref<string[]>([]), confirmPosting = ref(false), cancelReason = ref<string>()
const commandRetry = ref<SemiCountCommand>(), createRetry = ref<{ ids: string[]; requestId: string }>()
const canOperate = computed(() => !!state.value?.permissions.operate)
const canCorrect = computed(() => !!state.value?.permissions.correct)
const editing = computed(() => current.value?.status === 'DRAFT' && (canOperate.value || canCorrect.value))
const batches = computed(() => state.value?.batches ?? [])
const options = (values: string[]) => [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b, 'zh-CN', { numeric: true }))
const warehouses = computed(() => options(batches.value.map(batch => batch.warehouse_name || '')))
const places = computed(() => options(batches.value.filter(batch => !warehouse.value || batch.warehouse_name === warehouse.value).map(batch => batch.location_label || '')))
const states = computed(() => options(batches.value.map(batch => batch.process_state || '')))
const filtered = computed(() => {
  const term = search.value.trim().toLowerCase()
  return batches.value.filter(batch => (!warehouse.value || batch.warehouse_name === warehouse.value)
    && (!location.value || batch.location_label === location.value) && (!process.value || batch.process_state === process.value)
    && (!bucket.value || batch.batch_bucket === bucket.value) && (withZero.value || Number(batch.quantity) > 0)
    && (!term || [batch.item_name, batch.item_code, batch.lot, batch.source_no].join(' ').toLowerCase().includes(term)))
})
const visible = computed(() => filtered.value.slice(page.value * 30, page.value * 30 + 30))
const allVisible = computed(() => visible.value.length > 0 && visible.value.every(batch => selected.value.includes(batch.id)))
const labels = { DRAFT: '待过账', POSTED: '已过账', CANCELLED: '已取消' }
const actionNames = { DRAFT: '新建盘点', SAVE: '保存实盘', REFRESH: '更新账面', POST: '确认过账', CANCEL: '取消盘点' }
let original = '', loadSequence = 0
let focusAfterClose: HTMLElement | undefined
let closedCountNo = ''
let linkedCountOpened = ''
watch(() => [route.query.count, state.value?.counts], async () => {
  const ref=typeof route.query.count==='string'?route.query.count:''
  if(!ref || linkedCountOpened===ref || !state.value) return
  const doc=state.value.counts.find(item=>item.count_no===ref)
  if(doc){linkedCountOpened=ref;await nextTick();show(doc,Array.from(document.querySelectorAll<HTMLElement>('[data-count-number]')).find(el=>el.dataset.countNumber===ref))}
}, {flush:'post'})
function batchIdentity(batch: WarehouseBatch) {
  const source=safe(batch.source_no)
  return [source || '未填写外部凭证',batch.received_on,'追溯尾号 '+(batch.source_document || batch.id).slice(-6)].join(' · ')
}

watch([warehouse, location, process, bucket, search, withZero], () => { page.value = 0 })
watch(warehouse, () => { location.value = '' })

function selectPage(event: Event) {
  const pageIds = new Set(visible.value.map(batch => batch.id))
  selected.value = (event.target as HTMLInputElement).checked
    ? [...new Set([...selected.value, ...pageIds])]
    : selected.value.filter(id => !pageIds.has(id))
}
function show(doc: SemiCount, trigger?: HTMLElement) {
  if (trigger) {
    focusAfterClose = trigger
    message.value = ''
  }
  current.value = structuredClone(toRaw(doc))
  original = editSnapshot(current.value)
  formError.value = ''; confirmPosting.value = false; cancelReason.value = undefined
}
function editSnapshot(doc: SemiCount) {
  return JSON.stringify([doc.business_date, doc.lines.map(line => [line.actual, line.reason])])
}
function changedFields() { return current.value && editSnapshot(current.value) !== original }
// Any edit after human review invalidates the confirmation checkbox.
watch(() => current.value ? editSnapshot(current.value) : '', () => { confirmPosting.value=false }, {flush:'sync'})
function confirmRefresh() {
  if (!current.value || busy.value) return
  if (current.value.lines.some(line=>line.actual!=='' || line.reason.trim()) &&
      !window.confirm('更新账面将清空本单所有已填写实盘数量与差异原因（包括已保存草稿）。取消可保留原值；确定后必须重新盘点。')) return
  void act('REFRESH')
}

function leave() {
  if (busy.value || commandRetry.value || createRetry.value) return false
  return !changedFields() || window.confirm('实盘资料尚未保存，确定放弃本次修改？')
}
function close() {
  if (!leave()) return
  closedCountNo = current.value?.count_no || ''
  current.value = undefined
  formError.value = ''
}
function returnFocus(event: Event) {
  event.preventDefault()
  const element = focusAfterClose
  if (element?.isConnected && !element.matches(':disabled')) element.focus()
  else document.querySelector<HTMLElement>(`[data-count-number="${closedCountNo}"]`)?.focus()
}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate(leave)
onBeforeUnmount(() => { loadSequence++ })

async function load() {
  const ticket = ++loadSequence
  loading.value = true; error.value = ''
  try {
    const value = await api.workspace()
    if (ticket !== loadSequence) return
    state.value = value
    const valid = new Set(value.batches.map(batch => batch.id))
    selected.value = selected.value.filter(id => valid.has(id))
    page.value = Math.min(page.value, Math.max(0, Math.ceil(filtered.value.length / 30) - 1))
    const openCount = current.value
    if (openCount) {
      const latest = value.counts.find(doc => doc.count_no === openCount.count_no)
      if (latest && latest.revision === openCount.revision) {
        openCount.changed_batch_ids = latest.changed_batch_ids
      } else if (latest) {
        show(latest)
        formError.value = '盘点单已由其他人更新，请核对最新记录。'
      }
    }
  } catch (failure) {
    if (ticket === loadSequence) { state.value = undefined; error.value = getApiErrorMessage(failure) }
  } finally {
    if (ticket === loadSequence) loading.value = false
  }
}
onMounted(load)
function uncertain(failure: unknown) {
  const status = isAxiosError(failure) ? failure.response?.status : undefined
  return !status || status >= 500 || status === 408
}
async function create(event: MouseEvent) {
  if (!canOperate.value || busy.value || (!selected.value.length && !createRetry.value)) return
  const trigger = event.currentTarget as HTMLElement
  const command = createRetry.value ?? { ids: [...selected.value], requestId: warehouseRequestId() }
  busy.value = true; error.value = ''; message.value = ''
  try {
    const result = await api.create(command.ids, command.requestId)
    createRetry.value = undefined; selected.value = []
    await load()
    await nextTick()
    show(state.value?.counts.find(doc => doc.count_no === result.count_no) ?? result, trigger)
  } catch (failure) {
    createRetry.value = uncertain(failure) ? command : undefined
    error.value = createRetry.value ? '暂未收到建单结果。请按原批次重试。' : getApiErrorMessage(failure)
  } finally { busy.value = false }
}
async function act(action: SemiCountAction) {
  if (!current.value || busy.value || (action === 'POST' ? !canCorrect.value || (!commandRetry.value && !confirmPosting.value) : !canOperate.value)) return
  const command = commandRetry.value ?? {
    request_id: warehouseRequestId(), action, expected_revision: current.value.revision, business_date: current.value.business_date,
    lines: action === 'POST' || action === 'SAVE' ? current.value.lines.map(({ batch_id, actual, reason }) => ({ batch_id, actual, reason })) : [],
    confirmed: confirmPosting.value, reason: action === 'CANCEL' ? cancelReason.value : '',
  }
  busy.value = true; formError.value = ''; message.value = ''
  try {
    const result = await api.act(current.value.count_no, command)
    commandRetry.value = undefined
    show(result)
    message.value = ({ SAVE: '已保存实盘草稿。', POST: '盘点已过账，库存按差额调整。', REFRESH: '已更新账面，请重新填写实盘数量。', CANCEL: '盘点单已取消。' })[command.action]
    await load()
    if (error.value) formError.value = error.value
  } catch (failure) {
    if (uncertain(failure)) {
      commandRetry.value = command
      formError.value = '暂未收到操作结果，请使用原内容重试。'
    } else {
      commandRetry.value = undefined
      if (action === 'POST' || isAxiosError(failure) && failure.response?.status === 409) { confirmPosting.value=false; await load() }
      formError.value = getApiErrorMessage(failure)
    }
  } finally { busy.value = false }
}

function difference(actual: string, batch: WarehouseBatch) {
  if (!/^\d+(\.\d{1,6})?$/.test(actual)) return '—'
  const amount = remaining(actual, batch.quantity)
  return Number(amount) > 0 ? '+' + amount : amount
}
function statusLabel(batch: WarehouseBatch) {
  return [bucketName(batch.batch_bucket), batch.quality_status === 'HOLD' ? '暂停发料' : batch.quality_status === 'REJECTED' ? '不合格' : ''].filter(Boolean).join(' · ')
}
</script>

<template>
  <div class="semi-inventory-setup warehouse-operations-live">
    <div class="warehouse-table-heading">
      <div><h2>库存盘点</h2><p>按批次核对账面和实盘。仓管填写，主管核对后按差额过账。</p></div>
      <Button variant="outline" :disabled="busy || loading || !!createRetry" @click="load">刷新</Button>
    </div>
    <p v-if="error" class="fabric-row-error semi-setup-feedback" role="alert">{{ safe(error) }}</p>
    <p v-if="message && !current" class="fabric-message semi-setup-feedback" role="status">{{ message }}</p>
    <section v-if="canOperate" class="semi-setup-card" aria-label="选择盘点批次">
      <div class="warehouse-table-heading">
        <div><h3>选择盘点批次</h3><p>已选 {{ selected.length }} 个批次</p></div>
        <Button :disabled="busy || loading || (!selected.length && !createRetry)" @click="create">{{ createRetry ? '按原批次重试' : '新建盘点单' }}</Button>
      </div>
      <fieldset class="semi-setup-toolbar" :disabled="busy || !!createRetry">
        <label>查找批次<Input v-model="search" type="search" placeholder="产品 / 编码 / 批号" aria-label="查找盘点批次" /></label>
        <label>仓库<select v-model="warehouse" aria-label="盘点仓库"><option value="">全部仓库</option><option v-for="name in warehouses" :key="name">{{ name }}</option></select></label>
        <label>仓位<select v-model="location" aria-label="盘点仓位"><option value="">全部仓位</option><option v-for="name in places" :key="name">{{ name }}</option></select></label>
        <label>加工状态<select v-model="process" aria-label="盘点加工状态"><option value="">全部加工状态</option><option v-for="name in states" :key="name">{{ name }}</option></select></label>
        <label>库存类型<select v-model="bucket" aria-label="盘点库存类型"><option value="">全部库存类型</option><option value="NORMAL">正常库存</option><option value="DEFECT_PENDING">待处理不良</option></select></label>
        <label class="semi-setup-check"><input v-model="withZero" type="checkbox">显示零库存</label>
      </fieldset>
      <div v-if="visible.length" class="semi-setup-table semi-count-select-table">
        <table>
          <thead><tr><th><label class="semi-count-select-all"><input type="checkbox" aria-label="选择本页盘点批次" :checked="allVisible" :disabled="busy || !!createRetry" @change="selectPage"><span class="semi-count-mobile-label">选择本页批次</span></label></th><th>产品名称 / 编码</th><th>加工状态</th><th>仓位 / 批号</th><th>库存类型</th><th>账面数量</th></tr></thead>
          <tbody><tr v-for="batch in visible" :key="batch.id">
            <td><input v-model="selected" :value="batch.id" type="checkbox" :disabled="busy || !!createRetry" :aria-label="`选择 ${safe(batch.item_name)} ${safe(batch.lot)} ${safe(batch.location_label)} ${batchIdentity(batch)}`"></td>
            <td><span class="semi-count-product">{{ safe(batch.item_name) }}</span><small>{{ safe(batch.item_code) }}</small></td><td data-label="加工状态">{{ safe(batch.process_state) }}</td>
            <td data-label="仓位 / 批号 / 来源"><span>{{ safe(batch.location_label) }}</span><small>{{ safe(batch.lot) }}</small><small>{{ batchIdentity(batch) }}</small></td>
            <td data-label="库存状态">{{ statusLabel(batch) }}</td><td data-label="账面数量">{{ batch.quantity }} {{ safe(batch.unit) }}</td>
          </tr></tbody>
        </table>
      </div>
      <p v-else class="semi-setup-empty" role="status">暂无符合条件的正式仓位批次。</p>
      <div v-if="filtered.length > 30" class="semi-setup-toolbar">
        <span>共 {{ filtered.length }} 个批次 · 第 {{ page + 1 }} 页</span>
        <Button size="sm" variant="outline" :disabled="!page" @click="page--">上一页</Button>
        <Button size="sm" variant="outline" :disabled="(page + 1) * 30 >= filtered.length" @click="page++">下一页</Button>
      </div>
    </section>
    <section v-if="state || loading" class="semi-setup-card" aria-label="盘点单">
      <div class="warehouse-table-heading"><h3>盘点单</h3></div>
      <p v-if="loading" class="semi-setup-empty" role="status">正在读取盘点单…</p>
      <div v-else-if="state?.counts.length" class="semi-setup-table">
        <table>
          <thead><tr><th>盘点单号</th><th>盘点日期</th><th>经办人</th><th>批次数</th><th>状态</th><th>操作</th></tr></thead>
          <tbody><tr v-for="doc in state.counts" :key="doc.count_no">
            <td><strong>{{ doc.count_no }}</strong></td><td>{{ doc.business_date }}</td><td>{{ safe(doc.actor_name) }}</td><td>{{ doc.lines.length }}</td>
            <td><StatusPill :label="labels[doc.status]" :tone="doc.status === 'POSTED' ? 'teal' : doc.status === 'DRAFT' ? 'amber' : 'slate'" />
              <small v-if="doc.changed_batch_ids?.length">{{ doc.changed_batch_ids.length }} 个批次账面已变化</small></td>
            <td><Button size="sm" variant="outline" :data-count-number="doc.count_no" @click="show(doc, $event.currentTarget as HTMLElement)">查看盘点单</Button></td>
          </tr></tbody>
        </table>
      </div>
      <p v-else class="semi-setup-empty" role="status">暂无盘点单。</p>
    </section>
    <WarehouseDetailDialog v-if="current" :title="`库存盘点 · ${current.count_no}`" :icon="ClipboardList" wide
      close-label="关闭盘点单" @close="close" @close-auto-focus="returnFocus">
      <template #status><StatusPill :label="labels[current.status]" :tone="current.status === 'POSTED' ? 'teal' : current.status === 'DRAFT' ? 'amber' : 'slate'" /></template>
      <p v-if="message" class="fabric-message mb-3" role="status">{{ message }}</p>
      <p v-if="current.changed_batch_ids?.length" class="fabric-row-error mb-3" role="alert">选中的批次账面有变化。请更新账面并重盘后再过账。</p>
      <div class="semi-setup-toolbar !px-0 !pt-0">
        <label v-if="editing">盘点日期<Input v-model="current.business_date" type="date" :max="today" :disabled="busy || !!commandRetry" aria-label="盘点日期" /></label>
        <p v-else>盘点日期 {{ current.business_date }}</p>
        <span class="text-muted-foreground">建单人 {{ safe(current.actor_name) }} · {{ formatBusinessDateTime(current.created_at) }}</span>
      </div>
      <div class="semi-setup-table semi-count-edit-table">
        <table>
          <thead><tr><th>批次 / 仓位</th><th>库存类型</th><th>账面数量</th><th>实盘数量</th><th>差异</th><th>差异原因</th></tr></thead>
          <tbody><tr v-for="(line, index) in current.lines" :key="line.batch_id" :data-changed="current.changed_batch_ids?.includes(line.batch_id)">
            <td><strong>{{ safe(line.snapshot.item_name) }}</strong><small>{{ safe(line.snapshot.item_code) }} · {{ safe(line.snapshot.lot) }}</small>
              <small>{{ safe(line.snapshot.location_label) }}</small><small>{{ batchIdentity(line.snapshot) }}</small></td>
            <td data-label="库存状态">{{ statusLabel(line.snapshot) }}<small v-if="current.changed_batch_ids?.includes(line.batch_id)" class="fabric-row-error">账面已变化</small></td>
            <td data-label="账面数量">{{ line.snapshot.quantity }} {{ safe(line.snapshot.unit) }}</td>
            <td v-if="editing" data-label="实盘数量"><Input v-model.trim="line.actual" inputmode="decimal" maxlength="32" :aria-label="`第 ${index + 1} 行实盘数量`" :disabled="busy || !!commandRetry" /></td>
            <td v-else data-label="实盘数量">{{ line.actual || '—' }}<span class="semi-count-mobile-label"> {{ safe(line.snapshot.unit) }}</span></td>
            <td data-label="差异">{{ difference(line.actual, line.snapshot) }}<span class="semi-count-mobile-label"> {{ safe(line.snapshot.unit) }}</span></td>
            <td v-if="editing" data-label="差异原因"><Input v-model.trim="line.reason" class="count-reason" maxlength="1000" :aria-label="`第 ${index + 1} 行差异原因`" :disabled="busy || !!commandRetry" /></td>
            <td v-else data-label="差异原因">{{ safe(line.reason) }}</td>
          </tr></tbody>
        </table>
      </div>
      <ol class="semi-setup-empty !px-0" aria-label="盘点办理记录">
        <li v-for="(event, index) in current.events" :key="index">{{ actionNames[event.action] }} · {{ safe(event.actor_name) }} · {{ formatBusinessDateTime(event.at) }}<template v-if="event.reason"> · {{ safe(event.reason) }}</template></li>
      </ol>
      <label v-if="editing && canCorrect" class="semi-setup-check flex items-center gap-2"><input v-model="confirmPosting" type="checkbox" :disabled="!!current.changed_batch_ids?.length || busy || !!commandRetry">已核对实盘数量、日期和差异原因</label>
      <label v-if="cancelReason !== undefined" class="block mt-3">取消原因<Input v-model.trim="cancelReason" aria-label="取消原因" :disabled="busy || !!commandRetry" /></label>
      <template v-if="editing || formError" #actions>
        <div class="semi-setup-dialog-actions">
          <p v-if="formError" class="fabric-row-error" role="alert">{{ safe(formError) }}</p>
          <Button v-if="commandRetry" :disabled="busy" @click="act(commandRetry.action)">用原内容重试</Button>
          <template v-else-if="editing">
            <Button v-if="canOperate" variant="ghost" :disabled="busy" @click="cancelReason === undefined ? cancelReason = '' : undefined">取消盘点</Button>
            <Button v-if="canOperate && cancelReason !== undefined" variant="outline" :disabled="!cancelReason || busy" @click="act('CANCEL')">确认取消</Button>
            <Button v-if="canOperate" variant="outline" :disabled="busy" @click="confirmRefresh">更新账面并重盘</Button>
            <Button v-if="canOperate" :variant="canCorrect ? 'outline' : 'default'" :disabled="busy || !current.business_date" @click="act('SAVE')">保存实盘草稿</Button>
            <Button v-if="canCorrect" :disabled="!confirmPosting || !current.business_date || !!current.changed_batch_ids?.length || busy" @click="act('POST')">确认过账</Button>
          </template>
        </div>
      </template>
    </WarehouseDetailDialog>
  </div>
</template>
