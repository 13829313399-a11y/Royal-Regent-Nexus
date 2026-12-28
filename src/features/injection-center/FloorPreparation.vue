<script setup lang="ts">
import { computed } from 'vue'
import { ArrowRight, ChevronRight, Clock3 } from '@lucide/vue'
import { format, type Floor } from './model'
const props = defineProps<{
  floor: Floor
  active?: string
  filter: string
  lost: boolean
}>()
const emit = defineEmits<{
  filter: [s: string]
  station: [machine: string, id: string]
}>()
const rows = computed(() => new Map(props.floor.rows.map((r) => [r.id, r])))
const open = computed(() => {
  const jobs = new Set<string>(),
    machines = new Set<string>()
  for (const a of props.floor.feedback ?? []) {
    if (a.closedAt) continue
    if (a.line && rows.value.get(a.line)?.machine === a.machine) jobs.add(a.line)
    if (!a.line || a.category === '机台故障') machines.add(a.machine)
  }
  return { jobs, machines }
})
const work = computed(() =>
  (props.floor.preparations ?? []).flatMap((p) => {
    const row = rows.value.get(p.id)
    if (!row) return []
    const feedback = open.value.jobs.has(p.id)
      ? '有反馈待处理'
      : open.value.machines.has(p.machine)
        ? '本机有反馈'
        : ''
    const status =
      feedback || (p.occupied ? '' : p.period === '已到计划时间' ? '已到计划时间' : '计划准备')
    const label = [
      p.machine + ' 机',
      row.change + '准备',
      row.tool,
      row.bill,
      row.color,
      p.prepare.slice(5, 16).replace('T', ' '),
      p.occupied && '实物仍在别机',
      status,
      '查看交接',
    ]
      .filter(Boolean)
      .join(' · ')
    return [{ ...p, row, prior: rows.value.get(p.ahead), status, label }]
  }),
)
const current = computed(() => work.value.filter((x) => x.period !== '下一班'))
const upcoming = computed(() => work.value.filter((x) => x.period === '下一班'))
const list = computed(() => (props.filter === 'next' ? upcoming.value : current.value))
const filters = computed(() => [
  { id: '', label: '机台安排', count: 0 },
  { id: 'now', label: '本班待备', count: current.value.length },
  { id: 'next', label: '下一班', count: upcoming.value.length },
])
</script>
<template>
  <div v-if="work.length || filter" class="ic-prep">
    <div class="ic-prep-tabs" role="group" aria-label="按发布准备时间查看">
      <button
        v-for="f in filters"
        :key="f.id"
        :aria-pressed="f.id === filter"
        @click="emit('filter', f.id)"
      >
        {{ f.label }}<span v-if="f.id">{{ f.count }}</span>
      </button>
    </div>
    <template v-if="filter">
      <p>
        <Clock3 />{{
          lost
            ? '上次读取的计划，恢复连接后再核对。'
            : '按发布的准备时间排序，实际换模前核对在机情况。'
        }}
      </p>
      <div v-if="!list.length" class="ic-empty">暂时没有待准备任务</div>
      <button
        v-for="item in list"
        :key="item.id"
        class="ic-prep-row"
        :aria-current="item.id === active ? 'true' : undefined"
        :aria-label="item.label"
        @click="emit('station', item.machine, item.id)"
      >
        <span class="ic-prep-time" :class="{ reached: item.period === '已到计划时间' }"
          ><b>{{ item.prepare.slice(11, 16) }}</b
          ><small>{{ item.prepare.slice(5, 10) }}</small></span
        >
        <span class="ic-prep-station"
          ><b>{{ item.machine }} 机</b
          ><small>{{ item.row.change }} · {{ format(item.row.setup) }} 分钟</small></span
        >
        <span class="ic-prep-job">
          <span
            ><span v-if="item.prior" class="ic-prep-previous"
              >{{ item.prior.tool }}<ArrowRight /></span
            ><b>{{ item.row.tool }}</b> {{ item.row.name }}</span
          >
          <small>{{
            [item.row.bill, item.row.material, item.row.color, item.row.powder]
              .filter(Boolean)
              .join(' · ')
          }}</small>
        </span>
        <span class="ic-prep-state">
          <b v-if="item.occupied" class="warn">实物仍在别机</b>
          <b v-if="item.status" :class="{ warn: item.status !== '计划准备' }">{{ item.status }}</b>
          <small v-if="item.prior">前单欠 {{ format(item.prior.left) }} 啤</small>
          <small v-else>核对机台实物</small>
        </span>
        <ChevronRight />
      </button>
    </template>
  </div>
