<script setup lang="ts">
import FabricApprovalBackLink from './FabricApprovalBackLink.vue'
import FabricCutoverReturn from './FabricCutoverReturn.vue'
import { fabricCustomerLabel, fabricQuantity } from './fabricDisplay'
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { ArrowLeftRight, ArrowUpRight } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type { FabricIssueGroup, WarehouseDocument } from '@/api/warehouseOperations'
import { subcontractOrderLink } from '@/api/fabricSubcontract'
import { formatBusinessDateTime } from '@/lib/dateTime'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { documentProgress, supplierPolicyLabel, fabricOperationLabel, operationLabels } from './operations'
import { receiptHistory } from './fabricReceiptLinks'
import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'
import { fabricRecord, fabricRollStock, requestExtra, requestRemainder } from './fabricRollIssue'
import { cuttingDestination } from '@/features/cutting-operations/location'

const props = defineProps<{ record: WarehouseDocument; issueGroup?: FabricIssueGroup; printError?: string; rawReturn?: boolean
  original?: WarehouseDocument; cuttingLine?: string; related?: WarehouseDocument[] }>()
const emit = defineEmits<{ close: []; print: []; closeAutoFocus: [event: Event] }>()

const entry = computed(() => props.record.data)
const batch = computed(() => props.record.batch_snapshot)
const issuedBatch = computed(() => props.record.kind === 'ISSUE' ? batch.value
  : props.record.kind === 'CORRECTION' && props.original?.kind === 'ISSUE' ? props.original.batch_snapshot : undefined)
const subcontract = computed(() => entry.value.subcontract_order_id || batch.value?.subcontract_order_id)
const kind = computed(() => props.record.kind)
const handoverIssue = computed(() => kind.value === 'ISSUE' && entry.value.handover_document_id
  ? { path: `${WAREHOUSE_HOME}/material-handover`, query: { factory: WAREHOUSE_FACTORY, tab: 'documents', document: entry.value.handover_document_id } }
  : undefined)
const unit = computed(() => entry.value.unit || batch.value?.unit)
const isRequest = computed(() => kind.value === 'REQUEST')
const isTransfer = computed(() => kind.value === 'TRANSFER')
const isLocation = computed(() => kind.value === 'LOCATION_BIND')
const quantityLabel = computed(() => {
  if (isLocation.value) return '核实时结余'
  if (isRequest.value) return '申请数量'
  switch (kind.value) {
    case 'RECEIPT': return '本笔入库'
    case 'SUPPLIER_REPLACEMENT': return '本次补回'
    case 'SUPPLIER_RETURN': return '本次退货'
    case 'ISSUE': return '本笔出库'
    case 'SUB_REWORK': return '退厂返工数量'
    case 'RETURN': return '本笔退料'
    case 'TRANSFER': return '本笔调仓'
    case 'CORRECTION': return '冲销数量'
    case 'OPENING': return '期初数量'
    case 'STOCKTAKE': return '盘点差额'
    default: return '本笔数量'
  }
})
const place = computed(() => entry.value.location || batch.value?.location_label || batch.value?.location)
const lot = computed(() => entry.value.lot || batch.value?.lot)
const roll = computed(() => entry.value.roll_no || batch.value?.roll_no)
const progress = computed(() => documentProgress(props.record))
const extra = computed(() => requestExtra(entry.value.quantity, props.record.issued_quantity))
const moved = computed(() => entry.value.restored_segments ?? entry.value.moved_segments)
const loss = computed(() => entry.value.subcontract_loss)
const physicalLoss = computed(() => loss.value ? [
  ...loss.value.raw_loss.map(row => ({ ...row, label: '原料余损' })),
  ...loss.value.rework_loss.map(row => ({ ...row, label: '返修未回' })),
] : [])
const status = computed(() => props.record.reversed ? '已冲销' : isLocation.value ? '数量未变' : props.record.closed ? '已关闭' : isRequest.value ? '' : progress.value === '已登记' ? '已登记' : '')
</script>

