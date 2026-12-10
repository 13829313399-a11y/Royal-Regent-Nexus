<script setup lang="ts">
import { computed, ref, useId } from 'vue'

const props = withDefaults(defineProps<{
  label?: string
  moreLabel?: string
  unifiedButtons?: boolean
  inlineActions?: boolean
  activeMore?: readonly (boolean | string | null | undefined)[]
}>(), { label: '筛选条件', moreLabel: '更多筛选', inlineActions: true, unifiedButtons: true })

const moreOpen = ref(false)
const moreId = useId()
const activeCount = computed(() => props.activeMore?.filter(Boolean).length ?? 0)
</script>

<template>
  <div class="carton-filter-bar" :class="{ 'carton-filter-unified': unifiedButtons }" role="group" :aria-label="label">
    <div class="carton-filter-main" :class="{ 'carton-filter-inline': inlineActions }">
      <div class="carton-filter-fields"><slot /></div>
      <div v-if="$slots.actions || $slots.more" class="carton-filter-actions">
        <button v-if="$slots.more" type="button" :aria-expanded="moreOpen" :aria-controls="moreId" class="bg-white" @click="moreOpen = !moreOpen">
          <span aria-hidden="true">{{ moreOpen ? '▾' : '▸' }}</span> {{ moreLabel }}
          <span v-if="activeCount">（{{ activeCount }} 项已设置）</span>
        </button>
        <slot name="actions" />
      </div>
    </div>
    <div v-if="$slots.more" v-show="moreOpen" :id="moreId" class="carton-filter-fields carton-filter-extra"><slot name="more" /></div>
    <div v-if="$slots.toolbar" class="carton-filter-toolbar"><slot name="toolbar" /></div>
    <slot name="footer" :more-open="moreOpen" />
  </div>
</template>

<style>
.carton-filter-bar { min-width:0; padding:12px 16px; border-bottom:1px solid var(--color-teal-100); background:var(--color-teal-50); font-size:12px; }
.carton-filter-main { display:contents; }
.carton-filter-inline { display:flex; flex-wrap:wrap; align-items:flex-end; gap:10px 12px; }
.carton-filter-inline > .carton-filter-fields { flex:1 1 350px; }
.carton-filter-inline > .carton-filter-actions { flex:0 1 auto; margin-top:0; margin-left:auto; }
.dark .carton-filter-bar { background:color-mix(in oklch,var(--primary) 16%,var(--card)); border-bottom-color:var(--border); }
.carton-filter-fields { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(145px,100%),1fr)); align-items:end; gap:10px 12px; min-width:0; }
.carton-filter-fields > label,.carton-filter-fields > .carton-filter-field { display:flex; flex-direction:column; align-items:stretch; gap:6px; min-width:0; margin:0; color:var(--muted-foreground); font-size:11px; font-weight:600; }
.carton-filter-fields :is(select,input:not([type=checkbox]),button[aria-haspopup]) { width:100%; min-width:0; max-width:100%; height:36px; margin:0; border:1px solid var(--input); border-radius:8px; padding:0 10px; background:var(--card); color:var(--foreground); font-size:12px; font-weight:400; }
.carton-filter-fields input[type=checkbox] { width:16px; height:16px; margin:0; }
.carton-filter-fields .carton-filter-check { flex-direction:row; align-items:center; align-self:end; min-height:36px; }
.carton-filter-actions { display:flex; flex-wrap:wrap; align-items:center; justify-content:flex-end; gap:8px; margin-top:10px; }
.carton-filter-actions > button { min-height:36px; border:1px solid var(--input); border-radius:8px; padding:0 12px; font-size:12px; white-space:nowrap; }
.carton-filter-toolbar { display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin-top:12px; }
.carton-filter-unified > .carton-filter-toolbar { justify-content:flex-end; }
.carton-workspace-button,
.carton-filter-unified :is(.carton-filter-toolbar, .carton-filter-actions) > button {
  display:inline-flex; align-items:center; justify-content:center; gap:.375rem;
  height:2.25rem; min-height:2.25rem; padding:0 .75rem; border:1px solid var(--color-slate-200);
  border-radius:var(--radius-lg, .5rem); background:var(--color-white); color:var(--color-slate-700);
  font-size:.75rem; line-height:1rem; font-weight:600; white-space:nowrap;
}
.carton-workspace-button:not(:focus-visible),
.carton-filter-unified :is(.carton-filter-toolbar, .carton-filter-actions) > button:not(:focus-visible) { box-shadow:none; }
.carton-workspace-button:hover:not(:disabled),
.carton-filter-unified :is(.carton-filter-toolbar, .carton-filter-actions) > button:hover:not(:disabled) { border-color:var(--color-slate-400); }
.carton-workspace-button.carton-button-primary,
.carton-filter-unified .carton-filter-toolbar > .carton-button-primary {
  background:var(--color-teal-700); border-color:var(--color-teal-700); color:white;
}
.carton-workspace-button:disabled,
.carton-filter-unified :is(.carton-filter-toolbar, .carton-filter-actions) > button:disabled { opacity:.4; cursor:not-allowed; }
.carton-filter-extra { margin-top:10px; }
@media(max-width:639px) {
  .carton-filter-bar { padding:12px; }
  .carton-filter-inline { display:grid; grid-template-columns:minmax(0,1fr); }
  .carton-filter-fields { grid-template-columns:repeat(2,minmax(0,1fr)); }
  .carton-filter-inline > .carton-filter-actions { margin-left:0; }
}
</style>
