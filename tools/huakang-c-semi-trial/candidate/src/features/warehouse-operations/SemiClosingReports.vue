<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { ClipboardList } from '@lucide/vue'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { semiOperationLabel } from './operations'
import type { WarehouseOperationKind } from '@/api/warehouseOperations'
import type { ReportSourceDetail } from '@/api/semiClosing'
import StatusPill from '@/components/common/StatusPill.vue'
import type { MonthlyReport, ReconciliationReport } from '@/api/semiClosing'

const props = defineProps<{ monthly?: MonthlyReport; reconciliation?: ReconciliationReport }>()
const selectedDetail=ref<{title:string;rows:ReportSourceDetail[]}>()
const archiveLabel=computed(()=> (props.monthly||props.reconciliation)?.archive_status==='ARCHIVED'?'签时原件':(props.monthly||props.reconciliation)?.archive_status==='LEGACY_NO_SNAPSHOT'?'历史无原件，仅当前重算':'实时核对')
watch(()=>[props.monthly,props.reconciliation],()=>selectedDetail.value=undefined)
const page = ref(0), count = computed(() => props.monthly?.rows.length ?? 0)
const rows = computed(() => props.monthly?.rows.slice(page.value * 30, (page.value + 1) * 30) ?? [])
watch(() => props.monthly, () => { page.value = 0 })
const columns = [
  ['opening', '期初'], ['inbound', '本期入库'], ['outbound', '本期出库'], ['adjustment', '盘点调整'], ['closing', '期末'],
] as const
</script>

