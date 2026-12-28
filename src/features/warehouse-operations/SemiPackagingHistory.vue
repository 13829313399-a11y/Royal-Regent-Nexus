<script setup lang="ts">
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { pendingHandoffQuantity, remaining, signedDefectAllowance } from './operations'
import { semiVoucher } from './semiPresentation'
import { semiPaperNumber } from './semiVoucherPrint'

const props = defineProps<{
  rows: WarehouseDocument[]
  documents: ReadonlyMap<string, WarehouseDocument>
  operate: boolean
  busy: boolean
}>()
const emit = defineEmits<{ detail: [record: WarehouseDocument]; receive: [notice: WarehouseDocument] }>()
function paper(row: WarehouseDocument) {
  const no = semiVoucher(row.data.source_no)
  return no
    ? [no, row.data.source_line].filter(Boolean).join(' / ')
    : row.kind === 'PACK_SEND'
      ? semiPaperNumber(row)
      : ''
}
function label(row: WarehouseDocument) {
  if (row.kind === 'PACK_RETURN_NOTICE')
    return row.data.pack_return_class === 'DEFECT' ? '不良退回预告' : '未签退料预告'
  if (row.kind === 'PACK_RECEIVE') return '包装签收'
  if (row.kind === 'DEFECT_RETURN') return '签后不良退回'
  if (row.kind === 'RETURN') return '未签退回'
  return '差异结案'
}
const entries = computed(() =>
  props.rows.map((row) => {
    const original = props.documents.get(row.data.original_id)
    const send = original?.kind === 'PACK_SEND' ? original : undefined
    const notice = row.kind === 'PACK_RETURN_NOTICE'
    const balance = notice ? remaining(row.data.quantity, row.actual_returned) : '0'
    const allowance =
      !send || send.reversed || !notice
        ? '0'
        : row.data.pack_return_class === 'DEFECT'
          ? signedDefectAllowance(send)
          : pendingHandoffQuantity(send)
    const canReceive = !!(
      props.operate &&
      send &&
      !send.read_only &&
      !row.read_only &&
      !row.reversed &&
      Number(balance) > 0 &&
      Number(allowance) > 0
    )
    return { row, send, notice, balance, canReceive }
  }),
)
</script>
<template>
  <div class="warehouse-table-scroll" tabindex="0" role="region" aria-label="包装签收、退回与结案记录">
    <table class="warehouse-records-table semi-document-table pack-history">
      <thead>
        <tr>
          <th>业务 / 日期</th>
          <th>产品 / 包装部门</th>
          <th>本次数量</th>
          <th>原包装发出</th>
          <th>本次凭证 / 经办人</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="{ row, send, notice, balance, canReceive } in entries"
          :key="row.id"
          :class="{ 'is-reversed': row.reversed }"
        >
          <td data-label="业务 / 日期">
            <strong>{{ label(row) }}</strong
            ><small>{{ row.business_date }}</small
            ><small v-if="row.reversed">已冲销</small>
          </td>
          <td data-label="产品 / 包装部门">
            <strong>{{ row.data.item_name || send?.data.item_name }}</strong>
            <small>{{
              [row.data.item_code || send?.data.item_code, row.data.counterparty || send?.data.counterparty]
                .filter(Boolean)
                .join(' · ')
            }}</small>
            <small v-if="['DEFECT_RETURN', 'RETURN'].includes(row.kind) && row.data.location"
              >入库 {{ row.data.location }}</small
            >
          </td>
          <td data-label="本次数量">
            <strong>{{ row.data.quantity }} {{ row.data.unit || send?.data.unit }}</strong>
            <small v-if="notice && !row.reversed" :class="{ attention: Number(balance) > 0 }"
              >已关联实退 {{ row.actual_returned || '0' }} ·
              {{ Number(balance) > 0 ? '预告余 ' + balance : '已收齐' }}</small
            >
            <small v-else-if="row.kind === 'DEFECT_RETURN' && !row.reversed">进入不良库存</small>
            <small v-else-if="row.kind === 'PACK_RECEIVE' && row.data.source_system !== 'PACKAGING_HANDOFF'"
              >历史代录</small
            >
          </td>
          <td data-label="原包装发出">
            <button
              v-if="send"
              type="button"
              class="original"
              :aria-label="'查看原包装发出 ' + paper(send)"
              @click="emit('detail', send)"
            >
              {{ paper(send) }}
            </button>
            <span v-else>原单待核对</span>
            <small v-if="send">{{ send.data.production_no || send.batch_snapshot?.production_no }}</small>
          </td>
          <td data-label="本次凭证 / 经办人">
            {{ paper(row) || '未另填凭证' }}<small>{{ row.actor_name }}</small>
          </td>
          <td class="warehouse-record-actions semi-row-actions">
            <Button v-if="canReceive" size="sm" :disabled="busy" @click="emit('receive', row)">按预告实收</Button>
            <Button size="sm" variant="outline" :data-semi-focus="'detail:' + row.id" @click="emit('detail', row)"
              >详情</Button
            >
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
<style scoped>
.pack-history td {
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.original {
  color: var(--primary);
  cursor: pointer;
  max-width: 100%;
  overflow-wrap: anywhere;
  text-align: left;
  font-weight: 600;
}
.original:hover {
  text-decoration: underline;
}
.pack-history .attention {
  color: #875300;
}
.pack-history .is-reversed {
  color: var(--muted-foreground);
}
@media (min-width: 901px) {
  .pack-history th:last-child {
    width: clamp(11rem, 17%, 14rem);
  }
  .pack-history th:first-child {
    width: 14%;
  }
  .pack-history th:nth-child(3) {
    width: 14%;
  }
}
</style>
