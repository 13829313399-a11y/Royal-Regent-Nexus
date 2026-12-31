<script setup lang="ts">
import { computed } from 'vue'
import type { EpCell } from './report'

const props = defineProps<{
  widths: number[]
  heights: number[]
  scale: number
  selected: EpCell
}>()
const columns = computed(() => props.widths.map((n) => n * props.scale + 'px').join(' '))
const rows = computed(() => props.heights.map((n) => n * props.scale + 'px').join(' '))
</script>

<template>
  <div class="ep-grid">
    <div class="ep-corner" aria-hidden="true"></div>
    <div class="ep-columns" aria-hidden="true" :style="{ gridTemplateColumns: columns }">
      <span
        v-for="(_, i) in widths"
        :key="i"
        :class="{
          current: i + 1 >= selected.x && i < selected.x + (selected.w ?? 1) - 1,
        }"
        >{{ String.fromCharCode(65 + i) }}</span
      >
    </div>
    <div class="ep-rows" aria-hidden="true" :style="{ gridTemplateRows: rows }">
      <span
        v-for="(_, i) in heights"
        :key="i"
        :class="{
          current: i + 1 >= selected.y && i < selected.y + (selected.h ?? 1) - 1,
        }"
        >{{ i + 1 }}</span
      >
    </div>
    <slot />
  </div>
</template>

<style scoped>
.ep-grid {
  display: grid;
  width: max-content;
  grid-template-columns: var(--ep-row-gutter) auto;
  grid-template-rows: 25px auto;
  isolation: isolate;
}
.ep-corner,
.ep-columns,
.ep-rows {
  position: sticky;
  background: #eef1f2;
  color: #46534e;
  font:
    12px/1 Arial,
    sans-serif;
  font-variant-numeric: tabular-nums;
  user-select: none;
}
.ep-corner {
  inset: 0 auto auto 0;
  z-index: 4;
  border: solid #c4cbc8;
  border-width: 0 1px 1px 0;
}
.ep-columns,
.ep-rows {
  display: grid;
  z-index: 3;
}
.ep-columns {
  top: 0;
}
.ep-rows {
  left: 0;
}
.ep-columns span,
.ep-rows span {
  display: grid;
  place-items: center;
  overflow: hidden;
  border: solid #c5ccc9;
  border-width: 0 1px 1px 0;
}
.current {
  background: #d3e9df;
  color: #065739;
  font-weight: 700;
}
.ep-columns .current {
  box-shadow: inset 0 -2px #13805c;
}
.ep-rows .current {
  box-shadow: inset -2px 0 #13805c;
}
</style>
