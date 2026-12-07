<script setup lang="ts">
import { useId } from 'vue'
withDefaults(defineProps<{ origin?: string; moving?: boolean }>(), { origin: '河源' })
const id = useId()
</script>
<template>
  <svg viewBox="0 0 480 190" class="passage-chart" aria-hidden="true">
    <defs>
      <pattern :id="id + '-grid'" width="32" height="24" patternUnits="userSpaceOnUse">
        <path d="M32 0H0v24" fill="none" stroke="#68bab1" stroke-opacity=".19" />
      </pattern>
      <radialGradient :id="id + '-light'">
        <stop stop-color="#47d5bb" stop-opacity=".19" />
        <stop offset="1" stop-color="#47d5bb" stop-opacity="0" />
      </radialGradient>
    </defs>
    <rect width="480" height="190" :fill="'url(#' + id + '-grid)'" />
    <ellipse cx="256" cy="100" rx="215" ry="91" :fill="'url(#' + id + '-light)'" />
    <g fill="#24605e" stroke="#45827c" stroke-width=".8" opacity=".65">
      <path d="M0 0h177l-13 8-23 1-9 12-22 4-14 14-18-3-13 14-17 1-7 16-15 5-7 23L0 106Z" />
      <path
        d="m41 83 12-8 8 3-6 12-11 4Zm190 12 19-13 10 5-5 12-17 3Zm-8 19 11-5 6 7-8 3Zm56 15 23-18 15 3 8 11-5 9-6-1-11 12-13-3Zm47 32 18-5 16 6 19-3 27 7 3 5-32 2-25-4-13 2Zm46-54 11-7 5 4-7 12Zm24-9 8-13 7-4 2 10-9 10Z"
      />
    </g>
    <g fill="none" stroke="#75c6b7" opacity=".24">
      <circle cx="104" cy="51" r="16" />
      <circle cx="104" cy="51" r="25" />
      <path d="M78 51h52m-26-26v52M362 119h30m-15-15v30" />
    </g>
    <path
      d="M104 51C156 48 164 114 230 113S310 82 377 119"
      class="chart-route"
      :class="{ 'chart-moving': moving }"
    />
    <circle v-if="moving" r="3.5" fill="#fff2c0" class="sailing" />
    <circle cx="104" cy="51" r="4" fill="#91f4de" />
    <circle cx="377" cy="119" r="5" fill="#ffc36a" />
    <g class="chart-name">
      <text x="118" y="39">{{ origin }}</text>
      <text x="348" y="144">RRI / RRM</text>
    </g>
    <g class="chart-mark">
      <text x="178" y="163">SOUTH CHINA SEA</text>
      <path d="M444 38V14l-4 7m4-7 4 7" fill="none" stroke="currentColor" />
      <text x="440" y="11">N</text>
    </g>
  </svg>
</template>
<style scoped>
.passage-chart {
  display: block;
  width: 100%;
  height: auto;
}
.chart-route {
  fill: none;
  stroke: #78dac8;
  stroke-width: 2;
  stroke-dasharray: 6 5;
}
.chart-moving {
  animation: course 6s linear infinite;
}
.sailing {
  offset-path: path('M104 51C156 48 164 114 230 113S310 82 377 119');
  animation: sail 3s ease-in-out infinite;
}
.chart-name {
  font:
    600 12px system-ui,
    sans-serif;
  fill: #dcf3eb;
}
.chart-mark {
  font:
    8px ui-monospace,
    monospace;
  letter-spacing: 1.8px;
  fill: #8ab4ac;
  color: #8ab4ac;
}
@keyframes course {
  to {
    stroke-dashoffset: -66;
  }
}
@keyframes sail {
  to {
    offset-distance: 100%;
  }
}
@media (prefers-reduced-motion: reduce) {
  .chart-moving,
  .sailing {
    animation: none;
  }
  .sailing {
    display: none;
  }
}
</style>
