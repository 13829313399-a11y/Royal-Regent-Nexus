<script setup lang="ts">
import { fabricCustomerLabel } from './fabricDisplay'
import { computed, shallowRef, ref, watch, nextTick } from 'vue'
import { RouterLink } from 'vue-router'
import { handoverDocument, purchaseLocation, purchaseLocationId, receiptStock } from './fabricReceiptLinks'
import { sourceLabel, usageLabel } from './fabricSourceLabels'
import { ArrowUpRight, Boxes, Check, CircleAlert, ClipboardList, RotateCcw } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { fabricReceivingApi, materialCategoryLabels, type FabricReceipt, type HandoverReceiptDetail, type ReceiptLineEvidence } from '@/api/fabricReceiving'
import { getApiErrorMessage } from '@/lib/http'
import { quantityText, receiptQuantity } from './receiptQuantities'
import { purchasePriceText } from './purchasePrice'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import FabricReceiptMetadataDialog from './FabricReceiptMetadataDialog.vue'
import FabricReceiptMetadataHistory from './FabricReceiptMetadataHistory.vue'
import FabricApprovalBackLink from './FabricApprovalBackLink.vue'

const props = defineProps<{ record: FabricReceipt; packagingGroup?: string; canCorrect?: boolean; canRequest?: boolean; canReverse?: boolean }>()
const emit = defineEmits<{ close: []; metadataSaved: []; reverse: [] }>()
const editingMetadata = ref(false)
const handover = shallowRef<HandoverReceiptDetail>()
const packaging = computed(() => props.record.packaging ?? handover.value?.observation?.packaging)
const packagingRows = ref<HTMLElement[]>([])
watch([() => props.packagingGroup, editingMetadata, packaging], async ([group, editing]) => {
  if (!group || editing) return
  await nextTick()
  packagingRows.value.find(node => node.dataset.packagingGroup === group)?.scrollIntoView({ block: 'nearest' })
}, { immediate: true, flush: 'post' })

const isFabric = computed(() => props.record.material_category === 'FABRIC')
const isHandover = computed(() => props.record.receipt_origin === 'HANDOVER' || !!props.record.handover_document_id)
const handoverLoading = ref(false)
const handoverError = ref('')
const detailAttempt = ref(0)
watch([() => isHandover.value ? props.record.id : undefined, detailAttempt, () => props.record.metadata_history?.[0]?.id], async ([id], _, onCleanup) => {
  handover.value = undefined
  handoverError.value = ''
  handoverLoading.value = !!id
  if (!id) return

  const controller = new AbortController()
  onCleanup(() => controller.abort())
  try {
    const detail = await fabricReceivingApi.handoverDetail(id, controller.signal)
    if (!controller.signal.aborted) handover.value = detail
  } catch (error) {
    if (!controller.signal.aborted) handoverError.value = getApiErrorMessage(error)
  } finally {
    if (!controller.signal.aborted) handoverLoading.value = false
  }
}, { immediate: true })

const batches = computed(() => handover.value?.batches ?? props.record.batches)
const observation = computed(() => handover.value?.observation)
const correctedBatches = computed(() => handover.value?.batches.filter(batch => batch.reversal) ?? [])
const allReversed = computed(() => handover.value
  ? batches.value.length > 0 && correctedBatches.value.length === batches.value.length
  : !!props.record.reversed)
const partlyReversed = computed(() => correctedBatches.value.length > 0 && !allReversed.value)
const canEditMetadata = computed(() => (props.canCorrect || props.canRequest)
  && !allReversed.value && (!isHandover.value || !!handover.value))
function metadataSaved() {
  editingMetadata.value = false
  emit('metadataSaved')
}
const originalQuantity = computed(() => handover.value?.original_quantity ?? props.record.quantity)
const shownQuantity = computed(() => partlyReversed.value ? handover.value?.effective_quantity : originalQuantity.value)
const zeroReceipt = computed(() => props.record.stock_posted === false && receiptQuantity(props.record.quantity) === 0n)
const status = computed(() => {
  if (allReversed.value) return { label: '已冲销 · 原单保留', tone: 'reversed', icon: RotateCcw }
  if (partlyReversed.value) return { label: '部分批次已冲销', tone: 'warning', icon: RotateCcw }
  if (zeroReceipt.value) return { label: '零入库差异单', tone: 'warning', icon: CircleAlert }
  return { label: '已入库', tone: 'posted', icon: Check }
})

