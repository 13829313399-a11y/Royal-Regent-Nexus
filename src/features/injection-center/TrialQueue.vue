<script setup lang="ts">
import { computed, ref } from 'vue'
import { type Board, type Line, format } from './model'
import { lastOutputs, type trialStations } from './desk'

const props = defineProps<{
  board: Board
  row: Line
  label?: string
  queues: NonNullable<ReturnType<typeof trialStations>>
  target: string
  busy: boolean
}>()
const preview = defineModel<boolean>({ required: true })
const showAll = ref(false)
const actuals = computed(() => lastOutputs(props.board))
const stations = computed(() =>
  (showAll.value ? props.queues.all : props.queues.related).map((g) => {
    const list = preview.value ? g.after : g.before
    const current = list[0]
    const record = current && actuals.value.get(current.id)
    return {
      ...g,
      current,
      output: record?.actual != null ? format(record.actual) : record?.pending ? '待补' : '—',
      cells: [[current], [list[1]], list.slice(2)],
    }
  }),
)
const extended = computed(() => stations.value.some((g) => g.cells[2]!.length > 1))
</script>
<template>
  <div class="ic-trial-pair">
    <div class="ic-pair-controls">
      <strong :id="'pace-name-' + row.id">{{ row.name || row.mold }}调机对照 {{ label }}</strong>
      <button
        v-if="queues.all.length > 2"
        type="button"
        class="ic-order-link"
        :aria-expanded="showAll"
        @click="showAll = !showAll"
      >
        {{ showAll ? '只看关联机台' : '看全部 ' + queues.all.length + ' 台' }}
      </button>
      <div class="ic-switch" role="group" aria-label="试排前后对照">
        <button
          type="button"
          :aria-pressed="!preview"
          :class="{ on: !preview }"
          :disabled="busy"
          @click="preview = false"
        >
          原排期
        </button>
        <button
          type="button"
          :aria-pressed="preview"
          :class="{ on: preview }"
          :disabled="busy"
          @click="preview = true"
        >
          试放{{ target }}
        </button>
      </div>
    </div>
    <div class="ic-pair-rows" role="table" aria-label="试排机台与后续顺序">
      <div class="ic-pair-line ic-pair-head" role="row">
        <span role="columnheader">机台</span><span role="columnheader">当前 / 首单</span>
        <span role="columnheader">{{ board.shift.day.slice(5) }} {{ board.shift.shift }}</span>
        <span role="columnheader">欠数（啤）</span><span role="columnheader">下一单</span>
        <span role="columnheader">{{ extended ? '后续顺序' : '再下一单' }}</span>
      </div>
      <div
        role="row"
        class="ic-pair-line"
        v-for="g in stations"
        :key="g.machine"
        :class="{ 'is-other': g.before === g.after }"
        :data-station="g.machine"
      >
        <b role="rowheader">{{ g.machine }}<small v-if="g.stopped">停机</small></b>
        <template v-for="(jobs, i) in g.cells" :key="i">
          <div
            role="cell"
            class="ic-pair-job"
            :class="{ 'is-moved': jobs.some((r) => r?.id === row.id) }"
          >
            <template v-for="r in jobs" :key="r?.id">
              <div
                v-if="r"
                :class="{ 'is-transfer': r.id === row.id }"
                :title="(r.name || r.mold) + ' · ' + r.mold + ' · ' + r.bill"
              >
                <b>{{ r.name || r.mold }}</b>
                <small
                  >{{ r.mold }} <span v-if="r.id === row.id">{{ r.bill }}</span></small
                >
              </div>
              <span v-else>—</span>
            </template>
            <span v-if="!jobs.length">—</span>
          </div>
          <template v-if="i === 0">
            <span role="cell" class="ic-pair-sum">{{ g.output }}</span>
            <b role="cell" class="ic-pair-sum">{{ g.current ? format(g.current.left) : '—' }}</b>
          </template>
        </template>
        <div v-if="g.current" role="cell" class="ic-pair-brief">
          <span>首单{{ board.shift.shift }}实报 {{ g.output }}</span>
          <span>欠 {{ format(g.current.left) }} 啤</span>
        </div>
      </div>
    </div>
    <div v-if="!preview" class="ic-before-notice">
      当前草稿 · {{ row.machine }} {{ row.name || row.mold }} 按近期班产推算可能晚
      {{ board.pace?.lines[row.id]?.estimate?.late }} 天
      <button class="ic-btn" :disabled="busy" @click="preview = true">查看调机效果</button>
    </div>
  </div>
