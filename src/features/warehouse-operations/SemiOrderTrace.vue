<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ClipboardList } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { documentProgress, operationLabels, sumQuantities } from './operations'
import type { SemiOrderProgress, WarehouseDocument } from '@/api/warehouseOperations'
import { associatedOpening } from './semiReceiptFacts'
import { semiDocumentTitle, semiReleaseFields, semiVoucher } from './semiPresentation'
import { openSemiVoucher, semiPaperNumber, semiPrintLabel } from './semiVoucherPrint'

const props = defineProps<{
  open: boolean
  order: SemiOrderProgress
  release: WarehouseDocument
  documents: WarehouseDocument[]
  canOperate: boolean
}>()
const emit = defineEmits<{
  plan: [row: WarehouseDocument]
  close: []
  closeAutoFocus: [event: Event]
  detail: [row: WarehouseDocument]
  receipt: []
}>()

const opening = computed(() => associatedOpening(props.order, props.release, props.documents))
const page = ref(0)
const pageSize = 20
const visible = computed(() => props.documents.slice(page.value * pageSize, (page.value + 1) * pageSize))
const taskUnits = computed(
  () => new Map(props.documents.filter((row) => row.kind === 'TASK').map((row) => [row.id, row.data.unit])),
)
const documentsById = computed(() => new Map(props.documents.map((row) => [row.id, row])))
const printError = ref('')
let detailTrigger = ''
function openDocument(row: WarehouseDocument) {
  detailTrigger = `trace-detail:${row.id}`
  emit('detail', row)
}
function restoreDetailTrigger(event: Event) {
  if (!detailTrigger) return
  const target = [...document.querySelectorAll<HTMLElement>('[data-semi-focus]')].find(
    (element) => element.dataset.semiFocus === detailTrigger,
  )
  detailTrigger = ''
  if (target) {
    event.preventDefault()
    target.focus()
  }
}
function print(row: WarehouseDocument) {
  printError.value = openSemiVoucher(row, { release: props.release, task: documentsById.value.get(row.data.task_id) })
}
function originalLabel(row: WarehouseDocument) {
  const id = row.data.original_id || row.data.task_id
  if (!id) return ''
  const original = documentsById.value.get(id)
  return original ? semiDocumentTitle(original) : '已保留原记录关联'
}
watch(
  () => props.documents.length,
  (length) => {
    page.value = Math.min(page.value, Math.max(0, Math.ceil(length / pageSize) - 1))
  },
)
</script>

