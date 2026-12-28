<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { semiVoucher } from './semiPresentation'
import { Button } from '@/components/ui/button'
import { ClipboardList } from '@lucide/vue'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { semiOperationLabel, remaining } from './operations'
import type { WarehouseOperationKind } from '@/api/warehouseOperations'
import type { ReportSourceDetail } from '@/api/semiClosing'
import StatusPill from '@/components/common/StatusPill.vue'
import type { MonthlyReport, ReconciliationReport } from '@/api/semiClosing'

const props = defineProps<{ monthly?: MonthlyReport; reconciliation?: ReconciliationReport }>()
const selectedDetail = ref<{ title: string; rows: ReportSourceDetail[] }>()
const archiveLabel = computed(() =>
  (props.monthly || props.reconciliation)?.archive_status === 'ARCHIVED'
    ? '签时原件'
    : (props.monthly || props.reconciliation)?.archive_status === 'LEGACY_NO_SNAPSHOT'
      ? '历史无原件，仅当前重算'
      : '实时核对',
)
watch(
  () => [props.monthly, props.reconciliation],
  () => (selectedDetail.value = undefined),
)
const page = ref(0),
  count = computed(() => props.monthly?.rows.length ?? 0)
const rows = computed(() => props.monthly?.rows.slice(page.value * 30, (page.value + 1) * 30) ?? [])
watch(
  () => props.monthly,
  () => {
    page.value = 0
  },
)
function recordLink(row: ReportSourceDetail) {
  if (!row.record_sequence) return
  const kind = row.record_kind || row.kind
  const base = '/modules/pmc-warehouse/semi-finished-warehouse'
  const to = (section: string, view: string, extra: Record<string, string> = {}) => ({
    path: base + '/' + section,
    query: {
      factory: 'huakang-c',
      view,
      record_seq: String(row.record_sequence),
      record_kind: kind,
      record_day: row.day,
      ...extra,
    },
  })
  if (['TASK', 'TASK_CLOSE', 'PROCESS_ARRIVAL'].includes(kind))
    return to('receipts', 'processing', { processing_lane: 'tasks' })
  if (kind === 'CORRECTION') return to('exceptions', 'differences')
  if (
    [
      'RECEIPT',
      'ISSUE',
      'RETURN',
      'TRANSFER',
      'PROCESS_SEND',
      'PROCESS_RETURN',
      'PROCESS_LATE_RETURN',
      'PACK_SEND',
      'PACK_RECEIVE',
      'DEFECT_RETURN',
      'REWORK_SEND',
      'REWORK_RETURN',
      'DEFECT_TO_NORMAL',
      'DEFECT_SCRAP',
      'OPENING',
      'STOCKTAKE',
    ].includes(kind)
  )
    return to('inventory', 'movements')
  if (kind === 'SEMI_RELEASE') return to('receipts', 'pending')
}
function notArrived(pending?: string, arrived?: string) {
  const n = remaining(pending || '0', arrived || '0')
  return Number(n) > 0 ? n : '0'
}
const columns = [
  ['opening', '期初'],
  ['inbound', '本期入库'],
  ['outbound', '本期出库'],
  ['adjustment', '盘点调整'],
  ['closing', '期末'],
] as const
</script>

