<script setup lang="ts">
import { computed, markRaw, nextTick, onBeforeUnmount, reactive, ref, shallowRef } from 'vue'
import { isAxiosError } from 'axios'
import { Check, FileSpreadsheet, History, Save, Sheet, Trash2 } from '@lucide/vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { getApiErrorMessage } from '@/lib/http'
import { importFactoryScheduleFile, previewScheduleFile, type SchedulePreview, type ScheduleSheetPreview, type ScheduleFileImportResult } from '@/api/shippingMail'
import { buildScheduleMapping, initialScheduleChoices, reuseScheduleMapping, savedSheets, scheduleFields, scheduleMappingStore, type SavedScheduleMapping } from './scheduleMappings'
import ShippingScheduleHistory from './ShippingScheduleHistory.vue'

const props = defineProps<{ factoryId: string; factoryLabel: string; userId: string; disabled: boolean }>()
const emit = defineEmits<{
  imported: [result: ScheduleFileImportResult]
  deleted: [count: number]
  'template-import': [file: File, password: string]
}>()
const open = ref(false)
const history = ref(false)
const uploading = ref(false)
const deleting = ref(false)
const busy = computed(() => uploading.value || deleting.value)
const reading = ref(false)
const file = shallowRef<File>()
const input = ref<HTMLInputElement>()
const password = ref('')
const needPassword = ref(false)
const passwordInput = ref<HTMLInputElement>()
interface SheetDraft {
  preview: ScheduleSheetPreview
  header: number
  choices: Record<string, number>
  unresolved: string[]
}
const sheets = shallowRef<SchedulePreview['sheets']>([])
const available = computed(() => sheets.value.filter(s => !s.reason).map(s => s.name))
const drafts = reactive(new Map<string, SheetDraft>())
const included = ref(new Set<string>())
const ordered = computed(() => available.value.filter(name => included.value.has(name)))
const activeSheet = ref('')
const previewPicker = ref<HTMLSelectElement>()
const draft = computed(() => drafts.get(activeSheet.value))
const preview = computed(() => draft.value?.preview)
const sourceColumns = computed(() => new Map(preview.value?.columns.map(column => [column.index, column])))
const choices = computed(() => draft.value?.choices ?? {})
const unresolved = computed(() => draft.value?.unresolved ?? [])
const header = computed({
  get: () => draft.value?.header ?? 1,
  set: value => { if (draft.value) draft.value.header = value },
})
const mappingName = ref('')
const saved = shallowRef<SavedScheduleMapping[]>([])
const selectedName = ref('')
const selected = computed(() => saved.value.find(rule => rule.name === selectedName.value))
const pending = ref<'save' | 'remove' | 'template' | ''>('')
const allowTemplate = ref(false)
const error = ref('')
const note = ref('')
const fields = scheduleFields(props.factoryId)
const storage = scheduleMappingStore(props.userId, props.factoryId)
const generation = getAuthenticationGeneration()
const current = () => active && generation === getAuthenticationGeneration()
let active = true
let request = 0
let launcher: HTMLElement | null = null
function focusLauncher() { launcher?.focus() }
onBeforeUnmount(() => { active = false; request++ })
const entries = computed(() => ordered.value.map(name => {
  const page = drafts.get(name)!
  const mapping = buildScheduleMapping(page.preview, page.choices)
  const valid = !page.preview.issue && page.header === page.preview.header_row && !page.unresolved.length &&
    !!mapping.columns.code && (!!mapping.columns.contract || (props.factoryId !== 'huakang-a' && !!mapping.columns.so))
  return { mapping, preview: page.preview, valid }
}))
const incomplete = computed(() => entries.value.filter(item => !item.valid).map(item => item.mapping.sheet))
const mapped = computed(() => entries.value.find(item => item.mapping.sheet === activeSheet.value)?.mapping)
const ready = computed(() => !props.disabled && !reading.value && !busy.value && !needPassword.value)
const canImport = computed(() => ready.value && !pending.value && entries.value.length > 0 && !incomplete.value.length)

