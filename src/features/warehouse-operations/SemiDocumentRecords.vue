<script setup lang="ts">
import { computed } from 'vue'
import SemiRepairFeeLink from './SemiRepairFeeLink.vue'
import { RouterLink, type RouteLocationRaw } from 'vue-router'
import { Button } from '@/components/ui/button'
import type { WarehouseDocument, WarehouseOperationKind } from '@/api/warehouseOperations'
import {
  taskSettlement,
  receiptOriginLabels,
  receiptReviewLabel,
  documentProgress,
  hasUnissuedRemainder,
  remaining,
  receiptNeedsLink,
  semiOperationLabel,
} from './operations'
import { semiPrintLabel } from './semiVoucherPrint'
import { semiDocumentProduct, semiVoucher } from './semiPresentation'

const props = defineProps<{
  view?: string
  settlements?: boolean
  canReopen?: boolean
  rows: WarehouseDocument[]
  pendingClosures?: Record<string, string>
  corrections: boolean
  busy: boolean
  issue: boolean
  actions: (row: WarehouseDocument) => { kind: WarehouseOperationKind; label: string }[]
  canCorrect: (row: WarehouseDocument) => boolean
  destination: (row: WarehouseDocument) => RouteLocationRaw | undefined
  receiptFlow?: boolean
}>()
defineEmits<{
  closure: [row: WarehouseDocument]
  detail: [row: WarehouseDocument]
  print: [row: WarehouseDocument]
  action: [kind: WarehouseOperationKind, row: WarehouseDocument]
  attribution: [row: WarehouseDocument]
  supplement: [row: WarehouseDocument]
}>()
const originalLabel = (row: WarehouseDocument) =>
  row.data.reversed_kind ? semiOperationLabel(row.data.reversed_kind) : '原单'
const target = (row: WarehouseDocument) => (props.corrections ? props.destination(row) : undefined)
const destinationLabel = () =>
  props.settlements
    ? '结差依据'
    : props.corrections
      ? '更正依据'
      : props.view === 'history'
        ? '入库仓位 / 交接方'
        : props.view === 'pending-issues'
          ? '领用方 / 来单部门'
          : '仓位 / 去向'

const receipts = computed(() => props.view === 'history')
const requests = computed(() => props.view === 'pending-issues')
const firstColumn = computed(() =>
  props.settlements
    ? '加工单 / 结差日'
    : props.corrections
      ? '更正日期 / 原业务'
      : requests.value
        ? '申请单 / 日期'
        : receipts.value
          ? '入库类型 / 日期'
          : '业务 / 日期',
)

