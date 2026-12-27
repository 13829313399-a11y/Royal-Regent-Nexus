<script setup lang="ts">
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { remaining, semiHandoffActions, semiOperationLabel } from './operations'
import { semiDocumentProduct, semiVoucher } from './semiPresentation'

const props = defineProps<{
  rows: WarehouseDocument[]
  related?: WarehouseDocument[]
  canReturn: boolean
  busy: boolean
}>()
const recordsById = computed(() => new Map([...(props.related || []), ...props.rows].map((r) => [r.id, r])))
const related = (id?: string) => (id ? recordsById.value.get(id) : undefined)
function refText(row?: WarehouseDocument) {
  if (!row) return '见详情'
  return [semiVoucher(row.data.source_no) || '未另填纸凭证', row.data.source_line && '行 ' + row.data.source_line]
    .filter(Boolean)
    .join(' · ')
}
function sourceNumber(row: WarehouseDocument) {
  const paper = semiVoucher(row.data.source_no)
  return paper && row.data.source_line ? paper + ' / ' + row.data.source_line : paper || '未另填纸凭证'
}
function actual(row: WarehouseDocument) {
  return row.kind === 'CORRECTION' ? related(row.data.original_id) || row : row
}
function direction(row: WarehouseDocument) {
  const origin = actual(row),
    data = origin.data,
    kind = origin.kind
  const location = origin.batch_snapshot?.location_label || origin.batch_snapshot?.location || data.location
  if (['STOCKTAKE', 'STOCK_HOLD', 'STOCK_RELEASE', 'QUALITY'].includes(kind)) return [location, '']
  const outgoing = [
    'TRANSFER',
    'ISSUE',
    'PROCESS_SEND',
    'PACK_SEND',
    'REWORK_SEND',
    'DEFECT_SCRAP',
    'DEFECT_TO_NORMAL',
  ].includes(kind)
  const incoming = [
    'TRANSFER',
    'RECEIPT',
    'RETURN',
    'PROCESS_RETURN',
    'PROCESS_LATE_RETURN',
    'DEFECT_RETURN',
    'REWORK_RETURN',
    'OPENING',
    'DEFECT_TO_NORMAL',
  ].includes(kind)
  const from = outgoing ? location : '',
    to = incoming ? data.location : ''
  return row.kind === 'CORRECTION' ? [to, from] : [from, to]
}
defineEmits<{ detail: [row: WarehouseDocument]; return: [row: WarehouseDocument] }>()
function inventoryEffect(row: WarehouseDocument) {
  const unit = row.data.unit || row.batch_snapshot?.unit || ''
  const amount = row.data.quantity || '0'
  const reversing = row.kind === 'CORRECTION'
  const kind = reversing ? row.data.reversed_kind : row.kind
  const plus = reversing ? '−' : '+',
    minus = reversing ? '+' : '−'
  if (kind === 'TRANSFER') return `${minus}${amount} / ${plus}${amount} ${unit}（两仓位合计0）`
  if (kind === 'DEFECT_TO_NORMAL') return `${minus}${amount} 不良 / ${plus}${amount} 正常 ${unit}`
  if (kind && ['PACK_RECEIVE', 'TASK_CLOSE', 'PACK_CLOSE', 'REWORK_CLOSE', 'PROCESS_ARRIVAL'].includes(kind))
    return '实物影响 0（交接进度）'
  if (kind && ['SEMI_RELEASE', 'REQUEST', 'REQUEST_CLOSE', 'TASK', 'PROCESS_REALLOCATE'].includes(kind))
    return '实物影响 0（单据变更）'
  if (kind && ['STOCK_HOLD', 'STOCK_RELEASE', 'QUALITY'].includes(kind)) return '实物影响 0（状态调整）'
  if (kind === 'STOCKTAKE') return `盘点调整 ${Number(amount) > 0 ? '+' : ''}${amount} ${unit}`
  if (kind === 'OPENING') return `期初 ${plus}${amount} ${unit}（非首收）`
  if (
    kind &&
    ['RECEIPT', 'RETURN', 'PROCESS_RETURN', 'PROCESS_LATE_RETURN', 'DEFECT_RETURN', 'REWORK_RETURN'].includes(kind)
  )
    return `库存 ${plus}${amount} ${unit}`
  if (kind && ['ISSUE', 'PROCESS_SEND', 'PACK_SEND', 'REWORK_SEND', 'DEFECT_SCRAP'].includes(kind))
    return `库存 ${minus}${amount} ${unit}`
  return '库存影响以原凭证为准'
}
</script>
<template>
  <div class="semi-movement-records" role="region" aria-label="业务记录">
    <table class="warehouse-records-table semi-movement-table">
      <colgroup>
        <col class="movement-kind" />
        <col />
        <col class="movement-quantity" />
        <col />
        <col />
        <col class="movement-actions" />
      </colgroup>
      <thead>
        <tr>
          <th>业务 / 日期</th>
          <th>产品 / 加工状态</th>
          <th class="numeric">数量 / 影响</th>
          <th>仓位 / 去向</th>
          <th>来源凭证 / 经办人</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.id">
          <td data-label="业务 / 日期">
            <strong>{{
              row.kind === 'CORRECTION'
                ? '冲销 · ' + semiOperationLabel(row.data.reversed_kind || row.kind).replace(/^登记/, '')
                : semiOperationLabel(row.kind).replace(/^登记/, '')
            }}</strong>
            <small>{{ row.business_date }}</small>
            <small
              v-if="
                row.data.semi_accounting_period && row.data.semi_accounting_period !== row.business_date.slice(0, 7)
              "
              >核算期 {{ row.data.semi_accounting_period }}</small
            >
            <small v-if="row.data.semi_source_table_month">原表 {{ row.data.semi_source_table_month }}</small>
            <small v-if="row.reversed">已冲销</small>
          </td>
          <td data-label="产品">
            <strong>{{ semiDocumentProduct(row) || '—' }}</strong
            ><small>{{
              [
                row.data.item_code || row.batch_snapshot?.item_code,
                row.data.process_state || row.batch_snapshot?.process_state,
              ]
                .filter(Boolean)
                .join(' · ')
            }}</small>
          </td>
          <td data-label="数量" class="numeric">
            <b>{{ row.data.quantity || '—' }}</b> {{ row.data.unit || row.batch_snapshot?.unit
            }}<small>{{ inventoryEffect(row) }}</small
            ><small v-if="row.kind === 'ISSUE' && !row.reversed"
              >已退 {{ row.returned_quantity || '0' }} · 可退 {{ remaining(row.data.quantity, row.returned_quantity) }}
              {{ row.data.unit }}</small
            >
          </td>
          <td data-label="仓位 / 去向">
            <div v-if="direction(row)[0]">{{ direction(row)[1] ? '转出 ' : '' }}{{ direction(row)[0] }}</div>
            <div v-if="direction(row)[1]">{{ direction(row)[0] ? '转入 ' : '' }}{{ direction(row)[1] }}</div>
            <small v-if="actual(row).data.counterparty">{{ actual(row).data.counterparty }}</small
            ><span v-if="!direction(row).some(Boolean) && !actual(row).data.counterparty">—</span>
          </td>
          <td data-label="来源凭证 / 经办人">
            {{ sourceNumber(row)
            }}<small v-if="row.data.original_id || (row.kind === 'DEFECT_SCRAP' && row.data.batch_id)"
              >{{ row.kind === 'ISSUE' ? '原申请' : row.kind === 'RETURN' ? '原发出' : '原单' }}
              {{ refText(related(row.data.original_id || row.data.batch_id)) }}</small
            ><small v-if="row.kind === 'RETURN' && related(row.data.original_id)?.data.original_id"
              >原申请 {{ refText(related(related(row.data.original_id)?.data.original_id)) }}</small
            ><small v-if="row.data.bulk_request_id">同单配套</small><small>{{ row.actor_name }}</small>
          </td>
          <td data-label="操作">
            <div class="semi-movement-slots">
              <Button
                v-if="
                  canReturn &&
                  row.kind === 'ISSUE' &&
                  semiHandoffActions(row).some((action) => action.kind === 'RETURN')
                "
                variant="outline"
                size="sm"
                :disabled="busy"
                @click="$emit('return', row)"
                >退料</Button
              >
              <Button
                variant="outline"
                size="sm"
                class="detail-slot"
                :data-semi-focus="'detail:' + row.id"
                @click="$emit('detail', row)"
                >详情</Button
              >
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