<template>
  <WarehouseDetailDialog :title="`${rawReturn ? '委外原料退回' : fabricOperationLabel(kind).replace(/^登记/, '')}详情`" :description="`业务日期 ${record.business_date}`"
    :icon="ArrowLeftRight" close-label="关闭业务单据详情" @close="emit('close')" @close-auto-focus="emit('closeAutoFocus', $event)">
    <template v-if="status" #status>
      <span class="fabric-detail-badge" :data-tone="record.reversed ? 'warning' : 'posted'">{{ status }}</span>
    </template>
    <FabricCutoverReturn />
    <FabricApprovalBackLink />
    <section class="fabric-detail-overview" :class="{ 'fabric-return-overview': kind === 'SUPPLIER_RETURN' }" aria-label="业务概览">
      <div class="fabric-detail-identity">
        <h3>{{ entry.item_name || batch?.item_name || entry.source_no || '物料未记录' }}</h3>
        <p v-if="entry.item_code || batch?.item_code">{{ entry.item_code || batch?.item_code }}</p>
      </div>
      <dl v-if="isLocation ? batch?.quantity : entry.quantity" class="fabric-detail-metrics">
        <div v-if="supplierPolicyLabel(record)"><dt>退货处理方式</dt><dd>{{ supplierPolicyLabel(record) }}</dd></div>
        <div><dt>{{ quantityLabel }}</dt><dd><strong>{{ fabricQuantity(isLocation ? batch?.quantity : entry.quantity) }}</strong> <small>{{ unit }}</small></dd></div>
        <div v-if="!record.reversed && (kind === 'SUPPLIER_RETURN' || record.supplier_returned_quantity)"><dt>退货与补回</dt><dd>{{ progress }}</dd></div>
        <template v-if="isRequest">
          <div><dt>已发数量</dt><dd><strong>{{ fabricQuantity(record.issued_quantity ?? '0') }}</strong> <small>{{ unit }}</small></dd></div>
          <div v-if="!record.closed"><dt>待发数量</dt><dd><strong>{{ fabricQuantity(requestRemainder(entry.quantity, record.issued_quantity)) }}</strong> <small>{{ unit }}</small></dd></div>
          <div v-if="extra !== '0'"><dt>累计超发</dt><dd><strong>{{ fabricQuantity(extra) }}</strong> <small>{{ unit }}</small></dd></div>
        </template>
      </dl>
    </section>

    <p v-if="printError" role="alert" class="fabric-error">{{ printError }}</p>
    <section v-if="kind === 'CORRECTION' || record.reversed || record.close_reason" class="fabric-detail-section">
      <h3>{{ kind === 'CORRECTION' || record.reversed ? '冲销说明' : '关闭说明' }}</h3>
      <p>{{ progress }}</p>
      <p v-if="kind === 'CORRECTION' && entry.reason">{{ entry.reason }}</p>
    </section>

    <section class="fabric-detail-section">
      <h3>{{ isTransfer || isLocation ? '仓位与批次' : '办理明细' }}</h3>
      <dl class="fabric-detail-fields">
        <template v-if="isTransfer || isLocation">
          <div><dt>{{ isTransfer ? '调出仓位' : '核实前仓位' }}</dt><dd>{{ batch?.location_label || batch?.location || '未记录' }}</dd></div>
          <div><dt>{{ isTransfer ? '调入仓位' : '核实后仓位' }}</dt><dd>{{ entry.location || '未记录' }}</dd></div>
        </template>
        <div v-else-if="place"><dt>仓位</dt><dd>{{ place }}</dd></div>
        <div v-if="lot || ((entry.material_category || batch?.material_category) === 'FABRIC' && place)"><dt>缸号 / 批号</dt><dd>{{ lot || '未记录' }}</dd></div>
        <div v-if="roll"><dt>卷号</dt><dd>{{ roll }}</dd></div>
        <div v-if="entry.counterparty"><dt>{{ kind === 'SUB_REWORK' || rawReturn ? '加工厂' : kind === 'RECEIPT' ? '来源单位' : kind === 'SUPPLIER_RETURN' ? '退至供应商' : ['ISSUE', 'REQUEST', 'RETURN'].includes(kind) ? '领用方' : '往来单位' }}</dt><dd>{{ entry.counterparty }}</dd></div>
        <div v-if="subcontract"><dt>委外单</dt><dd><Button as-child size="sm" variant="outline"><RouterLink :to="subcontractOrderLink(subcontract, record.id)">查看原委外单<ArrowUpRight :size="14" aria-hidden="true" /></RouterLink></Button></dd></div>
        <div v-if="record.accounting_month"><dt>归属账期</dt><dd>{{ record.accounting_month }}</dd></div>
        <div v-if="entry.unit_price !== undefined && entry.unit_price !== ''"><dt>单价</dt><dd>{{ entry.unit_price }} {{ entry.currency }} / {{ entry.price_unit || unit }}</dd></div>
        <div v-if="entry.memo_unit_price"><dt>备注单价</dt><dd>{{ entry.memo_unit_price }} {{ entry.memo_currency }} / {{ entry.memo_price_unit || unit }}</dd></div>
        <div v-if="entry.cutting_return_id && entry.cutting_return_id !== record.id"><dt>原裁床退料</dt><dd><RouterLink :to="fabricRecord(entry.cutting_return_id)">查看退料凭证</RouterLink></dd></div>
        <div v-if="entry.cutting_issue_id"><dt>原裁床实发</dt><dd><RouterLink :to="fabricRecord(entry.cutting_issue_id)">查看实发凭证</RouterLink></dd></div>
        <div v-if="entry.source_no"><dt>来源凭证</dt><dd>{{ entry.source_no }}</dd></div>
        <div v-if="entry.direct_source_no && entry.direct_source_no !== entry.source_no"><dt>仓管填写的凭证号</dt><dd>{{ entry.direct_source_no }}</dd></div>
        <div v-if="entry.issue_match_origin === 'DIRECT'"><dt>领料单关联</dt><dd>已确认另外出库，未抵扣待发量</dd></div>
        <div v-if="entry.receipt_reference && entry.receipt_reference !== entry.source_no"><dt>关联入库单号</dt><dd>{{ entry.receipt_reference }}</dd></div>
        <div v-if="entry.production_no"><dt>生产 / 放产单号</dt><dd>{{ entry.production_no }}</dd></div>
        <div v-if="entry.due_date"><dt>需求日期</dt><dd>{{ entry.due_date }}</dd></div>
        <div v-if="entry.purpose"><dt>用途 / 工序</dt><dd>{{ entry.purpose }}</dd></div>
        <div v-if="entry.issue_destination === 'INDONESIA'"><dt>出库去向</dt><dd>发印尼（印尼专员领走打包）</dd></div>
        <div v-if="entry.process_state || batch?.process_state"><dt>加工状态</dt><dd>{{ entry.process_state || batch?.process_state }}</dd></div>
        <div v-if="entry.responsible_person"><dt>确认人</dt><dd>{{ entry.responsible_person }}</dd></div>
        <div v-if="issueGroup" class="wide"><dt>订单配套组</dt><dd>{{ issueGroup.order_no }} · {{ issueGroup.name }}</dd></div>
        <div v-if="entry.reason && kind !== 'CORRECTION'" class="wide"><dt>{{ kind === 'SUB_REWORK' ? '退修原因' : '办理依据' }}</dt><dd>{{ entry.reason }}</dd></div>
        <div v-if="entry.receipt_note && entry.receipt_note !== entry.reason" class="wide"><dt>收料备注</dt><dd>{{ entry.receipt_note }}</dd></div>
        <div v-if="kind === 'QUALITY'"><dt>质检结论</dt><dd>{{ progress }}</dd></div>
        <div v-if="kind === 'CORRECTION' && entry.reversed_kind"><dt>原业务</dt><dd>{{ operationLabels[entry.reversed_kind] }}</dd></div>
        <div><dt>经办人</dt><dd>{{ record.actor_name || '未记录' }}</dd></div>
      </dl>
    </section>

    <section v-if="loss" class="fabric-detail-section">
      <h3>批准的委外损耗</h3>
      <dl class="fabric-detail-fields">
        <div v-for="(row, index) in physicalLoss" :key="index" class="wide">
          <dt>{{ row.label }} · {{ row.item_name }}</dt>
          <dd>{{ fabricQuantity(row.quantity) }} {{ row.unit }}</dd>
          <dd v-for="share in row.shares" :key="share.customer_name">{{ fabricCustomerLabel(share.customer_name) }}
            <span v-for="(amount, currency) in share.amounts" :key="currency"> · {{ currency }} {{ Number(amount).toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2}) }}</span>
          </dd>
          <dd v-if="row.batch_id || row.stock_issue_id || row.stock_id" class="mt-2 flex flex-wrap gap-2">
            <Button v-if="row.batch_id" as-child size="sm" variant="outline"><RouterLink :to="fabricRollStock(row.batch_id)">查看原批次</RouterLink></Button>
            <Button v-if="row.stock_issue_id || row.stock_id" as-child size="sm" variant="outline"><RouterLink :to="fabricRecord((row.stock_issue_id || row.stock_id)!)">查看原发出凭证</RouterLink></Button>
          </dd>
        </div>
        <div v-for="row in loss.shortfalls" :key="row.item_name" class="wide">
          <dt>产物少回结案 · {{ row.item_name }}</dt><dd>{{ fabricQuantity(row.quantity) }} {{ row.unit }}</dd>
        </div>
      </dl>
    </section>

    <section v-if="entry.roll_flow || moved || entry.fabric_over_issue" class="fabric-detail-section">
      <h3>{{ entry.restored_segments ? '冲销恢复分段' : '卷料流向与计价段' }}</h3>
      <dl class="fabric-detail-fields">
        <div v-if="entry.roll_flow"><dt>实体卷</dt><dd>{{ entry.roll_flow.roll_no }} · {{ entry.roll_flow.lot }}</dd></div>
        <div v-if="entry.roll_flow && kind === 'ISSUE'"><dt>办理时余卷</dt><dd>{{ fabricQuantity(entry.roll_flow.remaining_quantity) }} {{ unit }}</dd></div>
        <div v-if="moved"><dt>{{ entry.restored_segments ? '恢复数量' : '本笔分段数量' }}</dt><dd>计价 {{ fabricQuantity(moved.priced_quantity) }} · 免费 {{ fabricQuantity(moved.free_quantity) }} {{ unit }}</dd></div>
        <div v-if="entry.fabric_over_issue"><dt>原申请累计超发</dt><dd>{{ fabricQuantity(entry.fabric_over_issue.extra_quantity) }} {{ unit }} · {{ entry.fabric_over_issue.percentage }}%</dd></div>
      </dl>
    </section>
    <section v-if="original || handoverIssue || related?.length || cuttingLine || entry.roll_flow || issuedBatch" class="fabric-detail-section">
      <h3>关联单据</h3>
      <div class="flex flex-wrap gap-2">
        <Button v-if="original" as-child variant="outline"><RouterLink :to="fabricRecord(original.id, original.kind === 'REQUEST')">查看原{{ original.kind === 'REQUEST' ? '领料申请' : '业务单' }}</RouterLink></Button>
        <Button v-if="handoverIssue" as-child variant="outline">
          <RouterLink :to="handoverIssue">查看交接领料单 {{ entry.source_no }} · {{ entry.handover_line_id }}</RouterLink>
        </Button>
        <Button v-if="issuedBatch && !entry.roll_flow" as-child variant="outline">
          <RouterLink :to="fabricRollStock(issuedBatch.id)">查看原批次</RouterLink>
        </Button>
        <Button v-if="issuedBatch?.receipt_record_id" as-child variant="outline">
          <RouterLink :to="receiptHistory(issuedBatch.receipt_record_id, issuedBatch.packaging_group_id)">
            {{ issuedBatch.packaging_group_id ? '原收货包装' : '查看原入库' }}
          </RouterLink>
        </Button>
        <Button v-if="entry.roll_flow" as-child variant="outline"><RouterLink :to="fabricRollStock(entry.roll_flow.batch_id)">原批次及实体卷</RouterLink></Button>
        <Button v-if="entry.roll_flow?.destination_batch_id" as-child variant="outline"><RouterLink :to="fabricRollStock(entry.roll_flow.destination_batch_id)">查看退回或调入的卷</RouterLink></Button>
        <Button v-if="cuttingLine" as-child variant="outline"><RouterLink :to="cuttingDestination(cuttingLine, record.business_date.slice(0, 7), 'materials', 'warehouse', record.id)">查看裁床{{ kind === 'ISSUE' ? '实发与签收' : '原记录' }}</RouterLink></Button>
        <Button v-for="row in related" :key="row.id" as-child variant="outline"><RouterLink :to="row.kind === 'CUTTING_RECEIPT' && cuttingLine ? cuttingDestination(cuttingLine, row.business_date.slice(0, 7), 'materials', 'warehouse', row.id) : fabricRecord(row.id)">{{ operationLabels[row.kind] }} · {{ row.business_date }}</RouterLink></Button>
      </div>
    </section>

    <section v-if="entry.allocations?.length" class="fabric-detail-section">
      <h3>用料分配</h3>
      <dl class="fabric-detail-fields">
        <div v-for="(allocation, index) in entry.allocations" :key="index"><dt>{{ allocation.production_no }}</dt><dd>{{ fabricQuantity(allocation.quantity) }} {{ unit }}</dd></div>
      </dl>
    </section>

    <details class="fabric-detail-section fabric-detail-disclosure">
      <summary>登记与追溯</summary>
      <dl class="fabric-detail-fields fabric-detail-disclosure-body">
        <div><dt>登记时间</dt><dd>{{ formatBusinessDateTime(record.occurred_at) }}</dd></div>
        <div v-if="entry.source_version"><dt>来源版本</dt><dd>{{ entry.source_version }}</dd></div>
        <div class="wide"><dt>本笔记录编号</dt><dd class="fabric-detail-code">{{ record.id }}</dd></div>
        <div v-if="entry.source_line" class="wide"><dt>来源明细编号</dt><dd class="fabric-detail-code">{{ entry.source_line }}</dd></div>
        <div v-if="entry.original_id" class="wide"><dt>关联原单编号</dt><dd class="fabric-detail-code">{{ entry.original_id }}</dd></div>
        <div v-if="entry.task_id" class="wide"><dt>加工任务编号</dt><dd class="fabric-detail-code">{{ entry.task_id }}</dd></div>
        <div v-if="issueGroup" class="wide"><dt>关联领料单</dt><dd class="fabric-detail-code">{{ issueGroup.request_ids.join('、') }}</dd></div>
      </dl>
    </details>
    <template v-if="kind === 'ISSUE' || kind === 'RECEIPT' || $slots.actions" #actions>
      <Button v-if="kind === 'ISSUE'" type="button" variant="outline" @click="emit('print')">打印发料单</Button>
      <Button v-else-if="kind === 'RECEIPT'" as-child variant="outline">
        <RouterLink :to="{ path: '/modules/pmc-warehouse/fabric-warehouse/receipts', query: { factory: 'huakang-c', view: 'history', receipt: record.receipt_record_id || record.id } }">
          查看入库单详情<ArrowUpRight :size="15" aria-hidden="true" />
        </RouterLink>
      </Button>
      <slot name="actions" />
    </template>
  </WarehouseDetailDialog>
</template>
