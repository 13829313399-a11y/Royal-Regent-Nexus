<script setup lang="ts">
import { computed, ref } from 'vue'
import { Search } from '@lucide/vue'
import { time, format, type Line, type Board, type Action } from './model'
import { blockers, deliveryDays } from './workflow'
const props = defineProps<{
  board: Board
  mode: string
  action: Action
  busy: boolean
}>()
const emit = defineEmits<{
  open: [page: string, rows: Line[], key: string]
  detail: [line: Line]
}>()
const q = ref('')
const items = computed(() => blockers(props.board))
const alerts = computed(() => Object.entries(props.board.floorIssues || {}))
const labels = {
  工模库: '补充工模',
  日历: '补时长',
  机台: '核对机台',
  详情: '核对任务',
  试排: '调整排期',
  产量: '核对产量',
  发布: '核对发布范围',
}
const events = computed(() =>
  props.board.handoverLog?.filter((e) =>
    [e.machine, e.actor, e.fromTool, e.toTool, e.note]
      .join(' ')
      .toLowerCase()
      .includes(q.value.trim().toLowerCase()),
  ),
)
</script>
<template>
  <div class="ic-body ic-review">
    <template v-if="mode === '待处理'">
      <h3 v-if="alerts.length">现场反馈 · {{ alerts.length }} 条</h3>
      <div v-for="[key, a] in alerts" :key="key" class="ic-line">
        <span
          ><b>{{ a.machine }} · {{ a.tool }}</b
          ><small>{{ a.actor }}　{{ time(a.stamp) }}</small></span
        >
        <span class="warn">{{ a.note }}</span>
        <button class="ic-btn" :disabled="busy" @click="action('resolve', { ref: key })">
          标记已处理
        </button>
      </div>
      <h3 v-if="items.length">按原因合并 · {{ items.length }} 项</h3>
      <div v-for="group in items" :key="group.title + group.key" class="ic-problem">
        <div class="ic-line">
          <span>
            <b>{{ group.action === '机台' ? group.key + ' · ' : '' }}{{ group.title }}</b>
            <small
              >{{ group.rows.length }} 条任务 ·
              {{ [...new Set(group.rows.map((r) => r.mold))].slice(0, 4).join('、')
              }}{{ group.rows.length > 4 ? ' 等' : '' }}</small
            >
          </span>
          <button
            v-if="group.title.includes('大模上小机')"
            class="ic-btn plain"
            @click="emit('open', '机台', group.rows, group.key)"
          >
            核对 {{ group.key }} 机安
          </button>
          <button class="ic-btn" @click="emit('open', group.action, group.rows, group.key)">
            {{ labels[group.action] }}
          </button>
        </div>
        <details v-if="group.rows.length > 1">
          <summary>查看关联任务</summary>
          <button class="ic-line" v-for="r in group.rows" :key="r.id" @click="emit('detail', r)">
            {{ r.machine || '待排' }} · {{ r.mold }} · {{ r.name }}　{{ r.bill
            }}<span>{{
              deliveryDays(r) ? '晚 ' + deliveryDays(r) + ' 天' : '欠 ' + format(r.left) + ' 啤'
            }}</span>
          </button>
        </details>
      </div>
      <div v-if="!alerts.length && !items.length" class="ic-empty">暂无需要人工处理的异常</div>
    </template>
    <template v-else>
      <div class="ic-inline">
        <label class="ic-search"
          ><Search /><input
            v-model="q"
            placeholder="搜索机号、工模、人员"
            aria-label="搜索换模记录" /></label
        ><small>最近 800 条交接与现场反馈</small>
      </div>
      <div v-for="e in events" :key="e.stamp" class="ic-line">
        <b
          >{{ e.machine }} ·
          {{ e.operation === 'up' ? '上模' : e.operation === 'down' ? '下模' : '现场反馈' }}</b
        >
        <span
          >{{ e.note || (e.operation === 'up' ? e.toTool : e.fromTool)
          }}<small>{{ e.actor }}　{{ e.stamp.slice(0, 19).replace('T', ' ') }}</small></span
        >
      </div>
      <div v-if="!events?.length" class="ic-empty">暂无匹配的交接记录</div>
    </template>
  </div>
</template>
