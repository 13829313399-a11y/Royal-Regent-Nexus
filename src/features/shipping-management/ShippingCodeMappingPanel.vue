<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Download, Info, Plus, RefreshCw, RotateCcw, Search, Trash2, Upload } from '@lucide/vue'
import { exportCodeMappingRows, fetchMappingYear, importCodeMappingFile } from '@/api/shippingMail'

import { isShippingFactory, shippingFactoryProfiles } from './contracts'
import { downloadBlob } from './downloadBlob'
import ShippingMappingPreview from './ShippingMappingPreview.vue'
import { customMappingKey, deletedMappingKey, loadCustomRows, loadDeletedKeys, loadGeneratedMappingRows, legacyRowKey, rowKey, yearOptions, type CodeRow } from './shippingCodeMappings'

const props = defineProps<{ factoryId: string }>()
const emit = defineEmits<{ notify: [message: string] }>()

const factoryName = computed(() => isShippingFactory(props.factoryId) ? shippingFactoryProfiles[props.factoryId].label : props.factoryId)
const rows = ref<CodeRow[]>([])
const keyword = ref('')
const appliedKeyword = ref('')
const activeCustomer = ref<string>('全部')
const page = ref(1)
const pageSize = 50
const selectedKeys = ref<string[]>([])
const viewedRow = ref<CodeRow | null>(null)
const deletedKeys = ref<Set<string>>(new Set(loadDeletedKeys(props.factoryId)))
const fileInput = ref<HTMLInputElement | null>(null)
const importingFile = ref(false)
const CUSTOM_KEY = customMappingKey(props.factoryId)

const customRows = ref<CodeRow[]>(loadCustomRows(props.factoryId))

function storeMappingData(key: string, records: CodeRow[] | string[]) {
  try {
    window.localStorage.setItem(key, JSON.stringify(records))
  } catch {
    emit('notify', `${factoryName.value}的货号映射保存失败，请检查浏览器存储空间或权限后重试。`)
    return false
  }
  window.dispatchEvent(new StorageEvent('storage', { key }))
  return true
}
const customers = computed(() => ['全部', ...new Set(rows.value.map((row) => row.customer).filter(Boolean))])

const filteredRows = computed(() => {
  const search = appliedKeyword.value.trim().toLowerCase()
  return rows.value.filter((row) => {
    if (activeCustomer.value !== '全部' && row.customer !== activeCustomer.value) return false
    if (!search) return true
    return [
      row.code,
      row.name,
      row.contractNo,
      row.transport,
      row.plate,
      row.trip,
      row.containerType,
      row.containerNo,
      row.sealNo,
    ].some((field) => String(field || '').toLowerCase().includes(search))
  })
})

const pageCount = computed(() => Math.max(1, Math.ceil(filteredRows.value.length / pageSize)))
const pagedRows = computed(() => filteredRows.value.slice((page.value - 1) * pageSize, page.value * pageSize))

watch([appliedKeyword, activeCustomer], () => { page.value = 1 })

const statusDot: Record<CodeRow['tone'], string> = {
  blue: 'bg-blue-500',
  orange: 'bg-amber-500',
  red: 'bg-rose-500',
}

const selectedYear = ref('2026')
const generatedRows = ref<CodeRow[]>([])
const importedRows = ref<CodeRow[]>([])
const loadingYear = ref(false)
const loadingGenerated = ref(true)
const loading = computed(() => loadingYear.value || loadingGenerated.value)
const registrationReady = ref(false)
const loadError = ref('')
const yearCache = new Map<string, CodeRow[]>()

function modeLabel(row: CodeRow) {
  const mode = String(row.mode || row.containerMode || '-').trim()
  const customer = String(row.customer || '').trim()
  if (customer && customer !== '-' && mode.startsWith(customer)) {
    return mode.slice(customer.length).replace(/^出/, '').trim() || '-'
  }
  return mode || '-'
}

const allPageSelected = computed(() => pagedRows.value.length > 0 && pagedRows.value.every((row) => selectedKeys.value.includes(rowKey(row))))
const somePageSelected = computed(() => pagedRows.value.some((row) => selectedKeys.value.includes(rowKey(row))))

function toggleRow(row: CodeRow) {
  const key = rowKey(row)
  selectedKeys.value = selectedKeys.value.includes(key) ? selectedKeys.value.filter((item) => item !== key) : [...selectedKeys.value, key]
}

