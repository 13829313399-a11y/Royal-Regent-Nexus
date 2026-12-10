<script setup lang="ts">
defineProps<{ kind: string; left?: boolean }>()
</script>
<template>
  <svg viewBox="0 0 116 154" class="mo-print" fill="none" aria-hidden="true">
    <path d="M14 21h45" stroke="var(--dye)" stroke-width="5" stroke-linecap="round" />
    <path d="M14 30h26m5 0h6M14 137h24m49 0h13" stroke="#98a9bc" stroke-width="2" stroke-linecap="round" />
    <path d="M91 15h11v13H91z" fill="var(--foil)" opacity=".85" />
    <template v-if="kind === 'production-plan'">
      <g v-if="left">
        <rect x="13" y="44" width="90" height="78" rx="5" fill="#f5f9ff" stroke="#c7d5e5" />
        <path d="M13 57v-8q0-5 5-5h80q5 0 5 5v8" fill="var(--dye)" />
        <g v-for="i in 7" :key="i" :transform="'translate(' + (i * 12.3 + 9) + ' 0)'">
          <path d="M-1 51h2" stroke="white" stroke-width="2" stroke-linecap="round" />
          <circle
            v-for="j in 5"
            :key="j"
            :cy="54 + j * 12"
            :r="[11, 16, 23, 24, 25].includes((j - 1) * 7 + i) ? 4.6 : 1.35"
            :fill="
              i === 4 && j === 2
                ? '#ed9b22'
                : [16, 23, 24, 25].includes((j - 1) * 7 + i)
                  ? 'var(--dye)'
                  : '#8b9cb1'
            "
          />
        </g>
      </g>
      <g v-else>
        <path
          v-for="i in 7"
          :key="i"
          :d="'M' + (i * 13 + 5) + ' 41v82'"
          stroke="#bacadf"
          stroke-dasharray="2 2"
        />
        <g
          v-for="(bar, i) in [
            [14, 40],
            [29, 55],
            [47, 24],
            [22, 48],
            [64, 36],
          ]"
          :key="i"
        >
          <rect x="13" :y="44 + i * 16" width="89" height="8" rx="3" fill="#e7edf6" />
          <rect
            :x="bar[0]"
            :y="44 + i * 16"
            :width="bar[1]"
            height="8"
            rx="3"
            :fill="['var(--dye)', '#16a9ad', '#ed9b22', 'var(--dye)', '#68aaf4'][i]"
          />
        </g>
      </g>
    </template>
    <g v-else>
      <g v-for="i in 4" :key="i" :transform="'translate(14 ' + (21 + i * 22) + ')'">
        <rect width="13" height="13" rx="3" :fill="i === 4 ? '#dce5ee' : 'var(--dye)'" />
        <path v-if="i !== 4" d="M3 6l2.5 3L10 4" stroke="white" stroke-width="2" />
        <path d="M22 3h56m-56 7h34" stroke="#9aaec3" stroke-width="3" stroke-linecap="round" />
      </g>
    </g>
  </svg>
</template>
