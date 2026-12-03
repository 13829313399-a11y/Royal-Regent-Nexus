<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { SlidersHorizontal, X } from '@lucide/vue'
import type { DayQuery, Layout, PlanColumn, PrivateView, Rule } from './dailyTypes'
const props = defineProps<{
  mode: string
  field: string
  columns: PlanColumn[]
  layout: Layout[]
  query: DayQuery
  views: PrivateView[]
  error: string
}>()
const emit = defineEmits<{
  close: []
  apply: [rules: Rule[], sort: string, desc: boolean]
  layout: [columns: Layout[]]
  save: [name: string]
  load: [view: PrivateView]
  preset: [name: string]
}>()
const box = ref<HTMLDialogElement>(),
  rules = ref<{ field: string; op: Rule['op']; raw: string }[]>([]),
  sort = ref(''),
  desc = ref(false),
  name = ref('')
function resetRule(rule: { op: Rule['op']; raw: string }) {
  rule.op = 'eq'
  rule.raw = ''
}
function add(key = props.columns[0]?.key ?? 'machine') {
  rules.value.push({ field: key, op: 'eq', raw: '' })
}
watch(
  () => [props.mode, props.field],
  async () => {
    if (!props.mode) {
      box.value?.close()
      return
    }
    rules.value = props.query.filters.map((r) => ({
      field: r.field,
      op: r.op,
      raw: r.values.join('|'),
    }))
    sort.value = props.query.sort ?? ''
    desc.value = props.query.descending
    if (props.field) add(props.field)
    await nextTick()
    if (!box.value?.open) box.value?.showModal()
  },
  { immediate: true },
)
function apply() {
  emit(
    'apply',
    rules.value.map((r) => ({
      field: r.field,
      op: r.op,
      values: ['empty', 'known'].includes(r.op)
        ? []
        : r.op === 'in' || r.op === 'range'
          ? r.raw.split('|')
          : [r.raw],
    })),
    sort.value,
    desc.value,
  )
}
function update(i: number, patch: Partial<Layout>) {
  const l = props.layout.map((c) => ({ ...c }))
  Object.assign(l[i]!, patch)
  if (l.some((c) => c.visible)) emit('layout', l)
}
function move(i: number, dir: number) {
  const l = [...props.layout]
  const to = i + dir
  if (!l[to]) return
  ;[l[i], l[to]] = [l[to]!, l[i]!]
  emit('layout', l)
}
const boolField = (f: string) => ['ready', 'review', 'locked'].includes(f)
const kind = (f: string) => props.columns.find((c) => c.key === f)?.type ?? 'text'
function inputType(f: string) {
  const t = kind(f)
  return t === 'number' ? 'number' : t === 'date' ? 'date' : t === 'time' ? 'datetime-local' : 'text'
}
function bound(raw: string, i: number) {
  return raw.split('|')[i] ?? ''
}
function setBound(r: { raw: string }, i: number, value: string) {
  const pair = [bound(r.raw, 0), bound(r.raw, 1)]
  pair[i] = value
  r.raw = pair.join('|')
}
const nameOf = (k: string) => props.columns.find((c) => c.key === k)?.label ?? k
</script>
<template>
  <dialog
    ref="box"
    class="p2-dialog"
    aria-labelledby="day-settings-title"
    @cancel="emit('close')"
    @close="emit('close')"
  >
    <header>
      <SlidersHorizontal :size="18" />
      <h2 id="day-settings-title">
        {{ mode === 'columns' ? '列设置' : mode === 'views' ? '保存的视图' : '组合筛选' }}
      </h2>
      <button aria-label="关闭" @click="emit('close')"><X :size="19" /></button>
    </header>
    <div class="dialog-body">
      <template v-if="mode === 'filters'">
        <div v-for="(r, i) in rules" :key="i" class="rule">
          <label
            >字段<select
              v-model="r.field"
              @change="resetRule(r)"
            >
              <option v-for="c in columns" :key="c.key" :value="c.key">
                {{ c.label }}
              </option>
              <option value="review">有待核资料</option>
              <option value="ready">已齐料</option>
              <option value="actual">执行状态</option>
            </select></label
          >
          <label
            >条件<select v-model="r.op">
              <option value="eq">精确等于</option>
              <option v-if="kind(r.field) === 'text' && !boolField(r.field)" value="contains">
                文本包含
              </option>
              <option value="in">多个值之一</option>
              <option v-if="['number', 'date', 'time'].includes(kind(r.field))" value="range">区间</option>
              <option value="empty">空值或待核</option>
              <option value="known">已有数值</option>
            </select></label
          >
          <template v-if="r.op === 'range'"
            ><label v-for="(lab, n) in ['下限', '上限']" :key="lab"
              >{{ lab
              }}<input
                :type="inputType(r.field)"
                :aria-label="lab + ' ' + (i + 1)"
                :value="bound(r.raw, n)"
                @input="setBound(r, n, ($event.target as HTMLInputElement).value)" /></label
          ></template>
          <label v-else-if="!['empty', 'known'].includes(r.op)"
            >{{ r.op === 'in' ? '多值以 | 分隔' : '筛选值' }}
            <select v-if="boolField(r.field)" v-model="r.raw">
              <option value="">请选择</option>
              <option value="true">是</option>
              <option value="false">否</option>
            </select>
            <select v-else-if="r.field === 'actual'" v-model="r.raw">
              <option value="">请选择</option>
              <option
                v-for="(v, k) in {
                  queued: '待排队',
                  observed: '接管时在机',
                  setup: '换模调机',
                  trial: '试啤',
                  running: '正在生产',
                  downtime: '停机',
                  finished: '已完工',
                }"
                :key="k"
                :value="k"
              >
                {{ v }}
              </option>
            </select>
            <input
              v-else
              :value="r.raw"
              @input="r.raw = ($event.target as HTMLInputElement).value"
              :type="r.op === 'in' ? 'text' : inputType(r.field)"
              :aria-label="'条件值 ' + (i + 1)"
          /></label>
          <button type="button" @click="rules.splice(i, 1)">移除</button>
        </div>
        <button @click="add()">＋ 加入条件</button
        ><label
          >分析排序<select v-model="sort">
            <option value="">按真实机台队列</option>
            <option v-for="c in columns" :key="c.key" :value="c.key">
              {{ c.label }}
            </option>
          </select></label
        ><label v-if="sort"><input v-model="desc" type="checkbox" /> 降序</label>
        <p>所有条件同时生效，范围包含两端。</p>
        <button class="action" @click="apply">应用筛选</button></template
      >
      <template v-else-if="mode === 'columns'"
        ><div v-for="(c, i) in layout" :key="c.key" class="column-rule">
          <label
            ><input type="checkbox" :checked="c.visible" @change="update(i, { visible: !c.visible })" />
            {{ nameOf(c.key) }}</label
          >
          <label
            ><input type="checkbox" :checked="c.frozen" @change="update(i, { frozen: !c.frozen })" />
            冻结</label
          >
          <label
            >宽度<input
              type="number"
              min="64"
              max="640"
              :value="c.width"
              @change="
                update(i, {
                  width: Math.min(640, Math.max(64, Number(($event.target as HTMLInputElement).value))),
                })
              "
          /></label>
          <button :aria-label="'前移' + nameOf(c.key)" :disabled="i === 0" @click="move(i, -1)">↑</button
          ><button
            :aria-label="'后移' + nameOf(c.key)"
            :disabled="i === layout.length - 1"
            @click="move(i, 1)"
          >
            ↓
          </button>
        </div></template
      >
      <template v-else-if="mode === 'views'"
        ><div class="draft-toolbar" aria-label="岗位预设">
          <button
            v-for="p in ['完整视图', '排期', '生产', '物料', '换模']"
            :key="p"
            @click="emit('preset', p)"
          >
            {{ p }}
          </button>
        </div>
        <label>视图名称<input v-model.trim="name" maxlength="60" placeholder="如：夜班换模" /></label
        ><button class="action" :disabled="!name" @click="emit('save', name)">保存当前筛选与列设置</button>
        <button v-for="v in views" :key="v.name" class="view-link" @click="emit('load', v)">
          {{ v.name }} · v{{ v.version }}
        </button>
        <p v-if="!views.length">本账号在本厂还没有保存的视图。</p></template
      >
      <p v-if="error" role="alert">{{ error }}</p>
    </div>
  </dialog>
</template>
