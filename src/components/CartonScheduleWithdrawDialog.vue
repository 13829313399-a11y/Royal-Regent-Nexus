<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import { cartonProcurementApi, type CartonImportBatchResponse, type ScheduleWithdrawPreview } from '@/api/cartonProcurement'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string; batch: CartonImportBatchResponse }>()
const emit = defineEmits<{ close: []; complete: [batch: CartonImportBatchResponse]; pending: [value: boolean] }>()
const preview = shallowRef<ScheduleWithdrawPreview>()
const error = ref('')
const loading = ref(false)
const busy = ref(false)
const confirmed = ref(false)
const reason = ref('')
const requestId = ref('')
let reader: AbortController | undefined
let disposed = false
const reasonLength = computed(() => [...reason.value.trim()].length)
const opener = typeof document !== 'undefined' ? document.activeElement : null
const canSubmit = computed(() => !busy.value && !loading.value && !!preview.value?.preview_fingerprint
  && !preview.value.blockers.length && confirmed.value && reasonLength.value >= 4 && reasonLength.value <= 500)
const sections = computed(() => [
  { title: '将消失的独有有效行', count: preview.value?.unique_count, rows: preview.value?.unique_rows },
  { title: '将回浮的更早批次行', count: preview.value?.resurfaced_count, rows: preview.value?.resurfaced_rows },
  { title: '将换位的当前代表行', count: preview.value?.replacement_count, rows: preview.value?.replacement_rows },
])

async function load() {
  reader?.abort()
  const controller = new AbortController()
  reader = controller
  loading.value = true
  preview.value = undefined
  confirmed.value = false
  requestId.value = ''
  error.value = ''
  try {
    const result = await cartonProcurementApi.previewScheduleWithdrawal(props.factoryId, props.batch.id, controller.signal)
    if (!controller.signal.aborted) preview.value = result
  } catch (cause) {
    if (!controller.signal.aborted) error.value = getApiErrorMessage(cause)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

async function submit() {
  const fingerprint = preview.value?.preview_fingerprint
  if (!canSubmit.value || !fingerprint) return
  busy.value = true
  emit('pending', true)
  requestId.value ||= crypto.randomUUID()
  error.value = ''
  try {
    const result = await cartonProcurementApi.undoScheduleImport(props.factoryId, props.batch.id, reason.value.trim(),
      { preview_fingerprint: fingerprint, confirmed: true, request_id: requestId.value })
    if (!disposed) emit('complete', result)
  } catch (cause) {
    if (!disposed) error.value = getApiErrorMessage(cause)
  } finally {
    busy.value = false
    if (!disposed) emit('pending', false)
  }
}

watch(() => [props.factoryId, props.batch.id], load, { immediate: true })
watch(reason, () => { requestId.value = '' })
onBeforeUnmount(() => {
  disposed = true
  reader?.abort()
  if (busy.value) emit('pending', false)
  void nextTick(() => {
    if (!(opener instanceof HTMLElement)) return
    if (opener.isConnected) opener.focus()
  })
})
</script>

<template>
  <CartonOrderDetailDialog compact title="预演退回周排期" :description="batch.original_filename" close-label="关闭退回预演" :busy="busy" @close="emit('close')">
    <p v-if="loading" role="status" class="text-sm text-slate-600">正在核查下游并重算排期…</p>
    <p v-if="error" role="alert" class="rounded-lg bg-rose-50 p-3 text-sm text-rose-900">
      {{ error }} <button type="button" class="ml-2 font-semibold underline" :disabled="busy" @click="load">重新预演</button>
    </p>
    <div v-if="preview?.blockers.length" class="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
      <strong>禁止退回</strong>
      <ul class="mt-1 list-disc pl-5"><li v-for="blocker in preview.blockers" :key="blocker">{{ blocker }}</li></ul>
    </div>
    <form v-else-if="preview?.preview_fingerprint" id="schedule-withdraw-confirmation" class="space-y-4" @submit.prevent="submit">
      <section aria-label="退回影响" class="rounded-xl border border-rose-200 bg-rose-50 p-4 text-rose-950">
        <p class="font-semibold">本次退回会移除 {{ preview.unique_count }} 条独有有效行</p>
        <p class="mt-1 text-sm">回浮 {{ preview.resurfaced_count }} 行 · 代表换位 {{ preview.replacement_count }} 行 · 汇总净变化 {{ preview.net_difference }} 行 · 关闭自动异常 {{ preview.automatic_exceptions }} 项</p>
      </section>
      <div v-for="section in sections" :key="section.title" class="rounded-lg border border-slate-200 p-3 text-sm">
        <h3 class="font-semibold">{{ section.title }}（{{ section.count ?? 0 }}）</h3>
        <ul v-if="section.rows?.length" class="mt-1 divide-y divide-slate-100">
          <li v-for="row in section.rows" :key="[row.batch_id, row.source_sheet, row.source_row].join('/')" class="break-all py-2 text-slate-700">
            {{ row.contract_no || '无合同号' }} · {{ row.item_no || '无货号' }} · 数量 {{ row.quantity ?? '—' }}<br>
            {{ row.filename }} · {{ row.source_sheet }} · 第 {{ row.source_row }} 行
            <span v-if="row.replacement" class="block text-teal-800">
              回浮来源：{{ row.replacement.filename }} · {{ row.replacement.source_sheet }} · 第 {{ row.replacement.source_row }} 行
            </span>
          </li>
        </ul>
        <p v-else class="mt-1 text-slate-600">无</p>
        <p v-if="(section.count ?? 0) > (section.rows?.length ?? 0)" class="text-xs text-slate-500">明细预览仅展示前 {{ section.rows?.length }} 项。</p>
      </div>
      <fieldset :disabled="busy" class="space-y-3">
        <label class="flex items-start gap-2 rounded-lg bg-rose-50 p-3 text-sm font-medium text-rose-950">
          <input v-model="confirmed" required type="checkbox" class="mt-0.5 accent-rose-700">
          我已逐项核对预演，确认按此影响退回。
        </label>
        <div class="text-sm">
          <label for="schedule-withdraw-reason" class="font-medium text-slate-800">退回原因</label>
          <span id="schedule-withdraw-reason-length" class="ml-2 text-xs text-slate-600">4–500 字</span>
          <textarea id="schedule-withdraw-reason" v-model="reason" required maxlength="1000" rows="3" aria-describedby="schedule-withdraw-reason-length"
            class="mt-1 block w-full rounded-lg border border-slate-300 p-3" />
        </div>
      </fieldset>
    </form>
    <template #footer>
      <button form="schedule-withdraw-confirmation" type="submit" class="h-9 rounded-lg bg-rose-800 px-4 text-xs font-semibold text-white disabled:opacity-40" :disabled="!canSubmit">
        {{ busy ? '正在退回…' : '确认退回' }}
      </button>
    </template>
  </CartonOrderDetailDialog>
</template>
