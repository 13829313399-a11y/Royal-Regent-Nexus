<script setup lang="ts">
import { RouterLink, type RouteLocationRaw } from 'vue-router'
import { Button } from '@/components/ui/button'
import type { WarehouseDocument, WarehouseOperationKind } from '@/api/warehouseOperations'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { documentProgress, hasUnissuedRemainder, semiCanLink, semiOperationLabel } from './operations'
import { semiPrintLabel } from './semiVoucherPrint'
import { semiVoucher } from './semiPresentation'

const props = defineProps<{ rows: WarehouseDocument[]; activity: boolean; corrections: boolean; busy: boolean; issue: boolean;
  actions: (row: WarehouseDocument) => { kind: WarehouseOperationKind; label: string }[]; canCorrect: (row: WarehouseDocument) => boolean;
  destination: (row: WarehouseDocument) => RouteLocationRaw | undefined }>()
defineEmits<{ detail: [row: WarehouseDocument]; print: [row: WarehouseDocument]; action: [kind: WarehouseOperationKind, row: WarehouseDocument] }>()
const originalLabel = (row: WarehouseDocument) => row.data.reversed_kind ? semiOperationLabel(row.data.reversed_kind) : '原单'
const target = (row: WarehouseDocument) => props.activity || props.corrections ? props.destination(row) : undefined
</script>
<template>
  <div class="warehouse-table-scroll" tabindex="0" role="region" aria-label="业务记录">
    <table class="warehouse-records-table semi-document-table">
      <thead><tr><th>{{ corrections ? '更正日期 / 原业务' : activity ? '业务 / 时间' : '业务 / 日期' }}</th><th>产品 / 数量进度</th><th>{{ corrections ? '更正依据' : '仓位 / 去向' }}</th><th>来源凭证 / 经办人</th><th>操作</th></tr></thead>
      <tbody><tr v-for="row in rows" :key="row.id">
        <td data-label="业务 / 日期"><strong>{{ corrections ? originalLabel(row) : semiOperationLabel(row.kind) }}</strong><small>{{ activity ? '业务日期 ' : '' }}{{ row.business_date }}</small><small v-if="activity">登记时间 {{ formatBusinessDateTime(row.occurred_at) }}</small></td>
        <td data-label="产品"><strong>{{ row.data.item_name || row.batch_snapshot?.item_name || '—' }}</strong><small>{{ [row.data.item_code || row.batch_snapshot?.item_code, row.data.process_state || row.batch_snapshot?.process_state].filter(Boolean).join(' · ') }}</small>
          <span v-if="row.data.quantity && row.kind !== 'TASK_CLOSE'">{{ row.data.quantity }} {{ row.data.unit || row.batch_snapshot?.unit }}</span><small>{{ documentProgress(row) }}</small></td>
        <td :data-label="corrections ? '更正依据' : '仓位 / 去向'"><template v-if="corrections">{{ semiVoucher(row.data.reason) }}</template><template v-else>{{ row.data.location || row.batch_snapshot?.location || '—' }}<small>{{ row.data.counterparty }}</small></template></td>
        <td data-label="来源凭证 / 经办人">{{ semiVoucher(row.data.source_no) || (row.kind === 'TASK_CLOSE' ? semiVoucher(row.data.task_close_voucher) : '') || '未另填凭证' }}<small>{{ row.actor_name }}</small></td>
        <td class="warehouse-record-actions semi-row-actions">
          <template v-if="!activity && !corrections">
            <small v-if="semiCanLink(row)">放产待核对</small>
            <Button v-if="issue && hasUnissuedRemainder(row)" size="sm" :disabled="busy" @click="$emit('action', 'ISSUE', row)">办理出库</Button>
            <Button v-for="action in actions(row)" :key="action.kind" size="sm" variant="outline" :disabled="busy" :data-semi-focus="action.kind + ':' + row.id" @click="$emit('action', action.kind, row)">{{ action.label }}</Button>
            <Button v-if="canCorrect(row)" size="sm" variant="outline" :disabled="busy" @click="$emit('action', 'CORRECTION', row)">{{ row.kind.endsWith('_CLOSE') ? '冲销结案' : '冲销' }}</Button>
          </template>
          <Button v-if="!corrections && semiPrintLabel(row)" size="sm" variant="outline" @click="$emit('print', row)">{{ semiPrintLabel(row) }}</Button>
          <Button size="sm" variant="outline" :data-semi-focus="'detail:' + row.id" @click="$emit('detail', row)">详情</Button>
          <RouterLink v-if="target(row)" :to="target(row)!" class="semi-source-link">{{ corrections ? '前往原单 ↗' : '前往原业务单据 ↗' }}</RouterLink>
        </td>
      </tr></tbody>
    </table>
  </div>
</template>
