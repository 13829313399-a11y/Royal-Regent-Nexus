<script setup lang="ts">
import { provide } from "vue";
import { Boxes, History, Route } from "@lucide/vue";
import { useOperations } from "../composables/useOperations";
import { operationsKey } from "../operationsContext";
import OperationsResources from "../components/operations/OperationsResources.vue";
import OperationsInsights from "../components/operations/OperationsInsights.vue";
import OperationsReconciliation from "../components/operations/OperationsReconciliation.vue";
const operations = useOperations();
provide(operationsKey, operations);
const { pendingTotal, advice, adviceError, message, pendingBusy, calculating } = operations;
function reveal(id: string) {
  const el = document.getElementById(id);
  el?.focus({ preventScroll: true });
  el?.scrollIntoView({ block: "start" });
}
</script>
<template>
  <section class="collaboration">
    <nav class="collab-nav" aria-label="生产协同分区">
      <button type="button" @click="reveal('tdp-resources')"><Boxes :size="17" />协同台账</button>
      <button type="button" @click="reveal('tdp-insights')"><Route :size="17" />排程建议 <span>{{ calculating ? '…' : adviceError ? '—' : advice.length }}</span></button>
      <button type="button" @click="reveal('tdp-trace')"><History :size="17" />待核对与追溯 <span>{{ pendingBusy || operations.pendingError.value ? '—' : pendingTotal }}</span></button>
    </nav>
    <p v-if="message" role="status" class="collab-message">{{ message }}</p>
    <OperationsResources id="tdp-resources" tabindex="-1" />
    <OperationsInsights id="tdp-insights" tabindex="-1" />
    <OperationsReconciliation id="tdp-trace" tabindex="-1" />
  </section>
</template>
<style>
.tdp-theme .collaboration { display: grid; gap: 16px; grid-template-columns: minmax(0,1fr); }
.tdp-theme .collab-nav {
  display: flex; align-items: center; gap: 8px; background: #113e43; background-image: linear-gradient(110deg,#063f40,#234255);
  color: #fff; border-radius: 16px; padding: 10px; position: sticky; z-index: 4; top: 8px; overflow: auto; box-shadow: 0 6px 16px -12px #082132;
}
.tdp-theme .collab-nav button { flex: none; display: flex; align-items: center; gap: 8px; font-weight: 550; font-size: 14px; padding: 8px 14px; border-radius: 10px; }
.tdp-theme .collab-nav button:hover { background: #ffffff17; }
.tdp-theme .collab-nav button:focus-visible { outline-color: #8ff5e7; }
.tdp-theme .collab-nav span { background: #ffffff17; padding-inline: 8px; border-radius: 7px; }
.tdp-theme .collab-message { position: sticky; top: 74px; z-index: 3; background: #fff5db; color: #74470c; border-radius: 12px; padding: 12px 16px; font-size: 13px; }
.tdp-theme .collaboration > .panel-card { scroll-margin-top: 125px; }
.tdp-theme .collaboration > .panel-card:focus-visible { outline: 2px solid var(--ring); }
.tdp-theme .collaboration .tdp-switch { width: fit-content; margin-bottom: 16px; flex-wrap: wrap; }
.tdp-theme .collaboration .resource-items { overflow-wrap: anywhere; font-size: 14px; }
.tdp-theme .resource-items article { padding: 15px; border-radius: 12px; background: #f4f8fa; margin-top: 8px; }
.tdp-theme .spool-meter { display: flex; align-items: center; flex-wrap: wrap; margin: 8px 0; gap: 8px; }
.tdp-theme .spool-meter meter { width: 130px; }
.tdp-theme .insights-panel .section-heading { align-items: center; }
.tdp-theme .insights-panel h2 { display: flex; align-items: center; gap: 8px; }
.tdp-theme .insights-panel h2 svg { color: #5658bb; }
.tdp-theme .advice-row { display: grid; grid-template-columns: minmax(160px,1fr) minmax(225px,2fr) auto; gap: 15px; align-items: center; margin-top: 8px; padding: 14px; font-size: 14px; background: linear-gradient(100deg,#f2f4ff,#f8fafc); border: 1px solid #e4e9f6; border-radius: 13px; }
.tdp-theme .advice-actions { display: flex; gap: 7px; flex-wrap: wrap; }
.tdp-theme .advice-actions button { font-size: 13px; }
.tdp-theme .advice-job strong { display: block; overflow-wrap: anywhere; }
.tdp-theme .advice-job :is(span,b) { display: inline-block; font-size: 12px; color: var(--tdp-muted); margin-top: 5px; }
.tdp-theme .advice-job b { color: #006455; margin-left: 8px; }
.tdp-theme .advice-job b.unassigned, .tdp-theme .advice-notice, .tdp-theme .pending-order b { color: #8b4705; }
.tdp-theme .tdp-empty { padding: 22px; color: var(--tdp-muted); text-align: center; font-size: 14px; }
.tdp-theme .pending-order { font-size: 14px; padding-inline: 10px; overflow-wrap: anywhere; }
.tdp-theme .run-selected { background: #e6f4ee; }
.tdp-theme [aria-label="生产追溯"] { font-size: 14px; overflow-wrap: anywhere; }
@media (max-width: 960px) {
  .tdp-theme .advice-row { grid-template-columns: minmax(0,1fr); gap: 8px; }
  .tdp-theme .collaboration .form-grid { grid-template-columns: repeat(2,minmax(0,1fr)); }
}
@media (max-width: 700px) {
  .tdp-theme .collab-nav, .tdp-theme .collab-message { position: static; }
  .tdp-theme .collab-nav { padding: 6px; flex-wrap: wrap; }
  .tdp-theme .collab-nav button { font-size: 12px; padding: 5px; }
  .tdp-theme .collaboration > .panel-card { scroll-margin-top: 165px; padding: 12px; }
  .tdp-theme .collaboration .form-grid { grid-template-columns: minmax(0,1fr); }
}
</style>
