<script setup lang="ts">
import { computed, nextTick, onDeactivated, ref, watch } from 'vue'
import { Plus, Replace, Search, Trash2 } from '@lucide/vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import Button from '@/components/ui/button/Button.vue'
import { testGroups, testNameKey, testRows, type ApplicationForm } from './application'
import { changeTests, type TestAction, type TestEdit, type TestSide } from './testPlan'
import type { ApplicationScope } from './factory'

const props = defineProps<{ form: ApplicationForm; scope: ApplicationScope }>()
const buttons = [
  { action: '添加', icon: Plus }, { action: '删除', icon: Trash2 }, { action: '替换', icon: Replace },
] as const
const sides = [0, 1] as const
const action = ref<TestAction>()
const side = ref<TestSide>(0)
const selected = ref<number[]>([])
const additions = ref(['', ''])
const replacements = ref<Record<number, string>>({})
const search = ref('')
const onlySelected = ref(false)
const error = ref('')
const invalid = ref<TestEdit>()
const status = ref('')
defineExpose({ status })
const rows = computed(() => testRows(props.form.testPlan))
const visibleRows = computed(() => {
  const term = testNameKey(search.value)
  return rows.value[side.value]!.filter(row => (!onlySelected.value || selected.value.includes(row.id))
    && testNameKey(row.caption).includes(term))
})
const groups = computed(() => sides.map((column): TestEdit[] => {
  if (action.value === '添加') {
    return additions.value[column]!.split(/[\r\n\t]+/).filter(name => name.trim()).map(text => ({ side: column, text }))
  }
  return rows.value[column]!.filter(row => selected.value.includes(row.id))
    .map(row => ({ side: column, target: row.id, text: replacements.value[row.id] }))
}))
const edits = computed(() => groups.value.flat())
const toolbar = ref<HTMLElement>()
const panel = ref<HTMLFormElement>()
let opener: HTMLElement | null = null

function clearError() {
  error.value = ''
  invalid.value = undefined
}
function resetFilter() {
  search.value = ''
  onlySelected.value = false
}
function open(mode: TestAction, event: MouseEvent) {
  opener = event.currentTarget as HTMLElement
  selected.value = []
  additions.value = ['', '']
  replacements.value = {}
  resetFilter()
  clearError()
  status.value = ''
  action.value = mode
}
function close() {
  if (!action.value) return
  action.value = undefined
  void nextTick(() => opener?.focus({ preventScroll: true }))
}
function toggleRow(event: Event) {
  clearError()
  const checkbox = event.target as HTMLInputElement
  if (action.value === '替换' && checkbox.checked) {
    void nextTick(() => checkbox.closest('.test-row')?.scrollIntoView?.({ block: 'nearest' }))
  }
}
onDeactivated(close)
watch(() => props.form, () => { close(); status.value = '' })
watch(side, resetFilter)
watch([search, onlySelected], () => {
  const list = panel.value?.querySelector('.test-list')
  if (list) list.scrollTop = 0
})

async function submit() {
  const mode = action.value
  const count = edits.value.length
  if (!mode || !count) return
  const failure = changeTests(props.form, mode, edits.value, props.scope)
  if (failure) {
    const { edit } = failure
    error.value = failure.message
    invalid.value = edit
    if (edit) {
      side.value = edit.side
      resetFilter()
      await nextTick()
      const selector = mode === '添加' ? 'textarea' : '[data-row-id="' + edit.target + '"] input[type=text]'
      const field = panel.value?.querySelector<HTMLInputElement | HTMLTextAreaElement>(selector)
      field?.focus()
      if (field && edit.text) {
        const start = field.value.lastIndexOf(edit.text)
        if (start >= 0) field.setSelectionRange(start, start + edit.text.length)
      }
    }
    return
  }
  const id = props.form.items.at(-count)
  status.value = '已' + mode + ' ' + count + ' 项，新申请清单已更新。'
  close()
  await nextTick()
  if (mode !== '删除') {
    const input = toolbar.value?.closest('form')?.querySelector<HTMLInputElement>(
      '[data-test-id="' + id + '"] > input')
    input?.scrollIntoView?.({ block: 'center', inline: 'nearest' })
    input?.focus({ preventScroll: true })
  }
}
</script>