function togglePage() {
  const keys = pagedRows.value.map(rowKey)
  if (allPageSelected.value) {
    selectedKeys.value = selectedKeys.value.filter((key) => !keys.includes(key))
  } else {
    selectedKeys.value = [...new Set([...selectedKeys.value, ...keys])]
  }
}

function deleteRows(keys: string[]) {
  if (!keys.length) return
  const removing = new Set(keys)
  const deleted = new Set([...loadDeletedKeys(props.factoryId), ...keys])
  if (!storeMappingData(deletedMappingKey(props.factoryId), [...deleted])) return
  const kept = customRows.value.filter(row => !removing.has(rowKey(row)))
  if (kept.length < customRows.value.length) storeMappingData(CUSTOM_KEY, kept)
  selectedKeys.value = selectedKeys.value.filter((key) => !removing.has(key))
  page.value = Math.min(page.value, pageCount.value)
  emit('notify', `已删除 ${keys.length} 条货号映射`)
}

function deleteSelected() {
  deleteRows(selectedKeys.value)
}

function mergeRows() {
  if (!registrationReady.value) {
    rows.value = []
    return
  }
  const seen = new Set<string>()
  const combined = [...generatedRows.value, ...importedRows.value, ...customRows.value]
  rows.value = combined.filter((row) => {
    const key = rowKey(row)
    if (deletedKeys.value.has(key) || deletedKeys.value.has(legacyRowKey(row))) return false
    if (seen.has(key)) return false
    seen.add(key)
    return true
  }).map((row) => ({ ...row, category: row.category && row.category !== '-' ? row.category : '塑胶' }))
  page.value = 1
}

async function importMappingFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  importingFile.value = true
  try {
    const result = await importCodeMappingFile(props.factoryId, file)
    const imported = result.rows as CodeRow[]
    if (!storeMappingData(CUSTOM_KEY, [...imported, ...loadCustomRows(props.factoryId)])) return
    emit('notify', `${file.name} 已识别导入 ${result.count} 条货号映射。`)
  } catch (error) {
    emit('notify', `文件识别失败：${String(error)}`)
  } finally {
    importingFile.value = false
  }
}

async function loadYear(year: string) {
  loadError.value = ''
  const cached = yearCache.get(year)
  if (cached) {
    registrationReady.value = true
    importedRows.value = cached
    mergeRows()
    return
  }
  registrationReady.value = false
  rows.value = []
  loadingYear.value = true
  try {
    const data = await fetchMappingYear(props.factoryId, year)
    yearCache.set(year, data)
    registrationReady.value = true
    importedRows.value = data
    mergeRows()
  } catch (error) {
    importedRows.value = []
    mergeRows()
    loadError.value = `读取${factoryName.value} ${year} 年出货登记失败，请刷新重试。`
    emit('notify', `${loadError.value} ${String(error)}`)
  } finally {
    loadingYear.value = false
  }
}

async function changeYear() {
  selectedKeys.value = []
  await loadYear(selectedYear.value)
}

async function loadGeneratedRows() {
  loadingGenerated.value = true
  try {
    generatedRows.value = await loadGeneratedMappingRows(props.factoryId)
    mergeRows()
  } finally {
    loadingGenerated.value = false
  }
}

async function loadMappings() {
  yearCache.delete(selectedYear.value)
  try {
    await Promise.all([loadGeneratedRows(), loadYear(selectedYear.value)])
  } catch (error) {
    emit('notify', `货号映射自动导入失败：${String(error)}`)
  }
}

function onRowsStored(event: StorageEvent) {
  if (event.key !== CUSTOM_KEY && event.key !== deletedMappingKey(props.factoryId)) return
  customRows.value = loadCustomRows(props.factoryId)
  deletedKeys.value = new Set(loadDeletedKeys(props.factoryId))
  mergeRows()
}

onMounted(() => {
  window.addEventListener('storage', onRowsStored)
  void loadMappings()
})
onBeforeUnmount(() => window.removeEventListener('storage', onRowsStored))

