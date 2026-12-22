<script setup lang="ts">
import { computed } from 'vue'
import { ChevronRight } from '@lucide/vue'
import { type Board, time } from './model'
import { usePace } from './pace'
import { reviewGroups, type Publication } from './releaseReview'
import ShiftRail from './ShiftRail.vue'

const props = defineProps<{
  board: Board
  release: Publication
  identifiers: Map<string, string>
}>()
const review = computed(() => reviewGroups(props.board, props.release))
const groups = computed(() =>
  [
    { title: '优先核对', rows: review.value.priority, key: 'key' },
    { title: '准备和开工未跨班', rows: review.value.local, key: 'local' },
    { title: '在制进度和时间更新', rows: review.value.running, key: 'running' },
  ].filter((g) => g.rows.length),
)
const pace = usePace()
const adopted = computed(() => {
  const receipt = pace.value?.adopted
  return (
    receipt &&
    review.value.priority.find(
      (r) => r.row.id === receipt.id && r.row.machine === receipt.machine && r.moved,
    )
  )
})
const warnings = computed(() =>
  props.release.chosen.filter((r) => pace.value?.lines[r.id]?.estimate?.warning),
)
const joint = computed(() => {
  const receipt = props.board.jointAdopted
  if (!receipt || receipt.through !== pace.value?.through) return
  const chosen = new Set(props.release.chosen.map((r) => r.id))
  const total = receipt.changes.length
  const included = receipt.changes.filter((c) => chosen.has(c.id)).length
  return { total, included }
})
</script>
<template>
  <div class="ic-review">
    <div v-if="adopted || joint || warnings.length" class="ic-review-hint">
      <span v-if="joint" :class="{ warn: joint.included !== joint.total }">
        最近联合试排 {{ joint.total }} 条 ·
        {{
          joint.included === joint.total
            ? '已全部列入本次发布'
            : '本次只包含 ' + joint.included + ' 条，请核对范围'
        }}
      </span>
      <span v-if="adopted"
        >已采纳调机 · {{ adopted.row.name || adopted.row.mold }} 至 {{ adopted.row.machine }}</span
      >
      <span v-if="warnings.length" class="warn"
        >按近期班产推算，{{
          warnings
            .slice(0, 2)
            .map((r) => r.machine + ' ' + (r.name || r.mold))
            .join('、')
        }}{{ warnings.length > 2 ? '等 ' + warnings.length + ' 条' : '' }}仍有延期风险</span
      >
    </div>
    <details
      v-for="group in groups"
      :key="group.key"
      class="ic-review-group"
      :open="group.key === 'key'"
    >
      <summary>
        <ChevronRight /><strong>{{ group.title }} · {{ group.rows.length }} 条</strong>
        <span v-if="group.key === 'key' && review.scale" class="ic-review-key"
          >准备时间 <i />已发布 <i />草稿</span
        >
        <small v-else-if="group.key === 'local'">次日 08:00 前仍属前一天夜班</small>
        <small v-else-if="group.key === 'running'">已开始生产</small>
      </summary>
      <div
        v-if="group.key === 'key'"
        class="ic-review-line ic-review-axis"
        :class="{ 'has-scale': review.scale }"
      >
        <span>机台 / 任务</span>
        <ShiftRail v-if="review.scale" :scale="review.scale" axis />
        <span>准备开始</span><span>现场变化</span>
      </div>
      <details
        v-for="{
          row,
          fields,
          published,
          delta,
          moved,
          route,
          effect,
          opening,
          timing,
          timeField,
        } in group.rows"
        :key="row.id"
        class="ic-review-item"
      >
        <summary
          class="ic-review-line"
          :class="{ 'has-scale': group.key === 'key' && review.scale }"
        >
          <span class="ic-review-job">
            <ChevronRight />
            <span
              ><b>{{ row.machine }} · {{ row.name || row.mold }} {{ identifiers.get(row.id) }}</b>
              <small>{{ row.mold }} · {{ row.bill }}</small>
            </span>
          </span>
          <div v-if="group.key === 'key' && review.scale" class="ic-review-rail">
            <ShiftRail
              v-if="delta"
              :scale="review.scale"
              :from="published?.prepare"
              :to="row.slot?.prepare"
            />
            <small v-else>准备时间待核</small>
          </div>
          <span class="ic-review-pair">
            <template
              v-if="group.key === 'running' || (group.key === 'local' && timeField === 'end')"
            >
              <small>原完工 {{ time(published?.end) }}</small>
              <b>现完工 {{ time(row.slot?.end) }}</b>
            </template>
            <template v-else-if="group.key === 'local' && timeField === 'start'">
              <small>原开工 {{ time(published?.start) }}</small>
              <b>现开工 {{ time(row.slot?.start) }}</b>
            </template>
            <template v-else>
              <small>原准备 {{ time(published?.prepare) }}</small>
              <b>现准备 {{ time(row.slot?.prepare) }}</b>
            </template>
          </span>
          <span class="ic-review-effect">
            <b v-if="moved" class="ic-review-route">{{ route }}</b>
            <b v-else-if="group.key === 'running'">{{
              published?.change === '续啤' ? '续啤 → 生产中' : '在制时间更新'
            }}</b>
            <b v-else-if="delta?.changed" :class="{ warn: delta.early }"
              >{{ delta.early ? '提前到' : '推迟到' }} {{ delta.to.label }}</b
            >
            <b v-else-if="opening?.changed" class="warn">开工跨至 {{ opening.to.label }}</b>
            <b v-else-if="!effect">{{ timing }}</b>
            <small v-if="effect">{{ effect }}</small>
            <small v-else-if="group.key === 'key' && delta?.changed">{{ delta.label }}</small>
          </span>
        </summary>
        <div class="ic-release-diff">
          <div v-for="field in fields" :key="field.key" class="ic-changed-field">
            <span>{{ field.label }}</span>
            <span>{{ field.before }}</span
            ><span>→</span><strong>{{ field.after }}</strong>
          </div>
        </div>
      </details>
    </details>
  </div>