function receiptLabel(row: WarehouseDocument) {
  if (row.kind === 'REWORK_RETURN' || row.data.receipt_class?.startsWith('REWORK')) return '返修回仓'
  if (row.kind === 'PROCESS_LATE_RETURN') return '结案后补回'
  if (row.kind === 'PROCESS_RETURN') return '加工回货'
  if (row.data.supplement_of) return '差额补送'
  if (row.data.release_id) return '放产实收'
  if (
    row.kind === 'RECEIPT' &&
    row.data.receipt_origin &&
    ['PURCHASE', 'OUTSIDE', 'INTERNAL', 'OTHER'].includes(row.data.receipt_origin)
  )
    return '无单入库 · ' + receiptOriginLabels[row.data.receipt_origin]
  return '无单入库'
}
function receiptStatus(row: WarehouseDocument) {
  if (row.reversed) return '已冲销'
  if (row.attribution_split) return '已分配归属'
  if (receiptNeedsLink(row))
    return row.data.receipt_class === 'REWORK_UNLINKED'
      ? '待关联送修'
      : row.data.receipt_origin === 'UNKNOWN'
        ? '来源待核'
        : '待关联放产'
  if (row.data.receipt_class === 'REWORK_LINKED') return '已关联送修'
  const note = documentProgress(row)
  if (note !== '已登记') return note
  return ''
}
function requestStatus(row: WarehouseDocument) {
  if (row.reversed) return '已冲销'
  if (row.closed) return '余量已关闭'
  const pending = remaining(row.data.quantity, row.issued_quantity)
  return Number(pending) > 0
    ? '待发 ' + pending + ' ' + row.data.unit
    : Number(pending) < 0
      ? '历史超发 ' + pending.slice(1) + ' ' + row.data.unit
      : '已发完'
}
function reference(row: WarehouseDocument) {
  const paper =
    semiVoucher(row.data.source_no) || (row.kind === 'TASK_CLOSE' ? semiVoucher(row.data.task_close_voucher) : '')
  return paper && row.data.source_line ? paper + ' / ' + row.data.source_line : paper || '未另填凭证'
}
</script>
<template>
  <div class="warehouse-table-scroll" tabindex="0" role="region" aria-label="业务记录">
    <table
      class="warehouse-records-table semi-document-table"
      :class="{ 'semi-inbound': receipts, 'semi-requisition': requests }"
    >
      <thead>
        <tr>
          <th>{{ firstColumn }}</th>
          <th>{{ settlements ? '产品 / 核定差额' : receipts || requests ? '产品 / 加工状态' : '产品 / 数量进度' }}</th>
          <th v-if="receipts || requests" class="semi-layout-number">{{ receipts ? '实收数量' : '申请进度' }}</th>
          <th>{{ destinationLabel() }}</th>
          <th>{{ settlements ? '加工方 / 经办人' : requests ? '经办人' : '来源凭证 / 经办人' }}</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.id" :class="{ 'is-reversed': row.reversed }">
          <td :data-label="firstColumn">
            <strong>{{
              settlements
                ? reference(row)
                : corrections
                  ? originalLabel(row)
                  : requests
                    ? reference(row)
                    : receipts
                      ? receiptLabel(row)
                      : semiOperationLabel(row.kind)
            }}</strong>
            <small>{{ row.business_date }}</small>
            <small v-if="settlements">{{
              row.reversed ? '已冲销' : row.data.processing_close_scope === 'OUTPUT_ONLY' ? '只结产出' : '整单结案'
            }}</small>
          </td>
          <td data-label="产品 / 加工状态">
            <strong>{{ semiDocumentProduct(row) || semiVoucher(row.data.source_no, '原凭证') || '原凭证' }}</strong>
            <small>{{
              [
                row.data.item_code || row.batch_snapshot?.item_code,
                row.data.process_state || row.batch_snapshot?.process_state,
              ]
                .filter(Boolean)
                .join(' · ')
            }}</small>
            <template v-if="settlements">
              <small>{{ taskSettlement(row) }}</small>
              <small v-if="row.data.due_date && row.data.processing_close_scope === 'OUTPUT_ONLY'"
                >当时预计退料 {{ row.data.due_date }}</small
              > </template
            ><template v-else-if="!receipts && !requests">
              <span v-if="row.data.quantity && row.kind !== 'TASK_CLOSE' && row.kind !== 'REQUEST'"
                >{{ row.data.quantity }} {{ row.data.unit || row.batch_snapshot?.unit }}</span
              >
              <small>{{ documentProgress(row) }}</small>
            </template>
          </td>
          <td v-if="receipts" data-label="实收数量" class="semi-layout-number">
            <strong>{{ row.data.quantity }} {{ row.data.unit || row.batch_snapshot?.unit }}</strong>
            <small v-if="row.data.receipt_group_id && Number(row.data.delivery_difference)"
              >原报 {{ row.data.reported_quantity }} · 差 {{ row.data.delivery_difference }}</small
            >
            <small
              v-if="receiptStatus(row)"
              :class="{ 'needs-followup': receiptNeedsLink(row) || row.data.batch_bucket === 'DEFECT_PENDING' }"
              >{{ receiptStatus(row) }}</small
            >
          </td>
          <td v-else-if="requests" data-label="申请进度" class="semi-layout-number">
            <strong :class="{ 'needs-issue': hasUnissuedRemainder(row) }">{{ requestStatus(row) }}</strong>
            <small>申请 {{ row.data.quantity }} · 已发 {{ row.issued_quantity || '0' }} {{ row.data.unit }}</small>
          </td>
          <td :data-label="destinationLabel()">
            <template v-if="settlements || corrections">{{ semiVoucher(row.data.reason) }}</template>
            <template v-else-if="requests"
              >{{ row.data.counterparty || '领用方未填'
              }}<small v-if="row.data.requesting_department">来单 {{ row.data.requesting_department }}</small
              ><small v-if="row.data.production_no">生产单 {{ row.data.production_no }}</small></template
            >
            <template v-else
              >{{ row.data.location || row.batch_snapshot?.location || '未登记仓位'
              }}<small>{{ row.data.counterparty }}</small></template
            >
          </td>
          <td :data-label="settlements ? '加工方 / 经办人' : requests ? '经办人' : '来源凭证 / 经办人'">
            <template v-if="settlements"
              >{{ row.data.counterparty }}<small>{{ row.actor_name }}</small></template
            >
            <template v-else-if="requests">{{ row.actor_name }}</template>
            <template v-else
              >{{ reference(row) }}<small>{{ row.actor_name }}</small
              ><small v-if="row.kind === 'F2_SPLIT'">分配自原收货</small></template
            >
          </td>
          <td class="warehouse-record-actions semi-row-actions">
            <template v-if="!corrections">
              <Button
                v-if="receiptFlow && receiptNeedsLink(row)"
                size="sm"
                variant="outline"
                :disabled="busy"
                @click="$emit('attribution', row)"
                >{{ receiptReviewLabel(row) }}</Button
              ><Button
                v-if="
                  receiptFlow &&
                  row.kind === 'RECEIPT' &&
                  !row.reversed &&
                  Number(row.supplement_pending ?? -Number(row.data.delivery_difference)) > 0 &&
                  row.data.receipt_class === 'NORMAL'
                "
                size="sm"
                variant="outline"
                @click="$emit('supplement', row)"
                >登记实际补送（尚差 {{ row.supplement_pending ?? -Number(row.data.delivery_difference) }}
                {{ row.data.unit }}）</Button
              >
              <SemiRepairFeeLink v-if="view === 'rework' && row.repair_fee_anchor" :row="row" />
              <Button
                v-if="issue && hasUnissuedRemainder(row)"
                size="sm"
                :disabled="busy"
                @click="$emit('action', 'ISSUE', row)"
                >办理出库</Button
              >
              <Button
                v-for="action in actions(row).filter(
                  (a) => a.kind !== 'REQUEST_CLOSE' && (!receiptFlow || a.kind !== 'RELEASE_LINK'),
                )"
                :key="action.kind"
                size="sm"
                variant="outline"
                :disabled="busy"
                :data-semi-focus="action.kind + ':' + row.id"
                @click="$emit('action', action.kind, row)"
                >{{ action.label }}</Button
              >
              <RouterLink
                v-if="pendingClosures?.[row.id]"
                :to="{
                  path: '/modules/pmc-warehouse/semi-finished-warehouse/exceptions',
                  query: {
                    factory: 'huakang-c',
                    view: 'differences',
                    review: pendingClosures[row.id],
                    review_lane: 'operations',
                  },
                }"
                class="semi-source-link"
                >关闭待审批 ↗</RouterLink
              >
              <Button
                v-if="row.kind === 'REQUEST' && row.closed && canReopen && !row.data.opening_carry"
                size="sm"
                variant="outline"
                @click="$emit('closure', row)"
                >查看关闭凭证</Button
              >
            </template>
            <RouterLink
              v-if="settlements && row.data.original_id"
              class="semi-source-link"
              :to="{
                path: '/modules/pmc-warehouse/semi-finished-warehouse/receipts',
                query: {
                  factory: 'huakang-c',
                  view: 'processing',
                  processing_lane: 'tasks',
                  task_focus: row.data.original_id,
                },
              }"
              >查看原任务</RouterLink
            >
            <Button
              v-if="!corrections && semiPrintLabel(row)"
              size="sm"
              variant="outline"
              @click="$emit('print', row)"
              >{{ semiPrintLabel(row) }}</Button
            >
            <Button size="sm" variant="outline" :data-semi-focus="'detail:' + row.id" @click="$emit('detail', row)"
              >详情</Button
            >
            <Button
              v-if="!corrections && row.kind === 'REQUEST' && actions(row).some((a) => a.kind === 'REQUEST_CLOSE')"
              class="request-close-link"
              size="sm"
              variant="link"
              :disabled="busy"
              :data-semi-focus="'REQUEST_CLOSE:' + row.id"
              @click="$emit('action', 'REQUEST_CLOSE', row)"
              >{{ canReopen ? '关闭余量' : '申请关闭余量' }}</Button
            >
            <RouterLink v-if="target(row)" :to="target(row)!" class="semi-source-link">前往原单 ↗</RouterLink>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
<style scoped>
.semi-document-table .request-close-link {
  color: var(--destructive);
  font-size: 12px;
  padding-inline: 5px;
}
.semi-document-table .needs-issue {
  color: var(--primary);
}
.semi-document-table .needs-followup {
  color: #92500a;
}
.semi-document-table tr.is-reversed {
  color: var(--muted-foreground);
}
@media (min-width: 761px) {
  .semi-document-table:is(.semi-inbound, .semi-requisition) th:nth-child(1) {
    width: 14.5%;
  }
  .semi-document-table:is(.semi-inbound, .semi-requisition) th:nth-child(3) {
    width: 14.5%;
  }
  .semi-document-table.semi-requisition th:nth-child(5) {
    width: 10%;
  }
  .semi-document-table.semi-requisition th:last-child {
    width: clamp(17.75rem, 24%, 22rem);
  }
  .semi-document-table.semi-requisition :is(td, th):last-child {
    padding-left: 4px;
  }
  .semi-document-table :is(td, th).semi-layout-number {
    padding-right: 24px;
  }
}
</style>
