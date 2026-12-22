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
  stale?: boolean
}>()
const emit = defineEmits<{
  open: [page: string, rows: Line[], key: string]
  detail: [line: Line]
  refresh: []
}>()
const q = ref('')
const items = computed(() => blockers(props.board))
const alerts = computed(() => Object.entries(props.board.floorIssues || {}))
const replies = ref<Record<string, string>>(Object.create(null))
async function resolve(key: string) {
  if (props.busy || props.stale) return
  if (
    await props.action('resolve', {
      ref: key,
      reply: replies.value[key]?.trim() || '',
    })
  )
    delete replies.value[key]
}
function linked(id?: string) {
  return id && props.board.rows.find((r) => r.id === id && r.status !== '已归档')
}
function openLine(id?: string) {
  const line = linked(id)
  if (line) emit('detail', line)
}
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
    [
      e.machine,
      e.actor,
      e.fromTool,
      e.toTool,
      e.note,
      e.bill,
      e.tool,
      e.category,
      e.reply,
      e.closedBy,
    ]
      .join(' ')
      .toLowerCase()
      .includes(q.value.trim().toLowerCase()),
  ),
)
</script>
<template>
  <div class="ic-body ic-review">
    <template v-if="mode === '待处理'">
      <div class="ic-alert warn" v-if="stale" role="status">
        排期或现场反馈有更新。<button class="ic-btn" :disabled="busy" @click="emit('refresh')">
          刷新核对
        </button>
      </div>
      <slot />
      <h3 v-if="alerts.length">现场反馈 · {{ alerts.length }} 条</h3>
      <form
        v-for="[key, a] in alerts"
        :key="key"
        class="ic-feedback-item"
        @submit.prevent="resolve(key)"
      >
        <div>
          <b>{{ [a.machine + ' 机', a.tool, a.name].filter(Boolean).join(' · ') }}</b>
          <button v-if="linked(a.line)" type="button" class="ic-link" @click="openLine(a.line)">
            查看 {{ a.bill }}
          </button>
          <small
            >{{ a.actor }}　{{ time(a.stamp) }}{{ a.release ? ' · 发布 V' + a.release : '' }}</small
          >
        </div>
        <strong class="warn"
          >{{ a.category && a.category !== a.note ? a.category + ' · ' : '' }}{{ a.note }}</strong
        >
        <div>
          <input
            v-model="replies[key]"
            maxlength="200"
            :aria-label="a.machine + ' 处理说明'"
            :disabled="busy"
            placeholder="给现场的处理说明（选填）"
          />
          <button class="ic-btn" :disabled="busy || stale">
            {{ replies[key]?.trim() ? '回复并处理' : '标记已处理' }}
          </button>
        </div>
      </form>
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
      <div v-if="!$slots.default && !alerts.length && !items.length" class="ic-empty">
        暂无需要人工处理的异常
      </div>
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
          >{{
            e.operation === 'issue'
              ? [e.tool, e.bill, e.category !== e.note ? e.category : '', e.note]
                  .filter(Boolean)
                  .join(' · ')
              : e.operation === 'up'
                ? e.toTool
                : e.fromTool
          }}<small>{{ e.actor }}　{{ e.stamp.slice(0, 19).replace('T', ' ') }}</small>
          <small v-if="e.operation === 'issue'" :class="e.closedAt ? 'ic-good' : 'warn'">{{
            e.closedAt
              ? e.closedBy + ' 已处理 · ' + time(e.closedAt) + (e.reply ? '　' + e.reply : '')
              : '待处理'
          }}</small></span
        >
      </div>
      <div v-if="!events?.length" class="ic-empty">暂无匹配的交接记录</div>
    </template>
  </div>
</template>
<style scoped>
.ic-feedback-item {
  display: grid;
  gap: 10px;
  padding: 14px 0;
  border-bottom: 1px solid var(--line);
  margin-bottom: 12px;
  overflow-wrap: anywhere;
}
.ic-feedback-item > div {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.ic-feedback-item small {
  margin-left: auto;
  color: #506784;
}
.ic-feedback-item input {
  min-width: 150px;
  flex: 1;
}
.ic-feedback-item .ic-link {
  color: #1e58bb;
  font-size: 13px;
}
@media (max-width: 550px) {
  .ic-feedback-item small {
    margin-left: 0;
  }
  .ic-feedback-item input {
    flex-basis: 100%;
  }
  .ic-feedback-item .ic-btn {
    margin-left: auto;
  }
}
</style>
