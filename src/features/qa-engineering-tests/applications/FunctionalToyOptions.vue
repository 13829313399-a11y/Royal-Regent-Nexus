<script setup lang="ts">
import type { ApplicationScope } from './factory'
import { computed, nextTick, ref, watch } from 'vue'
import { Plus, Trash2 } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { addCustomExtra, customCatalog, functionalToyExtras, hideOriginalExtra, toyCatalog, type FunctionalExtras } from './functionalToyExtras'
import type { TestSide } from './testPlan'
import { builtInToyName, stages, standards, testNameKey, type ToyType } from './application'
import { customToyTypes, ToyTypeError } from './customToyTypes'

const props = defineProps<{ scope: ApplicationScope; anchor?: HTMLButtonElement; preset: ToyType | '新增' }>()
const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ apply: [type: ToyType, extras: FunctionalExtras] }>()
const builtIn = computed(() => typeof props.preset === 'string' && props.preset !== '新增' ? props.preset : undefined)
const catalog = computed(() => builtIn.value ? toyCatalog(builtIn.value) : customCatalog)
const title = computed(() => typeof props.preset !== 'string' ? props.preset.name + ' · 测试项目'
  : props.preset === '新增' ? '添加玩具类型' : builtInToyName(props.preset) + ' · 加测项目')
const toyName = ref('')
const nameInput = ref<HTMLInputElement>()
const unavailable = ref(false)
function emptyDraft(): Required<FunctionalExtras> {
  return { ids: [], custom: [], hidden: [], stage: '', standards: [] }
}
const draft = ref(emptyDraft())
const side = ref<TestSide>(0)
type Action = '添加' | '删除' | '恢复'
const mode = ref<Action>()
const name = ref('')
const control = ref<HTMLInputElement | HTMLSelectElement>()
const error = ref('')
const list = ref<HTMLElement>()
const groups = computed(() => catalog.value.groups.map(group => {
  const custom = draft.value.custom.filter(item => item.side === group.side)
  const items = group.items.filter(item => !draft.value.hidden.includes(item.id))
  const hidden = group.items.filter(item => draft.value.hidden.includes(item.id))
  const count = items.filter(item => draft.value.ids.includes(item.choiceId)).length
    + custom.filter(item => item.checked).length
  return { ...group, items, hidden, custom, count }
}))
const active = computed(() => groups.value[side.value]!)
const total = computed(() => groups.value.reduce((sum, group) => sum + group.count, 0))
const hasSelection = computed(() => Boolean(total.value || draft.value.stage || draft.value.standards.length))
const removable = computed(() => [
  ...active.value.custom.map(item => ({ label: item.name, checked: item.checked })),
  ...active.value.items.filter(item => !item.fixed)
    .map(item => ({ label: item.label, checked: draft.value.ids.includes(item.choiceId) })),
])

