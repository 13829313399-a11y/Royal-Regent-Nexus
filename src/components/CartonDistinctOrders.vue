<script setup lang="ts">
import { ref } from 'vue'
import type { ScheduleSummaryRow } from '@/features/carton-procurement/scheduleSummary'
import { http, getApiErrorMessage } from '@/lib/http'
import CartonOrderDetailDialog from './CartonOrderDetailDialog.vue'

const props = defineProps<{ row: ScheduleSummaryRow }>()
const emit = defineEmits<{ close: []; saved: [message: string] }>()
const reason = ref('')
const busy = ref(false)
const error = ref('')
async function confirmSeparate() {
  const { factory_id, batch_id, source_sheet, source_row, distinct } = props.row
  if (!distinct || busy.value || reason.value.trim().length < 2) return
  busy.value = true
  try {
    await http.post('/carton-procurement/schedule-summary/distinct', {
      factory_id, batch_id, source_sheet, source_row, token: distinct.token, reason: reason.value.trim(),
    })
    emit('saved', '已确认两笔独立需求。原采购单保留，未自动下单。')
  } catch (e) { error.value = getApiErrorMessage(e) }
  finally { busy.value = false }
}
</script>

<template>
  <CartonOrderDetailDialog compact title="核对两张 SO" :busy="busy"
    :description="[row.customer_name, row.contract_no, row.item_no].join(' · ')" close-label="关闭核对" @close="emit('close')">
    <div class="space-y-3 text-sm text-slate-800">
      <div v-for="line in row.distinct?.rows" :key="line.source_reference" class="break-words rounded-lg border border-slate-200 p-3">
        <strong>SO {{ line.source_reference }} · PO {{ line.customer_po }}</strong>
        <p>{{ line.quantity }} 件 · 装箱 {{ line.carton_rule || '待核' }} · 交期 {{ line.customer_due_date || '待核' }}</p>
        <p class="text-xs text-slate-600">{{ line.source_sheet }} 第 {{ line.source_row }} 行</p>
      </div>
      <p>只有已核实两张都要做，才可分别安排采购。如果是换号或还不确定，请保持暂停并核对原表。</p>
      <label class="block">核实依据
        <textarea v-model="reason" class="mt-1 w-full rounded-lg border border-slate-300 p-2" maxlength="300" rows="2" />
      </label>
      <p v-if="error" role="alert" class="text-rose-700">{{ error }}</p>
    </div>
    <template #footer>
      <button class="carton-workspace-button" :disabled="busy" @click="emit('close')">保持暂停</button>
      <button class="carton-workspace-button carton-button-primary" :disabled="busy || reason.trim().length < 2"
        @click="confirmSeparate">确认两笔独立需求</button>
    </template>
  </CartonOrderDetailDialog>
</template>