</template>
<style scoped>
.ic-trial-pair {
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  container: pair / inline-size;
}
.ic-pair-controls,
.ic-before-notice {
  display: flex;
  align-items: center;
  gap: 6px 14px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.ic-pair-controls strong {
  font-size: 15px;
  overflow-wrap: anywhere;
}
.ic-pair-controls .ic-switch,
.ic-before-notice button {
  margin-left: auto;
}
.ic-pair-controls .ic-switch button {
  font-size: 13px;
  min-height: 31px;
}
.ic-pair-line {
  display: grid;
  align-items: stretch;
  border-bottom: 1px solid var(--line);
  grid-template-columns:
    minmax(66px, 0.65fr) minmax(90px, 1.55fr) minmax(84px, 1fr)
    minmax(82px, 1fr) repeat(2, minmax(106px, 1.85fr));
  line-height: 1.3;
}
.ic-pair-line > * {
  min-width: 0;
  padding: 6px 10px;
  overflow-wrap: anywhere;
  align-self: center;
}
.ic-pair-sum,
.ic-pair-head span:nth-child(3),
.ic-pair-head span:nth-child(4) {
  text-align: right;
}
.ic-pair-line > *:nth-child(5) {
  padding-left: 20px;
}
.ic-pair-head {
  background: #f3f7fb;
  color: #425a77;
  font-size: 12px;
}
.ic-pair-job {
  align-self: stretch;
  display: flex;
  flex-direction: column;
  justify-content: center;
}
.ic-pair-job b,
.ic-pair-line > b {
  font-weight: 600;
}
.ic-pair-line small {
  display: block;
  font-size: 11.5px;
  color: #49627f;
}
.ic-pair-job.is-moved {
  background: #eef5ff;
  box-shadow: inset 3px 0 #326dd8;
}
.ic-pair-job .is-transfer b {
  color: #104fb1;
}
.ic-pair-line.is-other {
  color: #526a83;
}
.ic-before-notice {
  color: #924d05;
  background: #fff8ea;
  margin: 0;
  padding: 9px 12px;
}
@container pair (max-width:710px) {
  .ic-pair-controls .ic-switch {
    margin-left: 0;
  }
  .ic-pair-line {
    grid-template-columns:
      minmax(38px, 0.6fr) minmax(65px, 1.4fr) minmax(54px, 1fr)
      minmax(56px, 1.1fr) repeat(2, minmax(0, 1.6fr));
    font-size: 12px;
  }
  .ic-pair-line > *,
  .ic-pair-line > *:nth-child(5) {
    padding: 6px 4px;
  }
  .ic-pair-line small {
    font-size: 11px;
  }
}
.ic-pair-brief {
  display: none;
}
@container pair (max-width:495px) {
  .ic-pair-controls {
    gap: 5px 10px;
    justify-content: space-between;
  }
  .ic-pair-controls .ic-switch {
    width: 100%;
    display: grid;
    grid-template-columns: 1fr 1fr;
  }
  .ic-pair-line {
    grid-template-columns: minmax(40px, 0.65fr) repeat(3, minmax(0, 1.4fr));
    align-items: center;
    line-height: 1.45;
  }
  .ic-pair-head span:nth-child(3),
  .ic-pair-head span:nth-child(4),
  .ic-pair-sum {
    display: none;
  }
  .ic-pair-brief {
    grid-column: 2/-1;
    grid-row: 2;
    display: flex;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 0 6px;
    padding-block: 3px 6px;
    color: #4b627c;
    font-size: 11.5px;
  }
  .ic-pair-brief span + span {
    font-weight: 550;
  }
  .ic-pair-job small span {
    display: block;
  }
}
</style>
