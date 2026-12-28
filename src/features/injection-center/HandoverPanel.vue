<script setup lang="ts">
import { createRandomUuid } from '@/lib/randomUuid'
import { computed, ref, watch, onBeforeUnmount, onMounted } from 'vue'
import { onBeforeRouteUpdate, onBeforeRouteLeave } from 'vue-router'
import {
  ArrowDownToLine,
  ArrowUpFromLine,
  MessageSquareWarning,
  Check,
  ChevronRight,
} from '@lucide/vue'
import { http, getApiErrorMessage } from '@/lib/http'
import { api, format, time, type Floor, type Step } from './model'

const p = defineProps<{
  factory: string
  floor: Floor
  machine: string
  focusPreparation?: string
  step?: Step
  lost: boolean
}>()
const emit = defineEmits<{ sync: [] }>()
const busy = ref(false),
  error = ref(''),
  note = ref(''),
  writing = ref(false),
  notice = ref(''),
  last = ref(false)
const sentToken = ref(''),
  justConfirmed = ref(false)
let key = '',
  lastPayload = '',
  cooldown = 0
const rows = computed(() => p.floor.rows.filter((r) => r.machine === p.machine))
const categories = ['物料未到', '模具异常', '机台故障', '工艺异常', '缺夹具']
const selected = ref('')
const category = ref('')
const hasFeedback = computed(() => !!(note.value.trim() || category.value))
const receipts = computed(() =>
  (p.floor.feedback ?? [])
    .filter((a) => a.machine === p.machine)
    .sort(
      (a, b) =>
        Number(!!a.closedAt) - Number(!!b.closedAt) ||
        (b.closedAt || b.stamp).localeCompare(a.closedAt || a.stamp),
    ),
)
const openCount = computed(() => receipts.value.filter((a) => !a.closedAt).length)
const preparations = computed(
  () =>
    new Map(
      (p.floor.preparations ?? []).filter((x) => x.machine === p.machine).map((x) => [x.id, x]),
    ),
)
const focusPrep = computed(() =>
  p.focusPreparation && preparations.value.has(p.focusPreparation)
    ? rows.value.find((r) => r.id === p.focusPreparation)
    : undefined,
)
const current = computed(() => rows.value.find((r) => r.id === p.step?.currentId))
const next = computed(() => rows.value.find((r) => r.id === p.step?.nextId))
const after = computed(() => rows.value.find((r) => r.id === p.step?.afterId))
// Published totals can include earlier work. They do not prove an installation.
const hasProgress = computed(() => p.step?.action === 'up' && (next.value?.done ?? 0) > 0)
const nextTitle = computed(() => {
  if (p.step?.continues) return '同模下一单'
  if (p.step?.tool) return '下一模'
  return hasProgress.value ? '已有产量' : '待上模'
})
const cards = computed(() =>
  [
    { title: '当前在机', row: current.value },
    { title: nextTitle.value, row: next.value },
  ].filter((c) => !!c.row),
)
const separateFocus = computed(
  () => focusPrep.value && !cards.value.some((c) => c.row?.id === focusPrep.value?.id),
)
const targets = computed(() => {
  const options = cards.value.flatMap((c) =>
    c.row ? [{ id: c.row.id, title: c.title, tool: c.row.tool }] : [],
  )
  const focus = focusPrep.value
  if (focus && !options.some((x) => x.id === focus.id))
    options.push({ id: focus.id, title: '待准备', tool: focus.tool })
  return options
})
const disabled = computed(
  () => !p.step || busy.value || p.lost || justConfirmed.value || p.step?.token === sentToken.value,
)
const feedbackToken = ref('')
const feedbackFocus = ref('')
const changed = computed(
  () =>
    writing.value &&
    hasFeedback.value &&
    (feedbackToken.value !== p.step?.token ||
      feedbackFocus.value !== (focusPrep.value?.id ?? '') ||
      (selected.value
        ? !targets.value.some((t) => t.id === selected.value)
        : !!targets.value.length)),
)
function resetTarget() {
  selected.value =
    (
      focusPrep.value ??
      (current.value && current.value.left > 0 ? current.value : (next.value ?? current.value))
    )?.id ?? ''
  feedbackToken.value = p.step?.token ?? ''
  feedbackFocus.value = focusPrep.value?.id ?? ''
}
function compose(value: boolean) {
  note.value = ''
  category.value = ''
  resetTarget()
  notice.value = ''
  error.value = ''
  writing.value = value
}
function protect(e: BeforeUnloadEvent) {
  if (writing.value && hasFeedback.value) {
    e.preventDefault()
    e.returnValue = ''
  }
}
onMounted(() => window.addEventListener('beforeunload', protect))
onBeforeUnmount(() => window.removeEventListener('beforeunload', protect))
function canLeave() {
  if (busy.value) return false
  return (
    !writing.value || !hasFeedback.value || window.confirm('现场反馈还没发出，确定放弃并离开？')
  )
}
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate(
  (to, from) =>
    (to.query.machine === from.query.machine && to.query.factory === from.query.factory) ||
    canLeave(),
)
watch([() => p.step?.token, () => focusPrep.value?.id], () => {
  if (!hasFeedback.value) resetTarget()
  last.value = false
})
watch(receipts, (items) => {
  if (items.length && notice.value === '异常已反馈给排期员') notice.value = ''
})
onBeforeUnmount(() => window.clearTimeout(cooldown))
async function submit(operation: 'up' | 'down' | 'issue') {
  if (!p.step || disabled.value || (operation === 'issue' && (changed.value || !hasFeedback.value)))
    return
  const token = p.step.token
  const body = {
    kind: 'handover',
    operation,
    machine: p.machine,
    release: p.floor.version,
    token,
    note: operation === 'issue' ? note.value.trim() : undefined,
    ...(operation === 'issue' ? { category: category.value, line: selected.value } : {}),
  }
  const encoded = JSON.stringify(body)
  error.value = notice.value = ''
  busy.value = true
  try {
    if (encoded !== lastPayload) {
      key = createRandomUuid()
      lastPayload = encoded
    }
    await http.post(api(p.factory) + '/actions', { ...body, key })
    if (operation === 'issue') {
      notice.value = '异常已反馈给排期员'
      writing.value = false
      note.value = ''
      category.value = ''
    } else {
      sentToken.value = token
      justConfirmed.value = true
      cooldown = window.setTimeout(() => (justConfirmed.value = false), 1200)
      notice.value = operation === 'up' ? '上模已确认' : '下模已确认，欠数保留'
    }
    lastPayload = ''
    emit('sync')
  } catch (e) {
    error.value = getApiErrorMessage(e)
    emit('sync')
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <section
    v-if="step || writing || receipts.length"
    class="ic-handover"
    :aria-label="machine + ' 换模交接'"
  >
    <template v-if="step">
      <div v-if="focusPrep && separateFocus" class="ic-focus-prep">
        <b>{{ time(focusPrep.prepare) }} {{ focusPrep.change }}准备 · {{ focusPrep.tool }}</b>
        <small>{{
          [focusPrep.bill, focusPrep.name, focusPrep.material, focusPrep.color, focusPrep.powder]
            .filter(Boolean)
            .join(' · ')
        }}</small>
        <span v-if="preparations.get(focusPrep.id)?.occupied" class="warn"
          >实物仍在其他机台，请先核对下模。</span
        >
        <span v-else-if="preparations.get(focusPrep.id)?.ahead"
          >前单仍有欠数，请按实际进度交接。</span
        >
      </div>
      <div v-if="step.tool && !current" class="ic-installed">
        当前在机 <b>{{ step.tool }}</b> <small>没有对应的已发布任务</small>
      </div>
      <div v-else-if="!step.tool && step.previous" class="ic-installed">
        <Check />{{ step.previous }} 已下模<small>{{ time(step.downAt) }}　{{ step.downBy }}</small>
      </div>
      <div v-else-if="!step.tool && !step.downAt && next" class="ic-installed">
        {{ hasProgress ? '上模未登记，不影响报产。' : '暂无上模记录，请核对机号和实物' }}
      </div>
      <article
        v-for="{ title, row: r } in cards"
        :key="title"
        :class="{
          primary: r?.id === current?.id || !step.tool,
          'for-prep': r?.id === focusPrep?.id,
        }"
      >
        <template v-if="r">
          <div class="ic-floor-label">
            <b>{{ title }}</b
            ><span>{{ r.bill }}</span
            ><span v-if="r.id === current?.id && step.upAt"
              >{{ time(step.upAt) }} {{ step.upBy }} 上模</span
            ><span
              v-else-if="preparations.has(r.id)"
              :class="{
                warn: preparations.get(r.id)?.period === '已到计划时间',
              }"
              >{{ r.change }} · {{ time(r.prepare) }} 准备</span
            >
            <span v-else>计划 {{ time(r.prepare) }}</span>
          </div>
          <div class="ic-floor-name">
            <strong>{{ r.tool }}</strong
            >{{ r.name }}
          </div>
          <small v-if="r.tool !== r.mold">模号 {{ r.mold }}</small>
          <div class="ic-process">
            <span
              v-for="s in [
                r.color,
                r.powder && '色粉 ' + r.powder,
                r.material,
                r.coreRequirement === '需要抽芯' ? '需抽芯' : '',
                r.arm !== '无需' ? r.arm : '',
                r.fixture,
                r.kind,
                r.screw,
              ].filter(Boolean)"
              :key="s"
              >{{ s }}</span
            >
          </div>
          <p v-for="n in [...new Set([r.special, r.note, r.limits].filter(Boolean))]" :key="n">
            {{ n }}
          </p>
          <p v-if="preparations.get(r.id)?.occupied">实物仍在其他机台，请先核对下模。</p>
          <div class="ic-floor-qty">
            <span>已啤 {{ format(r.done) }} / {{ format(r.qty) }} 啤</span
            ><b>{{ r.left > 0 ? '欠 ' + format(r.left) + ' 啤' : '已完工' }}</b>
          </div>
          <div
            class="ic-bar"
            role="progressbar"
            aria-label="任务生产进度"
            :aria-valuemax="r.qty"
            :aria-valuenow="Math.min(r.qty, r.done)"
          >
            <i :style="{ width: Math.min(100, (r.done * 100) / r.qty) + '%' }"></i>
          </div>
        </template>
      </article>
    </template>
    <div class="ic-floor-act">
      <div v-if="notice" role="status" class="ic-good">{{ notice }}</div>
      <div v-if="error" role="alert" class="risk">{{ error }}</div>
      <template v-if="step">
        <p v-if="step.blocked" class="warn">{{ step.blocked }}</p>
        <p v-if="step.continues">
          同模连续生产，无需重复交接。{{ after ? '后续换至 ' + after.tool + '。' : '' }}
        </p>
        <button
          v-if="!writing && (step.continues || step.lastOnly)"
          class="ic-btn plain optional"
          @click="last = !last"
        >
          {{ step.continues ? '本模已全部下机' : '已实际下机，登记下模' }}<ChevronRight />
        </button>
        <template v-if="!writing && step.action && (last || (!step.continues && !step.lastOnly))">
          <small v-if="step.action === 'down' && current && current.left > 0"
            >实际拆下后再确认，欠数保留，可班后补登。</small
          >
          <button
            class="ic-btn main"
            :class="{
              primary: !hasProgress && !(focusPrep && step.action === 'down' && current?.left),
            }"
            :disabled="disabled || !!step.blocked"
            @click="step.action && submit(step.action)"
          >
            <ArrowDownToLine v-if="step.action === 'down'" /><ArrowUpFromLine v-else />
            {{ busy ? '提交中…' : step.action === 'down' ? '确认下模' : '确认上模' }}
            ·
            {{ step.action === 'down' ? step.tool : step.nextTool }}
          </button>
        </template>
        <button v-if="!writing" class="ic-btn plain" @click="compose(true)">
          <MessageSquareWarning />反馈现场异常
        </button>
      </template>
      <form v-if="writing" @submit.prevent="submit('issue')">
        <div
          v-if="step && targets.length > 1"
          class="ic-issue-target"
          role="group"
          aria-label="反馈对应任务"
        >
          <button
            type="button"
            v-for="card of targets"
            :key="card.id"
            :disabled="busy || changed"
            :aria-pressed="card.id === selected"
            @click="selected = card.id"
          >
            {{ card.title }} · {{ card.tool }}
          </button>
        </div>
        <div class="ic-issue-types" role="group" aria-label="常见现场异常">
          <button
            type="button"
            v-for="label of categories"
            :key="label"
            :disabled="busy || !step"
            :aria-pressed="label === category"
            @click="category = category === label ? '' : label"
          >
            {{ label }}
          </button>
        </div>
        <p v-if="!step" role="status" class="warn">
          本机交接已撤下。反馈尚未发送，可复制文字或等候新安排。
        </p>
        <textarea
          aria-label="异常说明"
          :readonly="busy || !step"
          maxlength="400"
          :required="!category"
          v-model="note"
          :placeholder="category ? '补充说明（选填）' : '选择上方情况，或直接填写现场情况'"
        />
        <div class="ic-inline">
          <button type="button" :disabled="busy" class="ic-btn" @click="compose(false)">
            取消
          </button>
          <button
            v-if="step && changed"
            type="button"
            class="ic-btn"
            :disabled="busy || lost"
            @click="resetTarget"
          >
            交接已变更，核对后继续
          </button>
          <button v-else-if="step" class="ic-btn primary" :disabled="disabled || !hasFeedback">
            发给排期员
          </button>
        </div>
      </form>
    </div>
    <details
      class="ic-receipts"
      v-if="receipts.length"
      :open="openCount > 0"
      :key="machine + '-' + receipts[0]?.closedAt"
    >
      <summary :class="{ warn: openCount > 0 }">
        {{
          openCount
            ? '已反馈 · ' + openCount + ' 条待处理'
            : '已处理 · ' + (receipts[0]?.reply || receipts[0]?.note)
        }}
        <small>{{ openCount ? '查看进度' : time(receipts[0]?.closedAt) }}</small>
      </summary>
      <div v-for="(item, i) of receipts" :key="item.stamp + '-' + i">
        <small
          >{{ time(item.stamp) }}　{{ item.actor }}　{{
            [item.tool, item.bill].filter(Boolean).join(' · ')
          }}</small
        >
        <b
          >{{ item.category && item.category !== item.note ? item.category + ' · ' : ''
          }}{{ item.note }}</b
        >
        <span v-if="item.closedAt"
          >{{ item.closedBy }} 已处理 · {{ time(item.closedAt)
          }}{{ item.reply ? '　' + item.reply : '' }}</span
        >
        <span v-else class="warn">等排期员处理</span>
      </div>
    </details>
  </section>