function resetSheets() {
  sheets.value = []
  activeSheet.value = ''
  drafts.clear()
  included.value.clear()
}
function launch(trigger: EventTarget | null, records: boolean, picked?: File) {
  if (!current() || props.disabled || open.value) return
  launcher = trigger as HTMLElement
  open.value = true
  history.value = records
  allowTemplate.value = !!picked
  if (picked) selectWorkbook(picked)
  try {
    saved.value = storage.list()
  } catch {
    error.value = '无法读取本机映射，请检查浏览器存储设置。仍可手动选择列。'
  }
}

// The toolbar picker and the dialog both preview first. Only an explicit
// template confirmation may bypass the user's sheet and column selections.
function previewWorkbook(picked: File, trigger: HTMLButtonElement) {
  launch(trigger, false, picked)
}
defineExpose({ previewWorkbook })

function confirmTemplate() {
  if (!current() || !ready.value || !file.value || !allowTemplate.value || pending.value !== 'template') return
  emit('template-import', file.value, password.value)
  close()
}

function clearFile() {
  request++
  file.value = undefined
  resetSheets()
  needPassword.value = reading.value = false
  password.value = error.value = note.value = ''
}
function close() {
  if (busy.value) return
  clearFile()
  open.value = false
  selectedName.value = mappingName.value = pending.value = ''
}

function readFile(event: Event) {
  const picker = event.target as HTMLInputElement
  const picked = picker.files?.[0]
  picker.value = ''
  if (picked) selectWorkbook(picked)
}

function pasteWorkbook(event: ClipboardEvent) {
  // Only accept a workbook on the upload screen. Never replace a mapping in progress.
  if (!open.value || history.value || sheets.value.length || needPassword.value || reading.value ||
      busy.value || pending.value || props.disabled || !current() || event.defaultPrevented) return
  if (event.target instanceof Element && event.target.closest('input, textarea, [contenteditable="true"]')) return
  event.preventDefault()
  const data = event.clipboardData
  const files = Array.from(data?.files ?? [])
  if (!files.length) {
    for (const item of Array.from(data?.items ?? [])) {
      const pasted = item.kind === 'file' && item.getAsFile()
      if (pasted) files.push(pasted)
    }
  }
  if (files.length !== 1) {
    error.value = files.length ? '一次只能粘贴一个 Excel 文件，文件内可多选工作表。'
      : '未收到 Excel 文件。请在文件夹中复制文件后粘贴，或点击选择文件。'
    return
  }
  selectWorkbook(files[0]!)
}

function selectWorkbook(picked: File) {
  if (!current() || props.disabled || busy.value || pending.value) return
  clearFile()
  if (!/\.(xlsx|xlsm|xls)$/i.test(picked.name)) {
    error.value = '请选择或粘贴 Excel 文件（xlsx、xlsm、xls）。'
    return
  }
  if (picked.size > 20 * 1024 * 1024) {
    error.value = 'Excel 文件超过 20 MB，请精简后重试。'
    return
  }
  file.value = picked
  void inspect()
}

function onError(err: unknown) {
  const code = isAxiosError(err) ? err.response?.data?.detail?.code : ''
  if (code === 'PASSWORD_REQUIRED' || code === 'INVALID_PASSWORD') {
    needPassword.value = true
    password.value = ''
    void nextTick(() => passwordInput.value?.focus())
    if (code === 'PASSWORD_REQUIRED') return
  }
  error.value = getApiErrorMessage(err)
}

