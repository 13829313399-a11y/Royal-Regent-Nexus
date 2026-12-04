<script setup lang="ts">
import { Check } from '@lucide/vue'

defineProps<{
  label: string
  steps: readonly { label: string; state: 'complete' | 'current' | 'waiting' }[]
}>()
</script>

<template>
  <article class="progress-axis" :aria-label="label">
    <div class="axis-identity"><slot name="identity" /></div>
    <ol class="axis-steps" :style="{ '--step-count': steps.length }">
      <li v-for="(step, index) in steps" :key="step.label" :data-state="step.state"
        :aria-current="step.state === 'current' ? 'step' : undefined">
        <span class="axis-dot" aria-hidden="true"><Check v-if="step.state === 'complete'" :size="13" :stroke-width="2.5" /><template v-else>{{ index + 1 }}</template></span>
        <h3>{{ step.label }}<span v-if="step.state === 'complete'" class="sr-only">，已完成</span></h3>
        <div class="axis-values"><slot :name="`step-${index}`" /></div>
      </li>
    </ol>
    <div v-if="$slots.actions" class="axis-actions"><slot name="actions" /></div>
    <div v-if="$slots.branch" class="axis-branch"><slot name="branch" /></div>
  </article>
</template>

<style scoped>
.progress-axis {
  --axis-complete: var(--color-status-success, #176449);
  --axis-current: var(--color-primary, #1d5285);
  --axis-branch-ink: light-dark(#623695, #ddc5ff);
  --axis-branch-bg: light-dark(#f7f1fd, #2c1e3e);
  position: relative;
  display: grid;
  grid-template-columns: minmax(9rem, 0.95fr) minmax(0, 3.65fr) minmax(0, auto);
  align-items: start;
  gap: 0.7rem 1.15rem;
  padding: 0.9rem 1rem;
  border: 1px solid var(--border);
  border-radius: 0.75rem;
  background: var(--card);
  color: var(--card-foreground);
  font-size: 0.8rem;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.axis-identity, .axis-values { display: grid; align-content: start; gap: 0.25rem; min-width: 0; }
.axis-identity { padding-inline-end: 0.65rem; border-inline-end: 1px solid var(--border); }
.axis-identity :deep(strong) { font-size: 0.9rem; font-weight: 650; }
.axis-steps {
  display: grid;
  grid-template-columns: repeat(var(--step-count), minmax(0, 1fr));
  padding: 0;
  margin: 0;
  list-style: none;
}
.axis-steps li { position: relative; min-width: 0; padding-inline-end: 0.55rem; }
.axis-steps li:not(:last-child)::after {
  content: '';
  position: absolute;
  inset: 10px 0 auto 22px;
  border-block-start: 1px solid var(--border);
}
.axis-steps li[data-state="complete"]::after { border-color: color-mix(in srgb, var(--axis-complete) 38%, var(--border)); }
.axis-dot {
  display: grid;
  place-items: center;
  width: 21px;
  height: 21px;
  border: 1px solid var(--border);
  border-radius: 50%;
  background: var(--muted);
  color: var(--muted-foreground);
  font-size: 0.65rem;
  font-weight: 700;
}
[data-state="complete"] .axis-dot { color: var(--axis-complete); background: color-mix(in srgb, var(--axis-complete) 11%, var(--card)); border-color: transparent; }
[data-state="current"] .axis-dot { color: var(--axis-current); background: color-mix(in srgb, var(--axis-current) 9%, var(--card)); border-color: currentColor; }
.axis-steps h3 { margin: 0.32rem 0 0.18rem; font-size: 0.77rem; font-weight: 650; }
.axis-values { font-variant-numeric: tabular-nums; }
.axis-values :deep(strong) { font-weight: 670; }
.axis-identity :deep(small), .axis-values :deep(small) { color: var(--muted-foreground); font-size: 0.73rem; }
.axis-actions { display: flex; max-width: 10rem; flex-wrap: wrap; justify-content: end; gap: 0.28rem; align-items: start; }
.axis-actions :deep(button) { height: auto; min-height: 1.8rem; padding: 0.24rem 0.52rem; font-size: 0.73rem; }
.axis-branch {
  display: flex;
  flex-wrap: wrap;
  gap: 0.18rem 0.9rem;
  grid-column: 2 / -1;
  padding: 0.22rem 0.55rem;
  border-inline-start: 2px solid var(--axis-branch-ink);
  border-radius: 0.25rem;
  background: var(--axis-branch-bg);
  color: var(--axis-branch-ink);
  font-size: 0.73rem;
}
@media (max-width: 800px) {
  .progress-axis { grid-template-columns: minmax(0, 1fr) auto; }
  .axis-identity { border-inline-end: 0; }
  .axis-actions { grid-column: 2; grid-row: 1; }
  .axis-steps, .axis-branch { grid-column: 1 / -1; }
}
@media (max-width: 480px) {
  .axis-steps { grid-template-columns: 1fr; gap: 0.6rem; }
  .axis-steps li { padding-inline-start: 1.8rem; }
  .axis-steps li:not(:last-child)::after { display: none; }
  .axis-dot { position: absolute; inset-inline-start: 0; top: 0; }
  .axis-steps h3 { margin-top: 0; }
}
</style>
