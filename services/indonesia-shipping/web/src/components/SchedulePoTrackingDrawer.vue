<script setup lang="ts">
import { ChevronDown, ChevronRight, RefreshCw } from '@lucide/vue'
import dayjs from 'dayjs'
import { ref, shallowRef, watch } from 'vue'
import { api } from '../api/client'
import {
  recordExplanation,
  trackingQuantities,
  trackingQuantity,
  trackingStatus,
  unitName,
  type PoTracking,
  type TrackingSelection,
} from '../features/schedules/poTracking'
import { shipmentDateOnly } from '../utils/shipmentDates'
import IndoBadge from './ui/IndoBadge.vue'
import IndoButton from './ui/IndoButton.vue'
import IndoDrawer from './ui/IndoDrawer.vue'
import IndoEmptyState from './ui/IndoEmptyState.vue'
import IndoTableShell from './ui/IndoTableShell.vue'

const props = defineProps<{
  scheduleId: number
  selection: TrackingSelection | null
}>()
defineEmits<{ close: [] }>()
const data = shallowRef<PoTracking | null>(null)
const loading = ref(false)
const error = ref('')
const revision = ref(0)
const expanded = ref(new Set<number>())

function toggle(id: number) {
  if (expanded.value.has(id)) expanded.value.delete(id)
  else expanded.value.add(id)
}

