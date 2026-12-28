<script setup lang="ts">
import SemiRepairFeeLink from './SemiRepairFeeLink.vue'
import { packNames, packInspection, receiptMicros, receiptText } from './semiReceiptQuantity'
import { computed } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { attributionDetail } from './semiAttribution'
import { associatedOpening } from './semiReceiptFacts'
import { sumQuantities } from './operations'
import SemiLateReview from './SemiLateReview.vue'
import { FileText } from '@lucide/vue'
import { RouterLink, type RouteLocationRaw } from 'vue-router'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import type { SemiOrderProgress, WarehouseDocument, WarehouseOperationKind } from '@/api/warehouseOperations'
import { formatBusinessDateTime } from '@/lib/dateTime'
import {
  receiptOriginLabels,
  canReviewReceipt,
  receiptReviewLabel,
  documentProgress,
  taskSettlement,
  hasUnissuedRemainder,
  semiOperationLabel,
} from './operations'
import { bucketName, safeInventoryText } from './semiInventorySetup'
import {
  semiControlScope,
  semiDocumentAmount,
  semiDocumentProduct,
  semiLogSubject,
  semiLogReference,
  semiLogReferenceLabel,
  semiDocumentTitle,
  semiReleaseFields,
  semiVoucher,
  semiSourceVersion,
} from './semiPresentation'
import { semiPaperNumber, semiPrintLabel } from './semiVoucherPrint'

const props = defineProps<{
  releaseProgress?: SemiOrderProgress
  releaseDocuments?: WarehouseDocument[]
  detail: WarehouseDocument
  detailOriginal?: WarehouseDocument
  detailArrival?: WarehouseDocument
  detailRelease?: WarehouseDocument
  detailTask?: WarehouseDocument
  detailOldTask?: WarehouseDocument
  protectedMonth?: string
  allowLateReview?: boolean
  progressOpen: boolean
  readOnlyDesk: boolean
  semiDifferences: boolean
  destination?: RouteLocationRaw
  returnLog?: RouteLocationRaw
  canIssue: boolean
  processingDesk?: boolean
  canAttribute?: boolean
  canCorrect: boolean
  canInstantPoint?: boolean
  loading: boolean
  printError: string
  actions: { kind: WarehouseOperationKind; label: string }[]
}>()
const auth = useAuthStore()
const reviewOutside = computed(
  () =>
    props.processingDesk &&
    props.canAttribute &&
    !props.readOnlyDesk &&
    props.detail.kind === 'PROCESS_RETURN' &&
    !!props.detail.data.arrival_id &&
    !props.detail.reversed &&
    !props.protectedMonth,
)