function focusList() {
  nextTick(() => (nameInput.value && !toyName.value ? nameInput.value
    : list.value?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]'))?.focus({ preventScroll: true }))
}
defineExpose({ focusList })

watch(open, visible => {
  if (!visible) return
  side.value = 0
  mode.value = undefined
  toyName.value = error.value = ''
  unavailable.value = false
  draft.value = emptyDraft()
  try {
    if (builtIn.value) Object.assign(draft.value, functionalToyExtras(props.scope, builtIn.value).read())
    else if (typeof props.preset !== 'string') Object.assign(draft.value, customToyTypes(props.scope).tests(props.preset))
  } catch {
    unavailable.value = true
  }
})

watch(side, () => {
  mode.value = undefined
  error.value = ''
})

function manage(action: Action) {
  mode.value = action
  name.value = error.value = ''
  if (action === '删除') {
    const checked = removable.value.filter(item => item.checked)
    if (checked.length === 1) name.value = checked[0]!.label
  } else if (action === '恢复' && active.value.hidden.length === 1) {
    name.value = active.value.hidden[0]!.label
  }
  nextTick(() => control.value?.focus())
}

function confirmChange() {
  if (!name.value.trim()) return
  if (mode.value === '添加') {
    const key = testNameKey(name.value)
    if (active.value.hidden.some(item => [item.label, item.label + item.english].some(text => testNameKey(text) === key))) {
      error.value = '这个项目已从清单移除。请返回后点击「恢复项目」。'
      return control.value?.focus()
    }
    error.value = addCustomExtra(draft.value.custom, side.value, name.value)
    if (error.value) return control.value?.focus()
  } else if (mode.value === '删除') {
    const original = active.value.items.find(item => item.label === name.value)
    if (original) hideOriginalExtra(draft.value, original.id, catalog.value)
    else draft.value.custom = draft.value.custom.filter(item => item.side !== side.value || item.name !== name.value)
  } else if (mode.value === '恢复') {
    const original = active.value.hidden.find(item => item.label === name.value)
    if (original) draft.value.hidden = draft.value.hidden.filter(id => id !== original.id)
  }
  mode.value = undefined
  nextTick(() => {
    const panel = list.value?.querySelector<HTMLElement>('[role="tabpanel"][data-state="active"]')
    if (panel) panel.scrollTop = 0
    focusList()
  })
}

function clearSelection() {
  draft.value.stage = ''
  draft.value.standards = []
  draft.value.ids = []
  for (const item of draft.value.custom) item.checked = false
}

function save() {
  if (unavailable.value) return
  try {
    const store = customToyTypes(props.scope)
    const saved = typeof props.preset === 'string' && props.preset !== '新增'
      ? { type: props.preset, tests: functionalToyExtras(props.scope, props.preset).save(draft.value) }
      : props.preset === '新增' ? store.add(toyName.value, draft.value) : store.save(props.preset, draft.value)
    open.value = false
    emit('apply', saved.type, saved.tests)
  } catch (reason) {
    error.value = reason instanceof ToyTypeError ? reason.message : '保存失败，请检查浏览器的本地存储后重试。'
    nameInput.value?.focus()
  }
}
</script>

<template>
  <Dialog v-model:open="open">
    <DialogContent :show-close-button="false" :aria-label="builtIn ? builtInToyName(builtIn) + '加测项目' : title"
      class="qae-functional-toy-extras z-[105] max-w-[580px] gap-0 rounded-xl border border-slate-200 bg-white p-0 shadow-lg"
      @close-auto-focus.prevent="anchor?.focus({ preventScroll: true })">
      <header>
        <div>
          <DialogTitle as="strong" :title="title">{{ title }}</DialogTitle>
          <button v-if="active.hidden.length && !mode" class="restore" type="button" aria-label="恢复项目"
            @click="manage('恢复')">恢复项目 ({{ active.hidden.length }})</button>
          <span role="status">{{ builtIn ? '已加选' : '已选' }} {{ total }} 项</span>
        </div>
        <input v-if="preset === '新增'" ref="nameInput" v-model="toyName" class="type-name" aria-label="玩具类型名称"
          placeholder="输入玩具类型名称，例如毛绒玩具" maxlength="40" autocomplete="off" @input="error = ''">
        <DialogDescription>下次选择此类型时自动勾选。{{ builtIn ? '默认项目保留，两栏同名加测项目同步勾选。' : '两栏测试项目可分别勾选。' }}</DialogDescription>
      </header>
      <div class="presets">
        <div class="preset" role="radiogroup" aria-label="样办阶段">
          <span>样办阶段 <small>单选</small></span>
          <label v-for="stage in stages" :key="stage" title="单击选择，双击取消勾选"
            @dblclick.prevent="draft.stage = ''">
            <input v-model="draft.stage" type="radio" name="toy-preset-stage" :value="stage"
              aria-keyshortcuts="Delete Backspace" @keydown.delete.prevent="draft.stage = ''">{{ stage }}
          </label>
        </div>
        <div class="preset" role="group" aria-label="测试标准">
          <span>测试标准 <small>多选</small></span>
          <label v-for="standard in standards" :key="standard" title="双击取消勾选"
            @dblclick.prevent="draft.standards = draft.standards.filter(value => value !== standard)">
            <input v-model="draft.standards" type="checkbox" :value="standard">{{ standard }}
          </label>
        </div>
      </div>
      <div ref="list" class="min-h-28 flex flex-col">
        <Tabs v-model="side" class="min-h-0 gap-0" :unmount-on-hide="true">
          <TabsList aria-label="加测类别" class="mx-2 mt-2 shrink-0 rounded-lg bg-slate-100">
            <TabsTrigger v-for="group in groups" :key="group.title" :value="group.side"
              class="flex-1 rounded-md px-2 text-[13px] data-[state=active]:bg-teal-800 data-[state=active]:text-white">
              {{ group.title }}<span v-if="group.count" class="text-xs tabular-nums">+{{ group.count }}</span>
            </TabsTrigger>
          </TabsList>
          <TabsContent v-for="group in groups" :key="group.title" :value="group.side" tabindex="-1"
            class="min-h-0 overflow-y-auto overscroll-contain">
            <div v-if="group.custom.length" class="options custom" role="group" aria-label="自定义加测项目">
              <label v-for="item in group.custom" :key="item.name">
                <input v-model="item.checked" type="checkbox" :aria-label="item.name">
                <span>{{ item.name }}</span><span class="default">自定义</span>
              </label>
            </div>
            <div class="options">
              <label v-for="item in group.items" :key="item.id" :class="{ 'is-default': item.fixed }">
                <input v-if="item.fixed" type="checkbox" checked disabled :aria-label="item.label" :value="item.id">
                <input v-else v-model="draft.ids" type="checkbox" :aria-label="item.label" :value="item.choiceId">
                <span>{{ item.label }} <small>{{ item.english }}</small></span>
                <span v-if="item.fixed" class="default">默认</span>
              </label>
            </div>
          </TabsContent>
        </Tabs>
      </div>
      <p v-if="unavailable" class="error" role="alert">无法读取已存清单，请关闭后重新选择。</p>
      <p v-else-if="error" class="error" role="alert">{{ error }}</p>
      <form v-if="mode" class="manage" @submit.prevent="confirmChange">
        <div>
          <input v-if="mode === '添加'" ref="control" v-model="name" type="text" aria-label="自定义项目名称"
            :placeholder="'输入' + active.title + '项目名称'" maxlength="60" autocomplete="off" @input="error = ''">
          <select v-else-if="mode === '删除'" ref="control" v-model="name" aria-label="选择要删除的项目">
            <option disabled value="">请选择要删除的项目</option>
            <option v-for="item in removable" :key="item.label" :value="item.label">{{ item.label }}{{ item.checked ? '（已勾选）' : '' }}</option>
          </select>
          <select v-else ref="control" v-model="name" aria-label="选择要恢复的项目">
            <option disabled value="">请选择要恢复的项目</option>
            <option v-for="item in active.hidden" :key="item.id" :value="item.label">{{ item.label }}</option>
          </select>
          <Button type="button" variant="outline" size="sm" @click="mode = undefined; error = ''; focusList()">返回</Button>
          <Button type="submit" size="sm" :disabled="!name.trim()" :class="{ danger: mode === '删除' }">确认{{ mode }}</Button>
        </div>
        <p v-if="mode === '添加'">新增项目会自动勾选。点击「保存并应用」生效。</p>
        <p v-else-if="mode === '删除'">从本栏加测清单移除，申请单保留原表项目和已填数据。点击「保存并应用」生效。</p>
        <p v-else>恢复到本栏原有位置。点击「保存并应用」生效。</p>
      </form>
      <footer v-else>
        <div class="tools">
          <Button type="button" variant="outline" size="sm" @click="manage('添加')"><Plus />添加项目</Button>
          <Button type="button" variant="outline" size="sm" class="remove" :disabled="!removable.length"
            @click="manage('删除')"><Trash2 />删除项目</Button>
        </div>
        <Button type="button" variant="ghost" size="sm" :disabled="!hasSelection" @click="clearSelection">{{ builtIn ? '清空全部加测' : '清空选择' }}</Button>
        <Button type="button" variant="outline" size="sm" @click="open = false">取消</Button>
        <Button type="button" size="sm" :disabled="unavailable || (preset === '新增' && !toyName.trim())" @click="save">保存并应用</Button>
      </footer>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
:global(.qae-functional-toy-extras) {
  display: flex;
  flex-direction: column;
  width: min(580px, 100vw - 20px);
  max-height: calc(100dvh - 32px);
  overflow-y: auto;
  overscroll-behavior: contain;
  color: #152e3b;
  font: 13px/1.45 "Microsoft YaHei", sans-serif;
}
header { padding: 12px 15px 10px; border-bottom: 1px solid #dce9e7; }
header div, footer, .manage div, .tools, label { display: flex; align-items: center; gap: 8px; }
strong { max-width: 65%; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: 15px; }
header div { flex-wrap: wrap; }
.restore { color: #006857; font-size: 12px; cursor: pointer; text-decoration: underline; text-underline-offset: 3px; }
header span { margin-left: auto; font-weight: 600; font-size: 12px; color: #006857; }
p { margin-top: 4px; color: #526573; font-size: 12px; }
.presets { padding: 8px 10px 0; user-select: none; }
.preset { display: grid; grid-template-columns: 100px 1fr 1fr 1.18fr 1.18fr 0.88fr; align-items: center; }
.preset + .preset { margin-top: 3px; }
.preset > span { padding-left: 5px; font-weight: 600; }
.preset label { padding-inline: 5px; gap: 5px; white-space: nowrap; }
.options {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 2px 8px;
  padding: 8px;
}
label { border-radius: 6px; padding: 5px 8px; min-height: 31px; cursor: pointer; }
label:not(.is-default):hover { background: #f0f7f6; }
label:not(.is-default):has(:checked) { color: #075c51; background: #dff6ee; }
label:has(:focus-visible) { outline: 2px solid #007466; outline-offset: -2px; }
label.is-default { color: #536675; background: #f6f8fa; cursor: default; }
small { font: 11px/1.3 Arial, sans-serif; color: #566977; }
.default { margin-left: auto; white-space: nowrap; font-size: 11px; }
.custom { border-bottom: 1px solid #dce9e7; overflow-wrap: anywhere; }
input[type="checkbox"], input[type="radio"] { margin: 0; flex: none; width: 15px; height: 15px; accent-color: #007466; cursor: inherit; }
footer, .manage { position: sticky; bottom: 0; background: white; border-top: 1px solid #dce9e7; padding: 10px; }
.tools { margin-right: auto; }
.remove { color: #b42318; }
.danger { background: #b42318; color: white; }
.type-name { display: block; width: 100%; margin-top: 8px; }
.manage input, .manage select, .type-name {
  flex: 1; min-width: 0; height: 34px; border: 1px solid #abc7c2; border-radius: 7px;
  padding: 0 8px; background: white; outline-color: #007466;
}
.error { color: #ab2835; margin: 0 12px 6px; }
@media (max-width: 540px) {
  .preset { display: flex; flex-wrap: wrap; justify-content: space-between; }
  .preset > span { width: 100%; }
  .preset label { font-size: 12px; gap: 4px; padding-inline: 3px; }
  .options { grid-template-columns: 1fr; }
  footer { flex-wrap: wrap; gap: 6px; padding: 6px; }
  .tools { width: 100%; }
  .tools button { flex: 1; }
  .tools + button { margin-right: auto; }
  footer button, .manage button { padding-inline: 8px; }
}
</style>
