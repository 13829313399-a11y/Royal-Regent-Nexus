<script setup lang="ts">
import { Button } from '@/components/ui/button'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { remaining, semiHandoffActions, semiOperationLabel } from './operations'
import { semiVoucher } from './semiPresentation'

const props=defineProps<{ rows: WarehouseDocument[]; related?: WarehouseDocument[]; canReturn: boolean; busy: boolean }>()
const related=(id?:string)=>[...props.rows,...(props.related||[])].find(r=>r.id===id)
function actual(row:WarehouseDocument){return row.kind==='CORRECTION'?related(row.data.original_id)||row:row}
function direction(row:WarehouseDocument){const origin=actual(row),data=origin.data,kind=origin.kind;const outgoing=['TRANSFER','ISSUE','PROCESS_SEND','PACK_SEND','REWORK_SEND','DEFECT_SCRAP','DEFECT_TO_NORMAL'].includes(kind);const incoming=['TRANSFER','RECEIPT','RETURN','PROCESS_RETURN','DEFECT_RETURN','REWORK_RETURN','OPENING','DEFECT_TO_NORMAL'].includes(kind);const from=outgoing?(origin.batch_snapshot?.location_label||origin.batch_snapshot?.location||data.location):'',to=incoming?data.location:'';return row.kind==='CORRECTION'?[to,from]:[from,to]}
defineEmits<{ detail: [row: WarehouseDocument]; return: [row: WarehouseDocument] }>()
function inventoryEffect(row: WarehouseDocument) {
  const unit=row.data.unit || row.batch_snapshot?.unit || ''
  const amount=row.data.quantity || '0'
  const reversing=row.kind==='CORRECTION'
  const kind=reversing?row.data.reversed_kind:row.kind
  const plus=reversing?'−':'+',minus=reversing?'+':'−'
  if(kind==='TRANSFER')return `${minus}${amount} / ${plus}${amount} ${unit}（两仓位合计0）`
  if(kind==='DEFECT_TO_NORMAL')return `${minus}${amount} 不良 / ${plus}${amount} 正常 ${unit}`
  if(kind==='PACK_RECEIVE'||kind==='TASK_CLOSE'||kind==='PACK_CLOSE'||kind==='REWORK_CLOSE')return '实物影响 0（交接进度）'
  if(kind==='STOCKTAKE')return `盘点调整 ${Number(amount)>0?'+':''}${amount} ${unit}`
  if(kind==='OPENING')return `期初 ${plus}${amount} ${unit}（非首收）`
  if(kind && ['RECEIPT','RETURN','PROCESS_RETURN','DEFECT_RETURN','REWORK_RETURN'].includes(kind))return `库存 ${plus}${amount} ${unit}`
  if(kind && ['ISSUE','PROCESS_SEND','PACK_SEND','REWORK_SEND','DEFECT_SCRAP'].includes(kind))return `库存 ${minus}${amount} ${unit}`
  return '库存影响以原凭证为准'
}
</script>
<template>
  <div class="semi-movement-records" role="region" aria-label="业务记录">
    <table class="warehouse-records-table semi-movement-table">
      <colgroup><col class="movement-kind" /><col /><col class="movement-quantity" /><col /><col /><col class="movement-actions" /></colgroup>
      <thead><tr><th>业务 / 日期</th><th>产品 / 加工状态</th><th class="numeric">数量</th><th>仓位 / 去向</th><th>来源凭证 / 经办人</th><th>操作</th></tr></thead>
      <tbody><tr v-for="row in rows" :key="row.id">
        <td data-label="业务 / 日期"><strong>{{ semiOperationLabel(row.kind) }}</strong><small>{{ row.business_date }}</small><small v-if="row.reversed">已冲销</small></td>
        <td data-label="产品"><strong>{{ row.data.item_name || row.batch_snapshot?.item_name || '—' }}</strong><small>{{ [row.data.item_code || row.batch_snapshot?.item_code, row.data.process_state || row.batch_snapshot?.process_state].filter(Boolean).join(' · ') }}</small></td>
        <td data-label="数量" class="numeric"><b>{{ row.data.quantity || '—' }}</b> {{ row.data.unit || row.batch_snapshot?.unit }}<small>{{ inventoryEffect(row) }}</small><small v-if="row.kind === 'ISSUE' && !row.reversed">已退 {{ row.returned_quantity || '0' }} · 可退 {{ remaining(row.data.quantity,row.returned_quantity) }} {{ row.data.unit }}</small></td>
        <td data-label="仓位 / 去向"><small v-if="direction(row)[0]">转出 / 原仓位：{{direction(row)[0]}}</small><small v-if="direction(row)[1]">转入 / 入库仓位：{{direction(row)[1]}}</small><small v-if="actual(row).data.counterparty">对方：{{actual(row).data.counterparty}}</small><span v-if="!direction(row).some(Boolean)&&!actual(row).data.counterparty">—</span></td>
        <td data-label="来源凭证 / 经办人">{{ semiVoucher(row.data.source_no) || '未另填纸凭证' }}<small v-if="row.data.original_id">原单：{{semiVoucher(related(row.data.original_id)?.data.source_no)||row.data.original_id}}<template v-if="related(row.data.original_id)?.data.source_line"> / {{related(row.data.original_id)?.data.source_line}}</template></small><small v-if="row.data.bulk_request_id" :title="row.data.bulk_request_id">配套组：{{row.data.bulk_request_id}} · 登记序 {{row.sequence}}</small><small>{{ row.actor_name }}</small></td>
        <td data-label="操作"><div class="semi-movement-slots">
          <Button v-if="canReturn && row.kind === 'ISSUE' && semiHandoffActions(row).some(action => action.kind === 'RETURN')" variant="outline" size="sm" :disabled="busy" @click="$emit('return', row)">退料</Button>
          <Button variant="outline" size="sm" class="detail-slot" :data-semi-focus="'detail:' + row.id" @click="$emit('detail', row)">详情</Button>
        </div></td>
      </tr></tbody>
    </table>
  </div>
</template>