const showExport = ref(false)
const exportPreview = ref<{ filename: string; rows: CodeRow[] } | null>(null)
const exportYear = ref('')
const exportMonth = ref('')
const exportDay = ref('')
const exportYears = computed(() => ['2026', '2025', '2024', '2023', '2022', '2021', '2020'])
const showAdd = ref(false)
const addForm = reactive({
  code: '', name: '', customer: '', perCarton: '', category: '塑胶',
  gross: '', net: '', volume: '', port: '盐田', note: '',
})
const addSaving = ref(false)

const showEdit = ref(false)
const editingRow = ref<CodeRow | null>(null)
const editForm = reactive({
  code: '', name: '', customer: '', perCarton: '', category: '',
  gross: '', net: '', volume: '', port: '', note: '',
})

function openAdd() {
  Object.assign(addForm, { code: '', name: '', customer: '', perCarton: '', category: '塑胶', gross: '', net: '', volume: '', port: '盐田', note: '' })
  showAdd.value = true
}

function saveAdd() {
  const code = addForm.code.trim()
  if (!code) {
    emit('notify', '请填写货号')
    return
  }
  addSaving.value = true
  try {
    const row: CodeRow = {
      code,
      name: addForm.name.trim() || '-',
      perCarton: addForm.perCarton.trim() || '-',
      category: addForm.category.trim() || '塑胶',
      note: addForm.note.trim() || '-',
      gross: addForm.gross.trim() || '-',
      net: addForm.net.trim() || '-',
      volume: addForm.volume.trim() || '-',
      source: '手工',
      customer: addForm.customer.trim() || '-',
      date: new Date().toISOString().slice(0, 10),
      port: addForm.port.trim() || '盐田',
      status: '已同步',
      tone: 'blue',
    }
    if (!storeMappingData(CUSTOM_KEY, [row, ...loadCustomRows(props.factoryId)])) return
    showAdd.value = false
    emit('notify', `已新增货号映射 ${code}`)
  } finally {
    addSaving.value = false
  }
}

function openExport() {
  const today = new Date()
  exportYear.value = String(today.getFullYear())
  exportMonth.value = ''
  exportDay.value = ''
  showExport.value = true
}

async function exportRows() {
  const prefix = exportYear.value
    ? `${exportYear.value}${exportMonth.value ? `-${exportMonth.value.padStart(2, '0')}` : ''}${exportDay.value ? `-${exportDay.value.padStart(2, '0')}` : ''}`
    : ''
  const sourceRows = prefix ? filteredRows.value.filter((row) => String(row.date || '').startsWith(prefix)) : filteredRows.value
  try {
    const { blob, filename } = await exportCodeMappingRows(props.factoryId, prefix, sourceRows as unknown as Array<Record<string, unknown>>)
    const saved = await downloadBlob(blob, filename)
    showExport.value = false
    exportPreview.value = { filename, rows: [...sourceRows] }
    emit('notify', saved)
  } catch (error) {
    emit('notify', `导出失败：${String(error)}`)
  }
}
function openEdit(row: CodeRow) {
  editingRow.value = row
  Object.assign(editForm, {
    code: row.code,
    name: row.name === '-' ? '' : row.name,
    customer: row.customer === '-' ? '' : row.customer,
    perCarton: row.perCarton === '-' ? '' : row.perCarton,
    category: row.category === '-' ? '' : row.category,
    gross: row.gross === '-' ? '' : row.gross,
    net: row.net === '-' ? '' : row.net,
    volume: row.volume === '-' ? '' : row.volume,
    port: row.port === '-' ? '' : (row.port || ''),
    note: row.note === '-' ? '' : row.note,
  })
  showEdit.value = true
}

function saveEdit() {
  const original = editingRow.value
  const code = editForm.code.trim()
  if (!original) return
  if (!code) {
    emit('notify', '请填写货号')
    return
  }
  const edited: CodeRow = {
    ...original,
    code,
    name: editForm.name.trim() || '-',
    perCarton: editForm.perCarton.trim() || '-',
    category: editForm.category.trim() || '塑胶',
    note: editForm.note.trim() || '-',
    gross: editForm.gross.trim() || '-',
    net: editForm.net.trim() || '-',
    volume: editForm.volume.trim() || '-',
    customer: editForm.customer.trim() || '-',
    port: editForm.port.trim() || '-',
    status: '已同步',
    tone: 'blue',
  }
  const custom = loadCustomRows(props.factoryId)
  const originalKey = rowKey(original)
  const customIndex = custom.findIndex(row => rowKey(row) === originalKey)
  if (customIndex >= 0) {
    custom[customIndex] = edited
  } else {
    const deleted = new Set([...loadDeletedKeys(props.factoryId), originalKey, legacyRowKey(original)])
    if (!storeMappingData(deletedMappingKey(props.factoryId), [...deleted])) return
    custom.unshift(edited)
  }
  if (!storeMappingData(CUSTOM_KEY, custom)) return
  customRows.value = loadCustomRows(props.factoryId)
  deletedKeys.value = new Set(loadDeletedKeys(props.factoryId))
  mergeRows()
  showEdit.value = false
  emit('notify', `已更新货号映射 ${code}`)
}