const attribution = computed(() => attributionDetail(props.detail, props.releaseDocuments || []))
const linkedRelease = computed(() =>
  props.detail.data.release_link_id
    ? props.releaseDocuments?.find((r) => r.id === props.detail.data.release_link_id)
    : undefined,
)
const sameHandover = computed(() => {
  const group = props.detail.data.receipt_group_id
  if (!group) return []
  return (props.releaseDocuments || [])
    .filter((row) => row.data.receipt_group_id === group && ['RECEIPT', 'REWORK_RETURN'].includes(row.kind))
    .slice()
    .reverse()
})
const packingSummary = computed(() => {
  const d = props.detail.data
  const total = packInspection(d.receipt_packs || [], d.quantity, !!d.pack_difference_confirmed).total
  const actual = receiptMicros(d.quantity, false)
  if (total === undefined || actual === undefined) return ''
  const difference = actual - total
  return (
    '包装合计 ' +
    receiptText(total) +
    ' ' +
    d.unit +
    (difference === 0n
      ? '，与实点相符'
      : '，实点' +
        (difference > 0n ? '多 ' : '少 ') +
        receiptText(difference < 0n ? -difference : difference) +
        ' ' +
        d.unit +
        (d.pack_difference_confirmed ? '（已核实）' : ''))
  )
})
const mayFee = computed(
  () =>
    !!auth.can?.('semi_operations:read', 'huakang-c', 'pmc-warehouse') &&
    ['operate', 'correct', 'master'].some((k) => auth.can?.('semi_operations:' + k, 'huakang-c', 'pmc-warehouse')),
)
const externalTask = computed(() => props.detail.kind === 'TASK' && props.detail.data.task_origin === 'EXTERNAL')
const taskRoute = computed(() => ({
  path: '/modules/pmc-warehouse/semi-finished-warehouse/receipts',
  query: { factory: 'huakang-c', view: 'processing', processing_lane: 'tasks', task_focus: props.detail.id },
}))
const feeRoute = computed(() => ({
  path: '/modules/pmc-warehouse/semi-finished-warehouse/closing',
  query: {
    factory: 'huakang-c',
    view: 'reconciliation',
    month: props.detail.business_date.slice(0, 7),
    fee_task: props.detail.id,
    fee_open: '1',
  },
}))
const opening = computed(() =>
  props.releaseProgress && props.detail.kind === 'SEMI_RELEASE'
    ? associatedOpening(props.releaseProgress, props.detail, props.releaseDocuments ?? [])
    : undefined,
)
const currentStock = computed(() =>
  sumQuantities(
    (props.releaseProgress?.stock ?? [])
      .filter(
        (s) =>
          s.item_code === props.detail.data.item_code &&
          s.process_state === props.detail.data.process_state &&
          s.unit === props.detail.data.unit,
      )
      .map((s) => s.quantity),
  ),
)
function titlePrefix(row: WarehouseDocument) {
  const title = semiDocumentTitle(row)
  const suffix = semiDocumentAmount(row)
  return suffix && title.endsWith(' · ' + suffix) ? title.slice(0, -suffix.length - 3) + ' · ' : title
}
function titleAmount(row: WarehouseDocument) {
  const suffix = semiDocumentAmount(row)
  return suffix && semiDocumentTitle(row).endsWith(' · ' + suffix) ? suffix : ''
}
const emit = defineEmits<{
  attribution: []
  lateReviewed: []
  close: []
  closeAutoFocus: [event: Event]
  original: [row: WarehouseDocument]
  print: []
  issue: []
  instantPoint: []
  action: [kind: WarehouseOperationKind]
}>()
</script>