async function inspect(target = '', row = 0) {
  if (!file.value || !current() || busy.value) return
  const id = ++request
  const rules = selected.value ? savedSheets(selected.value) : []
  const byName = new Map(rules.map(rule => [rule.sheet, rule]))
  const headers = !target && rules.length ? Object.fromEntries(rules.map(rule => [rule.sheet, rule.header_row])) : undefined
  if (!target) resetSheets()
  reading.value = true
  error.value = note.value = ''
  try {
    const data = await previewScheduleFile(props.factoryId, file.value, password.value, target, row, headers)
    if (id !== request || !current()) return
    needPassword.value = false
    const pages = new Map([data, ...(data.others ?? [])].map(page => [page.sheet, page]))
    const allowed = data.sheets.filter(s => !s.reason).map(s => s.name)
    if (!allowed.includes(data.sheet) || (target && (target !== data.sheet || row !== data.header_row)) ||
        (!target && allowed.some(name => !pages.has(name)))) {
      error.value = '工作表与选择不一致，请重新读取文件。'
      return
    }
    for (const name of target ? [target] : allowed) {
      const page = pages.get(name)!
      const rule = byName.get(name)
      const reused = rule && reuseScheduleMapping(rule, page)
      drafts.set(name, {
        preview: markRaw(page), header: page.header_row,
        choices: reused?.choices ?? initialScheduleChoices(page, props.factoryId), unresolved: reused?.missing ?? [],
      })
    }
    if (target) return
    sheets.value = data.sheets
    const missing = rules.filter(rule => !allowed.includes(rule.sheet))
    if (missing.length) {
      error.value = '映射中的「' + missing.map(rule => rule.sheet).join('、') + '」不可用，请重新勾选要导入的工作表。'
      return
    }
    included.value = new Set(rules.length ? byName.keys() : [data.sheet])
    activeSheet.value = rules[0]?.sheet ?? data.sheet
  } catch (err) {
    if (id === request && current()) onError(err)
  } finally {
    if (id === request) reading.value = false
  }
}

function applySaved() {
  mappingName.value = selectedName.value
  pending.value = ''
  if (file.value) void inspect()
}

function setIncluded(names: string[], focus: string) {
  if (busy.value || pending.value || reading.value) return
  error.value = note.value = ''
  included.value = new Set(names)
  activeSheet.value = included.value.has(focus) ? focus : ordered.value[0] ?? ''
}

function toggleSheet(name: string) {
  if (!available.value.includes(name)) return
  if (included.value.has(name)) setIncluded(ordered.value.filter(item => item !== name), activeSheet.value)
  else setIncluded([...ordered.value, name], name)
}

function showIncomplete() {
  const name = incomplete.value[0]
  if (!name) return
  activeSheet.value = name
  previewPicker.value?.focus()
}

function updateColumn(key: string, index: number) {
  if (!draft.value) return
  draft.value.choices[key] = index
  draft.value.unresolved = unresolved.value.filter(field => field !== key)
}

function refreshHeader() {
  if (preview.value && Number.isInteger(header.value) && header.value >= 1 && header.value <= 200 &&
      header.value !== preview.value.header_row) void inspect(activeSheet.value, header.value)
}
function saveOrRemove(action: 'save' | 'remove') {
  if (!current() || busy.value || reading.value) return
  const name = action === 'save' ? mappingName.value.trim() : selectedName.value
  if (!name || (action === 'save' && (!mapped.value || !canImport.value) && pending.value !== 'save')) return
  const removing = action === 'remove'
  error.value = note.value = ''
  try {
    if (pending.value !== action && (removing || storage.list().some(r => r.name === name))) {
      pending.value = action
      return
    }
    const [first, ...extra] = entries.value
    saved.value = removing ? storage.replace(name) : storage.replace(name, first!.mapping, first!.preview, extra)
    pending.value = ''
    selectedName.value = mappingName.value = removing ? '' : name
    note.value = removing ? '已删除映射，排期数据保留。' : '已保存映射「' + name + '」。'
  } catch {
    pending.value = ''
    error.value = '无法更新映射，请检查浏览器存储权限和剩余空间。'
  }
}

async function submit() {
  if (!current() || !file.value || !mapped.value || !canImport.value) return
  uploading.value = true
  error.value = note.value = ''
  try {
    const rules = entries.value.map(item => item.mapping)
    const result = await importFactoryScheduleFile(props.factoryId, file.value, password.value,
      rules.length === 1 ? rules[0]! : rules)
    if (!current()) return
    emit('imported', result)
    uploading.value = false
    close()
  } catch (err) {
    if (current()) onError(err)
  } finally {
    uploading.value = false
  }
}
</script>

