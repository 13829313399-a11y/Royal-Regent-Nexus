<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import type { ScheduleSummaryRow } from '@/features/carton-procurement/scheduleSummary'
import { http, getApiErrorMessage } from '@/lib/http'
import CartonOrderDetailDialog from './CartonOrderDetailDialog.vue'

const props = defineProps<{ row: ScheduleSummaryRow }>()
const emit = defineEmits<{ close: []; saved: [message: string] }>()
const pending = computed(() => props.row.correction)
const reviewing = computed(() => !!pending.value?.request_id)
const fields = [
  { key: 'quantity', title: '订单数量（件）', type: 'number' },
  { key: 'carton_rule', title: '装箱（内 / 外）', type: 'text' },
  { key: 'inspection_window', title: '验货期', type: 'date' },
  { key: 'customer_due_date', title: '走货期', type: 'date' },
] as const
const values = reactive<Record<string, string | number>>({})
const reason = ref('')
const cancel = ref(false)
const busy = ref(false)
const error = ref('')
const requestId = crypto.randomUUID()
const actions = { REQUEST: '已申请纠错，本行暂停办理，等待本厂主管审核。', APPROVE: '纠错已生效，请核对相关采购单及到货情况。',
  REJECT: '已退回申请，原排期保留。', WITHDRAW: '已撤回申请，原排期保留。' }
async function submit(action: keyof typeof actions) {
  if (busy.value) return
  error.value = ''
  if (reason.value.trim().length < 2) { error.value = '请填写至少两个字的原因。'; return }
  const patch: Record<string, string | number> = {}
  if (action === 'REQUEST' && !cancel.value) {
    for (const { key } of fields) {
      const value = String(values[key] ?? '').trim()
      if (value && value !== String(props.row[key] ?? '')) patch[key] = key === 'quantity' ? Number(value) : value
    }
    if (!Object.keys(patch).length) { error.value = '请填写需要更正的内容。'; return }
  }
  busy.value = true
  const { factory_id, batch_id, source_sheet, source_row } = props.row
  try {
    await http.post('/carton-procurement/schedule-corrections', {
      factory_id, batch_id, source_sheet, source_row, request_id: pending.value?.request_id || requestId,
      action, reason: reason.value.trim(), cancel: cancel.value, ...patch,
    })
    emit('saved', actions[action])
  } catch (e) { error.value = getApiErrorMessage(e) }
  finally { busy.value = false }
}
</script>

<template>
  <CartonOrderDetailDialog compact :title="reviewing ? '核对单行纠错' : '申请单行纠错'" :busy="busy"
    :description="[row.customer_name, row.contract_no, row.item_no].join(' · ')" close-label="关闭单行纠错" @close="emit('close')">
    <div class="space-y-3 text-sm text-slate-800">
      <p class="break-all text-xs text-slate-600">{{ row.filename }} · {{ row.source_sheet }} 第 {{ row.source_row }} 行</p>
      <p v-if="reviewing" class="rounded-lg bg-amber-50 p-3 text-amber-900">申请原因 · {{ pending?.reason }}</p>
      <label v-else class="flex items-center gap-2"><input v-model="cancel" type="checkbox" />撤掉这条误录需求</label>
      <p v-if="cancel || pending?.changes?.schedule_section === 'CANCELLED'" class="text-rose-700">审核后撤掉本行需求，保留原始记录。已办采购需另行核对。</p>
      <div v-else class="grid grid-cols-[1fr_1fr_minmax(0,1.4fr)] items-center gap-2">
        <span>项目</span><span>当前</span><span>{{ reviewing ? '申请改为' : '改为（留空不改）' }}</span>
        <template v-for="field in fields" :key="field.key">
          <span class="text-xs">{{ field.title }}</span>
          <span class="break-words tabular-nums">{{ row[field.key] || '—' }}</span>
          <span v-if="reviewing" class="font-semibold text-teal-800">{{ pending?.changes?.[field.key] ?? '不变' }}</span>
          <input v-else v-model="values[field.key]" :aria-label="'更正' + field.title" :type="field.type" :min="field.type === 'number' ? 1 : undefined"
            class="min-w-0 rounded-md border border-slate-300 bg-white px-2 py-2 text-xs" />
        </template>
      </div>
      <p class="text-xs leading-5 text-slate-600">只暂停当前行。合同、货号或客户有误，请先撤掉误录需求，再补导正确行。已发给东康的采购单、收料和库存均保留，按原单单独办理。</p>
      <label v-if="!reviewing || pending?.can_review || pending?.can_withdraw" class="block text-xs">
        {{ reviewing ? '处理说明' : '纠错原因' }}
        <textarea v-model="reason" class="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm" maxlength="300" rows="2" />
      </label>
      <p v-if="error" role="alert" class="text-sm text-rose-700">{{ error }}</p>
    </div>
    <template #footer>
      <button v-if="!reviewing" class="carton-workspace-button carton-button-primary" :disabled="busy" @click="submit('REQUEST')">提交主管审核</button>
      <button v-else-if="pending?.can_withdraw" class="carton-workspace-button" :disabled="busy" @click="submit('WITHDRAW')">撤回申请</button>
      <template v-if="reviewing && pending?.can_review">
        <button class="carton-workspace-button" :disabled="busy" @click="submit('REJECT')">退回申请</button>
        <button class="carton-workspace-button carton-button-primary" :disabled="busy" @click="submit('APPROVE')">确认更正</button>
      </template>
    </template>
  </CartonOrderDetailDialog>
</template>