<template>
  <WarehouseDetailDialog
    :title="
      detail.kind === 'TASK'
        ? externalTask
          ? '查看委外原单'
          : '查看加工任务'
        : '查看' + semiOperationLabel(detail.kind).replace(/^登记/, '')
    "
    :description="
      detail.data.source_meta ? undefined : titlePrefix(detail) + titleAmount(detail).replace(' ', '\u00a0')
    "
    :icon="FileText"
    wide
    :close-label="progressOpen ? '返回放产追货' : '关闭详情'"
    @close="emit('close')"
    @close-auto-focus="emit('closeAutoFocus', $event)"
  >
    <p v-if="protectedMonth && !detail.data.source_meta" class="fabric-message" role="status">
      {{ protectedMonth }} 已锁账，原单不能冲销。后续实物变动按实际日期另记。
    </p>
    <dl v-if="detail.data.source_meta" class="fabric-detail-section fabric-detail-fields semi-document-fields">
      <div v-if="semiLogSubject(detail)">
        <dt>{{ detail.kind.startsWith('MASTER_') ? '资料' : '业务事项' }}</dt>
        <dd>{{ semiLogSubject(detail) }}</dd>
      </div>
      <div v-if="semiLogReference(detail)">
        <dt>{{ semiLogReferenceLabel(detail) }}</dt>
        <dd>{{ semiLogReference(detail) }}</dd>
      </div>
      <div v-if="semiVoucher(detail.data.reason)">
        <dt>{{ detail.kind.startsWith('STOCKTAKE_') ? '盘点进展' : '结果与依据' }}</dt>
        <dd>{{ semiVoucher(detail.data.reason) }}</dd>
      </div>
      <div>
        <dt>业务日期</dt>
        <dd>{{ detail.business_date }}</dd>
      </div>
      <div>
        <dt>经办人</dt>
        <dd>{{ detail.actor_name }}</dd>
      </div>
      <div>
        <dt>登记时间</dt>
        <dd>{{ formatBusinessDateTime(detail.occurred_at) }}</dd>
      </div>
    </dl>
    <dl v-else-if="attribution" class="fabric-detail-section fabric-detail-fields semi-document-fields">
      <div>
        <dt>原收货</dt>
        <dd>
          <Button
            v-if="attribution.source"
            variant="link"
            size="sm"
            class="h-auto p-0"
            @click="emit('original', attribution.source)"
            >{{ semiDocumentTitle(attribution.source) }}</Button
          >
          <template v-else>{{ semiLogReference(detail) }}</template>
        </dd>
      </div>
      <div>
        <dt>{{ attribution.decision ? '审批结果' : '办理状态' }}</dt>
        <dd>{{ attribution.outcome }}</dd>
      </div>
      <div>
        <dt>{{ attribution.external ? '原委外单' : '原归属' }}</dt>
        <dd>{{ attribution.before }}</dd>
      </div>
      <div>
        <dt>{{ attribution.external ? '目标委外单' : '申请归属' }}</dt>
        <dd v-for="target in attribution.targets" :key="target">{{ target }}</dd>
      </div>
      <div v-if="attribution.request.data.evidence">
        <dt>核对依据</dt>
        <dd>{{ semiVoucher(attribution.request.data.evidence) }}</dd>
      </div>
      <div>
        <dt>申请原因</dt>
        <dd>{{ semiVoucher(attribution.request.data.reason) }}</dd>
      </div>
      <div>
        <dt>申请人 / 办理日</dt>
        <dd>{{ attribution.request.actor_name }} · {{ attribution.request.business_date }}</dd>
      </div>
      <div v-if="attribution.decision">
        <dt>{{ attribution.rejected ? '驳回原因' : '审批意见' }}</dt>
        <dd>{{ semiVoucher(detail.data.reason) }}</dd>
      </div>
      <div v-if="attribution.decision">
        <dt>审批人 / 审批日</dt>
        <dd>{{ detail.actor_name }} · {{ detail.business_date }}</dd>
      </div>
      <div>
        <dt>登记时间</dt>
        <dd>{{ formatBusinessDateTime(detail.occurred_at) }}</dd>
      </div>
    </dl>
    <dl
      v-else
      class="fabric-detail-section fabric-detail-fields semi-document-fields"
      :class="{ 'semi-late-detail': detail.kind === 'PROCESS_LATE_RETURN' }"
    >
      <div>
        <dt>{{ detail.data.opening_carry ? '期初截止日' : '实际业务日期' }}</dt>
        <dd>{{ detail.business_date }}</dd>
      </div>
      <div v-if="detail.data.semi_accounting_period || detail.data.semi_source_table_month">
        <dt>{{ detail.data.semi_source_table_month ? '核算期 / 原表' : '核算期' }}</dt>
        <dd>
          {{ detail.data.semi_accounting_period || detail.business_date.slice(0, 7) }}
          <template v-if="detail.data.semi_source_table_month">/ {{ detail.data.semi_source_table_month }}</template>
        </dd>
      </div>
      <div v-if="semiVoucher(detail.data.source_no) || semiSourceVersion(detail.data)">
        <dt>来源凭证</dt>
        <dd>
          {{ semiVoucher(detail.data.source_no)
          }}<template v-if="semiVoucher(detail.data.source_no) && detail.data.source_line">
            / {{ detail.data.receipt_line_kind === 'SYSTEM_SEQUENCE' ? '系统明细 ' : ''
            }}{{ detail.data.source_line }}</template
          >
          {{ semiSourceVersion(detail.data) }}
        </dd>
      </div>
      <div>
        <dt>产品</dt>
        <dd>
          {{ semiDocumentProduct(detail) || '—' }}
          {{ detail.data.item_code || detail.batch_snapshot?.item_code }}
        </dd>
      </div>
      <div>
        <dt>数量与进度</dt>
        <dd v-if="detail.kind === 'PACK_SEND' && !detail.reversed">{{ documentProgress(detail) }}</dd>
        <dd v-else-if="semiControlScope(detail)">
          {{ semiControlScope(detail)
          }}<template v-if="detail.batch_snapshot?.quantity && detail.batch_snapshot.unit"> · 库存数量不变</template>
          <br />{{ documentProgress(detail) }}
        </dd>
        <dd v-else-if="detail.kind === 'TASK_CLOSE'">{{ taskSettlement(detail) }} · 仓内实物不变</dd>
        <dd v-else>
          <span class="semi-doc-quantity"
            >{{ detail.data.quantity }} {{ detail.data.unit || detail.batch_snapshot?.unit }}</span
          ><br />{{ documentProgress(detail) }}
        </dd>
      </div>
      <div v-if="detail.data.opening_carry">
        <dt>期初承接原证</dt>
        <dd>
          <template v-if="detail.data.carry_source_date">原凭证日期 {{ detail.data.carry_source_date }} · </template
          >{{ detail.kind === 'OPENING' ? '仓内实物期初' : '历史已办量仅供续办' }}
          <template v-if="detail.kind === 'TASK'"
            >截止累计收 {{ detail.data.opening_received }}，已领 {{ detail.data.opening_issued }}
            {{ detail.data.unit }}。</template
          >
        </dd>
      </div>
      <div v-if="detail.kind === 'RECEIPT' && detail.data.receipt_origin">
        <dt>收货时登记的来源</dt>
        <dd>
          {{ receiptOriginLabels[detail.data.receipt_origin] || '其他'
          }}<template v-if="detail.data.receipt_order_ref">
            · 纸单生产单号 {{ semiVoucher(detail.data.receipt_order_ref) }}</template
          >
        </dd>
      </div>
      <div v-if="detail.data.receipt_packs?.length">
        <dt>箱袋明细与实点</dt>
        <dd>
          <p v-for="(p, i) in detail.data.receipt_packs" :key="i">
            {{ packNames[p.kind] }} <template v-if="p.kind !== 'LOOSE'">{{ p.count }} × {{ p.per_pack }} = </template
            >{{ p.total }} {{ detail.data.unit }}
          </p>
          <strong>{{ packingSummary }}</strong>
        </dd>
      </div>
      <div v-if="detail.data.receipt_group_id">
        <dt>纸单原报与实点</dt>
        <dd>
          原报 {{ detail.data.reported_quantity }} {{ detail.data.unit
          }}<template v-if="Number(detail.data.delivery_difference)"
            >，实点 {{ detail.data.quantity }} {{ detail.data.unit }}，相差 {{ detail.data.delivery_difference }}
            {{ detail.data.unit }}</template
          ><template v-else>，与实点相符</template
          ><template v-if="detail.data.source_department"> · 来单部门 {{ detail.data.source_department }}</template>
        </dd>
      </div>
      <div v-if="detail.kind === 'PACK_RECEIVE'">
        <dt>签收来源</dt>
        <dd>
          {{
            detail.data.source_system === 'PACKAGING_HANDOFF'
              ? '包装岗位来源回执'
              : '历史代录（只读，不代表新包装授权）'
          }}
          · {{ detail.data.responsible_person || '原确认人未留存' }}
        </dd>
      </div>
      <div v-if="detail.kind === 'PACK_RETURN_NOTICE'">
        <dt>退料提出</dt>
        <dd>只记录包装提出，不改变库存。已关联实收 {{ detail.actual_returned || '0' }} {{ detail.data.unit }}</dd>
      </div>
      <div v-if="detail.data.requesting_department">
        <dt>原申请来单部门 / 实际领用方</dt>
        <dd>{{ detail.data.requesting_department }} / {{ detail.data.counterparty }}</dd>
      </div>
      <div v-if="detail.data.review_request_id">
        <dt>原审批</dt>
        <dd>
          <RouterLink
            :to="{
              path: '/modules/pmc-warehouse/semi-finished-warehouse/exceptions',
              query: { factory: 'huakang-c', view: 'differences', review: detail.data.review_request_id },
            }"
            @click="emit('close')"
            >查看原审批 ↗</RouterLink
          ><span v-if="detail.data.borrow_source_order">
            原生产单 {{ detail.data.borrow_source_order }} → 实际领用 {{ detail.data.borrow_target_order }}</span
          >
        </dd>
      </div>

      <div v-if="detail.kind === 'PROCESS_REALLOCATE'">
        <dt>原料分摊调整（产出不变）</dt>
        <dd>
          <p v-for="(a, i) in detail.data.after_allocations" :key="a.send_id">
            原发 {{ i + 1 }}：{{ detail.data.before_allocations?.[i]?.consumed_quantity }} → {{ a.consumed_quantity }}
            {{ a.unit }} · 产出 {{ a.output_quantity }} {{ detail.data.unit }}
          </p>
        </dd>
      </div>
      <div v-if="detail.data.release_link_date">
        <dt>归属调整</dt>
        <dd>
          {{ detail.data.release_link_date
          }}<template v-if="linkedRelease?.kind === 'F2_ATTRIBUTION'">
            · {{ linkedRelease.actor_name
            }}<template v-if="linkedRelease.data.evidence"> · {{ semiVoucher(linkedRelease.data.evidence) }}</template>
            <span>。仅调整归属，不能直接冲销实物。</span> </template
          ><template v-else> · 历史月报保留当日归属</template>
        </dd>
      </div>
      <template v-if="detailRelease">
        <div>
          <dt>生产单 / 部位</dt>
          <dd>
            {{ [detailRelease.data.production_no, detailRelease.data.part].filter(Boolean).join(' · ') || '未注明' }}
          </dd>
        </div>
        <div>
          <dt>{{ detailRelease.data.label_code ? '布标 / ' : '' }}放产明细</dt>
          <dd>
            <template v-if="detailRelease.data.label_code">{{ detailRelease.data.label_code }} · </template
            >{{ semiVoucher(detailRelease.data.source_no) || '原放产单' }} / {{ detailRelease.data.source_line }}
          </dd>
        </div>
        <template v-for="[key, label] in semiReleaseFields" :key="key"
          ><div v-if="detailRelease.data[key]">
            <dt>{{ label }}</dt>
            <dd>{{ detailRelease.data[key] }}</dd>
          </div></template
        >
      </template>
      <div v-if="detail.kind === 'SEMI_RELEASE' && detail.data.due_date">
        <dt>应收日期</dt>
        <dd>{{ detail.data.due_date }}</dd>
      </div>
      <div v-if="detail.data.original_id || detail.data.task_id">
        <dt>
          {{
            detailOriginal?.kind === 'REQUEST'
              ? '领料申请'
              : detailOriginal?.kind === 'TASK'
                ? '原加工任务'
                : '关联原单'
          }}
        </dt>
        <dd>
          <Button
            v-if="detailOriginal"
            variant="link"
            size="sm"
            class="h-auto p-0"
            @click="emit('original', detailOriginal)"
            >{{ titlePrefix(detailOriginal) }}<span class="semi-doc-quantity">{{ titleAmount(detailOriginal) }}</span
            ><template v-if="detailOriginal.data.source_line">
              · 行 {{ detailOriginal.data.source_line }}</template
            ></Button
          ><template v-else>已保留原记录关联</template>
        </dd>
      </div>
      <div v-if="detail.kind === 'TASK_CLOSE'">
        <dt>结差投入分笔</dt>
        <dd>
          <p v-for="line in detail.data.settled_input_differences || []" :key="line.send_id">
            {{ line.source_no || '原发出凭证' }}{{ line.source_line ? ' / ' + line.source_line : '' }} ·
            {{ line.item_code }} · {{ line.quantity }} {{ line.unit }}
          </p>
          <span v-if="!detail.data.settled_input_differences?.length">无非零投入差</span>
        </dd>
      </div>
      <div v-if="detailTask && detail.data.arrival_id">
        <dt>当前委外原单</dt>
        <dd>
          <Button variant="link" size="sm" @click="emit('original', detailTask)"
            >{{ titlePrefix(detailTask) }}<span class="semi-doc-quantity">{{ titleAmount(detailTask) }}</span></Button
          ><template v-if="detailOldTask"
            ><br />更正前原委外：<Button variant="link" size="sm" @click="emit('original', detailOldTask)"
              >{{ titlePrefix(detailOldTask)
              }}<span class="semi-doc-quantity">{{ titleAmount(detailOldTask) }}</span></Button
            >
            · 实物不增减</template
          >
        </dd>
      </div>
      <div v-if="detail.kind === 'F2_OUTSIDE_ATTRIBUTION'">
        <dt>原委外 → 正确委外</dt>
        <dd>
          {{ detail.data.before_task_no }} → {{ detail.data.target_task_no }}；沿原发与原点收调整归属，不重记数量。
        </dd>
      </div>
      <div v-if="detail.data.arrival_id">
        <dt>外发到厂原凭证</dt>
        <dd>
          <Button v-if="detailArrival" variant="link" size="sm" @click="emit('original', detailArrival)">{{
            [semiVoucher(detail.data.arrival_source_no), detail.data.arrival_source_line].filter(Boolean).join(' / ') ||
            '到厂记录'
          }}</Button
          ><span v-else>{{
            [semiVoucher(detail.data.arrival_source_no), detail.data.arrival_source_line].filter(Boolean).join(' / ') ||
            '到厂记录'
          }}</span>
        </dd>
      </div>
      <div v-if="detail.data.processing_allocations?.length">
        <dt>实际点收各原发核销</dt>
        <dd>
          <p v-for="line in detail.data.processing_allocations" :key="line.send_id">
            {{ [semiVoucher(line.source_no), line.source_line].filter(Boolean).join(' / ') || '原发明细' }} ·
            {{ line.item_code }} · 核销
            <span class="semi-doc-quantity">{{ line.consumed_quantity }} {{ line.unit }}</span> · 产出分配
            <span class="semi-doc-quantity">{{ line.output_quantity }} {{ detail.data.unit }}</span>
          </p>
        </dd>
      </div>
      <div v-else-if="detail.kind === 'PROCESS_RETURN'">
        <dt>原发出核销</dt>
        <dd>{{ detail.data.consumed_quantity }} {{ detail.data.consumed_unit || detail.batch_snapshot?.unit }}</dd>
      </div>
      <div v-if="detail.kind === 'STOCKTAKE'">
        <dt>账面 / 实盘</dt>
        <dd>{{ detail.data.book_quantity }} / {{ detail.data.actual_quantity }} {{ detail.data.unit }}</dd>
      </div>
      <div v-if="detail.kind === 'OPENING' || detail.kind === 'STOCKTAKE'">
        <dt>库存类型</dt>
        <dd>{{ bucketName(detail.data.batch_bucket) }}</dd>
      </div>
      <div v-if="detail.kind === 'OPENING' && detail.data.import_source">
        <dt>来源文件</dt>
        <dd>
          {{ safeInventoryText(detail.data.import_source.filename) }} · 期初库存 · 原表第
          {{ detail.data.import_source.row_number }} 行
        </dd>
      </div>
      <div v-if="detail.kind === 'LOCATION_BIND'">
        <dt>核实前仓位</dt>
        <dd>{{ detail.batch_snapshot?.location || '未填写' }}</dd>
      </div>
      <div
        v-if="
          detail.kind !== 'SEMI_RELEASE' &&
          (detail.data.location || detail.batch_snapshot?.location || detail.data.lot || detail.batch_snapshot?.lot)
        "
      >
        <dt>仓位 / 批号</dt>
        <dd>
          {{
            [detail.data.location || detail.batch_snapshot?.location, detail.data.lot || detail.batch_snapshot?.lot]
              .filter(Boolean)
              .join(' / ')
          }}
        </dd>
      </div>
      <div v-if="detail.data.process_state || detail.batch_snapshot?.process_state">
        <dt>加工状态 / 工序</dt>
        <dd>{{ detail.data.process_state || detail.batch_snapshot?.process_state }}</dd>
      </div>
      <div v-if="detail.data.purpose">
        <dt>{{ detail.kind === 'REWORK_SEND' ? '送修原因' : '用途' }}</dt>
        <dd>{{ detail.data.purpose }}</dd>
      </div>
      <div v-if="detail.kind !== 'SEMI_RELEASE' && detail.data.counterparty">
        <dt>{{ detail.kind === 'ISSUE' ? '领用方' : '往来单位' }}</dt>
        <dd>{{ detail.data.counterparty }}</dd>
      </div>
      <div v-if="detail.data.responsible_person">
        <dt>确认人</dt>
        <dd>{{ detail.data.responsible_person }}</dd>
      </div>
      <div v-if="semiVoucher(detail.data.reason)">
        <dt>依据</dt>
        <dd>{{ semiVoucher(detail.data.reason) }}</dd>
      </div>
      <div v-if="detail.data.business_note">
        <dt>业务归属</dt>
        <dd>{{ detail.data.business_note }}</dd>
      </div>
      <div>
        <dt>登记</dt>
        <dd>{{ detail.actor_name }} · {{ formatBusinessDateTime(detail.occurred_at) }}</dd>
      </div>
    </dl>
    <p v-if="opening && releaseProgress" class="fabric-message">
      有关联期初 {{ opening.quantity }} {{ detail.data.unit }}，历史收货待核。系统累计实收
      {{ releaseProgress.received }} {{ detail.data.unit }}（不含期初），当前本工序在库 {{ currentStock }}
      {{ detail.data.unit }}，名义待收差额 {{ releaseProgress.pending_receipt }}
      {{ detail.data.unit }}（未证实欠交，也不能推定已交完）。
    </p>
    <SemiLateReview
      v-if="detail.kind === 'PROCESS_LATE_RETURN'"
      :id="detail.id"
      :allow="!!allowLateReview"
      @saved="emit('lateReviewed')"
    />
    <div v-if="mayFee && detail.rework_send_id && !detail.reversed" class="fabric-detail-section semi-task-links">
      <RouterLink
        :to="{
          path: '/modules/pmc-warehouse/semi-finished-warehouse/exceptions',
          query: { factory: 'huakang-c', view: 'rework', rework_lane: 'sends', record: detail.rework_send_id },
        }"
        class="semi-source-link"
        @click="emit('close')"
        >查看原送修 ↗</RouterLink
      >
      <SemiRepairFeeLink :row="detail" explain />
    </div>
    <div v-if="externalTask" class="fabric-detail-section semi-task-links">
      <Button v-if="canInstantPoint && !readOnlyDesk" :disabled="loading" size="sm" @click="emit('instantPoint')"
        >当场点收</Button
      ><RouterLink :to="taskRoute" class="semi-source-link" @click="emit('close')">返回本单到厂／待点收 ↗</RouterLink
      ><RouterLink v-if="mayFee" :to="feeRoute" class="semi-source-link" @click="emit('close')"
        >按本委外原单查加工费用 ↗</RouterLink
      ><span v-else>费用核对需仓管或有权人员。</span>
    </div>
    <p v-if="printError" role="alert" class="fabric-row-error mx-6 my-3">{{ printError }}</p>
    <section v-if="!attribution && detail.data.allocations?.length" class="fabric-detail-section">
      <h3>用料分配</h3>
      <p v-for="(allocation, index) in detail.data.allocations" :key="index">
        {{ allocation.production_no }} · {{ allocation.quantity }}
      </p>
    </section>
    <details v-if="sameHandover.length > 1" class="fabric-detail-section fabric-detail-disclosure">
      <summary>同趟交接凭证与实点差异（{{ sameHandover.length }} 行）</summary>
      <dl class="fabric-detail-fields fabric-detail-disclosure-body semi-trip">
        <div v-for="row in sameHandover" :key="row.id">
          <dt>
            {{ row.data.receipt_line_kind === 'SYSTEM_SEQUENCE' ? '明细' : '原行' }} {{ row.data.source_line }} ·
            {{ semiDocumentProduct(row) }} · {{ row.data.process_state
            }}<strong v-if="row.id === detail.id">（本行）</strong>
          </dt>
          <dd>
            {{
              row.data.receipt_class === 'REWORK_UNLINKED'
                ? '待关联返修'
                : row.kind === 'REWORK_RETURN' || row.data.receipt_class === 'REWORK_LINKED'
                  ? '返修回仓'
                  : '正常货'
            }}
            · 原报 {{ row.data.reported_quantity }} {{ row.data.unit }} · 实点 {{ row.data.quantity }}
            {{ row.data.unit }} · 差 {{ row.data.delivery_difference }} {{ row.data.unit }}
            <strong v-if="row.reversed"> · 已冲销</strong>
          </dd>
        </div>
      </dl>
    </details>
    <details class="fabric-detail-section fabric-detail-disclosure">
      <summary>单据追溯</summary>
      <dl class="fabric-detail-fields fabric-detail-disclosure-body">
        <div>
          <dt>追溯编号</dt>
          <dd>{{ semiPaperNumber(detail) }}</dd>
        </div>
        <div v-if="detailOriginal">
          <dt>原记录</dt>
          <dd>{{ semiPaperNumber(detailOriginal) }}</dd>
        </div>
      </dl>
    </details>
    <template
      v-if="
        reviewOutside ||
        (canAttribute && canReviewReceipt(detail)) ||
        readOnlyDesk ||
        progressOpen ||
        actions.length ||
        canCorrect ||
        semiPrintLabel(detail) ||
        (hasUnissuedRemainder(detail) && canIssue)
      "
      #actions
    >
      <RouterLink v-if="returnLog" :to="returnLog" class="semi-source-link" @click="emit('close')"
        >返回操作日志 ↗</RouterLink
      >
      <RouterLink
        v-if="readOnlyDesk && destination"
        :to="destination!"
        class="semi-source-link"
        @click="emit('close')"
        >{{ semiDifferences ? '前往原单 ↗' : '前往原业务单据 ↗' }}</RouterLink
      >
      <Button
        v-if="!readOnlyDesk && hasUnissuedRemainder(detail) && canIssue"
        :disabled="loading"
        @click="emit('issue')"
        >办理出库</Button
      >
      <Button v-if="reviewOutside" variant="outline" :disabled="loading" @click="emit('attribution')"
        >申请更正委外原单</Button
      >
      <Button
        v-else-if="canAttribute && !readOnlyDesk && canReviewReceipt(detail)"
        variant="outline"
        :disabled="loading"
        @click="emit('attribution')"
        >{{ receiptReviewLabel(detail) }}</Button
      >
      <Button v-if="!semiDifferences && semiPrintLabel(detail)" variant="outline" @click="emit('print')">{{
        semiPrintLabel(detail)
      }}</Button>
      <Button v-if="progressOpen" variant="outline" @click="emit('close')">返回放产追货</Button>
      <Button
        v-for="action in readOnlyDesk ? [] : externalTask ? actions.filter((a) => a.kind !== 'TASK_CLOSE') : actions"
        :key="action.kind"
        :variant="['REQUEST_CLOSE', 'REWORK_CLOSE', 'DEFECT_SCRAP'].includes(action.kind) ? 'destructive' : 'outline'"
        :disabled="loading"
        @click="emit('action', action.kind)"
        >{{ action.label }}</Button
      >
      <details
        v-if="externalTask && !readOnlyDesk && (canCorrect || actions.some((a) => a.kind === 'TASK_CLOSE'))"
        class="semi-task-danger"
      >
        <summary>结单／更正</summary>
        <Button
          v-for="action in actions.filter((a) => a.kind === 'TASK_CLOSE')"
          :key="action.kind"
          size="sm"
          variant="destructive"
          :disabled="loading"
          @click="emit('action', action.kind)"
          >{{ action.label }}</Button
        ><Button
          v-if="canCorrect"
          size="sm"
          variant="destructive"
          :disabled="loading"
          @click="emit('action', 'CORRECTION')"
          >冲销</Button
        >
      </details>
      <Button
        v-else-if="!readOnlyDesk && canCorrect"
        variant="destructive"
        :disabled="loading"
        @click="emit('action', 'CORRECTION')"
        >{{ detail.kind === 'REQUEST_CLOSE' ? '撤销关闭并恢复未发余量' : '冲销' }}</Button
      >
    </template>
  </WarehouseDetailDialog>
