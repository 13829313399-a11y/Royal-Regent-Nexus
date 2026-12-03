<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { GitCompareArrows, X, Plus, LockKeyhole, FilePlus2, TriangleAlert } from '@lucide/vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import { failure } from './dailyTypes'
import { usePlanCommand } from './usePlanCommand'
import {
  hourMinute,
  riskName,
  type Work,
  type Mode,
  type Proposal,
  type Preview,
  type Timeline,
  type Move,
} from './assistTypes'
const props = defineProps<{
  api: PlanningApi
  data: Timeline
  active?: Work
  target?: string
  before?: string | null
}>()
const emit = defineEmits<{ close: []; draft: [plan: string, demand: string]; dirty: [on: boolean] }>()
const panel = ref<HTMLElement>(),
  mode = ref<Mode>('manual'),
  chosen = ref<Work[]>([]),
  machine = ref(''),
  beforeId = ref(''),
  failed = ref('')
const reason = ref(''),
  preview = ref<Preview>(),
  request = ref<Proposal>(),
  error = ref(''),
  busy = ref(false),
  faultOnly = ref(false),
  ack = ref(false)
const { send, busy: writing, error: writeError, responseStatus } = usePlanCommand(props.api)
const queue = ref<{ demand_id: string; code: string; order_no: string | null; sequence: number }[]>([]),
  queueSearch = ref(''),
  queuePage = ref(0),
  queueTotal = ref(0),
  qError = ref(''),
  qr = ref(0)
const stages: Record<Mode, string> = {
  manual: '移机 / 改序',
  urgent: '紧急插单',
  breakdown: '故障影响',
  priority: '同款优先',
}
function addActive() {
  if (props.active && !chosen.value.some((x) => x.demand_id === props.active?.demand_id))
    chosen.value.push(props.active)
}
function setTarget(target?: string, before?: string | null) {
  machine.value = target || props.active?.machine_id || props.data.machines[0]?.id || ''
  beforeId.value = before || ''
}
watch(
  () => props.target,
  () => setTarget(props.target, props.before),
)
watch(
  () => props.before,
  () => (beforeId.value = props.before || ''),
)
watch(
  () => props.active?.demand_id,
  () => {
    if (!chosen.value.length) addActive()
  },
  { immediate: true },
)
setTarget(props.target, props.before)
failed.value = props.active?.machine_id || ''
const alreadyScheduled =
  props.active?.planned ?? props.data.tasks.some((x) => x.demand_id === props.active?.demand_id)
