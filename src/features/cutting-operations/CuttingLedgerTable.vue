<script setup lang="ts">
import { ref } from 'vue'
import { ChevronRight } from '@lucide/vue'
import type { CuttingOrder } from './ordersApi'
import { orderProductName } from './orderDisplay'
import CuttingDetailDialog from './CuttingDetailDialog.vue'
import CuttingOrderReceipt from './CuttingOrderReceipt.vue'
import { cuttingDestination } from './location'

defineProps<{rows:CuttingOrder[]; disabled:boolean; selectedId?:string}>()
defineEmits<{open:[row:CuttingOrder]}>()
const detail=ref<CuttingOrder>()
function name(row:CuttingOrder){
  const product=orderProductName(row.snapshot)
  const code=String(row.snapshot.product_no??'').trim()
  return code && product.startsWith(code) ? product.slice(code.length).trim() || product : product
}
function changes(row:CuttingOrder){
  const old=row.current?.data.order
  if(!old||!row.needs_receipt)return []
  return ([['quantity','订单数量'],['requested_ship_date','交期']] as const).flatMap(([key,label])=>
    String(old[key]??'')===String(row.snapshot[key]??'') ? [] : [{label,old:old[key]??'—',current:row.snapshot[key]??'—'}])
}
</script>
<template>
  <div class="cutting-table-scroll report-order-list" tabindex="0" role="region" aria-label="生产台账订单列表">
    <table aria-label="生产订单">
      <thead><tr><th v-for="column in ['客户','订单号','货号','货名','订单套数','整单进度','已交接','操作']" :key="column" scope="col">{{column}}</th></tr></thead>
      <tbody>
        <tr v-for="row in rows" :key="row.line_id" :class="{reported:row.production?.reported}">
          <td>{{row.snapshot.customer_name || '—'}}</td>
          <td>
            <button class="number" type="button" :disabled="disabled" aria-haspopup="dialog" @click="detail=row">{{row.snapshot.reference_no || '订单详情'}}</button>
            <span v-if="row.needs_receipt" class="pending">{{row.snapshot.status==='cancelled'?'取消待确认':row.current?'变更待确认':'待签收'}}</span>
          </td>
          <td><strong>{{row.snapshot.product_no || '—'}}</strong></td>
          <td>{{name(row)}}</td>
          <td>{{row.current?.data.target_sets ?? '待核定'}}</td>
          <td>
            <template v-if="row.production?.reported">
              <span>{{row.production.completed}} / {{row.current?.data.target_sets ?? '—'}} 套</span>
              <progress v-if="row.current?.data.target_sets" :value="row.production.completed" :max="row.current.data.target_sets" aria-label="整单进度" />
            </template>
            <span v-else-if="row.production" class="unreported">未报产</span>
            <template v-else>—</template>
          </td>
          <td>{{row.production && (row.production.reported || row.production.handed) ? row.production.handed+' 套' : '—'}}
            <small v-if="row.production&&row.production.completed>row.production.handed" class="pending">{{row.current?.data.target_sets && row.production.completed>=row.current.data.target_sets?'待交接':'可交接'}} <span>{{row.production.completed-row.production.handed}} 套</span></small>
          </td>
          <td>
            <button v-if="row.current" type="button" class="records" :aria-current="selectedId===row.line_id?'true':undefined"
              :disabled="disabled" aria-haspopup="dialog" @click="$emit('open',row)">{{row.needs_receipt?'查看原记录':'查看记录'}}<ChevronRight :size="15" aria-hidden="true"/></button>
            <RouterLink v-if="row.needs_receipt&&!disabled" :to="cuttingDestination(row.line_id,'','planning')">前往排期确认</RouterLink>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
  <CuttingDetailDialog v-if="detail" title="订单详情" :subtitle="String(detail.snapshot.reference_no)" compact @close="detail=undefined">
    <strong>{{detail.snapshot.customer_name}} · {{detail.snapshot.product_no}} · {{name(detail)}}</strong>
    <p>订单数量 {{detail.snapshot.quantity ?? '—'}} {{detail.snapshot.order_unit}} · 交期 {{detail.snapshot.requested_ship_date || '—'}}</p>
    <p>裁床目标 {{detail.current?.data.target_sets ?? '待核定'}} 套</p>
    <template v-if="detail.needs_receipt&&detail.current">
      <strong>变更依据</strong>
      <p>已接 V{{detail.current.data.receipt?.source_version ?? detail.current.data.order.version ?? '—'}} · 待确认 V{{detail.source_version}}</p>
      <p v-for="change in changes(detail)" :key="change.label">{{change.label}} {{change.old}} → {{change.current}}</p>
      <p v-if="detail.snapshot.change_reason">变更说明 {{detail.snapshot.change_reason}}</p>
    </template>
    <template v-if="detail.current?.data.receipt">
      <strong>接单记录</strong>
      <CuttingOrderReceipt :receipt="detail.current.data.receipt" :record-version="detail.current.version" />
    </template>
  </CuttingDetailDialog>
</template>
<style scoped>
.report-order-list { border-radius:10px; --cutting-cell-space:10px clamp(8px,1vw,16px); font-variant-numeric:tabular-nums }
.report-order-list table { min-width:830px; table-layout:fixed; border-collapse:separate; border-spacing:0 }
.report-order-list th,.report-order-list td { padding:var(--cutting-cell-space); text-align:left; vertical-align:middle; border-bottom:1px solid var(--border); overflow-wrap:anywhere }
.report-order-list th { color:var(--foreground); background:color-mix(in srgb,var(--accent) 50%,var(--muted)) }
.report-order-list td { height:56px; background:var(--card) }
.report-order-list th:nth-child(1){width:10%}
.report-order-list th:nth-child(2){width:16%}
.report-order-list th:nth-child(3){width:11%}
.report-order-list th:nth-child(5){width:10%}
.report-order-list th:nth-child(7){width:13%}
.report-order-list td:nth-child(7){padding-inline:4px}
.report-order-list th:nth-child(6){width:15%}
.report-order-list th:last-child{width:13%}
.report-order-list :is(th,td):is(:nth-child(5),:nth-child(7),:last-child){text-align:center}
tr.reported td { background:color-mix(in srgb,var(--accent) 47%,var(--card)) }
tr.reported td:first-child { box-shadow:inset 3px 0 var(--primary) }
.report-order-list tbody tr:is(:hover,:focus-within) td { background:var(--accent) }
button,a { color:var(--primary); cursor:pointer; font-weight:600; min-height:34px; max-width:100%; overflow-wrap:anywhere }
button:disabled { opacity:.55; cursor:default }
.number { text-decoration:underline; text-underline-offset:4px; text-align:left }
.records { display:inline-flex; align-items:center; justify-content:center; gap:3px; white-space:nowrap }
.pending,a { display:block; font-size:13px }
.pending { color:var(--cutting-attention-ink,#884509) }
.pending span { white-space:nowrap }
.unreported { display:inline-flex; align-items:center; gap:6px; padding:3px 9px; border-radius:1em; color:var(--muted-foreground); background:var(--muted); font-size:13px; white-space:nowrap }
.unreported::before { content:""; width:6px; height:6px; border-radius:100%; background:currentColor }
progress { display:block; width:100%; height:6px; margin-top:4px; border:0; border-radius:10px; overflow:hidden; background:var(--border); accent-color:var(--primary) }
progress::-webkit-progress-bar { background:var(--border) }
progress::-webkit-progress-value { background:var(--primary); border-radius:10px }
</style>