</template>

<style scoped>
.semi-trip {
  grid-template-columns: 1fr;
  overflow-wrap: anywhere;
}
.semi-trip strong {
  color: var(--primary);
}
.semi-task-links {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}
.semi-task-danger {
  max-width: 100%;
  padding: 4px;
  color: var(--muted-foreground);
}
.semi-task-danger summary {
  cursor: pointer;
  padding: 6px;
}
.semi-doc-quantity {
  display: inline-block;
  white-space: nowrap;
}
.semi-document-fields > div,
.semi-document-fields dd,
.semi-document-fields dt {
  min-width: 0;
  max-width: 100%;
  overflow-wrap: anywhere;
}
.semi-document-fields dd :deep(button),
.semi-document-fields dd :deep(a) {
  white-space: normal;
  text-align: left;
  max-width: 100%;
  min-width: 0;
  min-height: 0;
  height: auto;
  display: inline;
  overflow-wrap: anywhere;
  padding: 0;
}
@media (max-width: 700px) {
  .semi-document-fields {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 700px) {
  .semi-late-detail {
    grid-template-columns: minmax(0, 1fr) !important;
  }
  .semi-late-detail > div,
  .semi-late-detail dd,
  .semi-late-detail dt {
    min-width: 0;
    max-width: 100%;
    overflow-wrap: anywhere;
  }
  .semi-late-detail dd :deep(button) {
    white-space: normal;
    text-align: left;
    max-width: 100%;
    display: inline;
    overflow-wrap: anywhere;
  }
}
</style>