if (!alreadyScheduled) mode.value = 'urgent'
watch(
  () => machine.value,
  () => {
    queuePage.value = 0
    queueSearch.value = ''
    beforeId.value = ''
  },
)
watch(
  () => queueSearch.value,
  () => (queuePage.value = 0),
)
watch(
  () => [
    machine.value,
    queueSearch.value,
    queuePage.value,
    props.data.plan.id,
    props.data.revision,
    qr.value,
  ],
  async (_, __, cleanup) => {
    let live = true
    cleanup(() => (live = false))
    qError.value = ''
    queue.value = []
    queueTotal.value = 0
    if (!machine.value) return
    try {
      const result = await props.api.post<{ data: typeof queue.value; total: number }>('/assist/queue', {
        plan_id: props.data.plan.id,
        machine_id: machine.value,
        search: queueSearch.value,
        offset: queuePage.value,
        limit: 40,
      })
      if (live) {
        queue.value = result.data
        queueTotal.value = result.total
      }
    } catch (e) {
      if (live) qError.value = failure(e)
    }
  },
  { immediate: true },
)
let serial = 0
watch(
  [
    mode,
    () =>
      chosen.value
        .map((x) => [x.demand_id, x.candidate_id])
        .flat()
        .join('/'),
    machine,
    beforeId,
    failed,
    faultOnly,
    () => props.data.start,
    () => props.data.end,
    () => props.data.plan.id,
    () => props.data.revision,
  ],
  () => {
    serial++
    preview.value = undefined
    request.value = undefined
    busy.value = false
    ack.value = false
    error.value = ''
    writeError.value = ''
  },
  { flush: 'sync' },
)
const includedMachines = computed(() => [
  ...new Set([
    ...chosen.value.map((x) => x.machine_id).filter((x): x is string => !!x),
    ...(machine.value ? [machine.value] : []),
    ...(mode.value === 'breakdown' && failed.value ? [failed.value] : []),
  ]),
])
const pending = computed(() => reason.value.trim() !== '' || !!preview.value || chosen.value.length > 0)
watch(pending, (d) => emit('dirty', d), { immediate: true })
function close() {
  if (writing.value) return
  if (pending.value && !window.confirm('放弃当前局部方案？')) return
  emit('dirty', false)
  emit('close')
}
async function run() {
  const n = ++serial
  error.value = ''
  writeError.value = ''
  preview.value = undefined
  request.value = undefined
  busy.value = true
  ack.value = false
  const moves: Move[] =
    mode.value === 'priority' || (mode.value === 'breakdown' && faultOnly.value)
      ? []
      : chosen.value.map((x) => ({
          demand_id: x.demand_id,
          machine_id: machine.value,
          before_id: beforeId.value || null,
          ...(x.candidate_id ? { candidate_id: x.candidate_id } : {}),
          ...(x.mold_id ? { mold_id: x.mold_id } : {}),
          ...(x.process_version ? { process_version: x.process_version } : {}),
        }))
  const body: Proposal = {
    plan_id: props.data.plan.id || null,
    as_of: props.data.as_of,
    start: props.data.start,
    end: props.data.end,
    mode: mode.value,
    machine_ids: includedMachines.value,
    movable_ids: chosen.value.map((x) => x.demand_id),
    moves,
    ...(mode.value === 'breakdown' ? { failed_machine_id: failed.value } : {}),
  }
  try {
    const result = await props.api.post<Preview>('/assist/preview', body)
    if (n === serial) {
      request.value = body
      preview.value = result
    }
  } catch (e) {
    if (n === serial) error.value = failure(e)
  } finally {
    if (n === serial) busy.value = false
  }
}
const pages = computed(() =>
  Math.ceil(
    Math.max(
      preview.value?.blockers_count || 0,
      preview.value?.differences_count || 0,
      preview.value?.fault_count || 0,
    ) / (preview.value?.limit || 40),
  ),
)
async function previewPage(offset: number) {
  if (!request.value || !preview.value || busy.value) return
  const signed = preview.value.token,
    n = ++serial
  busy.value = true
  error.value = ''
  try {
    const incoming = await props.api.post<Preview>('/assist/preview?offset=' + offset, request.value)
    if (n !== serial) return
    if (incoming.token !== signed) {
      preview.value = undefined
      request.value = undefined
      ack.value = false
      error.value = '依据已更新，请重新预览并确认全部差异。'
      return
    }
    preview.value = incoming
  } catch (e) {
    if (n === serial) error.value = failure(e)
  } finally {
    if (n === serial) busy.value = false
  }
}
async function accept() {
  if (!preview.value?.applicable || !request.value || !ack.value || !reason.value.trim()) return
  const res = await send<{ id: string; operation_id: string }>('/assist/apply', {
    expected_revision: preview.value.basis.factory_revision,
    reason: reason.value,
    token: preview.value.token,
    proposal: request.value,
  })
  if (res) {
    emit('dirty', false)
    emit('draft', res.id, chosen.value[0]?.demand_id || '')
  } else if (responseStatus.value === 409) {
    preview.value = undefined
    request.value = undefined
    ack.value = false
    error.value = '方案已过期，请重新预览并核对最新厂区修订。' + writeError.value
  }
}
void nextTick(() => panel.value?.focus())
</script>
<template>
  <section
    ref="panel"
    tabindex="-1"
    @keydown.esc.stop.prevent="close"
    class="p3-proposal"
    aria-label="局部重排工作区"
  >
    <header>
      <h3><GitCompareArrows :size="17" />局部重排</h3>
      <button title="关闭方案" aria-label="关闭局部方案" :disabled="writing" @click="close">
        <X :size="16" />
      </button>
    </header>
    <fieldset :disabled="writing">
      <div class="p3-mode">
        <label
          >分析方式<select v-model="mode">
            <option v-for="(name, key) in stages" :key="key" :value="key">{{ name }}</option>
          </select></label
        >
        <label v-if="mode === 'breakdown'"
          >故障机台<select v-model="failed">
            <option value="">选择机台</option>
            <option v-for="a in data.machines" :key="a.id" :value="a.id">{{ a.code }}</option>
          </select></label
        >
      </div>
      <p class="p3-window-note">
        {{ mode === 'breakdown' ? '假设故障时窗' : '所选时窗' }} {{ hourMinute(data.start) }} —
        {{ hourMinute(data.end) }}
      </p>
      <div class="p3-subhead">
        <b>可动任务范围 · {{ chosen.length }}</b
        ><button
          :disabled="!active || chosen.some((x) => x.demand_id === active?.demand_id)"
          @click="addActive"
        >
          <Plus :size="12" />纳入所选
        </button>
      </div>
      <ul class="p3-chips">
        <li v-for="x in chosen" :key="x.demand_id">
          <span>{{ x.order_no || x.code }}</span
          ><LockKeyhole v-if="x.protected" :size="11" /><button
            :aria-label="'移出范围 ' + x.code"
            @click="chosen = chosen.filter((v) => v.demand_id !== x.demand_id)"
          >
            <X :size="11" />
          </button>
        </li>
      </ul>
      <label v-if="mode === 'breakdown'" class="p3-inline"
        ><input type="checkbox" v-model="faultOnly" />只查看故障影响</label
      >
      <template v-if="mode !== 'priority' && !(mode === 'breakdown' && faultOnly)">
        <label
          >目标机台<select v-model="machine">
            <option v-for="a in data.machines" :key="a.id" :value="a.id">{{ a.code }}</option>
          </select></label
        >
        <div class="p3-ref-search">
          <label>查找参照作业<input v-model.trim="queueSearch" placeholder="单号或需求号" /></label
          ><label
            >插入位置<select v-model="beforeId">
              <option value="">队列末尾</option>
              <option v-if="beforeId && !queue.some((x) => x.demand_id === beforeId)" :value="beforeId">
                已选参照作业
              </option>
              <option v-for="x in queue" :key="x.demand_id" :value="x.demand_id">
                #{{ x.sequence }} {{ x.order_no || x.code }} 之前
              </option>
            </select></label
          >
        </div>
        <div v-if="queueTotal > 40" class="p3-pager">
          <button :disabled="!queuePage" @click="queuePage -= 40">前 40 项</button
          ><span>{{ queuePage + 1 }}–{{ Math.min(queuePage + 40, queueTotal) }} / {{ queueTotal }}</span
          ><button :disabled="queuePage + 40 >= queueTotal" @click="queuePage += 40">后 40 项</button>
        </div>
        <p v-if="qError" role="alert">{{ qError }} <button @click="qr++">重读队列</button></p></template
      >
      <p v-else-if="mode === 'priority'" class="p3-window-note">
        只调整已核同款胶件组中的所选队位。先核交期，再按齐料喷油与同权工艺的颜色深浅比较。
      </p>
      <button
        type="button"
        class="p3-primary"
        :disabled="busy || !chosen.length || !includedMachines.length"
        @click="run"
      >
        <GitCompareArrows :size="14" />{{ busy ? '正在计算…' : '预览变更与影响' }}
      </button>
    </fieldset>
    <p v-if="error || writeError" role="alert">{{ error || writeError }}</p>
    <section v-if="preview" class="p3-preview" aria-label="方案差异">
      <h4>
        变更影响 <span>{{ preview.changed }} 项队列调整</span>
      </h4>
      <p v-if="preview.baseline_issues_count" class="p3-hint">
        原版本已有 {{ preview.baseline_issues_count }} 项阻断，现方案逐项重新校验。
      </p>
      <p v-if="preview.fault.length">故障时窗影响 {{ preview.fault_count ?? preview.fault.length }} 项</p>
      <ul v-if="preview.fault.length">
        <li v-for="x in preview.fault" :key="x.demand_id">
          {{ x.code }} · {{ x.protected || (x.moved ? '已建议移出' : '在故障影响范围')
          }}<small>
            原预计完工 {{ hourMinute(x.end) }} → 故障假设 {{ hourMinute(x.expected_end) }} ·
            {{ riskName(x.risk) }}{{ x.outside ? ' · 范围外' : '' }}</small
          >
        </li>
      </ul>
      <div v-if="preview.blockers.length" class="p3-alert">
        <b><TriangleAlert :size="14" />{{ preview.blockers_count ?? preview.blockers.length }} 项阻断</b>
        <ul>
          <li v-for="(x, i) in preview.blockers" :key="i">{{ x.code }} · {{ x.rule }} {{ x.reason }}</li>
        </ul>
      </div>
      <div v-for="d in preview.differences" :key="d.demand_id" class="p3-diff">
        <b>{{ d.code }}</b
        ><em>{{ d.outside ? '范围外连带影响' : '所选任务' }}</em>
        <div>
          {{ d.before ? d.before.machine + ' #' + d.before.sequence : '待排' }} → {{ d.after?.machine }} #{{
            d.after?.sequence
          }}
        </div>
        <small>预计开工 {{ hourMinute(d.before?.start) }} → {{ hourMinute(d.after?.start) }}</small
        ><small
          >换模转色等准备 {{ d.before?.setup_minutes ?? '待核' }} →
          {{ d.after?.setup_minutes ?? '待核' }} 分钟</small
        ><small>预计完工 {{ hourMinute(d.before?.end) }} → {{ hourMinute(d.after?.end) }}</small
        ><small>预计入库 {{ hourMinute(d.before?.stock_in) }} → {{ hourMinute(d.after?.stock_in) }}</small
        ><small
          >交期差 {{ d.before?.slack == null ? '待核实' : d.before.slack + ' 天' }} →
          {{ d.after?.slack == null ? '待核实' : d.after.slack + ' 天' }}</small
        >
      </div>
      <p v-if="!(preview.differences_count ?? preview.differences.length)">
        {{
          (preview.fault_count ?? preview.fault.length)
            ? '本次仅分析故障时窗影响，队列保持原序。'
            : '当前方案没有队列或预测差异。'
        }}
      </p>
      <nav v-if="pages > 1" class="p3-pager" aria-label="方案详情分页">
        <button
          :disabled="busy || !preview.offset"
          @click="previewPage((preview.offset || 0) - (preview.limit || 40))"
        >
          上一页详情</button
        ><span>第 {{ Math.floor((preview.offset || 0) / (preview.limit || 40)) + 1 }} / {{ pages }} 页</span
        ><button
          :disabled="busy || (preview.offset || 0) / (preview.limit || 40) + 1 >= pages"
          @click="previewPage((preview.offset || 0) + (preview.limit || 40))"
        >
          下一页详情
        </button>
      </nav>
      <template v-if="preview.applicable"
        ><label
          >调整依据<input
            v-model.trim="reason"
            :disabled="writing"
            maxlength="600"
            placeholder="记录生成草稿的业务原因"
        /></label>
        <label class="p3-inline"
          ><input v-model="ack" type="checkbox" :disabled="writing" />已核对所选任务及范围外影响</label
        >
        <button class="p3-primary" :disabled="!ack || !reason || writing" @click="accept">
          <FilePlus2 :size="14" />{{ writing ? '保存中…' : '接受方案并保存草稿' }}
        </button></template
      >
    </section>
  </section>
</template>
