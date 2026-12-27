<script setup lang="ts">
import { computed } from 'vue'
import type { ReviewFacts } from './semiReviewFacts'
import SemiTaskPrice from './SemiTaskPrice.vue'

const props = defineProps<{ data: ReviewFacts; approving?: boolean }>()
const plan = computed(() => props.data.plan)
const closure = computed(() => props.data.close_facts)
</script>

<template>
  <section v-if="plan" class="review-facts" aria-label="加工方案明细">
    <div>
      <strong>{{ plan.task_origin === 'EXTERNAL' ? '外发加工' : '内部加工' }}</strong>
      <span v-if="data.counterparty">{{ data.counterparty }}</span>
      <span v-if="plan.purpose">{{ plan.purpose }}</span>
      <span v-if="plan.source_version">原单版本 {{ plan.source_version }}</span>
      <span v-if="plan.due_date">要求回期 {{ plan.due_date }}</span>
    </div>
    <div v-if="plan.release_no || plan.production_no || plan.task_origin === 'EXTERNAL'">
      <span v-if="plan.release_no"
        >原料放产 {{ plan.release_no }}<template v-if="plan.release_line"> / {{ plan.release_line }}</template></span
      >
      <span v-else-if="!plan.release_id && plan.task_origin === 'EXTERNAL'">独立方案，未关联原料放产</span>
      <span v-if="plan.production_no">生产单 {{ plan.production_no }}</span>
    </div>
    <div v-for="(line, i) in plan.planned_inputs" :key="i">
      <span>投入 {{ i + 1 }}</span
      ><span>{{ line.item_code }} · {{ line.process_state }}</span>
      <b>{{ line.quantity }} {{ line.unit }}</b>
    </div>
    <div>
      <span>计划产出</span
      ><span
        >{{ plan.item_code }} · {{ data.item_name
        }}<template v-if="plan.process_state"> · {{ plan.process_state }}</template></span
      >
      <b>{{ plan.quantity }} {{ plan.unit }}</b>
    </div>
    <SemiTaskPrice v-if="approving && plan.task_origin === 'EXTERNAL'" :plan="plan" />
  </section>
  <section v-if="closure" class="review-facts" aria-label="结差范围">
    <div>
      <span
        >{{ data.review_kind === 'REWORK_CLOSE' ? '原送修' : '计划产出' }} {{ closure.planned }} {{ data.unit }}</span
      >
      <span>已收 {{ closure.received }} {{ data.unit }}</span
      ><b>本次结差 {{ closure.shortage }} {{ data.unit }}</b>
    </div>
    <div v-if="closure.inputs.length">
      <strong>{{ data.close_scope === 'OUTPUT_ONLY' ? '原料继续追收' : '同时结清以下未回原料' }}</strong>
      <span v-if="data.close_scope === 'OUTPUT_ONLY' && closure.due_date">预计归还 {{ closure.due_date }}</span>
    </div>
    <div v-for="(line, i) in closure.inputs" :key="i">
      <span
        >原发 {{ line.source_no }}<template v-if="line.source_line"> / {{ line.source_line }}</template></span
      >
      <span>{{ line.item_code }} · {{ line.process_state }}</span
      ><b>{{ line.quantity }} {{ line.unit }}</b>
    </div>
  </section>
  <section
    v-if="data.source_batch_no || data.batch_location || data.batch_lot"
    class="review-facts"
    aria-label="来源批次"
  >
    <div>
      <strong
        >来源批 {{ data.source_batch_no
        }}<template v-if="data.batch_line">
          · {{ data.batch_auto_line ? '序号' : '行' }} {{ data.batch_line }}</template
        ></strong
      >
      <span v-if="data.batch_lot">批号 {{ data.batch_lot }}</span>
      <span>{{ [data.batch_process, data.batch_location].filter(Boolean).join(' · ') }}</span>
      <b v-if="data.batch_balance">申请时结余 {{ data.batch_balance }} {{ data.unit }}</b>
    </div>
  </section>
  <p v-if="data.approval" class="review-reply">
    <strong>{{ data.status === 'REJECTED' ? '驳回原因' : '批准依据' }}</strong>
    {{ data.approval.reason }} · {{ data.approval.actor_name }} · {{ data.approval.business_date }}
  </p>
  <p v-if="data.stale" class="review-stale" role="status">
    {{
      data.status === 'PENDING'
        ? '原单或库存已变化，不能按旧申请批准。请驳回后按最新情况申请。'
        : '原单或库存已变化，原批准不能实发。请重新核对申请。'
    }}
  </p>
</template>

<style scoped>
.review-facts {
  display: grid;
  gap: 5px;
  background: var(--muted);
  border-radius: var(--radius);
  padding: 10px 12px;
  margin: 6px 0;
  color: var(--foreground);
  font-size: 13px;
  overflow-wrap: anywhere;
}
.review-facts > div {
  display: flex;
  align-items: baseline;
  gap: 4px 12px;
  flex-wrap: wrap;
}
.review-facts b {
  margin-left: auto;
  font-variant-numeric: tabular-nums;
}
.review-reply,
.review-stale {
  overflow-wrap: anywhere;
  font-size: 13px;
}
.review-reply strong {
  margin-inline-end: 6px;
}
.review-stale {
  color: var(--destructive);
}
</style>