</template>
<style scoped>
.ic-focus-prep {
  display: grid;
  gap: 3px;
  color: #214e8c;
  font-size: 14px;
  padding: 8px 12px;
  border-left: 3px solid #2d68c6;
  background: #e8f1ff;
  border-radius: 2px 6px 6px 2px;
}
.ic-focus-prep small,
.ic-focus-prep span {
  color: #3d5d82;
  font-size: 13px;
}
.ic-floor-act form .ic-issue-target,
.ic-floor-act form .ic-issue-types {
  display: flex;
  justify-content: flex-start;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}
.ic-issue-target button,
.ic-issue-types button {
  font-size: 14px;
  min-height: 42px;
  background: #fff;
  border: 1px solid #c3d2e5;
  border-radius: 7px;
  padding: 6px 10px;
  color: #355270;
  white-space: normal;
  overflow-wrap: anywhere;
}
.ic-issue-target button[aria-pressed='true'],
.ic-issue-types button[aria-pressed='true'] {
  color: #174aa9;
  border-color: #3874c3;
  background: #eaf2ff;
  font-weight: 650;
}
.ic .ic-receipts {
  background: white;
  border: 1px solid var(--line);
  border-radius: 9px;
  color: #1a675b;
  padding: 0 12px;
}
.ic-receipts summary {
  cursor: pointer;
  padding: 11px 0;
  overflow-wrap: anywhere;
}
.ic-receipts small {
  font-size: 12px;
  color: #526782;
}
.ic-receipts summary small {
  margin-left: 10px;
}
.ic-receipts div {
  display: grid;
  gap: 4px;
  padding: 10px 0;
  border-top: 1px solid var(--line);
}
.ic-receipts b {
  color: var(--ink);
}
.ic-handover {
  max-width: 720px;
  width: 100%;
  margin: 0 auto;
  overflow-wrap: anywhere;
  padding: 12px;
  display: grid;
  gap: 9px;
}
.ic-installed,
.ic-floor-label,
.ic-floor-qty,
.ic-floor-name,
.ic-process {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.ic-installed,
.ic-floor-label,
.ic-floor-qty {
  font-size: 13px;
  color: #48617c;
}
.ic-installed small,
.ic-floor-label span:last-child,
.ic-floor-qty b {
  margin-left: auto;
}
.ic-floor-qty b {
  color: #15365c;
}
.ic-floor-label b {
  color: #154c99;
  background: #e8f0ff;
  border-radius: 5px;
  padding: 2px 7px;
}
.ic-handover article {
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 10px 14px;
}
.ic-handover article.primary {
  border-color: #adc9fa;
  background: #f7faff;
}
.ic-handover article.for-prep {
  box-shadow: inset 3px 0 #2d68c6;
  border-color: #adc9fa;
}
.ic-handover article.for-prep .ic-floor-label span:last-child:not(.warn) {
  color: #164d94;
  font-weight: 650;
}
.ic-floor-name {
  font-size: 17px;
  margin-top: 4px;
  font-weight: 600;
}
.ic-floor-name strong {
  font-size: 23px;
  line-height: 1.3;
  color: #113d78;
}
.ic-process {
  margin: 5px 0;
  font-size: 15px;
  font-weight: 550;
  gap: 4px 12px;
}
.ic-handover article p {
  margin: 4px 0;
  border-left: 3px solid #d78a19;
  padding: 3px 8px;
  color: #83450e;
  background: #fff8e7;
  white-space: pre-line;
}
.ic-handover .ic-bar {
  height: 5px;
  margin-top: 5px;
  width: 100%;
}
.ic-floor-act {
  display: grid;
  gap: 8px;
}
.ic .ic-floor-act .ic-btn {
  min-height: 44px;
}
.ic .ic-floor-act .ic-btn.main {
  white-space: normal;
  font-size: 18px;
  min-height: 48px;
  line-height: 1.35;
  padding: 9px 10px;
}
.ic .ic-floor-act .optional {
  justify-self: start;
  color: #34557f;
}
.ic-floor-act textarea {
  width: 100%;
  border: 1px solid #becddd;
  padding: 10px;
  min-height: 86px;
  border-radius: 8px;
  resize: vertical;
  margin-bottom: 6px;
  font-size: 16px;
}
.ic-floor-act form > div {
  justify-content: flex-end;
}
.ic-floor-act .ic-good {
  display: flex;
  align-items: center;
  gap: 4px;
}
.ic .ic-floor-act {
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
}
.ic .ic-floor-act > * {
  grid-column: 1/-1;
}
.ic .ic-floor-act .main:has(+ button) {
  grid-column: 1;
}
.ic .ic-floor-act .main + button {
  grid-column: 2;
  color: #385878;
  border-color: var(--line);
  background: white;
}
.ic .ic-floor-act > small {
  color: #536882;
}
@container (max-width: 455px) {
  .ic .ic-floor-act {
    grid-template-columns: minmax(0, 1fr);
  }
  .ic .ic-floor-act .main + button {
    grid-column: 1;
    background: transparent;
    border: 0;
  }
  .ic-handover {
    padding: 8px;
    gap: 8px;
  }
  .ic-handover article {
    padding: 9px 11px;
  }
  .ic-floor-label {
    font-size: 12px;
    gap: 5px;
  }
}
@media (max-height: 740px) {
  .ic-handover {
    padding: 8px;
    gap: 6px;
  }
  .ic-handover article {
    padding: 8px 11px;
  }
  .ic-handover .ic-floor-name strong {
    font-size: 20px;
  }
  .ic-handover .ic-process {
    margin: 3px 0;
    font-size: 14px;
  }
  .ic .ic-floor-act .ic-btn.main {
    font-size: 16px;
    min-height: 44px;
  }
  .ic-floor-act {
    gap: 4px;
  }
}
</style>
