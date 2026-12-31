<script setup lang="ts">
import type { QaEngineeringTestType } from './types'

withDefaults(defineProps<{
  type: QaEngineeringTestType
  size?: number
}>(), {
  size: 24,
})
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 32 32"
    fill="none"
    stroke="currentColor"
    stroke-width="1.5"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <g v-if="type === 'ep'">
      <path d="m16 4 10 5.5v12L16 27 6 21.5v-12z" />
      <path d="m6 9.5 10 6 10-6M16 15.5V27M11 7l10 5.5" />
    </g>
    <g v-else-if="type === 'drop'">
      <path d="M5 27h22" />
      <rect x="11.5" y="16" width="9" height="7" rx="1.5" />
      <path d="M16 4v9" />
      <path d="m12.5 9.5 3.5 3.5 3.5-3.5" />
      <path d="M8 23.5h3M21 23.5h3" />
    </g>
    <g v-else-if="type === 'tensile'">
      <path d="M5 10v12M8 10v12M27 10v12M24 10v12" />
      <path d="M8 16h3M21 16h3M11 16h10" />
      <path d="M11 13v6M21 13v6" />
      <path d="M8 16H4M3 16l2.5-2M3 16l2.5 2M24 16h4M29 16l-2.5-2M29 16l-2.5 2" />
    </g>
    <g v-else-if="type === 'torque'">
      <circle cx="16" cy="16" r="5.5" />
      <path d="M12.5 16h7" />
      <path d="M16 10.5v11" opacity=".35" />
      <path d="M16 4a12 12 0 0 1 10.4 6" />
      <path d="m26.5 6.5.4 4.2-4.2-.5" />
      <path d="M16 28A12 12 0 0 1 5.6 22" />
      <path d="m5.5 25.5-.4-4.2 4.2.5" />
    </g>
    <g v-else-if="type === 'transport'">
      <path d="M6 12h20v13H6z" />
      <path d="M6 17h20M16 12v13" />
      <path d="M11 12V8h10v4" />
      <path d="M16 3v3M13.5 4.5 16 3l2.5 1.5" opacity=".65" />
      <path d="M4 27.5h4M14 27.5h4M24 27.5h4" />
    </g>
    <g v-else-if="type === 'aging'">
      <circle cx="16" cy="12" r="4.5" />
      <path d="M16 2.5v2M16 19.5v2M6.5 12h2M23.5 12h2M9.3 5.3l1.4 1.4M21.3 17.3l1.4 1.4M22.7 5.3l-1.4 1.4M10.7 17.3l-1.4 1.4" />
      <path d="M8 26.5h16" />
      <path d="M12 23.5h8" opacity=".5" />
    </g>
    <g v-else>
      <path d="M6 11h20v15H6z" />
      <path d="M6 20h20" opacity=".5" />
      <path d="M11 5.5v3M16 4v4.5M21 5.5v3" />
      <path d="M9 26.5h3M15 26.5h3M21 26.5h3" />
      <path d="M11.5 16c1.2-1.6 3.3-1.6 4.5 0s3.3 1.6 4.5 0" opacity=".65" />
      <circle cx="10.5" cy="9" r=".8" fill="currentColor" stroke="none" />
      <circle cx="16" cy="8" r=".8" fill="currentColor" stroke="none" />
      <circle cx="21.5" cy="9" r=".8" fill="currentColor" stroke="none" />
    </g>
  </svg>
</template>
