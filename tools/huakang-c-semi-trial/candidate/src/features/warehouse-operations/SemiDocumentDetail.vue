<script setup lang="ts">
import { FileText } from '@lucide/vue'
import { RouterLink, type RouteLocationRaw } from 'vue-router'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import type { WarehouseDocument, WarehouseOperationKind } from '@/api/warehouseOperations'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { documentProgress, taskSettlement, hasUnissuedRemainder, semiOperationLabel } from './operations'
import { bucketName, safeInventoryText } from './semiInventorySetup'
import { semiDocumentTitle, semiReleaseFields, semiVoucher } from './semiPresentation'
import { semiPaperNumber, semiPrintLabel } from './semiVoucherPrint'

defineProps<{ detail: WarehouseDocument; detailOriginal?: WarehouseDocument; detailArrival?: WarehouseDocument; detailRelease?: WarehouseDocument;
  progressOpen: boolean; readOnlyDesk: boolean; semiDifferences: boolean; destination?: RouteLocationRaw; canIssue: boolean;
  canCorrect: boolean; loading: boolean; printError: string; actions: { kind: WarehouseOperationKind; label: string }[] }>()
const emit = defineEmits<{ close: []; closeAutoFocus: [event: Event]; original: [row: WarehouseDocument]; print: []; issue: []; action: [kind: WarehouseOperationKind] }>()
</script>

