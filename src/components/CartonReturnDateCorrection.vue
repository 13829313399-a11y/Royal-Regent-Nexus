<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { formatBusinessDate } from '@/lib/dateTime'
import CartonReasonQuickPicks from './CartonReasonQuickPicks.vue'
import { CARTON_REASON_PRESETS } from '@/features/carton-procurement/reasonPresets'

export interface ReturnDateCorrectionSource {
  movementId: string
  documentNo: string
  returnDate: string
  postingDate: string
  revision: number
  fingerprint: string
}
const props = defineProps<{ source: ReturnDateCorrectionSource; busy?: boolean; disabled?: boolean; error?: string }>()
const emit = defineEmits<{ save: [{ return_date: string; reason: string }]; cancel: [] }>()
const nextDate = ref(''), reason = ref(''), localError = ref('')
const today = () => formatBusinessDate(new Date().toISOString())
const verifying = computed(() => !props.source.returnDate)
const oldMonth = computed(() => props.source.returnDate.slice(0, 7))
watch([() => props.source.movementId, () => props.source.revision, () => props.source.fingerprint], () => {
  nextDate.value = ''; reason.value = ''; localError.value = ''
}, { immediate: true })
function save() {
  if (props.busy || props.disabled) return
  localError.value = ''
  if (!/^\d{4}-\d{2}-\d{2}$/.test(nextDate.value) || nextDate.value > today() || nextDate.value === props.source.returnDate) {
    localError.value = verifying.value
      ? '请填写不晚于今天的实际退货日期。'
      : '请填写不晚于今天、与原记录不同的实际退货日期。'
    return
  }
  emit('save', { return_date: nextDate.value, reason: reason.value.trim() ? reason.value : '' })
}
</script>

<template>
  <form :aria-label="verifying ? '核实实际退货日期' : '更正已录实际退货日期'" class="space-y-3 rounded-xl border border-amber-200 bg-white p-4 text-xs" @submit.prevent="save">
    <div>
      <h3 class="font-semibold text-slate-900">{{ verifying ? '核实实际退货日期' : '更正实际退货日期' }} · {{ source.documentNo }}</h3>
      <p v-if="verifying" class="mt-2 text-slate-600">按原退货凭证填写实际交接日期。该日期用于确定供应商对账月份，库存流水继续显示原记账日期。原月与新月均须可办理。</p>
      <p v-else class="mt-2 text-slate-600">保存后按新日期归入对账月份，原库存记账、签收、贷项和回款凭证保留。原月与新月均须可办理。</p>
    </div>
    <div class="grid gap-3 sm:grid-cols-2">
      <p v-if="!verifying" class="rounded-lg bg-slate-50 p-3">原实际退货日期 <b class="tabular-nums">{{ source.returnDate }}</b><span class="mt-1 block text-slate-500">旧归属月份 {{ oldMonth }}</span></p>
      <p class="rounded-lg bg-slate-50 p-3">库存原记账日期 <b class="tabular-nums">{{ source.postingDate }}</b></p>
      <label class="block font-semibold">{{ verifying ? '实际退货日期' : '更正后的实际退货日期' }}<input v-model="nextDate" :disabled="busy || disabled" required type="date" :max="today()" :aria-label="verifying ? '实际退货日期' : '更正后的实际退货日期'" class="mt-1 block h-10 w-full rounded-lg border border-input bg-card px-3 font-normal"><span class="mt-1 block font-normal text-slate-500">{{ verifying ? '对账归属月份' : '新归属月份' }} {{ nextDate ? nextDate.slice(0, 7) : '待填写' }}</span></label>
      <div class="space-y-1">
        <label class="block font-semibold">{{ verifying ? '核实依据（选填）' : '更正原因（选填）' }}</label>
        <CartonReasonQuickPicks v-model="reason" :options="CARTON_REASON_PRESETS.returnDate" :disabled="busy || disabled" />
        <textarea v-model="reason" :disabled="busy || disabled" maxlength="2000" rows="2" :aria-label="verifying ? '实际退货日期核实依据' : '实际退货日期更正原因'" class="mt-1 block w-full rounded-lg border border-input bg-card px-3 py-2 font-normal" :placeholder="verifying ? '可点选常见理由或补充核实依据（选填）' : '可点选常见理由或说明原日期错误（选填）'" />
      </div>
    </div>
    <p v-if="error || localError" role="alert" class="text-red-700">{{ error || localError }}</p>
    <div class="flex flex-wrap gap-2"><Button :disabled="busy || disabled" size="sm">{{ busy ? '正在保存…' : verifying ? '保存核实日期' : '保存更正日期' }}</Button><Button type="button" variant="outline" size="sm" :disabled="busy" @click="emit('cancel')">返回</Button></div>
  </form>
</template>
