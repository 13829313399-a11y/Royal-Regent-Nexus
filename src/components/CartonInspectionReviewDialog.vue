<script lang="ts">
import type { CartonScheduleDecision } from '@/api/cartonProcurement'

export interface CartonReviewDialogRow {
  id: string
  batchId?: string
  identity: string
  sourceSheet: string
  sourceRow: number
  reference: string
  itemNo: string
  orderNo: string
  decision: CartonScheduleDecision
  canAdjust: boolean
  canRush: boolean
}
</script>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watchEffect } from 'vue'
import axios from 'axios'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import { Button } from '@/components/ui/button'
import { cartonProcurementApi, type CartonScheduleReviewItem } from '@/api/cartonProcurement'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string; batchId?: string; rows: CartonReviewDialogRow[] }>()
const emit = defineEmits<{ close: []; done: [message: string, completedIds: string[]] }>()
const entries = ref(props.rows.map(row => ({
  row, decision: row.decision, changePlan: false, plan: row.decision.inspection_review?.planned_arrival || '', rush: false,
})))
const permitted = computed(() => new Map(props.rows.map(row => [row.id, row])))
const inactiveIds = new Set<string>()
const busy = ref(false)
const mustRefresh = ref(entries.value.some(entry => !entry.decision.review_fingerprint))
const error = ref(mustRefresh.value ? '请读取最新排期，再核对字段变化。' : '')
let active = true
onBeforeUnmount(() => { active = false })

type Entry = (typeof entries.value)[number]
function batchFor(row: CartonReviewDialogRow) {
  return row.batchId || props.batchId || row.decision.batch_id
}

function canRushOrder(entry: Entry) {
  const review = entry.decision.inspection_review
  return Boolean(review && (review.late_days ?? 0) > 0 && review.remaining_lines.length)
}

watchEffect(() => {
  for (const entry of entries.value) {
    const rights = permitted.value.get(entry.row.id)
    if (!rights?.canAdjust || !entry.decision.inspection_review) entry.changePlan = false
    if (!rights?.canRush || entry.decision.inspection_review?.rush || !canRushOrder(entry)) entry.rush = false
  }
})

function displayValue(field: string, value: string | null) {
  if (!value) return '未填'
  if (field !== '数量' || !/^\d+(\.\d+)?$/.test(value)) return value
  const [whole, fraction] = value.split('.')
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (fraction ? '.' + fraction : '')
}

async function recheck() {
  if (busy.value) return
  busy.value = true
  try {
    const batches = [...new Set(entries.value.map(entry => batchFor(entry.row)))]
    const fresh = new Map(await Promise.all(batches.map(async batch =>
      [batch, await cartonProcurementApi.scheduleEvidence(props.factoryId, batch)] as const)))
    if (!active) return
    const pending: Entry[] = []
    const resolved: string[] = []
    for (const entry of entries.value) {
      const batch = batchFor(entry.row)
      const decision = fresh.get(batch)?.marks[entry.row.identity]?.decision
      if (!decision || decision.batch_id !== batch || decision.order_id !== entry.decision.order_id) {
        emit('done', '排期批次或关联订单已变化，请从列表重新选择。', [...inactiveIds])
        return
      }
      if (!decision.changes.length) {
        resolved.push(entry.row.id)
        continue
      }
      if (!decision.review_fingerprint) {
        error.value = '尚未取得最新核对依据，请刷新列表后重试。'
        return
      }
      const newPlan = decision.inspection_review?.planned_arrival || ''
      entry.decision = decision
      if (!entry.changePlan || entry.plan === newPlan) {
        entry.changePlan = false
        entry.plan = newPlan
      }
      pending.push(entry)
    }
    for (const id of resolved) inactiveIds.add(id)
    if (!pending.length) {
      emit('done', '所选排期已无待核对变化。', [...inactiveIds])
      return
    }
    entries.value = pending
    mustRefresh.value = false
    error.value = '已更新排期和到货情况，请核对后再保存。'
  } catch (cause) {
    if (active) error.value = getApiErrorMessage(cause)
  } finally {
    if (active) busy.value = false
  }
}

async function save() {
  if (busy.value || mustRefresh.value || !entries.value.length) return
  const items: CartonScheduleReviewItem[] = []
  for (const entry of entries.value) {
    const { row, decision } = entry
    if (!decision.review_fingerprint || !permitted.value.has(row.id)) {
      mustRefresh.value = true
      error.value = '排期或办理权限已变化，请重新核对。'
      return
    }
    const item: CartonScheduleReviewItem = {
      batch_id: batchFor(row), source_sheet: row.sourceSheet, source_row: row.sourceRow, expected_fingerprint: decision.review_fingerprint,
    }
    const review = decision.inspection_review
    if (review) {
      const action: NonNullable<CartonScheduleReviewItem['inspection_action']> = {
        order_no: review.order_no, expected_revision: review.order_revision, expected_fingerprint: review.fingerprint,
      }
      if (entry.changePlan && permitted.value.get(row.id)?.canAdjust) {
        if (!entry.plan || entry.plan === review.planned_arrival) {
          error.value = `${row.reference} 请填写新的计划交期，或选择保留原计划。`
          return
        }
        action.planned_arrival = entry.plan
      }
      if (entry.rush && !review.rush && canRushOrder(entry) && permitted.value.get(row.id)?.canRush) action.mark_rush = true
      item.inspection_action = action
    }
    items.push(item)
  }
  busy.value = true
  error.value = ''
  try {
    await cartonProcurementApi.reviewScheduleChanges(props.factoryId, items)
    if (active) {
      const changed = items.filter(item => item.inspection_action?.planned_arrival).length
      const rushed = items.filter(item => item.inspection_action?.mark_rush).length
      const message = [`已核对 ${items.length} 条排期`, changed && `已调整 ${changed} 条计划交期`, rushed && `已标为急单 ${rushed} 条`].filter(Boolean).join('，')
      emit('done', message + '。', [...inactiveIds, ...entries.value.map(entry => entry.row.id)])
    }
  } catch (cause) {
    if (!active) return
    const status = axios.isAxiosError(cause) ? cause.response?.status : undefined
    mustRefresh.value = status !== 422
    error.value = mustRefresh.value ? `${getApiErrorMessage(cause)}。请重新核对当前状态。` : getApiErrorMessage(cause)
  } finally {
    if (active) busy.value = false
  }
}
</script>

