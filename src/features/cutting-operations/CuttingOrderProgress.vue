<script setup lang="ts">
import { computed } from 'vue'
const props = defineProps<{ completed:number; target?:number|null; handed?:number }>()
const percent = computed(() => {
  if (!props.target || props.target <= 0) return null
  return Math.floor(props.completed * 1000 / props.target) / 10
})
</script>

<template>
  <div class="order-progress">
    <div class="progress-text">
      <span>整单进度</span>
      <strong>{{ completed }}<template v-if="percent!==null"> / {{ target }}</template> 套</strong>
    </div>
    <div v-if="percent!==null" class="progress-meter">
      <div class="cutting-card-meter" role="meter" aria-label="订单合格完成进度"
        aria-valuemin="0" aria-valuemax="100" :aria-valuenow="Math.min(100,percent)"
        :aria-valuetext="completed+' / '+target+' 套'">
        <span :style="{width:Math.min(100,percent)+'%'}" />
      </div>
      <strong>{{ percent }}%</strong>
    </div>
    <span v-else>目标待核定</span>
    <span v-if="handed!=null">累计已交接 {{ handed }} 套</span>
  </div>
</template>

<style scoped>
.progress-meter { display:flex; align-items:center; gap:12px; }
.progress-meter .cutting-card-meter { flex:1; background:color-mix(in srgb, var(--primary) 13%, var(--muted)); }
.progress-meter strong { color:var(--primary); font-size:18px; line-height:1.2; }
.order-progress { display:grid; gap:6px; font-size:13px; font-variant-numeric:tabular-nums; }
.progress-text { display:flex; align-items:baseline; flex-wrap:wrap; gap:4px 16px; color:var(--muted-foreground); }
.progress-text > :last-child { margin-inline-start:auto; }
.progress-text strong { color:var(--primary); font-size:14px; }
</style>