<template>
  <div ref="toolbar" class="test-actions" role="group" aria-label="管理测试项目">
    <Button v-for="item in buttons" :key="item.action" type="button" variant="outline" size="sm"
      :class="{ remove: item.action === '删除' }" @click="open(item.action, $event)">
      <component :is="item.icon" aria-hidden="true" />{{ item.action }}测试项目
    </Button>
  </div>
  <Dialog :open="!!action" @update:open="show => { if (!show) close() }">
    <DialogContent v-if="action" class="max-w-xl gap-3 bg-white p-4 sm:p-6" @close-auto-focus.prevent>
      <DialogTitle class="pr-8 text-base font-semibold">{{ action }}测试项目</DialogTitle>
      <DialogDescription class="text-sm text-slate-600">
        可跨栏批量{{ action }}项目。确认后更新当前单，本机同账号、同厂区的新申请也会沿用。
      </DialogDescription>
      <form ref="panel" class="manage-tests" @submit.prevent="submit">
        <fieldset class="sides">
          <legend class="sr-only">项目类别</legend>
          <label v-for="column in sides" :key="column">
            <input v-model="side" type="radio" class="sr-only" name="test-side" :value="column"
              :aria-label="testGroups[column].title">
            {{ testGroups[column].title }}
            <span v-if="groups[column]!.length">{{ groups[column]!.length }}</span>
          </label>
        </fieldset>
        <template v-if="action === '添加'">
          <label for="qa-test-names" class="hint">每行一个项目，可从表格粘贴多行。每项最多 60 个字符。</label>
          <textarea id="qa-test-names" :key="side" v-model="additions[side]" rows="6"
            :aria-label="testGroups[side].title + '项目名称'" :aria-invalid="invalid?.side === side"
            :aria-describedby="invalid?.side === side ? 'qa-test-error' : undefined"
            placeholder="输入项目名称，按回车换行" @input="clearError" />
          <p class="hint">新项目按输入顺序加到各栏末尾，并在当前单勾选。</p>
        </template>
        <template v-else>
          <div class="filters">
            <label>
              <Search :size="16" aria-hidden="true" />
              <input v-model="search" type="search" aria-label="搜索测试项目" placeholder="搜索测试项目" @keydown.enter.prevent>
            </label>
            <button type="button" :aria-pressed="onlySelected" @click="search = ''; onlySelected = !onlySelected">
              {{ onlySelected ? '显示全部' : '只看已选' }}
            </button>
          </div>
          <div :key="side" class="test-list" role="group" :aria-label="testGroups[side].title + '测试项目'">
            <div v-for="row in visibleRows" :key="row.id" class="test-row" :data-row-id="row.id">
              <label>
                <input v-model="selected" :value="row.id" type="checkbox" :aria-label="row.caption" @change="toggleRow">
                <span>{{ row.label }}<small>{{ row.caption.slice(row.label.length) }}</small></span>
              </label>
              <input v-if="action === '替换' && selected.includes(row.id)" v-model="replacements[row.id]" type="text"
                placeholder="输入新名称" autocomplete="off" :aria-label="row.label + '的新项目名称'"
                :aria-invalid="invalid?.target === row.id" :aria-describedby="invalid?.target === row.id ? 'qa-test-error' : undefined"
                @input="clearError" @keydown.enter.prevent>
            </div>
            <p v-if="!visibleRows.length" class="empty">
              {{ search ? '没有匹配的测试项目' : onlySelected ? '本栏还没有选中项目' : '本栏暂无测试项目' }}
            </p>
          </div>
          <p v-if="action === '替换'" class="hint">逐项填写新名称。新项目在原位自动勾选，旧数量和结果会清空。</p>
          <p v-else class="warning">选中项目及其勾选、数量和结果将从当前单移除。历史记录不受影响。</p>
        </template>
        <p v-if="error" id="qa-test-error" role="alert" class="warning">{{ error }}</p>
        <footer>
          <span role="status">{{ action === '添加' ? '待添加' : '已选' }} {{ edits.length }} 项</span>
          <Button type="button" variant="outline" @click="close">取消</Button>
          <Button type="submit" :disabled="!edits.length" :class="{ danger: action === '删除' }">确认{{ action }}</Button>
        </footer>
      </form>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
