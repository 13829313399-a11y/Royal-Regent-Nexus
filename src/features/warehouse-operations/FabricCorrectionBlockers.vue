<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { Button } from '@/components/ui/button'
import type { FabricCorrectionCheck, WarehouseDocument } from '@/api/warehouseOperations'
import { subcontractOrderLink } from '@/api/fabricSubcontract'
import { cuttingDestination } from '@/features/cutting-operations/location'
import { fabricQuantity, fabricReference } from './fabricDisplay'
import { fabricRollStock } from './fabricRollIssue'

const props = defineProps<{
  check?: FabricCorrectionCheck
  documents: WarehouseDocument[]
  original: WarehouseDocument
  cuttingLine?: string
  loading: boolean
  error: string
  busy: boolean
}>()
defineEmits<{ view: [row: WarehouseDocument]; refresh: [] }>()

function destination(row: WarehouseDocument) {
  const data = row.data
  if (row.kind === 'ISSUE' && data.issue_destination === 'INDONESIA') return '印尼'
  if (['TRANSFER', 'RETURN', 'SUPPLIER_REPLACEMENT', 'LOCATION_BIND'].includes(row.kind)) return data.location
  if (['ISSUE', 'SUPPLIER_RETURN', 'SUB_REWORK'].includes(row.kind)) return data.counterparty
  return ''
}

function link(row: WarehouseDocument) {
  const data = row.data
  if (data.subcontract_order_id) return { label: '查看委外单', to: subcontractOrderLink(data.subcontract_order_id, row.id) }
  if (row.kind === 'CUTTING_RECEIPT' && props.cuttingLine)
    return { label: '查看裁床签收', to: cuttingDestination(props.cuttingLine, row.business_date.slice(0, 7), 'materials', 'warehouse', row.id) }
  if (row.kind === 'STOCKTAKE' && data.stocktake_id)
    return { label: '查看盘点单', to: { path: '/modules/pmc-warehouse/fabric-warehouse/inventory',
      query: { factory: 'huakang-c', view: 'stocktake', count: data.stocktake_id } } }
  if (['FABRIC_STOCK_POLICY', 'QUALITY'].includes(row.kind) && data.batch_id)
    return { label: '查看批次', to: fabricRollStock(data.batch_id) }
}

const lines = computed(() => {
  const records = new Map(props.documents.map(row => [row.id, row]))
  return props.check?.blockers.map(item => {
    const row = records.get(item.movement_id)
    const unit = row?.data.unit || row?.batch_snapshot?.unit || props.original.data.unit || props.original.batch_snapshot?.unit
    const quantity = row && ['ISSUE', 'TRANSFER', 'RETURN', 'SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT',
      'CUTTING_RECEIPT', 'STOCKTAKE', 'SUB_REWORK'].includes(row.kind) ? fabricQuantity(row.data.quantity) : ''
    const canView = row && ['ISSUE', 'TRANSFER', 'RETURN', 'SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT',
      'STOCKTAKE', 'LOCATION_BIND', 'SUB_REWORK'].includes(row.kind)
    return { ...item, row, unit, quantity, canView, destination: row && destination(row), link: row && link(row) }
  })
})
</script>

<template>
  <p v-if="loading" role="status" class="fabric-message">正在核对原单和后续记录…</p>
  <section v-else class="correction-blockers" aria-label="冲销受阻">
    <p role="alert">{{ check?.reason || error || '未取得原单核对结果，请重新核对。' }}</p>
    <ul v-if="lines?.length">
      <li v-for="line in lines" :key="line.movement_id">
        <div>
          <strong>{{ line.name }}<template v-if="line.quantity"> {{ line.row?.kind === 'STOCKTAKE' ? '差异 ' : '' }}{{ line.quantity }} {{ line.unit }}</template></strong>
          <span v-if="line.destination"> · {{ line.destination }}</span>
          <span v-if="line.row?.kind === 'ISSUE' && Number(line.row.returned_quantity) > 0">（已退 {{ fabricQuantity(line.row.returned_quantity) }} {{ line.unit }}）</span>
          <small v-if="line.row">{{ line.row.business_date }} · {{ fabricReference(line.row.data.source_no) || '未填纸单号' }} · 凭证 {{ line.row.id }}</small>
          <small v-else>凭证 {{ line.movement_id }} · 暂无法读取，请重新核对。</small>
          <p>{{ line.hint }}</p>
        </div>
        <Button v-if="line.link && !busy" as-child variant="outline" size="sm">
          <RouterLink :to="line.link.to">{{ line.link.label }}</RouterLink>
        </Button>
        <Button v-else-if="line.canView && line.row" type="button" variant="outline" size="sm" :disabled="busy"
          @click="line.row && $emit('view', line.row)">查看{{ line.name }}</Button>
      </li>
    </ul>
    <Button type="button" variant="outline" :disabled="busy" @click="$emit('refresh')">重新核对</Button>
  </section>
</template>

<style scoped>
.correction-blockers { padding: 14px; border: 1px solid var(--destructive); border-radius: 8px; overflow-wrap: anywhere; font-size: 14px; line-height: 1.6; }
.correction-blockers > p { color: var(--destructive); font-weight: 600; }
.correction-blockers ul { padding: 0; list-style: none; margin: 8px 0 0; }
.correction-blockers li { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; padding: 12px 0; border-top: 1px solid var(--border); }
.correction-blockers li > div { flex: 1 1 24rem; min-width: 0; font-variant-numeric: tabular-nums; }
.correction-blockers small { display: block; color: var(--muted-foreground); font-size: 13px; }
.correction-blockers > button { margin-top: 10px; }
</style>