<template>
  <WarehouseDetailDialog
    :open="open"
    :title="`放产追货 · ${release.data.production_no}`"
    :description="`${release.data.part}${release.data.label_code ? ` · 布标 ${release.data.label_code}` : ''}`"
    :icon="ClipboardList"
    close-label="关闭放产追货"
    wide
    @close="$emit('close')"
    @open-auto-focus="restoreDetailTrigger"
    @close-auto-focus="$emit('closeAutoFocus', $event)"
  >
    <div class="fabric-detail-overview">
      <div class="fabric-detail-identity">
        <h3>{{ release.data.item_name }}</h3>
        <p>{{ release.data.item_code }} · {{ release.data.process_state }}</p>
        <p>
          放产
          <template v-if="semiVoucher(release.data.source_no)"
            >{{ semiVoucher(release.data.source_no) }} / {{ release.data.source_line }} · </template
          >{{ release.business_date }}
        </p>
        <p v-if="release.data.due_date">应收日期 {{ release.data.due_date }}</p>
        <p v-for="[key, label] in semiReleaseFields.filter(([key]) => release.data[key])" :key="key">
          {{ label }} {{ release.data[key] }}
        </p>
      </div>
      <dl class="fabric-detail-metrics">
        <div>
          <dt>{{ opening ? '系统累计实收（不含期初）' : '累计实收' }}</dt>
          <dd>
            <strong>{{ order.received }}</strong> {{ release.data.unit }}
          </dd>
        </div>
        <div>
          <dt>{{ Number(release.data.quantity) === 0 ? '计划已取消' : '放产计划' }}</dt>
          <dd>
            <strong>{{ release.data.quantity }}</strong> {{ release.data.unit }}
            <small v-if="order.previous_plan !== undefined">原计划 {{ order.previous_plan }} {{ release.data.unit }} · {{ order.plan_change_date }} 变更</small>
          </dd>
        </div>
        <div>
          <dt>本工序在库</dt>
          <dd>
            <strong>{{
              sumQuantities(
                order.stock
                  .filter(
                    (s) =>
                      s.process_state === release.data.process_state &&
                      s.item_code === release.data.item_code &&
                      s.unit === release.data.unit,
                  )
                  .map((s) => s.quantity),
              )
            }}</strong>
            {{ release.data.unit }}
          </dd>
        </div>
        <div>
          <dt>{{ opening ? '名义待收差额' : '尚欠实收' }}</dt>
          <dd>
            <strong>{{ order.pending_receipt }}</strong> {{ release.data.unit }}
          </dd>
        </div>
        <div>
          <dt>超计划实收</dt>
          <dd>
            <strong>{{ order.extra_received }}</strong> {{ release.data.unit }}
          </dd>
        </div>
      </dl>
    </div>
    <p v-if="opening" class="fabric-message">
      有关联期初 {{ opening.quantity }}
      {{
        release.data.unit
      }}，历史收货待核。期初不是历史累计收货；名义差额不等于已证实欠交，也不能推定已交完。请核对原期初及历史收货凭证。
    </p>
    <section v-if="order.rework?.length" class="fabric-detail-section" aria-label="返修进度">
      <h3>返修进度</h3>
      <p v-for="item in order.rework" :key="JSON.stringify([item.item_code, item.unit, item.process_state])">
        <strong>{{ item.item_name }} · {{ item.process_state }} · {{ item.unit }}</strong
        ><br />
        不良退回 {{ item.defect_returned }} · 待处理 {{ item.defect_stock }} · 已送修 {{ item.rework_sent }} · 已返修
        {{ item.rework_returned }} · 在修 {{ item.rework_pending }} · 结案 {{ item.rework_closed }}
        <template v-if="Number(item.defect_to_normal) || Number(item.defect_scrapped)"
          ><br />转回正常 {{ item.defect_to_normal || '0' }} · 不良报废 {{ item.defect_scrapped || '0' }}</template
        >
      </p>
    </section>
    <div class="semi-trace-actions">
      <Button variant="outline" size="sm" :data-semi-focus="`trace-detail:${release.id}`" @click="openDocument(release)"
        >查看放产明细</Button
      >
      <Button v-if="canOperate" variant="outline" size="sm" @click="$emit('plan', release)">变更计划</Button>
      <Button
        v-if="canOperate"
        size="sm"
        :variant="Number(order.pending_receipt) > 0 ? 'default' : 'outline'"
        data-semi-focus="release-receipt"
        @click="$emit('receipt')"
        >登记实收</Button
      >
    </div>
    <section class="fabric-detail-section semi-trace-records">
      <h3>收发时间线</h3>
      <p v-if="printError" class="fabric-row-error" role="alert">{{ printError }}</p>
      <p v-if="!documents.length" class="text-muted-foreground">登记实收或加工任务后，可从这里查看关联记录。</p>
      <div v-else class="overflow-x-auto" role="region" aria-label="关联单据" tabindex="0">
        <table>
          <thead>
            <tr>
              <th scope="col">业务 / 日期</th>
              <th scope="col">产品 / 数量</th>
              <th scope="col">来源凭证 / 原单</th>
              <th scope="col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in visible" :key="row.id">
              <td>
                <strong>{{ operationLabels[row.kind] }}</strong
                ><small>{{ row.business_date }} · {{ row.actor_name }}</small>
              </td>
              <td>
                <strong>{{ row.data.quantity }} {{ row.data.unit }}</strong>
                <small>{{ row.data.item_code }} · {{ row.data.process_state }}</small>
                <small v-if="row.kind === 'PROCESS_RETURN'"
                  >核销 {{ row.data.consumed_quantity }} {{ row.data.consumed_unit }}</small
                >
                <small>{{ documentProgress(row, taskUnits.get(row.data.task_id)) }}</small>
              </td>
              <td>
                <strong>{{ semiDocumentTitle(row) }}</strong>
                <small v-if="originalLabel(row)">原单 {{ originalLabel(row) }}</small>
              </td>
              <td>
                <div class="semi-trace-actions">
                  <Button
                    variant="outline"
                    size="sm"
                    :data-semi-focus="`trace-detail:${row.id}`"
                    @click="openDocument(row)"
                    >详情</Button
                  >
                  <Button v-if="semiPrintLabel(row)" variant="outline" size="sm" @click="print(row)">{{
                    semiPrintLabel(row)
                  }}</Button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="documents.length > pageSize" class="semi-trace-pagination">
        <span>共 {{ documents.length }} 条</span>
        <Button variant="outline" size="sm" :disabled="page === 0" @click="page--">上一页</Button>
        <Button variant="outline" size="sm" :disabled="(page + 1) * pageSize >= documents.length" @click="page++"
          >下一页</Button
        >
      </div>
    </section>
    <details class="fabric-detail-section fabric-detail-disclosure">
      <summary>单据追溯</summary>
      <div class="fabric-detail-disclosure-body">{{ semiPaperNumber(release) }}</div>
    </details>
  </WarehouseDetailDialog>
</template>

<style scoped>
.semi-trace-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: start;
}
.semi-trace-records table {
  width: 100%;
  min-width: 550px;
  text-align: left;
  font-size: 12px;
}
.semi-trace-records th {
  padding: 8px 10px;
  font-weight: 600;
  background: var(--muted);
}
.semi-trace-records td {
  padding: 10px;
  vertical-align: top;
  overflow-wrap: anywhere;
}
.semi-trace-records tr + tr > td {
  border-top: 1px solid var(--border);
}
.semi-trace-records td small {
  display: block;
  margin-top: 3px;
  font-size: 11px;
  color: var(--muted-foreground);
}
.semi-trace-records td:nth-child(2) {
  font-variant-numeric: tabular-nums;
}
.semi-trace-pagination {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}
</style>
