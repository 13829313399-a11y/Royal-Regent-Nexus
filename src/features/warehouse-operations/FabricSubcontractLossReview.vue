<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { fabricApprovalLink } from './fabricApprovalLinks'
import type { LossApproval } from '@/api/fabricSubcontract'
import { fabricQuantity } from './fabricDisplay'
import { fabricRecord } from './fabricRollIssue'

const props = defineProps<{ approvals: LossApproval[]; canApprove: boolean }>()
const ordered = computed(() => [...props.approvals].reverse())
const status = (state: LossApproval['status']) => state === 'PENDING' ? '待审批，欠料保留' : state === 'APPROVED' ? '已批准结案' : '已退回'
</script>

<template>
  <section v-if="ordered.length" class="sub-loss-review" aria-label="委外损耗结案审批">
    <h3>损耗结案审批</h3>
    <details v-for="item in ordered" :key="item.id" :open="item === ordered[0]" :data-subcontract-record="item.id" tabindex="-1">
      <summary><strong>{{ status(item.status) }}</strong><span>{{ item.business_date }} · {{ item.submitted_by }}</span></summary>
      <div class="sub-loss-body">
        <p>{{ item.reason }}</p>
        <ul v-if="item.shortfalls.length">
          <li v-for="row in item.shortfalls" :key="row.output_id">{{ row.item_name }} · {{ item.status === 'APPROVED' ? '结案少回' : '拟结尾差' }} {{ fabricQuantity(row.quantity) }} {{ row.unit }}</li>
        </ul>
        <ul v-if="item.raw_loss.length || item.rework_loss.length">
          <li v-for="row in item.raw_loss" :key="row.send_id">{{ row.item_name }} · {{ item.status === 'APPROVED' ? '原料余损' : '原料余量' }} {{ fabricQuantity(row.quantity) }} {{ row.unit }}</li>
          <li v-for="row in item.rework_loss" :key="row.rework_id">{{ row.item_name }} · 返修未回 {{ fabricQuantity(row.quantity) }} {{ row.unit }}</li>
        </ul>
        <p v-if="item.decided_by">{{ item.decided_by }} · {{ item.decision_note }}</p>
        <RouterLink v-if="item.closure_id" :to="fabricRecord(item.closure_id)">查看损耗出库</RouterLink>
        <RouterLink v-if="item.status === 'PENDING' && canApprove" :to="fabricApprovalLink('review', item.id)">打开待我审批</RouterLink>
        <RouterLink v-else-if="item.status === 'APPROVED'" :to="fabricApprovalLink('audit', item.id)">查看审批记录</RouterLink>
      </div>
    </details>
  </section>
</template>

<style scoped>
.sub-loss-review{display:grid;gap:8px;padding:12px;border:1px solid var(--border);border-radius:8px;background:var(--card)}
.sub-loss-review h3{font-weight:700}.sub-loss-review details{border-bottom:1px solid var(--border);padding-bottom:8px}
.sub-loss-review details:last-child{border-bottom:0;padding-bottom:0}
.sub-loss-review summary{cursor:pointer;display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px;background:var(--muted);padding:8px;border-radius:6px}
.sub-loss-review summary span,.sub-loss-body{font-size:13px}.sub-loss-body{display:grid;gap:8px;padding:8px;color:var(--foreground)}
.sub-loss-body a{color:var(--primary);width:fit-content}
</style>