watch(
  [() => props.scheduleId, () => props.selection, revision],
  async ([id, selection], _, cleanup) => {
    data.value = null
    error.value = ''
    expanded.value.clear()
    loading.value = false
    if (!id || !selection?.orderNo.trim() || !selection.code.trim()) return
    const controller = new AbortController()
    cleanup(() => controller.abort())
    const config = {
      params: {
        order_no: selection.orderNo,
        code: selection.code,
        source: selection.source,
      },
      signal: controller.signal,
      skipErrorToast: true,
    }
    loading.value = true
    try {
      const response = await api.get<PoTracking>('/schedules/' + id + '/po-tracking', config)
      if (!controller.signal.aborted) data.value = response.data
    } catch (cause) {
      if (controller.signal.aborted) return
      const failure = cause as {
        response?: { data?: { error?: string } }
        message?: string
      }
      error.value = failure?.response?.data?.error || failure?.message || '加载失败，请重试'
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  },
  { immediate: true },
)
</script>

<template>
  <IndoDrawer
    :open="!!selection"
    :title="'PO 物料追踪 · ' + (selection?.orderNo || '')"
    side="right"
    size="wide"
    @update:open="!$event && $emit('close')"
  >
    <template #extra>
      <IndoButton variant="outline" size="sm" :loading="loading" @click="revision++">
        <RefreshCw :size="15" />刷新
      </IndoButton>
    </template>
    <p v-if="loading" role="status">正在读取采购、出库和货柜记录…</p>
    <aside v-else-if="error" class="order-read-error" role="alert">
      <span>物料进度加载失败 · {{ error }}</span>
      <IndoButton variant="outline" size="sm" @click="revision++">重新加载</IndoButton>
    </aside>
    <section v-else-if="data" class="po-tracking">
      <dl class="po-details">
        <div>
          <dt>客户 / 来源</dt>
          <dd>{{ data.customer }} / {{ data.source || 'RRI' }}</dd>
        </div>
        <div>
          <dt>完整货号</dt>
          <dd>{{ data.code }}</dd>
        </div>
        <div>
          <dt>品名</dt>
          <dd>{{ data.product_name || '—' }}</dd>
        </div>
        <div>
          <dt>排期走货期</dt>
          <dd>{{ data.eta || '—' }}</dd>
        </div>
        <div>
          <dt>查询范围</dt>
          <dd>同客户、同来源、同 PO 与货号的累计记录</dd>
        </div>
        <div>
          <dt>读取时间</dt>
          <dd>{{ dayjs(data.as_of).format('YYYY-MM-DD HH:mm:ss') }}</dd>
        </div>
      </dl>
      <div class="po-counts">
        <IndoBadge>物料 {{ data.material_count }} 项</IndoBadge>
        <IndoBadge>采购单 {{ data.purchase_order_count }} 张</IndoBadge>
        <IndoBadge tone="emerald">已走齐 {{ data.completed_count }} 项</IndoBadge>
        <IndoBadge tone="blue">未走齐 {{ data.outstanding_count }} 项</IndoBadge>
        <IndoBadge v-if="data.review_count" tone="amber">待核对 / 分配 {{ data.review_count }} 项</IndoBadge>
      </div>
      <IndoEmptyState
        v-if="!data.materials.length"
        title="尚无可关联的采购物料"
        description="请在采购明细关联此排期 PO 与完整货号。手动标记已下单不会建立数量关联。"
      />
      <template v-else>
        <aside v-if="data.review_count" class="po-review" role="status">
          部分采购明细的归属或数量待核对。“—”表示本 PO
          数量待确认，灰字“采购明细合计”是整条采购明细的累计数量。展开物料可查看原因和参考货柜记录。
        </aside>
        <p>
          数量按采购单位列示，不跨单位合计。已出运、已到港计入已走货。已装箱计入待出运，仍包含在还需走货中。
          优先分配已入库正品，再分配备品。先分配已出运，再分配待出运，草稿不参与。
          <span class="scroll-hint">左右滚动表格查看数量和状态。</span>
        </p>
        <IndoTableShell label="排期 PO 物料进度" class="po-table">
          <template #head>
            <tr>
              <th>物料 / 规格</th>
              <th>采购单 / 供应商</th>
              <th>单位</th>
              <th class="number">采购量（正品）</th>
              <th class="number">已到货</th>
              <th class="number">已走货</th>
              <th class="number">待出运</th>
              <th class="number">还需走货（正品）</th>
              <th class="po-status">状态 / 待核对原因</th>
            </tr>
          </template>
          <template v-for="item in data.materials" :key="item.po_item_id">
            <tr>
              <td class="wrap">
                <button
                  type="button"
                  class="data-link"
                  :aria-expanded="expanded.has(item.po_item_id)"
                  @click="toggle(item.po_item_id)"
                >
                  <component
                    :is="expanded.has(item.po_item_id) ? ChevronDown : ChevronRight"
                    :size="15"
                    aria-hidden="true"
                  />
                  {{ item.material_name || '未命名物料' }}
                </button>
                <small>{{ item.spec || '未填规格' }}</small>
              </td>
              <td class="wrap">
                {{ item.po_no }}
                <small v-if="item.source_po_no && item.source_po_no !== item.po_no"
                  >原单 {{ item.source_po_no }}</small
                >
                <small>{{ item.supplier || '未填供应商' }}</small>
              </td>
              <td>{{ unitName(item.unit) }}</td>
              <td v-for="(cell, index) in trackingQuantities(item)" :key="index" class="number">
                {{ trackingQuantity(cell.quantity) }}
                <small v-if="cell.spare && cell.spare > 0">另有备品 {{ trackingQuantity(cell.spare) }}</small>
                <small v-if="cell.quantity == null && cell.reference != null">
                  采购明细合计 {{ trackingQuantity(cell.reference) }}
                  <span v-if="cell.referenceSpare && cell.referenceSpare > 0"
                    >另有备品 {{ trackingQuantity(cell.referenceSpare) }}</span
                  >
                </small>
              </td>
              <td class="po-status wrap">
                <IndoBadge :tone="trackingStatus(item.status).tone">{{
                  trackingStatus(item.status).label
                }}</IndoBadge>
                <small v-if="item.status === 'review'" class="reason">{{
                  [...new Set(item.issues)].join('；')
                }}</small>
              </td>
            </tr>
            <tr v-if="expanded.has(item.po_item_id)">
              <td colspan="9" class="po-records">
                <aside v-if="item.issues.length" class="po-review">
                  这些数量尚不能准确归属本 PO
                  <ul>
                    <li v-for="issue in new Set(item.issues)" :key="issue">
                      {{ issue }}
                    </li>
                  </ul>
                </aside>
                <p>
                  采购明细 #{{ item.po_item_id }} · 关联排期 PO {{ item.linked_order_nos || '未关联' }} ·
                  采购明细累计出库（含备品）
                  {{ trackingQuantity(item.outbound_qty ?? item.reference_totals?.outbound_qty) }}
                  {{ unitName(item.unit) }}
                </p>
                <p v-if="!item.records.length">尚无货柜分配记录</p>
                <table v-else :aria-label="(item.material_name || '未命名物料') + '货柜分配记录'">
                  <thead>
                    <tr>
                      <th>货柜号</th>
                      <th>出库记录</th>
                      <th>出库日期</th>
                      <th>装柜日期</th>
                      <th>出运日期</th>
                      <th>状态</th>
                      <th class="number">实际数量</th>
                      <th class="number">其中正品</th>
                      <th class="number">其中备品</th>
                      <th>统计说明</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="row in item.records" :key="row.shipment_item_id">
                      <td>
                        {{ row.container_no || '未填写' }}<small>走货单 #{{ row.shipment_id }}</small>
                      </td>
                      <td>
                        {{ row.outbound_id ? 'OUT-' + row.outbound_id : '未关联' }}
                      </td>
                      <td>{{ shipmentDateOnly(row.out_date) || '—' }}</td>
                      <td>{{ shipmentDateOnly(row.load_date) || '—' }}</td>
                      <td>{{ shipmentDateOnly(row.ship_date) || '—' }}</td>
                      <td>
                        <IndoBadge :tone="trackingStatus(row.status).tone">{{
                          trackingStatus(row.status).label
                        }}</IndoBadge>
                      </td>
                      <td class="number">{{ trackingQuantity(row.qty) }} {{ unitName(row.unit) }}</td>
                      <td class="number">
                        {{ trackingQuantity(row.regular_qty) }}
                      </td>
                      <td class="number">
                        {{ trackingQuantity(row.spare_qty) }}
                      </td>
                      <td
                        class="wrap"
                        :class="{
                          reason: !row.counted && row.status !== 'draft',
                        }"
                      >
                        {{ recordExplanation(row) }}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </td>
            </tr>
          </template>
        </IndoTableShell>
      </template>
    </section>
  </IndoDrawer>
