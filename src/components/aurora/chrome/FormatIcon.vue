<script setup lang="ts">
import { computed } from 'vue'
import { Languages, Scissors } from '@lucide/vue'
import type { Operation } from '@/api/documentTools'
const props = defineProps<{ operation: Operation }>()
const formats = computed(() => props.operation.split(/_to_|_/))
</script>
<template>
  <span class="format" aria-hidden="true">
    <span class="source" :data-format="formats[0]"></span>
    <span class="result" :data-format="formats[1]">
      <Scissors v-if="formats[1] === 'split'" :size="13" />
      <Languages v-else-if="formats[1] === 'translate'" :size="13" />
      <svg v-else-if="formats[1] === 'pdf'" viewBox="0 0 18 18" width="14" height="14" fill="none">
        <path
          d="M4 15C6 14 11 3 8 2S9 13 15 12C18 11 9 8 4 12C1 14 2 16 4 15Z"
          stroke="currentColor"
          stroke-linejoin="round"
          stroke-width="1.45"
        />
      </svg>
      <svg v-else viewBox="0 0 16 16" width="13" height="13" fill="none">
        <path
          :d="formats[1] === 'word' ? 'M2 3l2.7 10L8 5l3.3 8L14 3' : 'M4 3l8 10M12 3L4 13'"
          stroke="currentColor"
          stroke-linejoin="round"
          stroke-linecap="round"
          stroke-width="2.1"
        />
      </svg>
    </span>
  </span>
</template>
<style scoped>
.format {
  display: inline-block;
  position: relative;
  flex: none;
  width: 23px;
  height: 23px;
  perspective: 90px;
}
.format span {
  position: absolute;
  display: grid;
  place-items: center;
  width: 17px;
  height: 20px;
  color: white;
  border-radius: 3px 5px 3px 3px;
  background: linear-gradient(
    145deg,
    color-mix(in srgb, var(--sheet) 63%, white),
    var(--sheet) 52%,
    color-mix(in srgb, var(--sheet) 78%, black)
  );
  box-shadow:
    0 1px 1px #102c4136,
    0 2px 5px #19394c21,
    inset 0 1px 1px #ffffff9e,
    inset 0 0 0 1px #00182f16;
}
[data-format] {
  --sheet: #5268a1;
}
[data-format='pdf'] {
  --sheet: #c64143;
}
[data-format='word'] {
  --sheet: #1966c5;
}
[data-format='excel'] {
  --sheet: #098159;
}
[data-format='translate'] {
  --sheet: #5651b9;
}
.source {
  top: 0;
  left: 0;
  transform: rotate(-9deg);
}
.result {
  right: 0;
  bottom: 0;
  transform: rotate(5deg);
  outline: 1px solid #ffffffb0;
}
@media (prefers-reduced-motion: no-preference) {
  .app-shell:not([data-home-motion='off']) .format span {
    transition: transform 0.38s cubic-bezier(0.17, 0.87, 0.25, 1.14);
  }
  .app-shell:not([data-home-motion='off']) button:is(:hover, :focus-visible) .source {
    transform: translate(-2px, -2px) rotate(-18deg);
  }
  .app-shell:not([data-home-motion='off']) button:is(:hover, :focus-visible) .result {
    transform: translate3d(2px, -1px, 12px) rotateY(-17deg);
  }
}
</style>
