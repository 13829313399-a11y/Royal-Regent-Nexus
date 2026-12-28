<script setup lang="ts">
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { ReceiptText, Save, Upload, Download, Plus, Search, RefreshCw } from '@lucide/vue'
import axios from 'axios'
import { api } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { useNavigationDraft } from '../auth/navigationState'
import {
  CURR,
  legacyProductCode,
  readQuoteWorkbook,
  exportQuoteWorkbook,
  type Quote,
  type QuoteFilters,
} from '../features/quotes/quoteWorkbook'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import IndoButton from '../components/ui/IndoButton.vue'
import IndoBadge from '../components/ui/IndoBadge.vue'
import IndoDirectoryTable from '../components/ui/IndoDirectoryTable.vue'
import ImportTemplateDownload from '../components/ImportTemplateDownload.vue'
import { toast } from '../components/ui/toast'
import { askConfirm } from '../components/ui/confirm'
const fields = [
  ['supplier', '供应商'],
  ['productCode', '货号'],
  ['matName', '物料名'],
  ['spec', '规格'],
  ['minQty', '起订量'],
  ['unitPrice', '单价'],
  ['currency', '币种'],
  ['quoteDate', '日期'],
  ['notes', '备注'],
] as const
const filters = [
  ['supplier', '供应商'],
  ['productCode', '货号'],
  ['matName', '物料名'],
  ['spec', '规格'],
  ['currency', '币种'],
] as const
const rows = ref<Quote[]>([]),
  query = ref(''),
  column = ref<QuoteFilters>({}),
  dirty = ref(false),
  busy = ref(false),
  loading = ref(false),
  error = ref(''),
  selected = ref<number[]>([]),
  fileInput = ref<HTMLInputElement>(),
  version = ref('')
const auth = useAuth(),
  editable = computed(() => auth.canEdit('quotes') && !busy.value && !loading.value && !error.value)
