<script setup lang="ts">
import { computed } from 'vue'
import type { ShiftScale } from './desk'

const props = defineProps<{
  scale: ShiftScale
  from?: string
  to?: string
  axis?: boolean
}>()
const path = computed(() => {
  if (!props.from || !props.to) return
  const start = props.scale.position(props.from)
  const end = props.scale.position(props.to)
  if (!Number.isFinite(start) || !Number.isFinite(end)) return
  return {
    start: start + '%',
    end: end + '%',
    left: Math.min(start, end) + '%',
    length: Math.abs(start - end) + '%',
    early: end < start,
  }
})
</script>
<template>
  <div
    class="ic-shift-rail"
    :class="{ 'is-axis': axis, 'is-early': path?.early }"
    aria-hidden="true"
  >
    <span v-for="band in scale.bands" :key="band.label" :class="{ 'is-night': band.night }">{{
      axis ? band.label : ''
    }}</span>
    <template v-if="path">
      <i class="ic-shift-path" :style="{ left: path.left, width: path.length }"></i>
      <i class="ic-shift-before" :style="{ left: path.start }"></i>
      <i class="ic-shift-after" :style="{ left: path.end }"></i>
    </template>
  </div>
</template>
<style scoped>
.ic-shift-rail {
  display: flex;
  position: relative;
  align-items: stretch;
  min-width: 0;
  height: 23px;
  --marker: #225bd0;
  --path: #7098e2;
}
.ic-shift-rail.is-early {
  --path: #d89857;
}
.ic-shift-rail span {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #f5f8fc;
  font-size: 11px;
  color: #445b76;
  text-align: center;
  line-height: 1.35;
}
.ic-shift-rail .is-night {
  background: #e5edf6;
}
.ic-shift-rail.is-axis {
  height: auto;
  min-height: 26px;
}
.ic-shift-rail.is-axis span {
  padding: 3px;
}
.ic-shift-rail i {
  position: absolute;
  top: 50%;
  transform: translate(-50%, -50%);
}
.ic-shift-path {
  height: 4px;
  transform: translateY(-50%) !important;
  background: var(--path);
}
.ic-shift-before {
  width: 2px;
  height: 18px;
  background: #52687f;
}
.ic-shift-after {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--marker);
}
</style>
