<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowRight } from '@lucide/vue'
import { paceDate } from './pace'
import type { Line } from './model'
import type { JointPreview, TrackSlot } from './joint'
import { trackScale, trackOrder } from './jointTracks'

const p = defineProps<{
  plan: JointPreview
  rows: Map<string, Line>
  labels: Map<string, string>
}>()
const lanes = ['before', 'after'] as const
const active = ref('')
const highlight = ref('')
const selected = computed(() => p.plan.changes.find((c) => c.id === active.value))
const moved = computed(() => new Map(p.plan.changes.map((c, index) => [c.id, index + 1])))
const scale = computed(() => trackScale(p.plan.tracks))
const stations = computed(() => trackOrder(p.plan.tracks, p.plan.changes, active.value))
const name = (id: string) => p.rows.get(id)?.name || p.rows.get(id)?.mold || '未命名胶件'
const stamp = (v: string) => paceDate(v, p.plan.at, true)
const describe = (id: string) =>
  [name(id), p.rows.get(id)?.mold, p.rows.get(id)?.bill, p.labels.get(id)]
    .filter(Boolean)
    .join(' · ')
const duration = (slot: TrackSlot) => stamp(slot.prepare) + ' 至 ' + stamp(slot.end)
const info = computed(() => {
  const id = highlight.value || active.value
  if (!id) return
  const old = p.plan.tracks.flatMap((s) => s.before).find((x) => x.id === id)
  const next = p.plan.tracks.flatMap((s) => s.after).find((x) => x.id === id)
  if (!old || !next) return
  return { id, before: duration(old), after: duration(next), fixed: !moved.value.has(id) }
})
function focus(id: string) {
  active.value = active.value === id ? '' : id
  highlight.value = ''
}
</script>

<template>
  <div v-if="scale" class="ij-tracks">
    <div class="ij-chips" role="group" aria-label="按调机明细对照">
      <button :aria-pressed="!active" @click="focus('')">全部机台</button>
      <button
        v-for="c in plan.changes"
        :key="c.id"
        :aria-pressed="active === c.id"
        :title="describe(c.id)"
        :aria-label="describe(c.id) + ' 从 ' + c.from + ' 调至 ' + c.machine"
        @click="focus(c.id)"
      >
        <span class="ij-index">{{ moved.get(c.id) }}</span
        ><b>{{ name(c.id) }}</b> {{ c.from }} <ArrowRight /> {{ c.machine }}
      </button>
    </div>
    <div class="ij-axis" role="group" aria-label="按标准排期对照机台占用时间">
      <div class="ij-ruler">
        <span>机台</span>
        <div>
          <span v-for="t in scale.ticks" :key="t.day" :style="{ left: t.left }">{{ t.label }}</span>
        </div>
      </div>
      <div v-for="station in stations" :key="station.machine" class="ij-station">
        <b>{{ station.machine }}</b>
        <div v-for="lane in lanes" :key="lane" class="ij-lane">
          <span>{{ lane === 'before' ? '原' : '调后' }}</span>
          <div class="ij-rail">
            <i v-for="t in scale.ticks" :key="t.day" :style="{ left: t.left }"></i>
            <button
              v-for="x in station[lane]"
              :key="x.id"
              :style="scale.bar(x)"
              class="ij-bar"
              :class="{
                moving: moved.has(x.id),
                incoming: lane === 'after',
                matched: info?.id === x.id,
              }"
              :title="describe(x.id) + ' · ' + duration(x)"
              :aria-label="
                [
                  station.machine,
                  lane === 'before' ? '调整前' : '调整后',
                  describe(x.id),
                  duration(x),
                ].join(' ')
              "
              :aria-pressed="info?.id === x.id"
              @click="highlight = highlight === x.id ? '' : x.id"
            >
              <span>{{ name(x.id) }}</span>
              <b v-if="moved.has(x.id)">{{ moved.get(x.id) }}</b>
            </button>
            <small v-if="!station[lane].length">无排单</small>
          </div>
        </div>
      </div>
    </div>
    <div v-if="info" class="ij-track-info" aria-live="polite">
      <b>{{ describe(info.id) }}</b>
      <span v-if="info.fixed">时间不变 · {{ info.before }}</span>
      <template v-else>
        <span>原 {{ info.before }}</span>
        <span>调后 {{ info.after }}</span>
      </template>
    </div>
    <div class="ij-note">
      <div class="ij-legend"><span>时间不变</span><span>原位置</span><span>新位置</span></div>
      <span
        >以每日 08:00 为界，按标准日产量显示准备至完工的占机时间。{{
          selected ? '' : '点胶件查看起止时间。'
        }}</span
      >
    </div>
  </div>
</template>
