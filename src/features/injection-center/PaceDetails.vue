<script setup lang="ts">
import { computed } from 'vue'
import { format, time, type Line } from './model'
import { gapText, paceDate, percent, trackable, unknownReason, usePace } from './pace'
import PaceBar from './PaceBar.vue'

const props = defineProps<{ r: Line; compact?: boolean }>()
const pace = usePace()
const line = computed(() => pace.value?.lines[props.r.id])
const estimate = computed(() => line.value?.estimate)
</script>

<template>
  <section
    v-if="trackable(r, line)"
    class="ic-pace-detail"
    :class="{ 'is-warning': estimate?.warning, 'is-compact': compact }"
  >
    <div class="ic-pace-numbers">
      <b>{{ estimate?.afterRun ? '后单交期推算' : '交班进度' }}</b>
      <small v-if="pace"
        >截至 {{ time(pace.through) }}
        <template v-if="pace.release">· 发布 V{{ pace.release }}</template></small
      >
    </div>
    <template v-if="line?.actual != null && line.planned != null">
      <PaceBar :actual="line.actual" :total="r.qty" :plan="line.planned" />
      <div class="ic-pace-numbers">
        <span class="ic-pace-key"
          ><i />实际 {{ format(line.actual) }} 啤（{{ percent(line.actual, r.qty) }}）</span
        >
        <span class="ic-pace-key"
          ><b />计划 {{ format(line.planned) }} 啤（{{ percent(line.planned, r.qty) }}）</span
        >
        <strong>{{ gapText(line) }}</strong>
      </div>
    </template>
    <template v-if="estimate && pace">
      <div class="ic-pace-conclusion">
        <b>{{ estimate.late ? '可能晚 ' + estimate.late + ' 天' : '预计按期' }}</b>
        <span
          >{{
            estimate.afterRun ? '受前单班产影响' : '按每班 ' + format(line?.median) + ' 啤'
          }}，推算 {{ paceDate(estimate.end, pace.through, true) }} 完工，{{
            paceDate(estimate.stock, pace.through)
          }}
          入库。</span
        >
      </div>
      <details v-if="!compact" class="ic-pace-evidence">
        <summary>
          推算依据 ·
          {{ estimate.afterRun ? '后单沿用标准班产' : '近 ' + line?.samples?.length + ' 班中位数' }}
          · 仅供参考
        </summary>
        <div v-if="line?.samples?.length" class="ic-pace-samples">
          <span v-for="s in line.samples" :key="s.day + s.shift"
            >{{ s.day.slice(5) }} {{ s.shift }}<b>{{ format(s.qty) }} 啤</b></span
          >
        </div>
        <p v-if="!estimate.afterRun">
          取近 7 天同一明细、机台和实物模具连续生产的最近 3–5
          个整班，按更正后的有效啤数算中位数。休息日跳过。
        </p>
        <p>
          以交班时刻为起点，按当前草稿顺序、转模转色时间和休息日推算，完工后 3
          天入库。若用标准日产量，{{ paceDate(estimate.standardEnd, pace.through, true) }} 完工，{{
            paceDate(estimate.standardStock, pace.through)
          }}
          入库。交期 {{ r.due }}。推算不修改排期。
        </p>
      </details>
    </template>
    <small v-else class="ic-pace-missing"
      >{{ line?.planned == null ? '暂无法判断' : '暂无交期推算' }} ·
      {{ unknownReason(line, pace) }}</small
    >
  </section>
</template>
