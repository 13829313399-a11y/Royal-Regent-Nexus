<script setup lang="ts">
import { format, time, type Floor } from './model'
defineProps<{ group: { rows: Floor['rows']; current?: string; next?: string } }>()
</script>
<template>
  <div v-for="r in group.rows" :key="r.id" class="ic-floor-line">
    <strong>
      {{
        r.left <= 0
          ? '已完工'
          : r.id === group.current
            ? '当前'
            : r.id === group.next
              ? '下一单'
              : '后续'
      }}
      · {{ r.change }}
    </strong>
    <div>
      <b>{{ r.tool }}　{{ r.name }}</b>
      <small>
        {{
          [r.bill, [r.color, r.powder].filter(Boolean).join(' '), r.material, r.arm, r.fixture]
            .filter(Boolean)
            .join(' · ')
        }}
      </small>
      <small v-if="r.coreRequirement === '需要抽芯'" class="warn">需要抽芯</small>
      <small v-if="r.note">{{ r.note }}</small
      ><small v-if="r.special">{{ r.special }}</small
      ><small v-if="r.limits">{{ r.limits }}</small>
    </div>
    <div>
      准备 {{ time(r.prepare) }} · {{ r.setup }} 分钟<small
        >开工 {{ time(r.start) }}　完工 {{ time(r.end) }}</small
      >
    </div>
    <div>
      {{ format(r.done) }} / {{ format(r.qty) }} 啤 <small>欠 {{ format(r.left) }} 啤</small>
      <div
        class="ic-bar"
        role="progressbar"
        aria-label="任务生产进度"
        :aria-valuemax="r.qty"
        :aria-valuenow="Math.min(r.qty, r.done)"
      >
        <i :style="{ width: Math.min(100, (r.done * 100) / r.qty) + '%' }" />
      </div>
    </div>
  </div>
</template>
<style scoped>
.ic-floor-line {
  overflow-wrap: anywhere;
}
@container (max-width:740px) {
  .ic .ic-floor-line {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 8px;
    padding: 12px;
  }
  .ic-floor-line > strong,
  .ic-floor-line > div:first-of-type {
    grid-column: 1/-1;
  }
}
</style>
