<script setup lang="ts">
import { computed, ref } from 'vue'
import { Archive, RotateCcw } from '@lucide/vue'
import { plants, type Board, type ScheduleReset } from './model'

const props = defineProps<{
  board: Board
  reset: ScheduleReset
  busy: boolean
  pending: boolean
  stale: boolean
}>()
const emit = defineEmits<{
  close: []
  refresh: []
  submit: [kind: string, payload: Record<string, unknown>]
}>()
const clearing = computed(() => props.reset.lines > 0)
const factory = computed(() => plants[props.board.factory])
const selected = ref(props.reset.backups[0]?.id)
const backup = computed(() => props.reset.backups.find((b) => b.id === selected.value))
const summary = computed(() => (clearing.value ? props.reset : backup.value))
const trial = computed(() => summary.value?.trial)
const floorSummary = computed(() => {
  if (!trial.value) return ''
  const { release, mounted } = trial.value
  const changes = []
  if (release) changes.push((clearing.value ? '将撤下' : '原') + `现场第 ${release} 版`)
  if (mounted) {
    changes.push(clearing.value ? `重置 ${mounted} 台机的上模状态` : `当时有 ${mounted} 台机已上模`)
  }
  return changes.join('，')
})
const reason = computed(() => {
  if (props.stale) return '排期或连接已变化，请刷新后重新核对。'
  if (props.pending) return '还有未确认的产量，请先回到产量登记核对。'
  return props.reset.blocked
})
function submit() {
  if (props.busy || reason.value || !summary.value) return
  emit('submit', clearing.value ? 'schedule-clear' : 'schedule-restore', {
    actor: props.board.actor,
    confirm: (clearing.value ? '清空' : '恢复') + factory.value + '排期',
    ...(clearing.value && trial.value && { withdrawRelease: trial.value.release }),
    ...(!clearing.value && { backupId: selected.value }),
  })
}
</script>

<template>
  <div class="ic-body reset-body">
    <div class="reset-scope">
      <b>{{ factory }} · {{ clearing ? '全厂排期' : '恢复备份' }}</b>
      <span v-if="clearing">第 {{ board.version }} 版</span>
    </div>
    <p v-if="clearing">清空范围包括本厂全部订单和班产，不受当前筛选或勾选限制。</p>
    <label v-else-if="backup" class="reset-choice">
      选择要恢复的排期
      <select v-model="selected" :disabled="busy">
        <option v-for="item in reset.backups" :key="item.id" :value="item.id">
          {{ item.stamp.slice(0, 16).replace('T', ' ') }} · 第 {{ item.version }} 版 ·
          {{ item.lines }} 条明细
        </option>
      </select>
      <small>{{ backup.source || '本厂排期' }} · {{ backup.actor }} 备份</small>
    </label>
    <p v-else>当前排期为空，暂无可恢复的备份。可通过「导入订单」开始排期。</p>
    <template v-if="summary">
      <dl>
        <div>
          <dt>订单</dt>
          <dd>{{ summary.bills }} <small>单</small></dd>
        </div>
        <div>
          <dt>排期明细</dt>
          <dd>{{ summary.lines }} <small>条</small></dd>
        </div>
        <div>
          <dt>班产流水</dt>
          <dd>{{ summary.shots.toLocaleString('zh-CN') }} <small>条</small></dd>
        </div>
      </dl>
      <div v-if="trial" class="reset-trial">
        <b>本地测试</b>
        <div>
          <p v-if="floorSummary">{{ floorSummary }}。</p>
          <p v-if="clearing && trial.running">{{ trial.running }} 条在制明细的班产会一并备份。</p>
          <p>{{ clearing ? '交接记录留档。恢复后' : '仅恢复到草稿，' }}需重新发布、上模。</p>
        </div>
      </div>
      <p v-if="clearing">
        保留 {{ board.machines.length }} 台机、实物模具、工模库和休息日。新排期从当前时间开始。
        可重新导入同一单号，旧班产不会带入新单。
      </p>
      <p v-if="clearing" class="reset-note">
        <Archive />
        <span>
          备份保存在本地排产库。排期为空且未发布、未外发时可恢复。
          <template v-if="reset.backups.length"
            >已有 {{ reset.backups.length }} 份备份会保留。</template
          >
        </span>
      </p>
      <p v-else>
        恢复订单、排机顺序和班产，沿用当前基础资料。恢复后该备份移出列表{{
          trial ? '。' : '，排期仍未发布。'
        }}
      </p>
    </template>
    <p v-if="reason" class="warn" role="alert">{{ reason }}</p>
  </div>
  <footer>
    <button class="ic-btn plain" :disabled="busy" @click="emit('close')">取消</button>
    <button v-if="stale" class="ic-btn" :disabled="busy" @click="emit('refresh')">刷新排期</button>
    <button
      v-else-if="summary && !reason"
      class="ic-btn primary"
      :class="{ clearing }"
      :disabled="busy"
      @click="submit"
    >
      <Archive v-if="clearing" /><RotateCcw v-else />
      {{ busy ? '处理中…' : clearing ? '备份并清空' : '恢复排期' }}
    </button>
  </footer>
</template>

<style scoped>
.reset-body {
  display: grid;
  gap: 14px;
  line-height: 1.65;
}
.reset-body p,
dl,
dd {
  margin: 0;
}
.reset-scope,
.reset-note {
  display: flex;
  align-items: center;
  gap: 8px;
}
.reset-scope {
  justify-content: space-between;
}
.reset-scope span,
dt {
  color: var(--muted);
  font-size: 13px;
}
dl {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  background: var(--paper);
  padding: 12px 0;
  border-radius: 9px;
  text-align: center;
}
dl div + div {
  border-left: 1px solid var(--line);
}
dd {
  font-size: 21px;
  font-weight: 650;
}
dd small {
  display: inline;
  font-weight: 400;
}
.reset-note {
  align-items: baseline;
  color: var(--muted);
}
.reset-note svg {
  align-self: flex-start;
  margin-top: 3px;
}
.reset-trial {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 2px 12px;
  padding: 10px 14px;
  background: #fff6e5;
  color: #854306;
  border-radius: 9px;
}
.reset-trial div {
  flex: 1 1 240px;
}
.reset-trial p {
  color: inherit;
}
.reset-body label.reset-choice {
  display: grid;
  gap: 6px;
  min-width: 0;
}
.reset-body .reset-choice select {
  width: 100%;
  max-width: none;
}
.ic-btn.primary.clearing {
  background: #b33428;
  border-color: #b33428;
}
.ic-btn.primary.clearing:hover:not(:disabled) {
  background: #92281e;
}
</style>