<template>
  <div
    v-if="(monthly || reconciliation)?.source_conflicts?.length"
    role="alert"
    class="semi-closing-notice semi-closing-error"
  >
    <strong>历史重复来源或归属冲突，保留原账，不能作为已核账。</strong>
    <p v-for="(row, index) in (monthly || reconciliation)?.source_conflicts" :key="index">
      {{ row.source_no }} / {{ row.source_line }} · {{ row.first_date }} 与 {{ row.second_date }} {{ row.reason || '' }}
    </p>
  </div>
  <template v-if="monthly">
    <p v-if="monthly.accounting_basis" class="semi-closing-notice semi-summary-basis">
      收货 {{ monthly.accounting_basis.receipt_day || '自然月'
      }}{{ monthly.accounting_basis.receipt_day ? '日截账' : '' }} · 发货
      {{ monthly.accounting_basis.issue_day || '自然月' }}{{ monthly.accounting_basis.issue_day ? '日截账' : ''
      }}<template v-if="monthly.accounting_basis.receipt_day || monthly.accounting_basis.issue_day">
        · 截账当日仍属本期，次日归下期。</template
      >
    </p>
    <details v-if="monthly.deferred_movements?.length" class="semi-closing-notice">
      <summary>本自然月实物已发生、归下期 {{ monthly.deferred_movements.length }} 项（不计本期期末）</summary>
      <div v-for="(r, i) in monthly.deferred_movements" :key="i">
        <RouterLink v-if="recordLink(r)" :to="recordLink(r)!">{{ semiVoucher(r.voucher, '查看原单') }}</RouterLink
        ><span v-else>{{ semiVoucher(r.voucher, '原单') }}</span> · {{ r.item_code }} · {{ r.day }} →
        {{ r.accounting_period }} · {{ r.amount }} {{ r.unit
        }}<template v-if="r.source_table_month"> · 原表 {{ r.source_table_month }}</template>
      </div>
    </details>
    <section v-if="monthly.totals.length" class="semi-closing-section semi-unit-summary" aria-label="按原单位汇总">
      <div class="semi-closing-table" tabindex="0" role="region" aria-label="库存类型和原单位汇总">
        <table class="semi-report-cards report-units">
          <thead>
            <tr>
              <th scope="col">库存汇总 / 原单位</th>
              <th v-for="[key, label] in columns" :key="key" scope="col" class="numeric">{{ label }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in monthly.totals" :key="item.batch_bucket + item.unit">
              <th scope="row">{{ item.bucket_name }} · {{ item.unit }}</th>
              <td
                :data-label="label"
                v-for="[key, label] in columns"
                :key="key"
                class="numeric"
                :class="{ 'semi-closing-emphasis': key === 'closing' }"
              >
                {{ item[key] }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <section class="semi-closing-section" aria-label="月报明细">
      <div class="semi-closing-caption">
        <h3>月报明细</h3>
        <span v-if="count">共 {{ count }} 行</span>
      </div>
      <div v-if="rows.length" class="semi-closing-table" tabindex="0" aria-label="收发存月报表格">
        <table class="semi-report-cards report-monthly">
          <thead>
            <tr>
              <th scope="col">产品名称 / 编码</th>
              <th scope="col">加工状态 / 仓库</th>
              <th scope="col">库存类型</th>
              <th scope="col">原单位</th>
              <th v-for="[key, label] in columns" :key="key" scope="col" class="numeric">{{ label }}</th>
              <th scope="col">核对</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in rows" :key="index">
              <td data-label="产品 / 编码">
                <strong>{{ row.item_name }}</strong
                ><small>{{ row.item_code }}</small>
              </td>
              <td data-label="加工状态 / 仓库">
                {{ row.process_state }}<small>{{ row.warehouse }}</small>
              </td>
              <td data-label="库存类型">{{ row.bucket_name }}</td>
              <td data-label="原单位">{{ row.unit }}</td>
              <td
                :data-label="label"
                v-for="[key, label] in columns"
                :key="key"
                class="numeric"
                :class="{ 'is-ending': key === 'closing' }"
              >
                <span :class="{ 'semi-closing-emphasis': key === 'closing' }">{{ row[key] }}</span>
                <small v-if="key === 'opening' && Number(row.opening_import)"
                  >含本月期初 {{ row.opening_import }}</small
                >
              </td>
              <td data-label="核对">
                <StatusPill
                  compact
                  :label="row.balanced ? '平账' : '待核对'"
                  :tone="row.balanced ? 'teal' : 'amber'"
                /><Button
                  v-if="row.source_details?.length"
                  size="sm"
                  variant="link"
                  @click="selectedDetail = { title: row.item_code + ' · ' + row.warehouse, rows: row.source_details }"
                  >凭证明细</Button
                ><small v-else>未保存明细</small>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="semi-closing-empty" role="status">暂无符合条件的收发存记录。</p>
      <div v-if="count > 30" class="semi-closing-caption">
        <span>第 {{ page + 1 }} / {{ Math.ceil(count / 30) }} 页</span>
        <div class="semi-closing-actions">
          <Button size="sm" variant="outline" :disabled="!page" @click="page--">上一页</Button>
          <Button size="sm" variant="outline" :disabled="(page + 1) * 30 >= count" @click="page++">下一页</Button>
        </div>
      </div>
    </section>
  </template>
  <template v-if="reconciliation">
    <section class="semi-closing-section" aria-label="加工任务对账">
      <div class="semi-closing-caption">
        <h3>加工任务</h3>
        <span>{{ reconciliation.tasks.length }} 个任务</span>
      </div>
      <div v-if="reconciliation.tasks.length" class="semi-closing-table" tabindex="0" aria-label="加工任务对账表格">
        <table class="semi-report-cards report-tasks">
          <thead>
            <tr>
              <th scope="col">任务 / 加工方</th>
              <th scope="col">产品 / 工序</th>
              <th scope="col">投入 · 发出原单位</th>
              <th scope="col">产出 · 回收原单位</th>
              <th scope="col">状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in reconciliation.tasks" :key="index">
              <td data-label="任务 / 加工方">
                <strong>{{ semiVoucher(row.voucher, '原单') }}</strong
                ><small
                  >{{
                    row.task_origin === 'EXTERNAL'
                      ? '外发原单'
                      : row.task_origin === 'INTERNAL'
                        ? '内部任务'
                        : '历史任务未分类'
                  }}
                  · {{ row.processor_code }} {{ row.counterparty }}</small
                >
              </td>
              <td data-label="产品 / 工序">
                <strong>{{ row.item_name }}</strong
                ><small>{{ [row.item_code, row.production_no, row.purpose].filter(Boolean).join(' · ') }}</small>
              </td>
              <td data-label="投入 · 发出原单位">
                <div v-for="(input, n) in row.inputs" :key="n" class="semi-closing-group">
                  <strong
                    >{{ input.item_code || '原签未记录原料码' }} · {{ input.item_name || '' }} ·
                    {{ input.process_state }} · {{ input.unit }}</strong
                  >
                  <div>
                    累计发出 {{ input.sent }} · 核销 {{ input.consumed }} · 退回 {{ input.returned }} · 待核销
                    {{ input.pending
                    }}<span v-if="Number(input.settled_difference) > 0">
                      · 已结投入差 {{ input.settled_difference }}（去向未知）</span
                    >
                  </div>
                  <small
                    >本月发出 {{ input.month_sent }} · 核销 {{ input.month_consumed }} · 退回
                    {{ input.month_returned }}</small
                  >
                </div>
                <span v-if="!row.inputs.length">尚无实际发出</span>
              </td>
              <td data-label="产出 · 回收原单位">
                <strong>{{ row.process_state }} · {{ row.unit }}</strong>
                <div>
                  计划 {{ row.planned }} · 累计回货 {{ row.received
                  }}<span v-if="Number(row.extra) > 0"> · 超收 {{ row.extra }}</span
                  ><template v-if="row.task_origin === 'EXTERNAL'"
                    ><span v-if="Number(row.arrived_pending)"> · 已到未点 {{ row.arrived_pending }}</span
                    ><span v-if="Number(notArrived(row.pending_output, row.arrived_pending))">
                      · 尚未送到 {{ notArrived(row.pending_output, row.arrived_pending) }}</span
                    ></template
                  ><template v-else>
                    · 待回 {{ row.pending_output || '0'
                    }}<span v-if="Number(row.arrived_pending) > 0"
                      >（含已到未点 {{ row.arrived_pending }}）</span
                    ></template
                  ><span v-if="Number(row.settled_output_difference) > 0">
                    · 已结产出差 {{ row.settled_output_difference }}</span
                  >
                </div>
                <small>本月回货 {{ row.month_received }}</small>
              </td>
              <td data-label="状态">
                <StatusPill
                  compact
                  :label="row.status_name"
                  :tone="row.status_name === '已结案' ? 'slate' : 'teal'"
                /><small v-if="row.closure_basis">{{ row.closure_basis }}</small
                ><Button
                  v-if="row.source_details?.length"
                  size="sm"
                  variant="link"
                  @click="selectedDetail = { title: semiVoucher(row.voucher, '原单'), rows: row.source_details }"
                  >凭证明细</Button
                ><small v-else>未保存明细</small>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="semi-closing-empty" role="status">暂无符合条件的加工任务。</p>
    </section>
    <section class="semi-closing-section" aria-label="返修交接对账">
      <div class="semi-closing-caption">
        <h3>返修交接</h3>
        <span>{{ reconciliation.reworks.length }} 笔送修</span>
      </div>
      <div v-if="reconciliation.reworks.length" class="semi-closing-table" tabindex="0" aria-label="返修交接对账表格">
        <table class="semi-report-cards report-repairs">
          <thead>
            <tr>
              <th scope="col">送修凭证 / 承修方</th>
              <th scope="col">产品 / 原单位</th>
              <th scope="col">累计送修</th>
              <th scope="col">修好 / 仍不良回仓</th>
              <th scope="col">结案少回</th>
              <th scope="col">在修待回</th>
              <th scope="col">状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in reconciliation.reworks" :key="index">
              <td data-label="送修凭证 / 承修方">
                <strong>{{ semiVoucher(row.voucher, '原单') }}</strong
                ><small>{{ row.counterparty }}</small>
              </td>
              <td data-label="产品 / 原单位">
                {{ row.item_name }} · {{ row.unit
                }}<small>{{ [row.item_code, row.production_no, row.process_state].filter(Boolean).join(' · ') }}</small>
              </td>
              <td data-label="累计送修">
                {{ row.sent }}<small>本月 {{ row.month_sent }}</small>
              </td>
              <td data-label="修好 / 仍不良回仓">
                {{ row.returned_normal }} / {{ row.returned_defect
                }}<small>本月 {{ row.month_returned_normal }} / {{ row.month_returned_defect }}</small>
              </td>
              <td data-label="结案少回">
                {{ row.short }}<small>本月 {{ row.month_short }}</small>
              </td>
              <td data-label="在修待回">{{ row.pending }}</td>
              <td data-label="状态">
                <StatusPill
                  compact
                  :label="row.status_name"
                  :tone="row.status_name === '在修' ? 'teal' : 'slate'"
                /><Button
                  v-if="row.source_details?.length"
                  size="sm"
                  variant="link"
                  @click="selectedDetail = { title: semiVoucher(row.voucher, '原单'), rows: row.source_details }"
                  >凭证明细</Button
                >
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="semi-closing-empty" role="status">暂无符合条件的返修记录。</p>
    </section>
  </template>
  <WarehouseDetailDialog
    v-if="selectedDetail"
    :title="selectedDetail.title + ' · 凭证明细'"
    :description="archiveLabel"
    :icon="ClipboardList"
    wide
    close-label="关闭凭证明细"
    @close="selectedDetail = undefined"
  >
    <p>
      {{ archiveLabel }} ·
      {{ (monthly || reconciliation)?.month }}；前期来源与本月发生分列，按原单位，不将发出和产出混相加。
    </p>
    <div class="semi-closing-detail-table">
      <table>
        <thead>
          <tr>
            <th>业务日 / 归属</th>
            <th>业务原件</th>
            <th>动作</th>
            <th class="numeric">数量 / 原单位</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, i) in selectedDetail.rows" :key="i">
            <td data-label="业务日 / 归属">
              {{ row.day }}<small>{{ row.period }}</small
              ><small v-if="row.accounting_period"
                >核算期 {{ row.accounting_period }}
                <template v-if="row.source_table_month">· 原表 {{ row.source_table_month }}</template></small
              ><small v-if="row.recorded_at">登记 {{ formatBusinessDateTime(row.recorded_at) }}</small>
            </td>
            <td data-label="业务原件">
              <RouterLink v-if="recordLink(row)" :to="recordLink(row)!">{{
                semiVoucher(row.voucher, '查看原单') || '原单'
              }}</RouterLink
              ><span v-else>{{ semiVoucher(row.voucher, '查看原单') || '原单' }}</span
              ><small v-if="row.original_voucher">原单 {{ semiVoucher(row.original_voucher, '详见原记录') }}</small>
            </td>
            <td data-label="动作">{{ semiOperationLabel(row.kind as WarehouseOperationKind) || '其他变动' }}</td>
            <td class="numeric" data-label="数量 / 原单位">{{ row.amount }} {{ row.unit }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </WarehouseDetailDialog>
</template>

<style scoped>
.semi-closing-detail-table {
  margin-top: 8px;
  min-width: 0;
}
.semi-closing-detail-table table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  font-size: 13px;
}
.semi-closing-detail-table th,
.semi-closing-detail-table td {
  text-align: left;
  vertical-align: top;
  padding: 9px 10px;
  border-bottom: 1px solid var(--border);
  overflow-wrap: anywhere;
}
.semi-closing-detail-table th {
  background: var(--muted);
  font-weight: 600;
}
.semi-closing-detail-table th:nth-child(1) {
  width: 36%;
}
.semi-closing-detail-table th:nth-child(2) {
  width: 32%;
}
.semi-closing-detail-table th:nth-child(3) {
  width: 17%;
}
.semi-closing-detail-table th:nth-child(4) {
  width: 15%;
}
.semi-closing-detail-table small {
  display: block;
  color: var(--muted-foreground);
  margin-top: 3px;
}
.semi-closing-detail-table .numeric {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
@media (max-width: 650px) {
  .semi-closing-detail-table table,
  .semi-closing-detail-table tbody,
  .semi-closing-detail-table tr,
  .semi-closing-detail-table td {
    display: block;
    width: 100%;
  }
  .semi-closing-detail-table thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .semi-closing-detail-table tr {
    border: 1px solid var(--border);
    border-radius: 6px;
    margin-bottom: 8px;
    padding: 5px;
  }
  .semi-closing-detail-table td,
  .semi-closing-detail-table td.numeric {
    text-align: left;
    border: 0;
    padding: 5px 8px;
  }
  .semi-closing-detail-table td::before {
    content: attr(data-label);
    display: block;
    color: var(--muted-foreground);
    font-size: 11px;
  }
}
</style>