<template>
  <CartonOrderDetailDialog compact title="核对排期变更" :description="`本次核对 ${entries.length} 条排期`" close-label="关闭排期核对" :busy="busy" @close="emit('close')">
    <ol class="divide-y divide-border text-sm">
      <li v-for="(entry, index) in entries" :key="entry.row.id" class="space-y-3 py-4 first:pt-0 last:pb-0">
        <header class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <h3 class="break-all font-bold text-foreground">{{ entry.row.reference }} <span class="font-normal text-muted-foreground">· {{ entry.row.itemNo }}</span></h3>
          <span v-if="entry.row.orderNo" class="break-all text-xs text-muted-foreground">{{ entry.row.orderNo }}</span>
        </header>
        <dl class="divide-y divide-border/60 rounded-lg bg-muted/40 px-3">
          <div v-for="field in entry.decision.review_fields" :key="field.field" class="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-2">
            <dt class="min-w-16 text-xs text-muted-foreground">{{ field.field }}</dt>
            <dd class="min-w-0 break-words tabular-nums"><span class="sr-only">原值 </span>{{ displayValue(field.field, field.before) }} <span aria-hidden="true" class="mx-1 text-muted-foreground">→</span> <strong><span class="sr-only">新值 </span>{{ displayValue(field.field, field.after) }}</strong></dd>
          </div>
        </dl>
        <p v-if="entry.decision.changes.includes('数量')" class="text-xs text-muted-foreground">核对后保留原采购数量。需要改量时，请在订单中办理改单。</p>
        <template v-if="entry.decision.inspection_review">
          <dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
            <dt class="text-muted-foreground">最迟到仓日</dt><dd class="font-semibold">{{ entry.decision.inspection_review.required_arrival }}</dd>
            <dt class="text-muted-foreground">原定到仓日</dt><dd>{{ entry.decision.inspection_review.planned_arrival || '待确认' }}</dd>
            <dt class="text-muted-foreground">待收纸品</dt><dd class="min-w-0 break-words"><span v-if="!entry.decision.inspection_review.remaining_lines.length">待核实</span><span v-for="(line, lineIndex) in entry.decision.inspection_review.remaining_lines" :key="lineIndex">{{ lineIndex ? '、' : '' }}{{ line.packaging_type }} {{ line.remaining_quantity }} {{ line.unit }}</span></dd>
          </dl>
          <p v-if="(entry.decision.inspection_review.late_days ?? 0) > 0" class="font-semibold text-amber-800">按原定到仓日会晚 {{ entry.decision.inspection_review.late_days }} 天。</p>
          <p v-else-if="!entry.decision.inspection_review.planned_arrival" class="text-amber-800">请向供应商确认剩余纸品的到仓日。</p>
          <p v-else class="text-teal-800">按原定到仓日可以赶上。</p>
          <fieldset v-if="permitted.get(entry.row.id)?.canAdjust" :disabled="busy || mustRefresh" class="space-y-2">
            <legend class="mb-1 font-semibold">是否修改计划交期？</legend>
            <label class="mr-4 inline-flex items-center gap-2"><input v-model="entry.changePlan" type="radio" :name="`inspection-plan-${index}`" :value="false">保留原计划</label>
            <label class="inline-flex items-center gap-2"><input v-model="entry.changePlan" type="radio" :name="`inspection-plan-${index}`" :value="true">修改计划交期</label>
            <label v-if="entry.changePlan" class="block text-xs">新的计划交期<input v-model="entry.plan" type="date" class="ml-2 rounded-md border border-input px-3 py-1.5"></label>
            <p v-if="entry.changePlan" class="text-xs text-muted-foreground">已发给供应商的采购单会按原改单流程生成交期变更版本。</p>
          </fieldset>
          <p v-else class="text-xs text-muted-foreground">需要调整计划交期时，请由有改单权限的同事办理。</p>
          <fieldset v-if="canRushOrder(entry)" :disabled="busy || mustRefresh" class="space-y-2">
            <legend class="mb-1 font-semibold">是否标为急单？</legend>
            <p v-if="entry.decision.inspection_review.rush" class="text-xs">本单已标为急单。</p>
            <label v-else-if="permitted.get(entry.row.id)?.canRush" class="inline-flex items-center gap-2"><input v-model="entry.rush" type="checkbox">标为急单，提醒供应商优先处理</label>
            <p v-else class="text-xs text-muted-foreground">请由有订单维护权限的同事办理催货。</p>
          </fieldset>
        </template>
      </li>
    </ol>
    <p v-if="error" role="alert" class="text-sm text-amber-800">{{ error }}</p>
    <template #footer>
      <Button v-if="mustRefresh" type="button" :disabled="busy" @click="recheck">重新核对当前状态</Button>
      <Button v-else type="button" :disabled="busy" @click="save">{{ busy ? '保存中…' : '保存核对结果' }}</Button>
    </template>
  </CartonOrderDetailDialog>
</template>