<template>
  <div class="inline-flex items-center gap-1.5 text-xs">
    <button type="button" class="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-800 px-2.5 font-semibold text-white hover:bg-emerald-900"
      :disabled="disabled" @click="launch($event.currentTarget, false)"><Sheet class="size-3.5" />自定义导入</button>
    <button type="button" class="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 font-medium text-slate-700 hover:border-emerald-400"
      :disabled="disabled" @click="launch($event.currentTarget, true)"><History class="size-3.5" />导入记录</button>
  </div>
  <Dialog :open="open" @update:open="!$event && close()">
    <DialogContent :show-close-button="!busy" class="max-w-[960px] gap-0 bg-white p-0 text-slate-900 sm:rounded-2xl"
      :class="history || sheets.length ? 'h-[min(740px,92dvh)]' : 'h-fit'"
      @close-auto-focus.prevent="focusLauncher" @interact-outside.prevent @paste="pasteWorkbook">
      <header class="border-b border-slate-200 px-5 pt-4">
        <div class="flex flex-wrap items-center gap-x-3 gap-y-1 pr-9">
          <DialogTitle class="text-base font-semibold">排期导入</DialogTitle>
          <span class="rounded-md bg-emerald-50 px-2 py-1 text-xs font-semibold text-emerald-900">{{ factoryLabel }}</span>
          <DialogDescription class="text-xs text-slate-600">仅操作当前厂区的工厂货期排单，源文件保持不变。</DialogDescription>
        </div>
        <div class="mt-2 flex gap-5 text-[13px] font-semibold">
          <button v-for="tab in [false, true]" :key="String(tab)" type="button" class="border-b-2 py-2.5"
            :class="history === tab ? 'border-emerald-700 text-emerald-800' : 'border-transparent text-slate-600'"
            :aria-pressed="history === tab" :disabled="busy || reading || !!pending" @click="history = tab">{{ tab ? '导入记录' : '选表与字段映射' }}</button>
        </div>
      </header>
      <ShippingScheduleHistory v-if="history" :factory-id="factoryId" :factory-label="factoryLabel" @deleting="deleting = $event" @deleted="emit('deleted', $event)" />
      <template v-else>
        <div class="min-h-0 flex-1 overflow-y-auto text-xs">
          <fieldset :disabled="busy || !!pending" class="grid min-w-0 grid-cols-1 gap-3 px-5 py-4">
            <div class="flex flex-wrap items-end gap-3">
              <div class="min-w-0 flex-[1_1_270px]">
                <label class="mb-1.5 block font-medium" for="schedule-mapping">我的映射</label>
                <div class="flex gap-1">
                  <select id="schedule-mapping" v-model="selectedName" :disabled="reading" class="control min-w-0 flex-1" @change="applySaved">
                    <option value="">自动匹配列名</option>
                    <option v-for="item in saved" :key="item.name" :value="item.name">{{ item.name }} · {{ item.additional?.length ? (item.additional.length + 1) + ' 张工作表' : item.sheet }}</option>
                  </select>
                  <button v-if="selected" type="button" class="inline-flex items-center gap-1 rounded-md px-2 font-medium text-rose-800 hover:bg-rose-50"
                    :disabled="reading" @click="saveOrRemove('remove')"><Trash2 class="size-3.5" />删除映射</button>
                </div>
              </div>
              <div v-if="file" class="flex min-w-0 flex-[1_1_340px] items-center gap-2 rounded-lg bg-slate-50 px-3 py-2.5">
                <FileSpreadsheet class="size-4 shrink-0 text-emerald-700" />
                <span class="min-w-0 flex-1 truncate font-medium" :title="file.name">{{ file.name }}</span>
                <button type="button" class="font-semibold text-emerald-800" @click="input?.click()">更换文件</button>
                <button v-if="!sheets.length && !needPassword && !reading" type="button" class="font-semibold text-emerald-800" @click="inspect()">重新读取</button>
              </div>
            </div>
            <input ref="input" type="file" accept=".xlsx,.xlsm,.xls" aria-label="选择排期 Excel" class="hidden" @change="readFile">
            <button v-if="!file" type="button" aria-keyshortcuts="Control+V Meta+V" class="mt-5 flex min-h-44 flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-emerald-400 bg-emerald-50/50 p-4 text-emerald-900 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-700" @click="input?.click()">
              <FileSpreadsheet class="mb-1 size-8 text-emerald-700" />
              <span class="flex flex-wrap items-center justify-center gap-1.5 text-sm font-semibold">
                选择 Excel 文件<span class="font-normal text-slate-600">或按</span>
                <kbd class="rounded border border-emerald-200 bg-white px-1.5 py-0.5 font-sans text-xs">Ctrl+V</kbd>粘贴文件
              </span>
              <span class="text-slate-600">支持 xlsx、xlsm、xls，最大 20 MB</span>
            </button>
            <div v-if="sheets.length" role="group" aria-label="选择要导入的工作表" class="min-w-0">
              <div class="mb-1.5 flex flex-wrap items-center gap-x-3">
                <span class="font-semibold">选择工作表（可多选）</span>
                <span role="status" class="text-slate-600">已选 {{ ordered.length }} / {{ available.length }} 张</span>
                <button type="button" class="ml-auto py-1 font-semibold text-emerald-800 hover:underline"
                  :disabled="reading || ordered.length === available.length" @click="setIncluded(available, activeSheet)">全选</button>
                <button type="button" class="py-1 font-semibold text-emerald-800 hover:underline"
                  :disabled="reading || !ordered.length" @click="setIncluded([], '')">清空选择</button>
              </div>
              <div class="flex max-h-32 min-w-0 flex-wrap gap-1.5 overflow-y-auto p-0.5">
                <button v-for="sheet in sheets" :key="sheet.name" type="button"
                  :aria-pressed="included.has(sheet.name)" :disabled="!!sheet.reason || reading"
                  class="inline-flex min-h-8 max-w-full items-center gap-1.5 rounded-md border px-2.5 py-1 font-medium focus-visible:outline-2 focus-visible:outline-emerald-700"
                  :class="sheet.reason ? 'border-slate-200 bg-slate-50 text-slate-600 disabled:opacity-100' :
                    included.has(sheet.name) ? 'border-emerald-600 bg-emerald-50 text-emerald-950' : 'border-slate-300 bg-white text-slate-700 hover:border-emerald-500'"
                  @click="toggleSheet(sheet.name)">
                  <span v-if="!sheet.reason" aria-hidden="true" class="grid size-3.5 shrink-0 place-items-center rounded-[3px] border"
                    :class="included.has(sheet.name) ? 'border-emerald-700 bg-emerald-700 text-white' : 'border-slate-400'">
                    <Check v-if="included.has(sheet.name)" class="size-3" :stroke-width="3" />
                  </span>
                  <span class="break-all">{{ sheet.name }}{{ sheet.reason ? '（' + sheet.reason + '）' : '' }}</span>
                  <span v-if="incomplete.includes(sheet.name)" class="text-amber-900">待核对</span>
                </button>
              </div>
            </div>
            <div v-if="preview" class="flex flex-wrap items-end gap-3 border-t border-slate-100 pt-3">
              <label class="grid min-w-0 flex-[1_1_190px] gap-1.5 font-medium sm:max-w-sm">当前预览
                <select ref="previewPicker" v-model="activeSheet" aria-label="当前预览" class="control w-full" :disabled="reading">
                  <option v-for="name in ordered" :key="name" :value="name">{{ name }}{{ incomplete.includes(name) ? '（待核对）' : '' }}</option>
                </select>
              </label>
              <label class="grid w-24 gap-1.5 font-medium">表头行
                <input v-model.number="header" :disabled="reading" type="number" min="1" max="200" class="control"
                  @keydown.enter.prevent="($event.target as HTMLInputElement).blur()" @change="refreshHeader">
              </label>
              <span class="pb-2 text-slate-600">切换预览可分别调整每张表的字段</span>
            </div>
            <p v-if="!file" class="text-center leading-6 text-slate-600">选择文件后，勾选一张或多张工作表，再核对字段。确认导入前不会写入排期。</p>
            <p v-else-if="sheets.length && !ordered.length" class="py-6 text-center text-slate-600">请至少勾选一张工作表。</p>
            <form v-if="needPassword" class="flex flex-wrap items-center gap-2" @submit.prevent="inspect()">
              <input ref="passwordInput" v-model="password" type="password" class="control" maxlength="255" autocomplete="off" placeholder="请输入文件打开密码" aria-label="排期表打开密码" required>
              <button type="submit" :disabled="reading" class="h-9 rounded-lg bg-emerald-800 px-3 font-semibold text-white">读取工作表</button>
            </form>
          </fieldset>
          <p v-if="reading" class="px-5 py-8 text-center text-slate-600" role="status">正在读取{{ activeSheet ? '「' + activeSheet + '」' : '工作表' }}和列名…</p>
          <template v-else-if="preview">
            <p v-if="!Number.isInteger(header) || header < 1 || header > 200" class="px-5 pb-2 text-rose-800">表头行需为 1 至 200 的整数。</p>
            <p v-else-if="header !== preview.header_row" class="px-5 pb-2 text-amber-900">表头已更改，需重新读取。
              <button type="button" class="font-semibold underline" @click="refreshHeader">重新读取</button>
            </p>
            <p v-else-if="preview.issue" class="px-5 pb-2 text-amber-900" role="alert">{{ preview.issue }}</p>
            <p v-else-if="!preview.columns.length" class="px-5 pb-2 text-amber-900">该行没有识别到列名，请修改表头行或取消勾选这张表。</p>
            <div class="sticky top-0 z-10 grid grid-cols-[24%_minmax(0,1fr)] items-center gap-2 bg-emerald-50 px-3 py-2.5 font-semibold text-emerald-950 sm:grid-cols-[24%_40%_1fr] sm:px-5">
              <span>排期字段</span>
              <div class="flex min-w-0 flex-wrap items-center gap-x-2">
                <span>Excel 来源列</span>
                <span class="truncate font-normal text-emerald-800" :title="preview.sheet">{{ preview.sheet }} · 第 {{ preview.header_row }} 行</span>
              </div>
              <span class="hidden sm:block">样例值</span>
            </div>
            <fieldset class="min-w-0 divide-y divide-slate-100 px-3 sm:px-5" :disabled="busy || !!pending">
              <div v-for="[key, label] in fields" :key="key" class="grid grid-cols-[24%_minmax(0,1fr)] items-center gap-x-2 gap-y-1 py-1.5 sm:grid-cols-[24%_40%_1fr]">
                <label :for="'map-' + key" class="font-medium text-slate-800">{{ label }}<span v-if="key === 'code' || (key === 'contract' && factoryId === 'huakang-a')" class="ml-1 text-rose-700">*</span></label>
                <select :id="'map-' + key" :value="unresolved.includes(key) ? -1 : choices[key] || 0"
                  :title="sourceColumns.get(choices[key] ?? 0)?.label"
                  class="control min-w-0" :class="unresolved.includes(key) ? 'border-amber-600' : !choices[key] ? 'text-slate-500' : 'excel-heading'"
                  @change="updateColumn(key, Number(($event.target as HTMLSelectElement).value))">
                  <option v-if="unresolved.includes(key)" :value="-1" disabled>列名缺失或重复，请重选</option>
                  <option :value="0">不导入</option>
                  <option v-for="col in preview.columns" :key="col.index" :value="col.index" class="excel-heading">{{ col.letter }} · {{ col.label }}</option>
                </select>
                <span class="col-start-2 break-all pl-1 leading-5 text-slate-700 sm:col-auto"><span class="mr-1 text-slate-500 sm:hidden">样例值</span>{{ sourceColumns.get(choices[key] ?? 0)?.sample || '—' }}</span>
              </div>
            </fieldset>
          </template>
        </div>
        <footer class="border-t border-slate-200 bg-white px-5 py-3 text-xs text-slate-700">
          <p v-if="error" role="alert" class="mb-2 text-rose-800">{{ error }}</p>
          <p v-if="note" role="status" class="mb-2 font-medium text-emerald-800">{{ note }}</p>
          <div v-if="pending === 'template'" role="alert" class="flex flex-wrap items-center justify-end gap-3">
            <span class="mr-auto leading-5">原模板会自动选择工作表和字段，忽略上方的勾选和映射。{{ factoryId === 'huaxing' ? '同时将「尺码」页的有效明细填入华兴货号映射。' : '' }}</span>
            <button type="button" class="h-9 px-3" @click="pending = ''">返回自定义</button>
            <button type="button" class="h-9 rounded-lg bg-emerald-800 px-3 font-semibold text-white" :disabled="!ready" @click="confirmTemplate">确认按原模板导入</button>
          </div>
          <div v-else-if="pending" role="alert" class="flex flex-wrap items-center justify-end gap-3">
            <span class="mr-auto break-words">{{ pending === 'remove' ? '删除映射「' + selectedName + '」？已导入的排期保留。' : '覆盖已有映射「' + mappingName.trim() + '」？' }}</span>
            <button type="button" class="h-9 px-3" @click="pending = ''">取消</button>
            <button type="button" class="h-9 rounded-lg bg-rose-700 px-3 font-semibold text-white" @click="saveOrRemove(pending)">{{ pending === 'remove' ? '确认删除映射' : '确认覆盖' }}</button>
          </div>
          <template v-else>
            <p v-if="factoryId === 'huaxing' && allowTemplate && file" class="mb-2 text-emerald-900">如需同时收录「尺码」页，请点「改用原模板」。</p>
            <p v-if="unresolved.length" role="alert" class="mb-2 text-amber-900">请核对 {{ unresolved.length }} 个缺失或重名的来源列，可选择「不导入」。</p>
            <p v-if="preview" class="mb-2 break-words leading-5" role="status">
              <strong class="text-emerald-900">将 {{ ordered.length }} 张工作表导入{{ factoryLabel }}</strong>
              <button v-if="incomplete.length" type="button" class="ml-2 font-semibold text-amber-900 underline" :disabled="reading || busy"
                @click="showIncomplete">{{ incomplete.length }} 张待核对</button>
              · 「{{ preview.sheet }}」已对应 {{ Object.keys(mapped?.columns ?? {}).length }} 项 · 必选备案号和{{ factoryId === 'huakang-a' ? '合同号' : '合同号或销售订单号' }}
            </p>
            <div class="flex flex-wrap items-center gap-2">
              <template v-if="preview">
                <input v-model="mappingName" class="control min-w-0 flex-[1_1_150px] sm:max-w-56" aria-label="映射名称" placeholder="输入映射名称" maxlength="60" :disabled="busy">
                <button type="button" :disabled="!mappingName.trim() || !canImport" class="inline-flex h-9 items-center gap-1 rounded-lg border border-emerald-300 px-3 font-semibold text-emerald-800" @click="saveOrRemove('save')">
                  <Save class="size-3.5" />保存映射
                </button>
              </template>
              <span class="text-slate-600">映射仅保存在本浏览器的当前账号和厂区</span>
              <button v-if="allowTemplate && file" type="button" class="ml-auto h-9 rounded-lg border border-slate-300 px-3 font-semibold text-slate-700"
                :disabled="!ready" @click="pending = 'template'">改用原模板</button>
              <button type="button" class="h-9 rounded-lg bg-emerald-800 px-4 font-semibold text-white" :class="{ 'ml-auto': !allowTemplate || !file }" :disabled="!canImport" @click="submit">
                {{ uploading ? '正在导入…' : ordered.length > 1 ? '确认导入 ' + ordered.length + ' 张' : '确认导入' }}
              </button>
            </div>
          </template>
        </footer>
      </template>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
.control { min-width: 0; height: 2.125rem; border: 1px solid #cbd5e1; border-radius: .5rem; padding: 0 .5rem; background: white; }
.control:focus-visible { outline: 2px solid #047857; outline-offset: 1px; }
.excel-heading { font-family: SimSun, '宋体', 'Songti SC', serif; font-size: 11pt; font-weight: 700; color: #000; }
@media (width < 40rem) {
  select.excel-heading { padding-inline: .25rem 0; }
}
option:not(.excel-heading) { font: 400 12px sans-serif; color: #475569; }
button:disabled { opacity: .5; cursor: not-allowed; }
</style>