<template>
  <div v-if="(monthly||reconciliation)?.source_conflicts?.length" role="alert" class="semi-closing-notice semi-closing-error"><strong>历史重复来源或归属冲突，保留原账，不能作为已核账。</strong><p v-for="(row,index) in (monthly||reconciliation)?.source_conflicts" :key="index">{{row.source_no}} / {{row.source_line}} · {{row.first_date}} 与 {{row.second_date}} {{row.reason||''}}</p></div>
  <template v-if="monthly">
    <section v-if="monthly.totals.length" class="semi-closing-summary" aria-label="按原单位汇总">
      <article v-for="item in monthly.totals" :key="item.batch_bucket + item.unit" class="semi-closing-summary-item">
        <h3>{{ item.bucket_name }} · {{ item.unit }}</h3>
        <dl class="semi-closing-amounts"><div v-for="[key, label] in columns" :key="key">
          <dt>{{ label }}</dt><dd :class="{ 'semi-closing-emphasis': key === 'closing' }">{{ item[key] }}</dd>
        </div></dl>
      </article>
    </section>
    <section class="semi-closing-section" aria-label="月报明细">
      <div class="semi-closing-caption"><h3>月报明细</h3><span v-if="count">共 {{ count }} 行</span></div>
      <div v-if="rows.length" class="semi-closing-table" tabindex="0" aria-label="收发存月报表格">
        <table>
          <thead><tr><th scope="col">产品名称 / 编码</th><th scope="col">加工状态 / 仓库</th><th scope="col">库存类型</th><th scope="col">原单位</th>
            <th v-for="[key, label] in columns" :key="key" scope="col" class="numeric">{{ label }}</th><th scope="col">核对</th></tr></thead>
          <tbody><tr v-for="(row, index) in rows" :key="index">
            <td><strong>{{ row.item_name }}</strong><small>{{ row.item_code }}</small></td>
            <td>{{ row.process_state }}<small>{{ row.warehouse }}</small></td>
            <td>{{ row.bucket_name }}</td><td>{{ row.unit }}</td>
            <td v-for="[key] in columns" :key="key" class="numeric">
              <span :class="{ 'semi-closing-emphasis': key === 'closing' }">{{ row[key] }}</span>
              <small v-if="key === 'opening' && Number(row.opening_import)">含本月期初 {{ row.opening_import }}</small>
            </td>
            <td><StatusPill compact :label="row.balanced ? '平账' : '待核对'" :tone="row.balanced ? 'teal' : 'amber'" /><Button v-if="row.source_details?.length" size="sm" variant="link" @click="selectedDetail={title:row.item_code+' · '+row.warehouse,rows:row.source_details}">凭证明细</Button><small v-else>未保存明细</small></td>
          </tr></tbody>
        </table>
      </div>
      <p v-else class="semi-closing-empty" role="status">暂无符合条件的收发存记录。</p>
      <div v-if="count > 30" class="semi-closing-caption">
        <span>第 {{ page + 1 }} / {{ Math.ceil(count / 30) }} 页</span>
        <div class="semi-closing-actions"><Button size="sm" variant="outline" :disabled="!page" @click="page--">上一页</Button>
          <Button size="sm" variant="outline" :disabled="(page + 1) * 30 >= count" @click="page++">下一页</Button></div>
      </div>
    </section>
  </template>
  <template v-if="reconciliation">
    <section class="semi-closing-section" aria-label="加工任务对账">
      <div class="semi-closing-caption"><h3>加工任务</h3><span>{{ reconciliation.tasks.length }} 个任务</span></div>
      <div v-if="reconciliation.tasks.length" class="semi-closing-table" tabindex="0" aria-label="加工任务对账表格">
        <table>
          <thead><tr><th scope="col">任务 / 加工方</th><th scope="col">产品 / 工序</th><th scope="col">投入 · 发出原单位</th>
            <th scope="col">产出 · 回收原单位</th><th scope="col">状态</th></tr></thead>
          <tbody><tr v-for="(row, index) in reconciliation.tasks" :key="index">
            <td><strong>{{ row.voucher }}</strong><small>{{ row.task_origin==='EXTERNAL'?'外发原单':row.task_origin==='INTERNAL'?'内部任务':'历史任务未分类' }} · {{ row.processor_code }} {{ row.counterparty }}</small></td>
            <td><strong>{{ row.item_name }}</strong><small>{{ [row.item_code, row.production_no, row.purpose].filter(Boolean).join(' · ') }}</small></td>
            <td>
              <div v-for="(input, n) in row.inputs" :key="n" class="semi-closing-group">
                <strong>{{ input.item_code || '原签未记录原料码' }} · {{ input.item_name || '' }} · {{ input.process_state }} · {{ input.unit }}</strong>
                <div>累计发出 {{ input.sent }} · 核销 {{ input.consumed }} · 退回 {{ input.returned }} · 待核销 {{ input.pending }}<span v-if="Number(input.settled_difference) > 0"> · 已结投入差 {{ input.settled_difference }}（去向未知）</span></div>
                <small>本月发出 {{ input.month_sent }} · 核销 {{ input.month_consumed }} · 退回 {{ input.month_returned }}</small>
              </div>
              <span v-if="!row.inputs.length">尚无实际发出</span>
            </td>
            <td><strong>{{ row.process_state }} · {{ row.unit }}</strong>
              <div>计划 {{ row.planned }} · 累计回货 {{ row.received }} · 超收 {{ row.extra }} · 待回 {{ row.pending_output ?? '0' }}<span v-if="Number(row.arrived_pending)>0"> · 到厂待点 {{ row.arrived_pending }}</span><span v-if="Number(row.settled_output_difference) > 0"> · 已结产出差 {{ row.settled_output_difference }}</span></div><small>本月回货 {{ row.month_received }}</small></td>
            <td><StatusPill compact :label="row.status_name" :tone="row.status_name === '已结案' ? 'slate' : 'teal'" /><small v-if="row.closure_basis">{{ row.closure_basis }}</small><Button v-if="row.source_details?.length" size="sm" variant="link" @click="selectedDetail={title:row.voucher,rows:row.source_details}">凭证明细</Button><small v-else>未保存明细</small></td>
          </tr></tbody>
        </table>
      </div>
      <p v-else class="semi-closing-empty" role="status">暂无符合条件的加工任务。</p>
    </section>
    <section class="semi-closing-section" aria-label="返修交接对账">
      <div class="semi-closing-caption"><h3>返修交接</h3><span>{{ reconciliation.reworks.length }} 笔送修</span></div>
      <div v-if="reconciliation.reworks.length" class="semi-closing-table" tabindex="0" aria-label="返修交接对账表格">
        <table>
          <thead><tr><th scope="col">送修凭证 / 承修方</th><th scope="col">产品 / 原单位</th><th scope="col">累计送修</th>
            <th scope="col">修好 / 仍不良回仓</th><th scope="col">结案少回</th><th scope="col">在修待回</th><th scope="col">状态</th></tr></thead>
          <tbody><tr v-for="(row, index) in reconciliation.reworks" :key="index">
            <td><strong>{{ row.voucher }}</strong><small>{{ row.counterparty }}</small></td>
            <td>{{ row.item_name }} · {{ row.unit }}<small>{{ [row.item_code, row.production_no, row.process_state].filter(Boolean).join(' · ') }}</small></td>
            <td>{{ row.sent }}<small>本月 {{ row.month_sent }}</small></td>
            <td>{{ row.returned_normal }} / {{ row.returned_defect }}<small>本月 {{ row.month_returned_normal }} / {{ row.month_returned_defect }}</small></td>
            <td>{{ row.short }}<small>本月 {{ row.month_short }}</small></td><td>{{ row.pending }}</td>
            <td><StatusPill compact :label="row.status_name" :tone="row.status_name === '在修' ? 'teal' : 'slate'" /><Button v-if="row.source_details?.length" size="sm" variant="link" @click="selectedDetail={title:row.voucher,rows:row.source_details}">凭证明细</Button></td>
          </tr></tbody>
        </table>
      </div>
      <p v-else class="semi-closing-empty" role="status">暂无符合条件的返修记录。</p>
    </section>
  </template>
  <WarehouseDetailDialog v-if="selectedDetail" :title="selectedDetail.title+' · 凭证明细'" :description="archiveLabel" :icon="ClipboardList" wide close-label="关闭凭证明细" @close="selectedDetail=undefined">
    <p>{{archiveLabel}} · {{(monthly||reconciliation)?.month}}；前期来源与本月发生分列，按原单位，不将发出和产出混相加。</p>
    <div class="semi-closing-table"><table><thead><tr><th>业务日 / 归属</th><th>业务原件</th><th>动作</th><th class="numeric">数量 / 原单位</th></tr></thead><tbody><tr v-for="(row,i) in selectedDetail.rows" :key="i"><td>{{row.day}}<small>{{row.period}}</small></td><td>{{row.voucher}}<small v-if="row.original_voucher">原单 {{row.original_voucher}}</small></td><td>{{semiOperationLabel(row.kind as WarehouseOperationKind)||row.kind}}</td><td class="numeric">{{row.amount}} {{row.unit}}</td></tr></tbody></table></div>
  </WarehouseDetailDialog>
</template>