</template>

<style scoped>
.po-tracking {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  container-type: inline-size;
}
.po-details {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px 24px;
}
.po-details div {
  overflow-wrap: anywhere;
}
.po-details dt,
.po-table small {
  color: var(--sea-muted);
  font-size: 12px;
}
.po-details dd {
  font-weight: 600;
}
.po-counts,
.po-table button {
  display: flex;
  gap: 6px;
  align-items: center;
}
.po-counts {
  flex-wrap: wrap;
}
.po-table button svg {
  flex-shrink: 0;
}
.po-table small,
.po-table small span {
  display: block;
}
.po-review,
.po-table .reason {
  color: #83460a;
}
.po-review {
  background: #fff5de;
  border-left: 3px solid #c37614;
  padding: 9px 12px;
  line-height: 1.6;
}
.po-review ul {
  list-style: disc;
  padding-left: 1.5em;
}
.po-table .number {
  text-align: right;
}
.po-table .wrap,
.po-table .po-records {
  white-space: normal;
  overflow-wrap: anywhere;
}
.po-table .wrap {
  min-width: 160px;
}
.po-table .po-records {
  background: #f2f8f6;
}
.po-records p {
  margin: 6px 0;
}
.po-records > :is(p, aside) {
  max-width: calc(100cqi - 30px);
  position: sticky;
  left: 13px;
}
.scroll-hint {
  display: none;
}
@container (max-width: 900px) {
  .scroll-hint {
    display: block;
    color: var(--sea-brand);
  }
}
.po-records table {
  background: white;
}
.po-records th {
  position: static;
}
@container (min-width: 850px) {
  .po-table .po-status {
    position: sticky;
    right: 0;
    background: #f8fcfa;
    box-shadow: -1px 0 var(--sea-line);
  }
  .po-table th.po-status {
    background: #edf5f2;
    z-index: 2;
  }
}
@container (max-width: 700px) {
  .po-details {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