useNavigationDraft(dirty, busy)
// Keep the row in the same filter while typing or filling. The snapshots never enter the saved data.
const filterSources = shallowRef(new WeakMap<Quote, Quote>())
watch(
  [query, column],
  () => {
    filterSources.value = new WeakMap()
  },
  { deep: true, flush: 'sync' },
)
function rememberFilterSource(q: Quote) {
  if ((query.value || Object.values(column.value).some(Boolean)) && !filterSources.value.has(q)) {
    filterSources.value.set(q, { ...q })
  }
}
const filtered = computed(() =>
  rows.value
    .map((q, i) => ({ q, i }))
    .filter(({ q: current }) => {
      const q = filterSources.value.get(current) ?? current
      return (
        filters.every(([k]) => !column.value[k] || (q[k] || (k === 'currency' ? '¥' : '')) === column.value[k]) &&
        [q.supplier, q.productCode, q.matName, q.spec, q.notes]
          .join('')
          .toLowerCase()
          .includes(query.value.trim().toLowerCase())
      )
    }),
)
const groups = computed(
  () => new Set(rows.value.map((q) => JSON.stringify([q.supplier, q.productCode, q.matName, q.spec]))).size,
)
const options = computed(() =>
  Object.fromEntries(
    filters.map(([k]) => [
      k,
      [
        ...new Set(
          rows.value
            .flatMap((r) =>
              [r, filterSources.value.get(r) ?? r].map((row) => row[k] || (k === 'currency' ? '¥' : '')),
            )
            .filter(Boolean),
        ),
      ].sort((a, b) => a.localeCompare(b, 'zh')),
    ]),
  ),
)
async function load(force = false) {
  if (loading.value || (!force && busy.value)) return
  if (
    !force &&
    dirty.value &&
    !(await askConfirm({ title: '重新加载报价', description: '放弃当前未保存的报价修改？' }))
  )
    return
  loading.value = true
  error.value = ''
  try {
    const resp = await api.get<Quote[]>('/quotes/blob')
    version.value = resp.headers['x-blob-version'] ?? ''
    rows.value = (Array.isArray(resp.data) ? resp.data : []).map((q) => ({
      ...q,
      productCode: q.productCode || legacyProductCode(q.notes),
    }))
    dirty.value = false
    selected.value = []
  } catch (e) {
    error.value = String(e)
  } finally {
    loading.value = false
  }
}
onMounted(() => load())
async function save() {
  if (!editable.value || !dirty.value) return
  busy.value = true
  try {
    const resp = await api.put('/quotes/blob', rows.value, {
      headers: { 'X-Expected-Version': version.value },
    })
    version.value = resp.headers['x-blob-version'] ?? version.value
    dirty.value = false
    toast.success('已保存')
  } catch (e) {
    if (axios.isAxiosError(e) && e.response?.status === 409) {
      toast.warning('数据已被他人修改，正在刷新报价')
      await load(true)
    }
  } finally {
    busy.value = false
  }
}
function add() {
  if (!editable.value) return
  rows.value.unshift({
    supplier: '',
    productCode: '',
    matName: '',
    spec: '',
    minQty: 0,
    unitPrice: 0,
    currency: '¥',
  })
  selected.value = []
  query.value = ''
  column.value = {}
  dirty.value = true
}
async function remove(indices: number[], all = false) {
  if (
    !editable.value ||
    !indices.length ||
    !(await askConfirm({
      title: all ? '清空全部报价' : '删除报价',
      description: '将移除 ' + indices.length + ' 条报价，保存全部后生效。',
      confirmLabel: all ? '清空' : '删除',
    }))
  )
    return
  const set = new Set(indices)
  rows.value = rows.value.filter((_, i) => !set.has(i))
  selected.value = []
  dirty.value = true
}
async function importFile(e: Event) {
  const input = e.target as HTMLInputElement,
    file = input.files?.[0]
  input.value = ''
  if (!file || !editable.value) return
  busy.value = true
  try {
    const { valid, skippedNoMinQty } = await readQuoteWorkbook(file)
    if (!valid.length) {
      toast.warning('未识别到有效报价，起订量必须大于 0')
      return
    }
    rows.value = [...valid, ...rows.value]
    selected.value = []
    dirty.value = true
    toast.success('已导入 ' + valid.length + ' 行，跳过 ' + skippedNoMinQty + ' 条无起订量记录，请保存全部')
  } catch (e) {
    toast.error('导入失败：' + String(e))
  } finally {
    busy.value = false
  }
}
function patch(q: Quote, k: keyof Quote, event: Event) {
  if (!editable.value) return
  rememberFilterSource(q)
  const value = (event.target as HTMLInputElement).value
  if (k === 'minQty' || k === 'unitPrice') q[k] = Math.max(0, Number(value) || 0)
  else q[k] = value
  dirty.value = true
}
const dragged = ref<{ row: number; field: keyof Quote } | null>(null)
const mime = 'application/x-quote-fill'
function drag(event: DragEvent, index: number, field: keyof Quote) {
  if (!event.dataTransfer || !editable.value) return
  dragged.value = { row: index, field }
  event.dataTransfer.effectAllowed = 'copy'
  event.dataTransfer.setData(mime, JSON.stringify({ rowIndex: index, field }))
}
function drop(event: DragEvent, target: number, field: keyof Quote) {
  if (!editable.value || !event.dataTransfer) return
  try {
    const payload = JSON.parse(event.dataTransfer.getData(mime))
    if (payload.field !== field) return
    const ids = filtered.value.map((r) => r.i),
      start = ids.indexOf(payload.rowIndex),
      end = ids.indexOf(target)
    if (start < 0 || end < 0 || start === end) return
    const affected = new Set(ids.slice(Math.min(start, end), Math.max(start, end) + 1))
    const value = rows.value[payload.rowIndex][field]
    for (const i of affected) {
      const q = rows.value[i]
      rememberFilterSource(q)
      Object.assign(q, { [field]: value })
    }
    dirty.value = true
    toast.success('已向' + (end > start ? '下' : '上') + '填充 ' + affected.size + ' 行')
  } catch {
    /* 忽略其他拖动来源 */
  } finally {
    dragged.value = null
  }
}
function selectAll(checked: boolean) {
  const next = new Set(selected.value)
  for (const { i } of filtered.value) {
    if (checked) next.add(i)
    else next.delete(i)
  }
  selected.value = [...next]
}
function clearFilters() {
  query.value = ''
  column.value = {}
}
</script>
<template>
  <section class="directory-page" aria-label="供应商报价">
    <IndoPageHeader :icon="ReceiptText" title="供应商报价" subtitle="按供应商、货号与起订量核对标准价及阶梯价。">
      <template #summary>
        <IndoBadge>{{ rows.length }} 条报价</IndoBadge>
        <IndoBadge tone="blue">{{ groups }} 个阶梯组</IndoBadge>
      </template>
      <template #actions>
        <IndoButton variant="outline" :disabled="busy || loading" @click="load()">
          <RefreshCw :size="15" />
          重新加载
        </IndoButton>
        <IndoButton :disabled="!editable || !dirty" @click="save">
          <Save :size="15" />
          保存全部
        </IndoButton>
      </template>
    </IndoPageHeader>
    <div v-if="dirty" role="status" class="notice-amber">报价有未保存的修改，请保存全部。</div>
    <div class="filter-line">
      <label class="search-field">
        <Search :size="16" />
        <input
          id="quotes-search"
          name="quotes-search"
          v-model="query"
          type="search"
          placeholder="搜索供应商 / 货号 / 物料 / 规格 / 备注"
        />
      </label>
      <label v-for="[k, l] in filters" :key="k">
        <select
          :id="'quotes-filter-' + k"
          :name="'quotes-filter-' + k"
          v-model="column[k]"
          :aria-label="l + '筛选'"
        >
          <option :value="undefined">全部{{ l }}</option>
          <option v-for="o in options[k]" :key="o" :value="o">{{ o }}</option>
        </select>
      </label>
      <IndoButton size="sm" variant="ghost" @click="clearFilters">清除筛选</IndoButton>
    </div>
    <div class="action-line quote-actions">
      <IndoButton variant="soft" :disabled="!editable" @click="add">
        <Plus :size="14" />
        新增报价
      </IndoButton>
      <IndoButton variant="outline" :disabled="!editable" @click="fileInput?.click()">
        <Upload :size="14" />
        导入 Excel
      </IndoButton>
      <input
        name="quotes-import-file"
        ref="fileInput"
        type="file"
        accept=".xls,.xlsx"
        hidden
        @change="importFile"
      />
      <ImportTemplateDownload kind="quotes" />
      <IndoButton variant="outline" :disabled="!rows.length || loading" @click="exportQuoteWorkbook(rows)">
        <Download :size="14" />
        导出 Excel
      </IndoButton>
      <IndoButton variant="ghost" :disabled="!editable || !selected.length" @click="remove([...selected])">
        批量删除 ({{ selected.length }})
      </IndoButton>
      <div class="quote-danger-actions">
        <IndoButton
          variant="outline"
          class="quote-clear"
          :disabled="!editable || !rows.length"
          @click="
            remove(
              rows.map((_, i) => i),
              true,
            )
          "
        >
          清空全部
        </IndoButton>
      </div>
    </div>
    <IndoDirectoryTable
      class="quote-table"
      :rows="filtered"
      :row-key="(r) => r.i"
      :loading="loading"
      :error="error"
      label="报价明细"
      @retry="load()"
    >
      <template #head>
        <tr>
          <th>
            <input
              name="quotes-select-all"
              type="checkbox"
              aria-label="选择筛选结果"
              :checked="!!filtered.length && filtered.every((r) => selected.includes(r.i))"
              @change="selectAll(($event.target as HTMLInputElement).checked)"
            />
          </th>
          <th>#</th>
          <th v-for="[k, l] in fields" :key="k" :data-field="k">{{ l }}</th>
          <th>操作</th>
        </tr>
      </template>
      <template #default="{ row, index }">
        <tr>
          <td>
            <input
              name="quotes-selected-row"
              v-model="selected"
              type="checkbox"
              :value="row.i"
              aria-label="选择报价"
            />
          </td>
          <td>{{ index + 1 }}</td>
          <td v-for="[k, l] in fields" :key="k">
            <div
              class="quote-fillable-cell"
              :data-dragging="(dragged?.row === row.i && dragged.field === k) || undefined"
              @dragover="$event.dataTransfer?.types.includes(mime) && $event.preventDefault()"
              @drop.prevent="drop($event, row.i, k)"
            >
              <select
                :name="'quote-' + k"
                v-if="k === 'currency'"
                :value="row.q.currency || '¥'"
                :aria-label="l"
                :disabled="!editable"
                @change="patch(row.q, k, $event)"
              >
                <option v-for="c in CURR" :key="c.value" :value="c.value">{{ c.label }}</option>
              </select>
              <input
                :name="'quote-' + k"
                v-else
                :aria-label="l"
                :value="row.q[k]"
                :placeholder="k === 'quoteDate' ? 'YYYY-MM-DD' : undefined"
                :type="k === 'minQty' || k === 'unitPrice' ? 'number' : 'text'"
                :min="0"
                :step="k === 'unitPrice' ? 0.0001 : 'any'"
                :disabled="!editable"
                @input="patch(row.q, k, $event)"
              />
              <span
                v-if="editable"
                class="quote-fill-handle"
                tabindex="-1"
                draggable="true"
                title="拖动填充相同内容"
                @dragstart="drag($event, row.i, k)"
                @dragend="dragged = null"
              />
            </div>
          </td>
          <td>
            <button class="data-link danger" :disabled="!editable" @click="remove([row.i])">删除</button>
          </td>
        </tr>
      </template>
    </IndoDirectoryTable>
  </section>
</template>
