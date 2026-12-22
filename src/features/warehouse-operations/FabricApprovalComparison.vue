<script setup lang="ts">
import { RouterLink, useRoute } from 'vue-router'
import { ArrowRight, ArrowUpRight, TriangleAlert } from '@lucide/vue'
import type { FabricApproval, FabricApprovalMode, FabricStockComparison } from '@/api/fabricApprovals'
import { fabricApprovalOrigin, productionStateLabels, stockStatusLabels, withApprovalFilters } from './fabricApprovalLinks'
import { fabricQuantity, fabricReference } from './fabricDisplay'

const props = defineProps<{ approval: FabricApproval; mode: FabricApprovalMode }>()
const route = useRoute()
const labels: Record<string, string> = {
  batch_id: '批次', actual: '实盘', book: '账面', difference: '差异', reason: '原因', scope: '明细范围', field: '字段',
  before: '变更前', after: '变更后', source_no: '来源凭证', original_id: '来源单据', item_name: '物料', quantity: '数量',
  unit: '单位', record_id: '关联流水', stage: '环节', order_line_id: '订单行', planned: '计划',
  expected: '预计回仓', received: '已回仓', shortfall: '拟结案尾差', line_id: '订单行', lot: '缸号', roll_no: '卷号',
  note: '备注', dye_lot: '缸号', customer_name: '客户名称', delivery_reference: '送货依据', currency: '币种',
  unit_price: '单价', paid_quantity: '计价数量', free_quantity: '免费数量',
}
function describe(value: unknown): string {
  if (value == null || value === '') return '—'
  if (typeof value === 'string') return labels[value] || fabricReference(value)
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  if (Array.isArray(value)) return value.map(describe).join('、')
  return Object.entries(value).map(([key, item]) => `${labels[key] || key} ${describe(item)}`).join(' · ')
}
function batchFields(batch: FabricStockComparison): Record<string, string> {
  return {
    '账面数量': `${fabricQuantity(batch.quantity)} ${batch.unit}`, '客户': batch.customer_name || '未记录',
    '库存状态': stockStatusLabels[batch.inventory_status], '放产单': batch.production_no || '未记录',
    '仓位': batch.location || '未记录', '缸号 / 卷号': `${batch.lot || '—'} / ${batch.roll_no || '—'}`,
    '库存金额': batch.valuation.map(row => row.currency && row.amount != null ? `${row.currency} ${row.amount}` : '待核价').join('；') || '—',
    ...(batch.valuation.some(row => row.unit_price) ? {
      '计价段单价': batch.valuation.filter(row => row.unit_price).map(row => `${row.unit_price} ${row.currency} / ${row.price_unit}`).join('；'),
    } : {}),
    ...(batch.valuation.some(row => row.priced_quantity != null) ? {
      '计价 / 免费': batch.valuation.filter(row => row.priced_quantity != null).map(row => `${row.priced_quantity} / ${row.free_quantity} ${batch.unit}`).join('；'),
    } : {}),
  }
}
function requestLink(id: string) { return withApprovalFilters(fabricApprovalOrigin(props.approval, props.mode, id), route.query) }
</script>