type DifferenceLine = Omit<ReceiptLineEvidence, 'batch_id' | 'shortage_quantity' | 'shortage_scope' | 'returned_to_supplier' | 'disposition'>
  & Partial<Pick<ReceiptLineEvidence, 'returned_to_supplier' | 'disposition'>>
const differenceLines = computed<DifferenceLine[]>(() => observation.value?.parts ?? props.record.receipt_lines ?? [])
const hasDifference = computed(() => !!observation.value || (!!differenceLines.value.length &&
  [props.record.shortage_quantity, props.record.returned_to_supplier].some(value => (receiptQuantity(value ?? '') ?? 0n) > 0n)))
const summary = computed(() => {
  const evidence = observation.value ?? props.record
  return [
    { label: '送货量', value: evidence.delivered_quantity },
    { label: '实点合计', value: evidence.counted_quantity },
    { label: correctedBatches.value.length ? '原入库合计' : '入库合计', value: observation.value ? originalQuantity.value : props.record.accepted_quantity },
    { label: '短少', value: evidence.shortage_quantity, difference: true },
    { label: '破损合计', value: evidence.damaged_quantity, difference: true },
    { label: '拒收合计', value: evidence.rejected_quantity, difference: true },
    { label: '其他不可用合计', value: evidence.other_unusable_quantity, difference: true },
    ...(!isHandover.value ? [{ label: '退供应商合计', value: props.record.returned_to_supplier, difference: true }] : []),
  ]
})
const differenceColumns = [
  { key: 'counted_quantity', label: '实点' },
  { key: 'damaged_quantity', label: '破损' },
  { key: 'rejected_quantity', label: '拒收' },
  { key: 'other_unusable_quantity', label: '其他不可用' },
  { key: 'accepted_quantity', label: '入库' },
] as const

function displayedQuantity(value?: string | null) {
  if (value == null || value === '') return '—'
  const quantity = receiptQuantity(value)
  return quantity === undefined ? value : quantityText(quantity)
}
</script>