</template>
<style scoped>
.ic-prep {
  border-bottom: 1px solid var(--line);
}
.ic-prep-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 8px 12px;
}
.ic-prep-tabs button,
.ic-prep p,
.ic-prep-previous {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.ic-prep-tabs button {
  min-height: 40px;
  font-weight: 600;
  font-size: 14px;
  color: #3d5675;
  padding: 0 12px;
  border-radius: 7px;
}
.ic-prep-tabs button span {
  font-variant-numeric: tabular-nums;
}
.ic .ic-prep-tabs button[aria-pressed='true'] {
  background: #eaf2ff;
  color: #164da2;
}
.ic-prep p {
  margin: 2px 16px 12px;
  font-size: 13px;
  color: #4c6682;
}
.ic-prep p svg {
  flex: none;
}
.ic .ic-prep-row {
  display: grid;
  text-align: left;
  align-items: center;
  grid-template-columns:
    85px minmax(130px, 0.7fr) minmax(0, 2fr) minmax(125px, 0.7fr)
    18px;
  gap: 16px;
  padding: 14px 18px;
  width: 100%;
  min-height: 77px;
  overflow-wrap: anywhere;
  border-top: 1px solid var(--line);
  white-space: normal;
}
.ic-prep-row[aria-current='true'],
.ic-prep-row:hover {
  background: #f0f6ff;
}
.ic-prep-row[aria-current='true'] {
  box-shadow: inset 3px 0 var(--blue);
}
.ic-prep-row small {
  display: block;
  font-size: 12px;
  color: #516882;
  margin-top: 3px;
  font-weight: 400;
}
.ic-prep-time {
  border-right: 1px solid var(--line);
  font-size: 19px;
  color: #1f58a6;
}
.ic-prep-time.reached {
  color: #984d0b;
}
.ic-prep-station,
.ic-prep-job b {
  font-size: 16px;
  color: #173f70;
}
.ic-prep-previous {
  margin-right: 6px;
  color: #516882;
  font-size: 13px;
  vertical-align: middle;
}
.ic-prep-state {
  font-size: 13px;
  text-align: right;
  color: #365d87;
}
.ic-prep-state b {
  display: block;
}
.ic-prep-row > svg {
  color: #486988;
}
@container (max-width:690px) {
  .ic .ic-prep-row {
    grid-template-columns: 63px minmax(0, 1fr) auto;
    gap: 8px 12px;
    padding: 12px;
  }
  .ic-prep-job {
    grid-area: 2/2/3/4;
  }
  .ic-prep-row > svg {
    display: none;
  }
  .ic-prep-state {
    grid-area: 1/3;
    font-size: 12px;
  }
  .ic-prep-station {
    font-size: 15px;
  }
  .ic-prep-tabs {
    padding: 6px 8px;
  }
  .ic-prep-tabs button {
    font-size: 13px;
    padding: 0 8px;
  }
}
@container (max-width:360px) {
  .ic-prep-tabs button {
    padding: 0 5px;
  }
  .ic .ic-prep-row {
    grid-template-columns: 55px minmax(0, 1fr);
    gap: 6px 10px;
  }
  .ic-prep-job,
  .ic-prep-state {
    grid-area: auto;
    grid-column: 2;
    text-align: left;
  }
  .ic-prep-state small {
    display: inline;
    margin-left: 6px;
  }
}
</style>