<template>
  <section class="fabric-approval-comparison">
    <h3>{{ approval.status === 'APPROVED' ? '改前改后' : '改前改后（拟）' }}</h3>
    <article v-for="change in approval.impact.changes" :key="change.before.id" class="fabric-approval-compare-row">
      <header><strong>{{ change.before.item_name }}</strong><small :title="change.before.roll_no ? undefined : change.before.id">{{ change.before.item_code }} · {{ change.before.roll_no || fabricReference(change.before.id, '批次') }}</small></header>
      <div class="fabric-approval-compare-grid">
        <div v-for="(batch, i) in [change.before, change.after]" :key="i" :class="{ 'fabric-approval-after': i === 1 }">
          <h4>{{ i === 0 ? '变更前' : '变更后' }}</h4>
          <dl><div v-for="(value, label) in batchFields(batch)" :key="label" :class="{ 'changed': i === 1 && value !== batchFields(change.before)[label] }"><dt>{{ label }}</dt><dd>{{ value }}</dd></div></dl>
        </div>
      </div>
    </article>
    <article v-for="request in approval.impact.requests" :key="request.original_id" class="fabric-approval-delta">
      <RouterLink :to="requestLink(request.original_id)">领料申请 <ArrowUpRight :size="14" aria-hidden="true" /></RouterLink>
      <dl><div><dt>原申请</dt><dd>{{ fabricQuantity(request.requested_quantity) }}</dd></div><div><dt>已发</dt><dd>{{ fabricQuantity(request.previously_issued) }}</dd></div><ArrowRight :size="17" aria-hidden="true" /><div><dt>发后累计</dt><dd>{{ fabricQuantity(request.after_quantity) }}</dd></div><div><dt>累计超发比例</dt><dd>{{ request.percentage }}%</dd></div></dl>
    </article>
    <article v-if="approval.impact.shortfalls" class="fabric-approval-compare-row">
      <header><strong>委外未回数量</strong><small>入账后结案并保留损耗依据</small></header>
      <div class="fabric-approval-compare-grid">
        <div><h4>变更前 · 待回</h4><dl><div v-for="(part, index) in approval.impact.shortfalls" :key="index"><dt>{{ describe(part.item_name || part.batch_id || part.line_id || '回货尾差') }}</dt><dd>{{ describe(part) }}</dd></div><div v-if="approval.impact.raw_loss?.length"><dt>原料损耗</dt><dd>{{ describe(approval.impact.raw_loss) }}</dd></div><div v-if="approval.impact.rework_loss?.length"><dt>返工损耗</dt><dd>{{ describe(approval.impact.rework_loss) }}</dd></div></dl></div>
        <div class="fabric-approval-after"><h4>变更后 · 结案</h4><dl><div class="changed"><dt>待回</dt><dd>0</dd></div></dl></div>
      </div>
    </article>
    <div v-if="approval.impact.accounting?.length" class="fabric-approval-accounts">
      <h4>{{ approval.status === 'APPROVED' ? '同笔转出、转入' : '拟转出、转入' }}</h4>
      <p v-if="approval.status !== 'APPROVED'">本次尚未入账</p>
      <ul><li v-for="(line, index) in approval.impact.accounting" :key="index">
        <span :data-direction="line.direction">{{ line.direction === 'TRANSFER_OUT' ? '转出' : '转入' }}</span>
        <strong>{{ line.customer_name || '未记录' }}</strong><span>{{ line.quantity }} {{ line.unit }}</span><span>{{ line.currency }} {{ line.amount || '待核价' }}</span>
      </li></ul>
    </div>
    <p v-if="!approval.impact.changes?.length && !approval.impact.requests?.length && !approval.impact.shortfalls && !approval.impact.dependencies?.length">本次业务保留原单与审核记录，现有库存数量及金额保持原样。</p>
  </section>
  <section class="fabric-approval-dependencies">
    <h3>上下游依赖</h3>
    <div v-if="approval.impact.production" class="fabric-approval-dependency">
      <TriangleAlert v-if="approval.impact.authorizer" :size="17" aria-hidden="true" />
      <p><strong>{{ productionStateLabels[approval.impact.production.state] }}</strong> · 原放产单 {{ approval.impact.production.release_no || '—' }}</p>
      <p v-if="approval.impact.authorizer">批准人 {{ approval.impact.authorizer }} · 批准依据 {{ approval.impact.authorization_basis }}</p>
    </div>
    <ul v-if="approval.impact.rolls?.length"><li v-for="roll in approval.impact.rolls" :key="roll.id">
      <strong :title="roll.id">{{ roll.item_name || roll.item_code || fabricReference(roll.id, '批次') }}</strong> · {{ roll.lot || '—' }} / {{ roll.roll_no || '—' }} · 在库 {{ roll.quantity }} {{ roll.unit }} · 拟发 {{ roll.picked }} {{ roll.unit }}
    </li></ul>
    <ul v-if="approval.impact.dependencies?.length"><li v-for="(dependency, index) in approval.impact.dependencies" :key="index">
      {{ Object.entries(dependency).filter(([key, value]) => key !== 'frozen_scope' && value !== '' && value != null).map(([key, value]) => `${labels[key] || key} ${describe(value)}`).join(' · ') || '来源与库存变化见原单' }}
    </li></ul>
    <p v-if="approval.impact.shortfalls">依照委外原单的历次实发、点收及返工记录结案。</p>
    <p v-if="approval.effect_ids.length">生效流水 {{ approval.effect_ids.length }} 条，可从操作日志回查。</p>
  </section>
</template>