<template>
<WarehouseDetailDialog :title="semiOperationLabel(detail.kind)" :description="semiDocumentTitle(detail)" :icon="FileText" wide
  :close-label="progressOpen ? '返回放产追货' : '关闭详情'" @close="emit('close')" @close-auto-focus="emit('closeAutoFocus', $event)">
  <dl class="fabric-detail-section fabric-detail-fields">
    <div><dt>业务日期</dt><dd>{{ detail.business_date }}</dd></div>
    <div><dt>来源</dt><dd>{{ semiVoucher(detail.data.source_no) || '未填写外部凭证' }}<template v-if="semiVoucher(detail.data.source_no) && detail.data.source_line"> / {{ detail.data.source_line }}</template> {{ semiVoucher(detail.data.source_version) }}</dd></div>
    <div><dt>产品</dt><dd>{{ detail.data.item_name || detail.batch_snapshot?.item_name || '—' }} {{ detail.data.item_code || detail.batch_snapshot?.item_code }}</dd></div>
    <div><dt>数量与进度</dt>
      <dd v-if="detail.kind === 'LOCATION_BIND'">数量未变，核实时结余 {{ detail.batch_snapshot?.quantity }} {{ detail.data.unit }}</dd>
      <dd v-else-if="detail.kind === 'TASK_CLOSE'">{{ taskSettlement(detail) }} · 仓内实物不变</dd>
      <dd v-else>{{ detail.data.quantity }} {{ detail.data.unit || detail.batch_snapshot?.unit }}<br />{{ documentProgress(detail) }}</dd>
    </div>
    <div v-if="detail.data.release_link_date"><dt>后补放产归属</dt><dd>补挂业务日 {{detail.data.release_link_date}} · 历史月报保留当日归属，不改写原收货事实。</dd></div>
    <template v-if="detailRelease">
      <div><dt>生产单 / 部位</dt><dd>{{ detailRelease.data.production_no }} · {{ detailRelease.data.part }}</dd></div>
      <div><dt>布标 / 放产明细</dt><dd>{{ detailRelease.data.label_code || '—' }} · {{ semiVoucher(detailRelease.data.source_no) || '原放产单' }} / {{ detailRelease.data.source_line }}</dd></div>
      <template v-for="[key, label] in semiReleaseFields" :key="key"><div v-if="detailRelease.data[key]"><dt>{{ label }}</dt><dd>{{ detailRelease.data[key] }}</dd></div></template>
    </template>
    <div v-if="detail.kind === 'SEMI_RELEASE' && detail.data.due_date"><dt>应收日期</dt><dd>{{ detail.data.due_date }}</dd></div>
    <div v-if="detail.data.original_id || detail.data.task_id">
      <dt>原单 / 加工任务</dt>
      <dd><Button v-if="detailOriginal" variant="link" size="sm" class="h-auto p-0" @click="emit('original', detailOriginal)">{{ semiDocumentTitle(detailOriginal) }}</Button><template v-else>已保留原记录关联</template></dd>
    </div>
    <div v-if="detail.kind === 'TASK_CLOSE'"><dt>结差投入分笔</dt><dd><p v-for="line in detail.data.settled_input_differences || []" :key="line.send_id">{{ line.source_no || '原发出凭证' }}{{ line.source_line ? ' / '+line.source_line : '' }} · {{ line.item_code }} · {{ line.quantity }} {{ line.unit }}</p><span v-if="!detail.data.settled_input_differences?.length">无非零投入差</span></dd></div>
    <div v-if="detail.data.arrival_id"><dt>外发到厂原凭证</dt><dd><Button v-if="detailArrival" variant="link" size="sm" @click="emit('original',detailArrival)">{{detail.data.arrival_source_no}} / {{detail.data.arrival_source_line}}</Button><span v-else>{{detail.data.arrival_source_no}} / {{detail.data.arrival_source_line}}</span></dd></div>
    <div v-if="detail.data.processing_allocations?.length"><dt>实际点收各原发核销</dt><dd><p v-for="line in detail.data.processing_allocations" :key="line.send_id">{{line.source_no}} / {{line.source_line}} · {{line.item_code}} · 核销 {{line.consumed_quantity}} {{line.unit}} · 产出分配 {{line.output_quantity}} {{detail.data.unit}}</p></dd></div>
    <div v-else-if="detail.kind === 'PROCESS_RETURN'"><dt>原发出核销</dt><dd>{{ detail.data.consumed_quantity }} {{ detail.data.consumed_unit || detail.batch_snapshot?.unit }}</dd></div>
    <div v-if="detail.kind === 'STOCKTAKE'"><dt>账面 / 实盘</dt><dd>{{ detail.data.book_quantity }} / {{ detail.data.actual_quantity }} {{ detail.data.unit }}</dd></div>
    <div v-if="detail.kind === 'OPENING' || detail.kind === 'STOCKTAKE'"><dt>库存类型</dt><dd>{{ bucketName(detail.data.batch_bucket) }}</dd></div>
    <div v-if="detail.kind === 'OPENING' && detail.data.import_source"><dt>来源文件</dt><dd>{{ safeInventoryText(detail.data.import_source.filename) }} · 期初库存 · 原表第 {{ detail.data.import_source.row_number }} 行</dd></div>
    <div v-if="detail.kind === 'LOCATION_BIND'"><dt>核实前仓位</dt><dd>{{ detail.batch_snapshot?.location || '未填写' }}</dd></div>
    <div v-if="detail.kind !== 'SEMI_RELEASE'"><dt>仓位 / 批号</dt><dd>{{ detail.data.location || detail.batch_snapshot?.location || '—' }} / {{ detail.data.lot || detail.batch_snapshot?.lot || '—' }}</dd></div>
    <div><dt>加工状态 / 工序</dt><dd>{{ detail.data.process_state || detail.batch_snapshot?.process_state || '—' }}<template v-if="detail.data.purpose"> / {{ detail.data.purpose }}</template></dd></div>
    <div v-if="detail.kind !== 'SEMI_RELEASE'"><dt>往来单位 / 确认人</dt><dd>{{ detail.data.counterparty || '—' }} / {{ detail.data.responsible_person || '—' }}</dd></div>
    <div><dt>依据</dt><dd>{{ semiVoucher(detail.data.reason) || '—' }}</dd></div>
    <div v-if="detail.data.business_note"><dt>业务归属</dt><dd>{{ detail.data.business_note }}</dd></div>
    <div><dt>登记</dt><dd>{{ detail.actor_name }} · {{ formatBusinessDateTime(detail.occurred_at) }}</dd></div>
  </dl>
  <div v-if="detail.kind==='TASK'&&detail.data.task_origin==='EXTERNAL'" class="fabric-detail-section"><RouterLink :to="{path:'/modules/pmc-warehouse/semi-finished-warehouse/receipts',query:{factory:'huakang-c',view:'processing',processing_lane:'tasks',fee_task:detail.id}}" class="semi-source-link" @click="emit('close')">按本委外原单查加工费用 ↗</RouterLink></div>
  <p v-if="printError" role="alert" class="fabric-row-error mx-6 my-3">{{ printError }}</p>
  <section v-if="detail.data.allocations?.length" class="fabric-detail-section">
    <h3>用料分配</h3>
    <p v-for="(allocation, index) in detail.data.allocations" :key="index">{{ allocation.production_no }} · {{ allocation.quantity }}</p>
  </section>
  <details class="fabric-detail-section fabric-detail-disclosure"><summary>单据追溯</summary><dl class="fabric-detail-fields fabric-detail-disclosure-body"><div><dt>追溯编号</dt><dd>{{ semiPaperNumber(detail) }}</dd></div><div v-if="detailOriginal"><dt>原记录</dt><dd>{{ semiPaperNumber(detailOriginal) }}</dd></div></dl></details>
  <template v-if="readOnlyDesk || progressOpen || actions.length || canCorrect || semiPrintLabel(detail) || (hasUnissuedRemainder(detail) && canIssue)" #actions>
    <RouterLink v-if="readOnlyDesk && destination" :to="destination!" class="semi-source-link" @click="emit('close')">{{ semiDifferences ? '前往原单 ↗' : '前往原业务单据 ↗' }}</RouterLink>
    <Button v-if="!readOnlyDesk && hasUnissuedRemainder(detail) && canIssue" :disabled="loading" @click="emit('issue')">办理出库</Button>
    <Button v-if="!semiDifferences && semiPrintLabel(detail)" variant="outline" @click="emit('print')">{{ semiPrintLabel(detail) }}</Button>
    <Button v-if="progressOpen" variant="outline" @click="emit('close')">返回放产追货</Button>
    <Button v-for="action in readOnlyDesk ? [] : actions" :key="action.kind" variant="outline" :disabled="loading" @click="emit('action', action.kind)">{{ action.label }}</Button>
    <Button v-if="!readOnlyDesk && canCorrect" variant="outline" :disabled="loading" @click="emit('action', 'CORRECTION')">冲销</Button>
  </template>
</WarehouseDetailDialog>
</template>
