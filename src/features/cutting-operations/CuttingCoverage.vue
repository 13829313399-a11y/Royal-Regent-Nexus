<script setup lang="ts">
import { computed } from 'vue'
import type { StockCheck } from './ordersApi'

const props = defineProps<{ check: StockCheck }>()
const missing = computed(() => props.check.lines.filter(line => Number(line.gap) > 0).length)
</script>

<template>
  <section class="coverage" aria-label="物料核对">
    <div class="coverage-head">
      <h3>物料核对 · {{ check.lines.length }} 项</h3>
      <strong v-if="check.state === 'ready'">账面足料</strong>
      <strong v-else-if="check.state === 'short'" class="review">{{ missing }} 项需补料</strong>
      <strong v-else class="review">请人工核实库存</strong>
    </div>
    <div v-if="check.lines.length" class="cutting-table-scroll" tabindex="0" role="region" aria-label="物料需求和缺口">
      <table>
        <thead><tr><th>物料编码 / 名称</th><th>理论用量</th><th>本单可覆盖</th><th>采购缺口</th></tr></thead>
        <tbody>
          <tr v-for="line in check.lines" :key="line.row">
            <td><b>{{ line.code }}</b> · {{ line.name }}<p v-if="line.reason" class="review">{{ line.reason }}</p></td>
            <td>{{ line.required }} {{ line.unit }}</td>
            <td>{{ line.covered == null ? '待核实' : line.covered + ' ' + line.unit }}</td>
            <td :class="{review: Number(line.gap) > 0}">{{ line.gap == null ? '待核实' : line.gap === '0' ? '无需采购' : line.gap + ' ' + line.unit }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else>暂时无法核对布料仓，请刷新或人工核定。</p>
    <p class="cutting-muted">先计已发量和未发申请，余量优先覆盖已按库存发布的任务，再按接单顺序估算。核对不锁库，实际领用以仓库发料为准。</p>
    <p v-if="check.lines.some(line => line.pending_inspection)" class="review">涉及待检批次，领用前请仓管核实质量状态。</p>
  </section>
</template>

<style scoped>
.coverage { display:grid; min-width:0; gap:10px; margin-block:14px; }
.coverage-head { display:flex; align-items:center; gap:12px; flex-wrap:wrap; justify-content:space-between; }
.coverage-head strong { color:var(--primary); }
.coverage table { width:100%; min-width:560px; font-variant-numeric:tabular-nums; }
.coverage :is(td,th):not(:first-child) { white-space:nowrap; text-align:right; }
.coverage td:first-child { overflow-wrap:anywhere; }
.coverage .review { color:#914510; font-weight:600; }
</style>