.test-actions, footer { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.test-actions button { font-size: 12px; gap: 4px; padding: 0 10px; }
.remove, .manage-tests .warning { color: #b42318; }
.manage-tests { display: flex; flex-direction: column; gap: 12px; min-width: 0; min-height: 0; overflow: auto; font-size: 14px; }
.sides { display: flex; flex: none; gap: 4px; padding: 4px; border-radius: 10px; background: #eef3f5; }
.sides label {
  flex: 1; display: flex; gap: 8px; align-items: center; justify-content: center;
  border-radius: 7px; min-height: 34px; color: #425766; font-weight: 600; cursor: pointer;
}
.sides label:has(:checked) { background: #08685e; color: white; }
.sides span { font-size: 12px; font-variant-numeric: tabular-nums; }
.sides label:has(:focus-visible), .test-row:has(:focus-visible), .filters label:focus-within, textarea:focus {
  outline: 2px solid #0d9488; outline-offset: -2px;
}
.filters, .filters label, .test-row, .test-row label { display: flex; align-items: center; gap: 10px; min-width: 0; }
.filters { flex: none; }
.filters label { flex: 1; color: #526575; }
.filters input { min-width: 0; flex: 1; outline: none; }
.filters button { min-height: 36px; color: #00675e; font-size: 13px; font-weight: 600; cursor: pointer; }
.filters label, .test-row input[type=text], textarea, .test-list {
  background: white; border: 1px solid #c7d6dc; border-radius: 8px;
}
.filters label, .test-row input[type=text] { padding: 0 10px; height: 36px; }
textarea { padding: 8px 12px; line-height: 1.8; min-height: 84px; resize: vertical; }
.test-list { height: min(340px, 42dvh); min-height: 100px; overflow: auto; overscroll-behavior: contain; }
.test-row { padding: 0 12px; }
.test-row + .test-row { border-top: 1px solid #e7edef; }
.test-row:has(:checked) { background: #eef9f6; }
.test-row label { flex: 1; padding: 9px 0; min-height: 44px; cursor: pointer; overflow-wrap: anywhere; }
.test-row input[type=checkbox] { flex: none; width: 16px; height: 16px; accent-color: #08766a; }
.test-row small { font-size: 12px; color: #526575; }
.test-row input[type=text] { min-width: 0; width: 45%; margin-block: 4px; }
.manage-tests [aria-invalid=true] { border-color: #b42318; }
.manage-tests p, .hint { color: #475569; font-size: 13px; overflow-wrap: anywhere; }
.empty { padding: 32px 12px; text-align: center; }
footer { justify-content: flex-end; }
footer span { margin-right: auto; color: #075e56; font-weight: 600; font-size: 13px; }
.danger { background: #b42318; color: white; }
.danger:hover { background: #991b1b; }
@media (max-width: 700px) {
  .test-actions { width: 100%; gap: 6px; }
  .test-actions button { flex: 1; padding-inline: 4px; }
  .test-actions button :deep(svg) { display: none; }
}
@media (max-width: 520px) {
  .test-row { flex-direction: column; align-items: stretch; gap: 0; }
  .test-row input[type=text] { width: auto; margin: 0 0 9px 26px; }
}
</style>