<template>
  <WarehouseDetailDialog v-if="!editingMetadata" title="入库单详情" :description="`${record.subcontract_order_id ? '委外回仓' : isHandover ? '送货单 / 扫码入库' : '手动入库'} · 收货日期 ${record.receipt_date}`"
    :icon="ClipboardList" close-label="关闭入库详情" wide @close="emit('close')">
    <template #status>
      <span class="fabric-detail-badge" :data-tone="status.tone">
        <component :is="status.icon" :size="14" aria-hidden="true" />{{ status.label }}
      </span>
    </template>

    <p v-if="record.subcontract_order_id" class="receipt-detail-hint">
      <RouterLink :to="{path:'/modules/pmc-warehouse/fabric-warehouse/inventory',query:{factory:'huakang-c',view:'subcontract',subcontract_id:record.subcontract_order_id}}" @click="emit('close')">查看原委外单 {{ record.subcontract_order_id }}</RouterLink>
    </p>

    <FabricApprovalBackLink />
    <section class="fabric-detail-overview">
      <div class="fabric-detail-identity">
        <h3>{{ record.facts.material_name || '未填物料名称' }}</h3>
        <p>{{ materialCategoryLabels[record.material_category] || '分类未注明' }} · {{ record.facts.material_code || '未填编码' }}</p>
        <p>{{ sourceLabel(record) }} · {{ usageLabel(record) }}</p>
      </div>
      <dl class="fabric-detail-metrics">
        <div>
          <dt>{{ isHandover && !handover?.has_posting ? (allReversed ? '所选批次原入库' : '所选批次入库') : allReversed ? '原入库数量' : partlyReversed ? '未冲销入库量' : '本次入库' }}</dt>
          <dd><strong>{{ displayedQuantity(shownQuantity) }}</strong> <small>{{ record.unit }}</small></dd>
          <p v-if="partlyReversed" class="receipt-detail-hint">原入库 {{ displayedQuantity(originalQuantity) }} {{ record.unit }}</p>
        </div>
        <div>
          <dt>实物明细</dt>
          <dd><strong>{{ isHandover ? batches.length : (record.receipt_lines?.length || batches.length) }}</strong> <small>项</small></dd>
        </div>
      </dl>
    </section>

    <p v-if="zeroReceipt" class="receipt-detail-alert">
      <CircleAlert :size="17" aria-hidden="true" />
      <span>本次入库 0，全部为差异/退供应商。凭证 {{ record.delivery_reference }}。请在差异明细核对实点及退回数量。</span>
    </p>
    <p v-if="handoverLoading" class="receipt-detail-hint" role="status">正在核对同次收货的分仓与差异…</p>
    <div v-else-if="handoverError" class="receipt-detail-alert" role="alert">
      <CircleAlert :size="17" aria-hidden="true" />
      <span>本次收货汇总读取失败，以下显示所选批次。{{ handoverError }}</span>
      <Button type="button" size="sm" variant="outline" @click="detailAttempt++">重试</Button>
    </div>
    <p v-else-if="handover && !handover.has_posting" class="receipt-detail-hint">
      这笔记录缺少同次收货凭证，以下显示所选批次。
    </p>

    <section v-if="record.reversal && !handover" class="fabric-detail-section receipt-detail-card receipt-detail-reversal">
      <h3><RotateCcw :size="17" aria-hidden="true" />{{ isHandover ? '批次冲销记录' : '整单冲销记录' }}</h3>
      <dl class="receipt-detail-fields">
        <div><dt>冲销日期</dt><dd>{{ record.reversal.date }}</dd></div>
        <div><dt>经办人</dt><dd>{{ record.reversal.actor_name || '—' }}</dd></div>
        <div class="wide"><dt>冲销原因</dt><dd>{{ record.reversal.reason || '—' }}</dd></div>
        <div class="wide"><dt>冲销单号</dt><dd class="receipt-detail-code">{{ record.reversal.id }}</dd></div>
      </dl>
    </section>

    <section v-if="packaging" class="fabric-detail-section receipt-detail-card" aria-label="原收货包装">
      <h3>原收货包装<small v-if="record.reversed">已冲销 · 原记录保留</small></h3>
      <p class="receipt-detail-hint">
        整捆标准 {{ displayedQuantity(packaging.standard_quantity) }} {{ packaging.unit }}/捆
        · 按原实点量记录，仅供交接参考
      </p>
      <ul class="receipt-packaging-history">
        <li v-for="group in packaging.groups" :key="group.id" ref="packagingRows" :data-packaging-group="group.id"
          :class="{ 'receipt-packaging-picked': group.id === packagingGroup }" :aria-current="group.id === packagingGroup ? 'true' : undefined">
          <strong>缸号 {{ group.dye_lot }} · {{ group.location }}</strong>
          <span>实点 {{ displayedQuantity(group.counted_quantity) }} {{ packaging.unit }} · {{ group.whole_bundle_count }} 整捆<template v-if="group.tail_quantity"> · 1 尾捆 {{ displayedQuantity(group.tail_quantity) }} {{ packaging.unit }}</template></span>
        </li>
      </ul>
      <p v-if="packaging.note" class="receipt-detail-hint">包装备注 {{ packaging.note }}</p>
    </section>

    <FabricReceiptMetadataHistory v-if="record.metadata_history?.length" :events="record.metadata_history" />
    <div class="receipt-detail-grid">
      <section v-if="batches.length" class="fabric-detail-section receipt-detail-card">
        <div class="receipt-detail-section-title">
          <h3><Boxes :size="17" aria-hidden="true" />实物批次明细</h3>
          <span v-if="handover?.has_posting && batches.length > 1">同一次收货 · {{ batches.length }} 个入库批次</span>
          <span v-else>{{ batches.length }} 个入库批次</span>
        </div>
        <table aria-label="入库批次明细" class="receipt-detail-batch-table">
          <thead>
            <tr>
              <th scope="col">仓位</th>
              <th v-if="isFabric" scope="col">缸号 / 卷号</th>
              <th scope="col" class="numeric">入库数量</th>
              <th scope="col">入库时质量</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="batch in batches" :key="batch.id">
              <td>
                <strong>{{ batch.location || '—' }}</strong>
                <small v-if="handover && batches.length > 1">
                  <template v-if="batch.id === record.id">当前批次</template>
                  <RouterLink v-else class="receipt-detail-batch-link"
                    :to="{ path: '/modules/pmc-warehouse/fabric-warehouse/receipts', query: { factory: 'huakang-c', view: 'history', receipt: batch.id } }"
                    :aria-label="`查看批次 ${batch.id} 的入库记录`">批次记录</RouterLink>
                </small>
              </td>
              <td v-if="isFabric">{{ batch.dye_lot || '—' }}<small>卷号 {{ batch.roll_no || '—' }}</small></td>
              <td class="numeric">
                <strong>{{ displayedQuantity(batch.quantity) }}</strong> {{ record.unit }}
                <small v-if="batch.customer_name !== undefined && batch.customer_name !== (record.customer_name || '')">客户 {{ fabricCustomerLabel(batch.customer_name) }}</small>
                <small v-if="batch.reversal">已冲销</small>
              </td>
              <td><span class="receipt-detail-quality">待检</span></td>
            </tr>
          </tbody>
        </table>
        <p v-if="handover?.has_posting && !hasDifference" class="receipt-detail-hint">本次收货未登记实点和差异数据。</p>
        <p v-else class="receipt-detail-hint">这里显示入库时的质量状态。后续质检和结余可到库存台账查看。</p>
      </section>
      <section v-else-if="!zeroReceipt" class="fabric-detail-section receipt-detail-card">
        <h3><Boxes :size="17" aria-hidden="true" />实物批次明细</h3>
        <p class="receipt-detail-hint">这笔单据没有记录批次明细。</p>
      </section>

      <section class="fabric-detail-section receipt-detail-card receipt-detail-source">
        <h3>收货与采购来源</h3>
        <dl class="receipt-detail-fields">
          <div class="receipt-detail-supplier"><dt>{{ record.source_type === 'CUSTOMER' ? '客供交接方' : '供应商' }}</dt><dd>{{ record.facts.supplier || '—' }}</dd></div>
          <div v-if="record.facts.order_no"><dt>采购单号</dt><dd>{{ record.facts.order_no }}</dd></div>
          <div><dt>送货依据</dt><dd>{{ record.delivery_reference || '—' }}</dd></div>
          <div v-if="record.delivery_note_date"><dt>送货单日期</dt><dd>{{ record.delivery_note_date }}</dd></div>
          <div><dt>收料客户</dt><dd>{{ fabricCustomerLabel(record.customer_name) }}</dd></div>
          <div v-if="record.purchase_status">
            <dt>采购归属</dt>
            <dd><span v-if="record.purchase_status === 'PENDING'" class="receipt-detail-quality">待补关联</span><template v-else>已补关联采购</template></dd>
          </div>
          <div v-if="record.facts.source_category"><dt>采购类型</dt><dd>{{ record.facts.source_category === 'SUPPLEMENT' ? '补数追货' : '正常采购' }}</dd></div>
          <div v-if="record.procurement_pending_reason" class="wide"><dt>原采购待核对原因</dt><dd>{{ record.procurement_pending_reason }}</dd></div>
          <div v-if="record.delivery_quantity != null && record.delivery_quantity !== ''">
            <dt>本单该采购明细到货量</dt><dd>{{ displayedQuantity(record.delivery_quantity) }} {{ record.unit }}</dd>
          </div>
          <div v-if="record.facts.production_no"><dt>生产 / 放产单号</dt><dd>{{ record.facts.production_no }}</dd></div>
          <div v-if="record.facts.plan_no"><dt>计划跟踪号</dt><dd>{{ record.facts.plan_no }}</dd></div>
          <div v-if="record.facts.contract_no"><dt>合同号</dt><dd>{{ record.facts.contract_no }}</dd></div>
        </dl>
      </section>

      <section v-if="hasDifference" class="fabric-detail-section receipt-detail-card receipt-detail-wide receipt-differences">
        <h3><CircleAlert :size="17" aria-hidden="true" />本次收货差异</h3>
        <dl class="receipt-detail-difference-summary">
          <div v-for="item in summary" :key="item.label"
            :class="{ 'is-difference': item.difference && (receiptQuantity(item.value ?? '') ?? 0n) > 0n }">
            <dt>{{ item.label }}</dt>
            <dd>{{ item.value == null || item.value === '' ? '—' : `${displayedQuantity(item.value)} ${record.unit}` }}</dd>
          </div>
        </dl>
        <p class="receipt-detail-hint" v-if="observation && !observation.complete">
          部分批次只登记了入库数量。下表显示已记录的实点和差异，未完整登记的合计留空。
        </p>
        <p class="receipt-detail-hint" v-else-if="!isHandover">手工入库按实点合计记送货量，纸单短少写备注。各项不可用量已当场退供应商。</p>
        <div class="receipt-detail-difference-scroll" tabindex="0" role="region" :aria-label="isFabric ? '逐卷差异' : '逐项差异'">
          <table class="receipt-detail-difference-table" :class="{ 'receipt-detail-observed-table': isHandover }">
            <thead>
              <tr>
                <th scope="col">{{ isFabric ? '仓位 / 缸号 / 卷号' : '仓位' }}</th>
                <th v-for="column in differenceColumns" :key="column.key" scope="col" class="numeric">{{ column.label }}</th>
                <th v-if="!isHandover" scope="col" class="numeric">退供应商</th>
                <th v-if="!isHandover" scope="col">去向</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(line, index) in differenceLines" :key="index">
                <td>{{ line.location || '—' }}<small v-if="isFabric">{{ line.dye_lot || '—' }} / {{ line.roll_no || '—' }}</small></td>
                <td v-for="column in differenceColumns" :key="column.key" class="numeric">{{ displayedQuantity(line[column.key]) }}</td>
                <td v-if="!isHandover" class="numeric">{{ displayedQuantity(line.returned_to_supplier) }}</td>
                <td v-if="!isHandover">{{ line.disposition === 'RETURNED_TO_SUPPLIER' ? '不可用量当场退供应商' : '可用量入库' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>

    <section v-if="correctedBatches.length" class="fabric-detail-section receipt-detail-card receipt-detail-reversal">
      <h3><RotateCcw :size="17" aria-hidden="true" />批次冲销记录</h3>
      <dl v-for="batch in correctedBatches" :key="batch.id" class="receipt-detail-fields">
        <div><dt>原批次</dt><dd>{{ batch.location }} · {{ displayedQuantity(batch.quantity) }} {{ record.unit }}</dd></div>
        <div><dt>原批次编号</dt><dd class="receipt-detail-code">{{ batch.id }}</dd></div>
        <div><dt>冲销日期 / 经办人</dt><dd>{{ batch.reversal?.date }} / {{ batch.reversal?.actor_name || '—' }}</dd></div>
        <div><dt>冲销单号</dt><dd class="receipt-detail-code">{{ batch.reversal?.id }}</dd></div>
        <div class="wide"><dt>冲销原因</dt><dd>{{ batch.reversal?.reason || '—' }}</dd></div>
      </dl>
    </section>

    <section v-if="record.difference_reason || record.note" class="fabric-detail-section receipt-detail-card">
      <h3>补充说明</h3>
      <dl class="receipt-detail-fields">
        <div v-if="record.difference_reason" class="wide"><dt>超收说明</dt><dd>{{ record.difference_reason }}</dd></div>
        <div v-if="record.note" class="wide"><dt>备注</dt><dd>{{ record.note }}</dd></div>
      </dl>
    </section>

    <details class="fabric-detail-section fabric-detail-disclosure">
      <summary>本次单价与金额</summary>
      <dl class="receipt-detail-fields fabric-detail-disclosure-body">
        <div><dt>{{ isHandover && !record.amount && record.unit_price ? '原送货单价' : '入库单价' }} / 计价单位</dt><dd>{{ record.unit_price || '未记录' }} / {{ record.price_unit || '未注明' }}</dd></div>
        <div><dt>币种</dt><dd>{{ record.currency || '未注明' }}</dd></div>
        <div><dt>{{ isHandover ? '所选入库批次金额' : '本次金额合计' }}</dt><dd>{{ record.amount ? `${record.amount} ${record.currency ?? ''}`.trim() : '未记录' }}</dd></div>
        <div v-if="record.delivery_price && (record.amount || !record.unit_price)">
          <dt>原送货单价</dt><dd>{{ record.delivery_price.unit_price }} {{ record.delivery_price.currency || '币种未注明' }}／{{ record.delivery_price.price_unit || '计价单位未注明' }}</dd>
        </div>
        <div v-if="record.purchase_price">
          <dt>追货表采购参考单价</dt>
          <dd>{{ purchasePriceText(record.purchase_price.unit_price, record.purchase_price.price_unit, record.purchase_price.currency) }}</dd>
        </div>
        <div v-if="record.memo_unit_price"><dt>备注单价</dt><dd>{{ record.memo_unit_price }} {{ record.memo_currency }}／{{ record.memo_price_unit }}</dd></div>
        <div v-if="record.order_basis" class="wide"><dt>{{ isHandover ? '所选批次的订货额度' : '收料时的订货额度' }}</dt><dd>版本 {{ record.order_basis.source_revision }} · 订货 {{ record.order_basis.ordered_quantity ?? '待核对' }} {{ record.unit }} · 此前已占 {{ record.order_basis.occupied_before }} · 本项占用 {{ record.order_basis.occupied_quantity }} · 额度外 {{ record.order_basis.outside_quota_quantity }}</dd></div>
        <div v-if="record.order_basis?.history_estimated" class="wide"><dt>历史占额依据</dt><dd>此前占额含未冻结的历史凭证估算。</dd></div>
        <div class="wide"><dt>价格依据</dt><dd>{{ record.price_basis || '本次入库单价未记录' }}</dd></div>
      </dl>
    </details>

    <details class="fabric-detail-section fabric-detail-disclosure">
      <summary>登记与追溯</summary>
      <dl class="receipt-detail-fields fabric-detail-disclosure-body">
        <div><dt>登记人</dt><dd>{{ record.actor_name || '—' }}</dd></div>
        <div><dt>登记时间</dt><dd>{{ formatBusinessDateTime(record.occurred_at) }}</dd></div>
        <div v-if="record.accounting_month"><dt>记账月份</dt><dd>{{ record.accounting_month }}</dd></div>
        <div><dt>{{ isHandover ? '所选入库批次编号' : '完整入库单号' }}</dt><dd class="receipt-detail-code">{{ record.id }}</dd></div>
        <div v-if="record.source_revision"><dt>采购来源版本</dt><dd>第 {{ record.source_revision }} 版</dd></div>
        <div v-if="record.operation_id && record.source_version"><dt>原单版本</dt><dd>{{ record.source_version }}</dd></div>
        <div class="wide"><dt>来源明细编号</dt><dd class="receipt-detail-code">{{ record.source_line_id || '—' }}</dd></div>
      </dl>
    </details>

    <template #actions>
      <Button v-if="purchaseLocationId(record.purchase_source_id)" as-child variant="soft">
        <RouterLink :to="purchaseLocation(record.purchase_source_id!)" @click="emit('close')">查看采购明细 <ArrowUpRight :size="15" aria-hidden="true" /></RouterLink>
      </Button>
      <Button v-if="canReverse" type="button" variant="outline" @click="emit('reverse')">{{ canCorrect ? '冲销原入库' : '申请冲销原入库' }}</Button>
      <Button v-if="canEditMetadata" type="button" variant="outline" @click="editingMetadata = true">{{ record.subcontract_order_id ? '更正客户名称' : '更正单号 / 缸卷号 / 客户' }}</Button>
      <Button v-if="record.handover_document_id" as-child variant="soft">
        <RouterLink :to="handoverDocument(record.handover_document_id)">
          查看原送货单<ArrowUpRight :size="15" aria-hidden="true" />
        </RouterLink>
      </Button>
      <Button v-if="!zeroReceipt && (record.receipt_origin !== 'SUBCONTRACT' || record.receipt_stock_key)" as-child variant="outline">
        <RouterLink :to="receiptStock(record.receipt_stock_key || record.id)">
          查看本次入库批次<ArrowUpRight :size="15" aria-hidden="true" />
        </RouterLink>
      </Button>
    </template>
  </WarehouseDetailDialog>
  <FabricReceiptMetadataDialog v-if="editingMetadata && canEditMetadata" :target="{ receipt_id: record.id }" :can-direct="!!canCorrect"
    @close="editingMetadata = false" @saved="metadataSaved" />
</template>

<style scoped>
.receipt-packaging-history { margin: 8px 0; display: grid; gap: 4px; }
.receipt-packaging-history li { display: flex; flex-wrap: wrap; gap: 4px 12px; padding: 6px 8px; border-radius: 6px; }
.receipt-packaging-picked { background: var(--accent); outline: 1px solid var(--ring); }
.receipt-detail-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--detail-gap);
}
.receipt-detail-wide, .receipt-detail-source:first-child { grid-column: 1 / -1; }
.receipt-detail-card h3 { display: flex; align-items: center; gap: 7px; font-size: 15px; font-weight: 650; line-height: 1.5; }
.receipt-detail-card h3 svg { flex: none; color: var(--primary); }
.receipt-detail-section-title { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 4px 12px; }
.receipt-detail-section-title > span, .receipt-detail-hint { color: var(--muted-foreground); font-size: 12px; }
.receipt-detail-hint { margin-top: 9px; line-height: 1.55; }
.receipt-detail-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 14px;
  margin: 9px 0 0;
}
.receipt-detail-fields .wide { grid-column: 1 / -1; }
.receipt-detail-fields dt { color: var(--muted-foreground); font-size: 12px; line-height: 1.45; }
.receipt-detail-fields dd {
  margin: 3px 0 0;
  font-size: 13px;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.receipt-detail-code { font-family: var(--font-mono, monospace); }

.receipt-detail-batch-table, .receipt-detail-difference-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  text-align: left;
  font-size: 13px;
  line-height: 1.5;
}
.receipt-detail-batch-table { table-layout: fixed; margin-top: 8px; }
.receipt-detail-batch-table th, .receipt-detail-difference-table th {
  padding: 7px 10px;
  background: var(--muted);
  color: var(--muted-foreground);
  font-size: 12px;
  font-weight: 600;
}
.receipt-detail-batch-table th:first-child { border-radius: 6px 0 0 6px; }
.receipt-detail-batch-table th:last-child { border-radius: 0 6px 6px 0; }
.receipt-detail-batch-table td, .receipt-detail-difference-table td {
  padding: 8px 10px;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
  overflow-wrap: anywhere;
}
.receipt-detail-batch-table .numeric, .receipt-detail-difference-table .numeric { text-align: right; font-variant-numeric: tabular-nums; }
.receipt-detail-batch-table small, .receipt-detail-difference-table small { display: block; margin-top: 3px; color: var(--muted-foreground); font-size: 11px; }
.receipt-detail-batch-link { color: var(--primary); text-decoration: underline; text-underline-offset: 2px; }
.receipt-detail-quality { display: inline-block; padding: 1px 6px; border: 1px solid #fde68a; border-radius: 4px; background: #fffbeb; color: #92400e; font-size: 11px; }

.receipt-detail-alert {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid #fde68a;
  border-radius: 8px;
  background: #fffbeb;
  color: #92400e;
  font-size: 13px;
  line-height: 1.6;
}
.receipt-detail-alert svg { flex: none; margin-top: 2px; }
.receipt-detail-reversal { border-left: 3px solid var(--muted-foreground); }
.receipt-detail-reversal h3 svg { color: var(--muted-foreground); }
.receipt-detail-reversal dl + dl { padding-top: 12px; border-top: 1px solid var(--border); }
.receipt-differences h3 svg { color: #92400e; }
.receipt-detail-difference-summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 1px;
  margin: 12px 0 0;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--border);
}
.receipt-detail-difference-summary > div { min-width: 0; padding: 8px 10px; background: var(--card); }
.receipt-detail-difference-summary > :last-child:nth-child(odd) { grid-column: span 2; }
.receipt-detail-difference-summary dt { color: var(--muted-foreground); font-size: 12px; }
.receipt-detail-difference-summary dd { margin: 3px 0 0; font-size: 14px; font-weight: 600; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.receipt-detail-difference-summary .is-difference { background: #fffbeb; }
.receipt-detail-difference-summary .is-difference dd { color: #92400e; }
.receipt-detail-difference-scroll { margin-top: 10px; overflow-x: auto; border: 1px solid var(--border); border-radius: 8px; }
.receipt-detail-difference-table { min-width: 570px; }
.receipt-detail-observed-table { min-width: 448px; }
.receipt-detail-difference-table .numeric { white-space: nowrap; }
.receipt-detail-difference-table tbody tr:last-child td { border-bottom: 0; }

@media (min-width: 1280px) {
  .receipt-detail-source .receipt-detail-fields { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .receipt-detail-difference-summary {
    grid-template-columns: none;
    grid-auto-flow: column;
    grid-auto-columns: minmax(0, 1fr);
  }
  .receipt-detail-difference-summary > :last-child:nth-child(odd) { grid-column: auto; }
}

@media (max-width: 940px) {
  .receipt-detail-grid { grid-template-columns: minmax(0, 1fr); }
  .receipt-detail-supplier { grid-column: 1 / -1; }
}

@media (max-width: 700px) {
  .receipt-detail-fields { gap: 10px 12px; }
  .receipt-detail-batch-table th, .receipt-detail-batch-table td { padding: 8px 5px; overflow-wrap: anywhere; }
  .receipt-detail-difference-summary { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
