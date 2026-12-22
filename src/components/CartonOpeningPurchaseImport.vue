<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { downloadOpeningPurchaseTemplate, readOpeningPurchaseFile, type OpeningPurchaseResult } from '@/api/cartonOpeningPurchases'
import { downloadWorkbook } from '@/features/carton-procurement/useSupplierPurchaseDocuments'
import { getApiErrorMessage } from '@/lib/http'
import type { ProductionFactoryContextId } from '@/data/enterpriseMock'
import CartonOrderDetailDialog from './CartonOrderDetailDialog.vue'

const props = defineProps<{ factoryId: ProductionFactoryContextId; connected: boolean }>()
const emit = defineEmits<{ close: []; closeAutoFocus: [event: Event]; imported: [count: number, factory: ProductionFactoryContextId] }>()
const file = ref<File | null>(null)
const preview = ref<OpeningPurchaseResult | null>(null)
const error = ref('')
const pending = ref<'' | 'template' | 'preview' | 'confirm'>('')
const ready = computed(() => props.connected && !pending.value)
const canConfirm = computed(() => ready.value && !!preview.value?.fingerprint && preview.value.rows.length > 0 && !preview.value.errors.length)
let active = true
onBeforeUnmount(() => { active = false })

async function downloadTemplate() {
  if (!ready.value) return
  error.value = ''
  pending.value = 'template'
  try {
    const blob = await downloadOpeningPurchaseTemplate(props.factoryId)
    if (active) downloadWorkbook(blob, '在途采购期初模板.xlsx')
  } catch (cause) {
    if (active) error.value = getApiErrorMessage(cause)
  } finally {
    pending.value = ''
  }
}

function selectFile(event: Event) {
  const selected = (event.target as HTMLInputElement).files?.[0]
  if (!selected || !ready.value) return
  file.value = selected
  void submit(false)
}

async function submit(confirm: boolean) {
  if (!ready.value || !file.value || (confirm && !canConfirm.value)) return
  const factory = props.factoryId
  const fingerprint = confirm ? preview.value?.fingerprint : undefined
  if (!confirm) preview.value = null
  error.value = ''
  pending.value = confirm ? 'confirm' : 'preview'
  try {
    const result = await readOpeningPurchaseFile(factory, file.value, fingerprint)
    if (!active) return
    if (confirm && !result.errors.length) {
      emit('imported', result.imported_count ?? result.order_count, factory)
    } else {
      preview.value = result
    }
  } catch (cause) {
    if (active) error.value = getApiErrorMessage(cause)
  } finally {
    pending.value = ''
  }
}
</script>

<template>
  <CartonOrderDetailDialog title="在途采购期初导入" close-label="关闭在途采购期初导入"
    description="承接切账前已下单、尚未收齐的采购。切前已收仅作期初记录；剩余待收在到货时办理收料。"
    :busy="!!pending" @close="emit('close')" @close-auto-focus="emit('closeAutoFocus', $event)">
    <div class="flex flex-wrap items-end gap-3">
      <button type="button" :disabled="!ready" class="carton-workspace-button" @click="downloadTemplate">
        {{ pending === 'template' ? '下载中…' : '下载在途采购期初模板' }}
      </button>
      <label class="grid gap-1 text-xs font-semibold">选择已填写的期初文件
        <input type="file" accept=".xlsx" :disabled="!ready" class="max-w-full rounded-lg border p-2 text-xs" @change="selectFile">
      </label>
      <button v-if="file" type="button" :disabled="!ready" class="carton-workspace-button" @click="submit(false)">重新预览</button>
    </div>
    <p v-if="pending === 'preview'" role="status" class="text-sm">正在核对期初文件…</p>
    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>
    <template v-if="preview">
      <ul v-if="preview.errors.length" role="alert" aria-label="导入错误" class="list-disc space-y-1 pl-5 text-sm text-red-700">
        <li v-for="(message, index) in preview.errors" :key="index">{{ message }}</li>
      </ul>
      <ul v-if="preview.warnings.length" aria-label="导入提醒" class="list-disc space-y-1 pl-5 text-sm text-amber-800">
        <li v-for="(message, index) in preview.warnings" :key="index">{{ message }}</li>
      </ul>
      <p role="status" class="text-sm font-semibold"><span v-if="preview.cutoff_date">切账日 {{ preview.cutoff_date }} · </span>共 {{ preview.order_count }} 张原采购单，{{ preview.rows.length }} 行纸品明细</p>
      <div v-if="preview.rows.length" class="max-h-[44vh] overflow-auto rounded-lg border">
        <table aria-label="在途采购期初预览" class="w-full min-w-max text-left text-xs">
          <thead class="sticky top-0 bg-slate-50"><tr>
            <th class="px-3 py-2">原采购单号</th><th class="px-3 py-2">客户 / 合同</th><th class="px-3 py-2">货号 / 纸品</th>
            <th class="px-3 py-2 text-right">原订数量</th><th class="px-3 py-2 text-right">切前已收</th><th class="px-3 py-2 text-right">剩余待收</th>
            <th class="px-3 py-2">单位</th><th class="px-3 py-2 text-right">单价</th><th class="px-3 py-2">交期</th>
          </tr></thead>
          <tbody class="divide-y"><tr v-for="(row, index) in preview.rows" :key="index">
            <td class="px-3 py-2">{{ row.order_no }}</td><td class="px-3 py-2">{{ row.customer_code || '—' }} / {{ row.contract_no || '—' }}</td>
            <td class="px-3 py-2">{{ row.item_no }} / {{ row.packaging_type }}<div class="text-xs text-slate-600">{{ row.paper_quality }} {{ row.specification }} {{ row.dimension_unit }}</div></td><td class="px-3 py-2 text-right tabular-nums">{{ row.ordered_quantity }}</td>
            <td class="px-3 py-2 text-right tabular-nums">{{ row.received_quantity }}</td><td class="px-3 py-2 text-right font-semibold tabular-nums">{{ row.remaining_quantity }}</td>
            <td class="px-3 py-2">{{ row.unit }}</td><td class="px-3 py-2 text-right tabular-nums">{{ row.unit_price ?? '—' }} {{ row.currency }}</td><td class="px-3 py-2">{{ row.due_date || '—' }}</td>
          </tr></tbody>
        </table>
      </div>
    </template>
    <template #footer>
      <button type="button" :disabled="!canConfirm" class="carton-workspace-button carton-button-primary" @click="submit(true)">
        {{ pending === 'confirm' ? '正在导入…' : '确认导入在途采购' }}
      </button>
    </template>
  </CartonOrderDetailDialog>
</template>