function applySearch() {
  appliedKeyword.value = keyword.value
  page.value = 1
}

function reset() {
  keyword.value = ''
  appliedKeyword.value = ''
  activeCustomer.value = '全部'
  selectedKeys.value = []
  page.value = 1
}
</script>

<template>
  <section class="space-y-3" aria-label="货号映射管理">
    <div class="rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/50 p-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex min-w-0 items-center gap-2">
          <h2 class="text-[16px] font-bold tracking-[-0.02em] text-emerald-950">{{ factoryName }} · 货号映射管理</h2>
          <span class="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-emerald-900">{{ rows.length }}</span>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <label class="relative">
            <span class="sr-only">搜索货号、柜号或车牌</span>
            <Search class="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-emerald-700/50" aria-hidden="true" />
            <input
              v-model="keyword"
              type="search"
              aria-label="搜索合同号或备案货号"
              placeholder="搜索备案货号 / 柜号 / 车牌"
              class="h-8 w-[220px] rounded-lg border border-emerald-100 bg-white pl-8 pr-2.5 text-[12px] text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-emerald-500 focus:ring-3 focus:ring-emerald-500/15"
              @keydown.enter="applySearch"
            >
          </label>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-800 px-3 text-[12px] font-semibold text-white shadow-sm transition hover:bg-emerald-900"
            @click="applySearch"
          >
            <Search class="size-3.5" aria-hidden="true" />搜索
          </button>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-900 transition hover:bg-emerald-50"
            :disabled="loading"
            @click="loadMappings"
          >
            <RefreshCw class="size-3.5" aria-hidden="true" />刷新
          </button>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-900 transition hover:bg-emerald-50 disabled:opacity-60"
            :disabled="importingFile || !registrationReady"
            @click="fileInput?.click()"
          >
            <Upload class="size-3.5" aria-hidden="true" />{{ importingFile ? '识别中…' : '导入文件' }}
          </button>
          <input ref="fileInput" type="file" accept=".xlsx,.xls" class="hidden" @change="importMappingFile">
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-900 transition hover:bg-emerald-50"
            @click="reset"
          >
            <RotateCcw class="size-3.5" aria-hidden="true" />重置
          </button>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-rose-200 bg-white px-3 text-[12px] font-semibold text-rose-600 transition hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-40"
            :disabled="!selectedKeys.length"
            @click="deleteSelected"
          >
            <Trash2 class="size-3.5" aria-hidden="true" />删除选中{{ selectedKeys.length ? `（${selectedKeys.length}）` : '' }}
          </button>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-900 transition hover:bg-emerald-50"
            :disabled="!registrationReady"
            @click="openExport"
          >
            <Download class="size-3.5" aria-hidden="true" />导出
          </button>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white shadow-sm transition hover:bg-emerald-800"
            :disabled="!registrationReady"
            @click="openAdd"
          >
            <Plus class="size-3.5" aria-hidden="true" />新增
          </button>
        </div>
      </div>

      <div class="mt-3 flex flex-wrap items-center gap-3">
        <label class="flex items-center gap-1.5 text-[11px] text-slate-500">年份
          <select v-model="selectedYear" class="h-7 rounded-lg border border-emerald-200 bg-white px-2 text-[11px] font-medium text-emerald-900" :disabled="loadingYear" @change="changeYear">
            <option v-for="year in yearOptions" :key="year" :value="year">{{ year }}</option>
          </select>
        </label>
        <span v-if="loading" class="text-[11px] text-emerald-700">读取中…</span>
        <span class="text-[11px] text-slate-500">客户筛选：</span>
        <button
          v-for="customer in customers"
          :key="customer"
          type="button"
          class="rounded-full px-2.5 py-1 text-[11px] font-medium transition"
          :class="activeCustomer === customer ? 'bg-emerald-900 text-white' : 'border border-emerald-100 bg-white text-slate-600 hover:border-emerald-200 hover:text-emerald-900'"
          @click="activeCustomer = customer; page = 1"
        >
          {{ customer }}
        </button>
      </div>
    </div>

    <p class="flex items-start gap-2 rounded-lg border border-emerald-100 bg-emerald-50/70 px-3 py-2 text-[11px] leading-5 text-emerald-900/80">
      <Info class="mt-0.5 size-3.5 shrink-0 text-emerald-700" aria-hidden="true" />
      多规格匹配规则：备案货号相同、货名相同、每箱个数不同 → 视为独立记录，分行展示，导出时各自对应正确重量。
    </p>

    <div class="overflow-hidden rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/40">
      <div class="max-h-[68vh] overflow-auto">
        <table class="w-full min-w-[1360px] border-collapse text-left text-[11px]">
          <thead class="sticky top-0 z-10 bg-emerald-50/95 text-[11px] font-semibold text-emerald-900/75 backdrop-blur-sm">
            <tr>
              <th scope="col" class="w-9 px-2 py-2 text-center">
                <input type="checkbox" aria-label="全选当前页" :checked="allPageSelected" :indeterminate="somePageSelected && !allPageSelected" @change="togglePage">
              </th>
              <th scope="col" class="whitespace-nowrap px-2 py-2">备案货号</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">箱数</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">每箱个数</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2">玩具类别</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">每箱毛重（kg）</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">每箱净重（kg）</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">体积</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2">来源</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2">国家</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2">客户</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-center">表格</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-emerald-50/80">
            <tr v-for="row in pagedRows" :key="rowKey(row)" class="bg-white/70 hover:bg-emerald-50/50" :class="selectedKeys.includes(rowKey(row)) ? 'bg-emerald-50/70' : ''">
              <td class="px-2 py-2 text-center">
                <input type="checkbox" :aria-label="`选择 ${row.code}`" :checked="selectedKeys.includes(rowKey(row))" @change="toggleRow(row)">
              </td>
              <td class="whitespace-nowrap px-2 py-2 font-semibold tabular-nums text-emerald-800">{{ row.code }}</td>
              <td class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-600">{{ row.cartons || '-' }}</td>
              <td class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-600">{{ row.perCarton }}</td>
              <td class="whitespace-nowrap px-2 py-2 text-slate-600">{{ row.category }}</td>
              <td class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-700">{{ row.gross }}</td>
              <td class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-700">{{ row.net }}</td>
              <td class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-700">{{ row.volume || '-' }}</td>
              <td class="whitespace-nowrap px-2 py-2">
                <span class="rounded-full border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-800">{{ row.source }}</span>
              </td>
              <td class="whitespace-nowrap px-2 py-2 text-slate-700">{{ row.country || '-' }}</td>
              <td class="max-w-[140px] truncate px-2 py-2 text-slate-700" :title="row.customer">{{ row.customer }}</td>
              <td class="whitespace-nowrap px-2 py-1 text-center">
                <button
                  type="button"
                  aria-haspopup="dialog"
                  :aria-label="`查看 ${row.code} 的表格`"
                  class="rounded px-1.5 py-1 font-semibold text-emerald-700 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-600"
                  @click="viewedRow = row"
                >查看</button>
              </td>
              
              <td class="whitespace-nowrap px-2 py-2 text-right">
                <div class="inline-flex items-center gap-2">
                  <button type="button" class="text-[11px] font-semibold text-emerald-700 hover:text-emerald-900" @click="openEdit(row)">编辑</button>
                  <button type="button" class="text-[11px] font-semibold text-rose-500 hover:text-rose-700" @click="deleteRows([rowKey(row)])">删除</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="filteredRows.length" class="flex flex-wrap items-center justify-between gap-2 border-t border-emerald-100 px-3 py-2 text-[11px] text-slate-600">
        <span>共 {{ filteredRows.length }} 条，第 {{ page }} / {{ pageCount }} 页</span>
        <div class="flex items-center gap-2">
          <button type="button" class="rounded border border-emerald-200 px-2 py-1 font-semibold text-emerald-800 disabled:opacity-40" :disabled="page <= 1" @click="page = Math.max(1, page - 1)">上一页</button>
          <button type="button" class="rounded border border-emerald-200 px-2 py-1 font-semibold text-emerald-800 disabled:opacity-40" :disabled="page >= pageCount" @click="page = Math.min(pageCount, page + 1)">下一页</button>
        </div>
      </div>
      <p v-if="!filteredRows.length" role="status" class="px-4 py-10 text-center text-[12px] text-slate-500">
        {{ loadError || (loading ? `正在读取${factoryName}的货号映射…` : rows.length ? '没有匹配的货号映射' : `${factoryName}暂无货号映射`) }}
      </p>
    </div>
    <ShippingMappingPreview
      v-if="viewedRow" :row="viewedRow" :factory-id="factoryId"
      @close="viewedRow = null"
    />
    <div v-if="exportPreview" class="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" @click.self="exportPreview = null">
      <div class="max-h-[90vh] w-full max-w-5xl overflow-hidden rounded-xl bg-white shadow-xl" role="dialog" aria-label="导出表格预览">
        <div class="flex items-center justify-between border-b border-slate-100 px-4 py-3">
          <div>
            <h3 class="text-[14px] font-bold text-emerald-950">导出表格预览</h3>
            <p class="mt-0.5 break-all text-[11px] text-slate-500">{{ exportPreview.filename }}</p>
          </div>
          <button type="button" class="text-slate-400 hover:text-slate-600" @click="exportPreview = null">关闭</button>
        </div>
        <div class="max-h-[70vh] overflow-auto">
          <table class="w-full min-w-[900px] text-left text-[11px]">
            <thead class="sticky top-0 bg-emerald-50 text-emerald-900/70">
              <tr>
                <th v-for="label in ['日期','合同号','备案货号','货名','每箱个数','类别','毛重','净重','体积','客户','港口','来源','状态']" :key="label" class="px-2 py-1.5 font-medium">{{ label }}</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="(row, index) in exportPreview.rows.slice(0, 200)" :key="`${rowKey(row)}-${index}`">
                <td class="px-2 py-1.5">{{ row.date || '-' }}</td>
                <td class="px-2 py-1.5">{{ row.contractNo || '-' }}</td>
                <td class="px-2 py-1.5 font-semibold text-emerald-800">{{ row.code }}</td>
                <td class="max-w-[180px] truncate px-2 py-1.5">{{ row.name }}</td>
                <td class="px-2 py-1.5">{{ row.perCarton }}</td>
                <td class="px-2 py-1.5">{{ row.category }}</td>
                <td class="px-2 py-1.5 text-right">{{ row.gross }}</td>
                <td class="px-2 py-1.5 text-right">{{ row.net }}</td>
                <td class="px-2 py-1.5 text-right">{{ row.volume }}</td>
                <td class="px-2 py-1.5">{{ row.customer }}</td>
                <td class="px-2 py-1.5">{{ row.port || '-' }}</td>
                <td class="px-2 py-1.5">{{ row.source }}</td>
                <td class="px-2 py-1.5">{{ row.status }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="flex items-center justify-between border-t border-slate-100 px-4 py-2 text-[11px] text-slate-500">
          <span>共 {{ exportPreview.rows.length }} 条{{ exportPreview.rows.length > 200 ? '，预览前 200 条' : '' }}</span>
          <button type="button" class="rounded border border-emerald-200 px-2 py-1 font-semibold text-emerald-800" @click="exportPreview = null">关闭</button>
        </div>
      </div>
    </div>
    <div v-if="showExport" class="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" @click.self="showExport = false">
      <div class="w-full max-w-sm rounded-xl bg-white p-4 shadow-xl" role="dialog" aria-label="选择导出日期">
        <div class="flex items-center justify-between">
          <h3 class="text-[14px] font-bold text-emerald-950">导出货号映射</h3>
          <button type="button" class="text-slate-400 hover:text-slate-600" @click="showExport = false">关闭</button>
        </div>
        <p class="mt-1 text-[11px] text-slate-500">按年月日筛选，留空表示全部。</p>
        <div class="mt-3 grid grid-cols-3 gap-2">
          <label class="text-[11px] text-slate-500">年
            <select v-model="exportYear" class="mt-1 h-8 w-full rounded border border-emerald-200 px-1 text-[12px]">
              <option value="">全部</option>
              <option v-for="year in exportYears" :key="year" :value="year">{{ year }}</option>
            </select>
          </label>
          <label class="text-[11px] text-slate-500">月
            <select v-model="exportMonth" class="mt-1 h-8 w-full rounded border border-emerald-200 px-1 text-[12px]">
              <option value="">全部</option>
              <option v-for="month in 12" :key="month" :value="String(month)">{{ month }}</option>
            </select>
          </label>
          <label class="text-[11px] text-slate-500">日
            <select v-model="exportDay" class="mt-1 h-8 w-full rounded border border-emerald-200 px-1 text-[12px]">
              <option value="">全部</option>
              <option v-for="day in 31" :key="day" :value="String(day)">{{ day }}</option>
            </select>
          </label>
        </div>
        <div class="mt-4 flex justify-end gap-2">
          <button type="button" class="h-8 rounded-lg border border-slate-200 px-3 text-[12px] font-semibold text-slate-600" @click="showExport = false">取消</button>
          <button type="button" class="h-8 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white" @click="exportRows">导出</button>
        </div>
      </div>
    </div>
    <div v-if="showAdd" class="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" @click.self="showAdd = false">
      <div class="w-full max-w-lg rounded-xl bg-white p-4 shadow-xl" role="dialog" aria-label="新增货号映射">
        <div class="flex items-center justify-between">
          <h3 class="text-[14px] font-bold text-emerald-950">新增货号映射</h3>
          <button type="button" class="text-slate-400 hover:text-slate-600" @click="showAdd = false">关闭</button>
        </div>
        <div class="mt-3 grid gap-2 sm:grid-cols-2">
          <label class="text-[11px] text-slate-500">备案货号 *<input v-model="addForm.code" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">货名<input v-model="addForm.name" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">客户<input v-model="addForm.customer" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">每箱个数<input v-model="addForm.perCarton" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">类别<input v-model="addForm.category" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">港口<input v-model="addForm.port" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">每箱毛重<input v-model="addForm.gross" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">每箱净重<input v-model="addForm.net" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">体积<input v-model="addForm.volume" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">备注<input v-model="addForm.note" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
        </div>
        <div class="mt-4 flex justify-end gap-2">
          <button type="button" class="h-8 rounded-lg border border-emerald-200 px-3 text-[12px] font-semibold text-emerald-800" @click="showAdd = false">取消</button>
          <button type="button" class="h-8 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white disabled:opacity-60" :disabled="addSaving" @click="saveAdd">保存</button>
        </div>
      </div>
    </div>
    <div v-if="showEdit" class="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" @click.self="showEdit = false">
      <div class="w-full max-w-lg rounded-xl bg-white p-4 shadow-xl" role="dialog" aria-label="编辑货号映射">
        <div class="flex items-center justify-between">
          <h3 class="text-[14px] font-bold text-emerald-950">编辑货号映射</h3>
          <button type="button" class="text-slate-400 hover:text-slate-600" @click="showEdit = false">关闭</button>
        </div>
        <p class="mt-1 text-[11px] text-slate-500">保存后会覆盖当前行的映射值，并用于后续导出。</p>
        <div class="mt-3 grid gap-2 sm:grid-cols-2">
          <label class="text-[11px] text-slate-500">备案货号 *<input v-model="editForm.code" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">货名<input v-model="editForm.name" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">客户<input v-model="editForm.customer" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">每箱个数<input v-model="editForm.perCarton" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">类别<input v-model="editForm.category" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">港口<input v-model="editForm.port" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">每箱毛重<input v-model="editForm.gross" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">每箱净重<input v-model="editForm.net" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">体积<input v-model="editForm.volume" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">备注<input v-model="editForm.note" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
        </div>
        <div class="mt-4 flex justify-end gap-2">
          <button type="button" class="h-8 rounded-lg border border-emerald-200 px-3 text-[12px] font-semibold text-emerald-800" @click="showEdit = false">取消</button>
          <button type="button" class="h-8 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white" @click="saveEdit">保存</button>
        </div>
      </div>
    </div>
  </section>
</template>
