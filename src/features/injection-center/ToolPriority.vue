<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { ArrowRight } from '@lucide/vue'
import { getApiErrorMessage, http } from '@/lib/http'
import { api, revision, time, type Board, type Action } from './model'

type Comparison = {
  before: number
  after: number
  problem: string
  changed: {
    id: string
    before: string
    after: string
    late: number
    nextLate: number
  }[]
}
type Preview = NonNullable<Board['sharedTools']>[number] & {
  at: string
  firstEnd: string
  secondStart: string
  reason?: string
  comparison?: Comparison
  stress?: Comparison
  recheck?: Comparison
  priority?: { maxWait: number } | null
  token?: string
}
const props = defineProps<{
  board: Board
  busy: boolean
  pending: boolean
  stale: boolean
  action: Action
}>()
const emit = defineEmits<{ refresh: []; back: []; failed: [e: unknown] }>()
const tool = ref(props.board.sharedTools?.[0]?.tool || '')
const loading = ref(false)
const failure = ref('')
const result = shallowRef<Preview>()
const rows = computed(() => new Map(props.board.rows.map((r) => [r.id, r])))
const first = computed(() => rows.value.get(result.value?.first || ''))
const second = computed(() => rows.value.get(result.value?.second || ''))
const delta = computed(() => result.value?.stress ?? result.value?.comparison)
const retry = ref(0)
function waitText(seconds: number) {
  if (seconds % 3600 === 0) return seconds / 3600 + ' 小时'
  return seconds % 60 === 0 ? seconds / 60 + ' 分钟' : seconds + ' 秒'
}
watch(
  [tool, () => props.board, () => props.stale, retry],
  async ([id, board, stale], _, onCleanup) => {
    result.value = undefined
    failure.value = ''
    loading.value = false
    if (!id || stale) return
    if (!board.sharedTools?.some((pair) => pair.tool === id)) {
      tool.value = ''
      return
    }
    const controller = new AbortController()
    onCleanup(() => controller.abort())
    loading.value = true
    try {
      const { data } = await http.post<Preview>(
        api(board.factory) + '/tool-preview',
        { ...revision(board), actor: board.actor, tool: id },
        { signal: controller.signal },
      )
      if (!controller.signal.aborted && data.tool === id) result.value = data
    } catch (e) {
      if (controller.signal.aborted) return
      failure.value = getApiErrorMessage(e)
      emit('failed', e)
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  },
  { immediate: true },
)
function save() {
  const p = result.value
  if (!p?.token || p.tool !== tool.value || props.stale || props.busy || props.pending) return
  void props.action('tool-priority', {
    actor: props.board.actor,
    tool: p.tool,
    token: p.token,
  })
}
</script>
<template>
  <div class="ic-body ic-tool-priority">
    <label v-if="board.sharedTools?.length"
      >同一副实物模具 · 两台机队首
      <select v-model="tool" :disabled="busy" aria-label="共用实物模具">
        <option v-if="!tool" value="" disabled>请选择实物模具</option>
        <option v-for="pair in board.sharedTools" :key="pair.tool" :value="pair.tool">
          {{ pair.tool }}　{{ rows.get(pair.first)?.machine }} → {{ rows.get(pair.second)?.machine
          }}{{ pair.reserved ? ' · 已指定' : '' }}
        </option>
      </select>
    </label>
    <div v-if="stale" class="ic-alert warn" role="status">
      排期已变化，请刷新核对。
      <button class="ic-btn" :disabled="busy" @click="emit('refresh')">刷新排期</button>
    </div>
    <p v-else-if="!tool && board.sharedTools?.length" class="warn" role="status">
      原模具的队首已变化，请重新选择。
    </p>
    <div v-else-if="failure" class="ic-alert danger" role="alert">
      {{ failure }}
      <button class="ic-btn" @click="retry++">重新比选</button>
    </div>
    <p v-else-if="loading" role="status">正在核对两种顺序和后续订单…</p>
    <template v-else-if="result && first && second">
      <div class="ic-tool-order">
        <span
          ><small>{{ result.reserved ? '已指定先用' : '当前先用' }}</small>
          <b
            >{{ first.machine }} · <span>{{ first.bill }}</span></b
          ><small>{{ time(result.firstEnd) }} 完工</small></span
        >
        <ArrowRight />
        <span
          ><small>接续用模</small
          ><b
            >{{ second.machine }} · <span>{{ second.bill }}</span></b
          >
          <small>{{ time(result.secondStart) }} 准备</small></span
        >
      </div>
      <template v-if="delta">
        <h3 v-if="result.stress">
          模拟{{ first.machine }}晚 1 分钟就绪，仍让{{ first.machine }}先用
        </h3>
        <h3 v-else-if="result.reserved">恢复默认顺序后的影响</h3>
        <h3 v-else>改为{{ second.machine }}先用，{{ first.machine }}接续</h3>
        <div class="ic-tool-summary">
          <span
            >{{ result.stress ? '模拟迟交' : '预计迟交' }}
            <b>{{ delta.before }} 单 → {{ delta.after }} 单</b></span
          >
          <span>{{ delta.changed.length }} 条明细受影响</span>
        </div>
        <small v-if="result.stress"
          >当前预计迟交 {{ result.comparison?.before }} 单。模拟不改动排期或机台可用时间。</small
        >
        <small v-else>基准 {{ time(result.at) }} · 按已知入库时间统计全厂迟交订单。</small>
        <small v-if="result.priority?.maxWait">
          保存后，{{ result.stress ? first.machine : second.machine }}比{{
            result.stress ? second.machine : first.machine
          }}晚就绪不超过 {{ waitText(result.priority.maxWait) }}时，仍优先用模。
        </small>
        <small v-if="result.recheck"
          >从现在复算，预计迟交 {{ result.recheck.before }} 单 →
          {{ result.recheck.after }} 单。</small
        >
        <p v-if="delta.problem && !result.reason" class="risk">
          {{ delta.problem }}，请核对后再决定。
        </p>
      </template>
      <p v-if="result.reason" class="warn">{{ result.reason }}</p>
      <div v-if="delta?.changed.length" class="ic-tool-impact">
        <div>
          <span>机台 / 订单</span><span>{{ result.stress ? '模拟默认入库' : '原预计入库' }}</span
          ><span>{{ result.stress ? '指定后' : '调整后' }}入库</span>
        </div>
        <div
          v-for="change in delta.changed"
          :key="change.id"
          :class="{ 'ic-tool-loss': change.nextLate > change.late }"
        >
          <span
            >{{ rows.get(change.id)?.machine }}<small>{{ rows.get(change.id)?.bill }}</small></span
          >
          <span
            >{{ time(change.before)
            }}<small v-if="change.late" class="risk">晚 {{ change.late }} 天</small
            ><small v-else>按期</small></span
          >
          <span
            >{{ time(change.after)
            }}<small :class="change.nextLate ? 'risk' : 'ic-good'">
              {{ change.nextLate ? '晚 ' + change.nextLate + ' 天' : '按期' }}</small
            ></span
          >
        </div>
      </div>
      <small v-if="result.token"
        >只更新草稿，不换机、不发布。队首、在机模具或等待时间超出本次比选范围时，指定顺序失效。</small
      >
      <p v-if="pending" class="warn">请先核对未保存的班产。</p>
    </template>
    <p v-else>当前没有可比选的共模队首。</p>
  </div>
  <footer>
    <button class="ic-btn" :disabled="busy" @click="emit('back')">返回待处理</button>
    <div class="ic-spacer" />
    <button
      v-if="result?.token && first && second"
      class="ic-btn"
      :class="{ primary: !result.reserved }"
      :disabled="busy || pending || stale"
      @click="save"
    >
      {{
        result.reserved
          ? '恢复默认顺序'
          : '指定' + (result.stress ? first : second).machine + '先用'
      }}
      · 保存草稿
    </button>
  </footer>
</template>