</template>
<style scoped>
.ic-review {
  container: review / inline-size;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.ic-review-hint,
.ic-review-group > summary,
.ic-review-key,
.ic-review-job {
  display: flex;
  align-items: center;
  gap: 6px;
}
.ic-review-hint {
  background: #f5f8fd;
  color: #164996;
  gap: 4px 18px;
  flex-wrap: wrap;
  padding: 8px 12px;
  border-radius: 6px;
  margin-bottom: 6px;
}
.ic-review .ic-review-group,
.ic-review .ic-review-item {
  padding: 0;
}
.ic-review .ic-review-group {
  border-bottom: 1px solid var(--line);
}
.ic-review .ic-review-item {
  border-bottom: 0;
}
.ic-review-group > summary {
  flex-wrap: wrap;
  padding: 10px 0;
  gap: 4px 6px;
  font-size: 14px;
}
.ic-review summary {
  cursor: pointer;
  list-style: none;
  margin: 0;
}
.ic-review summary::-webkit-details-marker {
  display: none;
}
.ic-review small,
.ic-review-key {
  font-size: 12px;
  color: #516781;
}
.ic-review small,
.ic-review b {
  display: block;
}
.ic-review-group > summary small,
.ic-review-key {
  margin-left: auto;
}
.ic-review-key i {
  display: inline-block;
  width: 2px;
  height: 13px;
  background: #52687f;
  margin-left: 6px;
}
.ic-review-key i:last-child {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #225bd0;
}
.ic-review svg {
  flex: none;
  width: 15px;
  height: 15px;
  color: #61748c;
}
.ic-review-group[open] > summary > svg,
.ic-review-item[open] > summary .ic-review-job svg {
  transform: rotate(90deg);
}
.ic-review-line {
  display: grid;
  align-items: center;
  grid-template-columns: minmax(0, 1.25fr) minmax(120px, 1fr) minmax(0, 1fr);
  gap: 6px 16px;
  padding: 7px 10px;
}
.ic-review-line.has-scale {
  grid-template-columns:
    minmax(150px, 1.35fr) minmax(0, 2.4fr) minmax(124px, 0.9fr)
    minmax(155px, 1.21fr);
}
.ic-review-axis {
  font-size: 12px;
  color: #425772;
  background: #f5f8fc;
  padding-block: 2px;
  border-block: 1px solid var(--line);
  min-height: 32px;
}
.ic-review-job b,
.ic-review-pair b,
.ic-review-effect b {
  font-weight: 550;
}
.ic-review-route {
  color: #194eb6;
}
.ic-review-item + .ic-review-item {
  border-top: 1px solid var(--line);
}
.ic-review-item .ic-release-diff {
  border: 0;
  background: #f7faff;
  padding: 6px 16px 11px 30px;
  font-size: 13px;
}
.ic-review-item[open] summary,
.ic-review-item summary:hover {
  background: #f3f7fd;
}
@container review (max-width:780px) {
  .ic-review-line,
  .ic-review-line.has-scale {
    padding: 9px 4px;
    grid-template-columns: minmax(130px, 1.2fr) minmax(124px, 0.85fr) minmax(0, 1.2fr);
    column-gap: 9px;
  }
  .ic-review-axis,
  .ic-review-rail {
    display: none;
  }
  .ic-review-key {
    display: none;
  }
}
@container review (max-width:500px) {
  .ic-review-line,
  .ic-review-line.has-scale {
    grid-template-columns: minmax(0, 1fr) 116px;
  }
  .ic-review-effect {
    grid-column: 1/-1;
    display: flex;
    align-items: center;
    gap: 3px 8px;
    flex-wrap: wrap;
    padding-left: 20px;
  }
  .ic-review-pair {
    font-size: 12px;
    text-align: right;
  }
  .ic-review-item .ic-release-diff {
    padding: 4px 6px 9px;
    font-size: 12px;
  }
  .ic-review-item .ic-changed-field {
    grid-template-columns: minmax(52px, 0.65fr) 1fr auto 1fr;
    gap: 5px;
  }
}
</style>
