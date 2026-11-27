<script setup lang="ts">
import { computed } from "vue";
import { ArrowRight, CalendarClock, LockKeyhole } from "@lucide/vue";
import { hourMinute } from "./assistTypes";
import type { Difference, Point } from "./optimizerTypes";

const props = defineProps<{
  rows: Difference[];
  active: string;
  baseline?: boolean;
  compact?: boolean;
  fault?: boolean;
}>();
defineEmits<{ select: [id: string] }>();
const shownStart = (p: Point | null) =>
  p && "scenario_start" in p ? p.scenario_start : p?.start;
const shownEnd = (p: Point | null) =>
  p && "scenario_end" in p ? p.scenario_end : p?.end;
const endpoints = (p: Point | null) => {
  const start = shownStart(p),
    end = shownEnd(p);
  return start && end ? [Date.parse(start), Date.parse(end)] : [];
};
const extent = computed(() => {
  const instants = props.rows.flatMap((r) => [
    ...endpoints(r.before),
    ...endpoints(r.after),
  ]);
  if (!instants.length) return null;
  const min = Math.min(...instants),
    max = Math.max(...instants);
  return { min, max: Math.max(min + 3600000, max) };
});
const ticks = computed(() =>
  extent.value
    ? Array.from({ length: 4 }, (_, i) =>
        hourMinute(
          new Date(
            extent.value!.min +
              ((extent.value!.max - extent.value!.min) * i) / 3,
          ).toISOString(),
        ),
      )
    : [],
);
function geometry(p: Point | null) {
  const [start, end] = endpoints(p);
  if (!extent.value || start == null || end == null) return undefined;
  const span = extent.value.max - extent.value.min;
  return {
    left: ((start - extent.value.min) / span) * 100 + "%",
    width: ((end - start) / span) * 100 + "%",
  };
}
const late = (p: Point | null) => {
  const slack = p && "scenario_slack" in p ? p.scenario_slack : p?.slack;
  return slack != null && Number(slack) < 0;
};
</script>
<template>
  <div class="opt-chart" :class="{ 'is-base': baseline }">
    <div class="opt-chart-head">
      <span>工单 / 机位</span>
      <div class="opt-ticks">
        <span v-for="(tick, i) in ticks" :key="i">{{ tick }}</span>
      </div>
    </div>
    <div v-if="!rows.length" class="opt-empty">
      <CalendarClock :size="23" /><strong>{{
        baseline ? "暂无已签的正式作业时段" : "此页没有时段差异"
      }}</strong
      ><span>有待核的时段可在订单原因中查看。</span>
    </div>
    <div
      v-else
      class="opt-tracks"
      :class="{ 'opt-tracks-small': compact }"
      tabindex="0"
      aria-label="滚动工单时间轴"
    >
      <button
        v-for="r in rows"
        :key="r.demand_id"
        class="opt-track"
        :class="{ chosen: active === r.demand_id }"
        @click="$emit('select', r.demand_id)"
        :aria-pressed="active === r.demand_id"
      >
        <span class="opt-track-label"
          ><strong
            >{{ r.code }} <LockKeyhole v-if="r.before?.locked" :size="11"
          /></strong>
          <small
            >{{ r.before?.machine || "待排"
            }}<template v-if="!baseline">
              <ArrowRight :size="10" />
              {{ r.after?.machine || "待核" }}</template
            ><span v-if="!baseline">
              ·
              {{
                r.outside
                  ? "选外连带"
                  : r.direct === false
                    ? "选内连带"
                    : "直接调整"
              }}</span
            ></small
          ></span
        >
        <span class="opt-lane"
          ><i
            v-if="geometry(r.before)"
            class="opt-bar-before"
            :style="geometry(r.before)"
            :title="
              (fault ? '故障下保留原队列 ' : '基线 ') +
              hourMinute(shownStart(r.before)) +
              ' → ' +
              hourMinute(shownEnd(r.before))
            "
          ></i>
          <i
            v-if="geometry(r.after)"
            class="opt-bar-after"
            :class="{ late: late(r.after) }"
            :style="geometry(r.after)"
            :title="
              (fault ? '故障下重排建议 ' : '建议 ') +
              hourMinute(shownStart(r.after)) +
              ' → ' +
              hourMinute(shownEnd(r.after))
            "
          ></i>
          <small
            v-if="
              (!geometry(r.before) && !geometry(r.after)) ||
              (r.after && !geometry(r.after))
            "
            >{{
              r.after && !geometry(r.after) ? "建议时段待核" : "时段待核"
            }}</small
          ></span
        >
      </button>
    </div>
  </div>
</template>
