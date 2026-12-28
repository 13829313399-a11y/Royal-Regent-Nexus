<script setup lang="ts">
import { computed, ref, onMounted, watch, onScopeDispose, defineAsyncComponent } from 'vue'
import { Boxes, Plus, Upload, RefreshCw, Save, Search, ChevronsUpDown } from '@lucide/vue'
import { api, type Material, type Product, type ProductDetail, type Molding } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { useNavigationDraft } from '../auth/navigationState'
import { productDictionary, saveProductDetail, productEndpoint } from '../features/products/productSupplierSync'
import { loadImportProductDetail } from '../api/importProductDetail'
import { nexusBase } from '../deployment'
import { onBeforeRouteLeave } from 'vue-router'
import { readEngineering, uploadEngineeringImages } from '../features/products/productImport'
import {
  mergeImportedMaterials,
  recommendMaterialChoices,
  resolveMaterialImport,
  type ImportChoice,
} from '../utils/materialImportMerge'
import { mergeImportedMoldings } from '../utils/moldingImportMerge'
import MoldingsEditor from '../features/products/MoldingsEditor.vue'
import ImportTemplateDownload from '../components/ImportTemplateDownload.vue'
import MaterialImportReview from '../components/MaterialImportReview.vue'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import IndoButton from '../components/ui/IndoButton.vue'
import IndoBadge from '../components/ui/IndoBadge.vue'
import IndoModal from '../components/ui/IndoModal.vue'
import IndoDrawer from '../components/ui/IndoDrawer.vue'
import IndoTabs from '../components/ui/IndoTabs.vue'
import IndoDirectoryTable from '../components/ui/IndoDirectoryTable.vue'
import IndoSkeleton from '../components/ui/IndoSkeleton.vue'
import { useDirectoryLoad } from '../components/ui/useDirectoryLoad'
import { askConfirm } from '../components/ui/confirm'
import { toast } from '../components/ui/toast'
const MaterialsEditor = defineAsyncComponent({
  loader: () => import('../features/products/MaterialsEditor.vue'),
  loadingComponent: IndoSkeleton,
  delay: 100,
})
const auth = useAuth(),
  editable = computed(() => auth.canEdit('products'))
const inactive = ref(false),
  query = ref(''),
  customer = ref(''),
  customers = ref<string[]>([]),
  sort = ref<0 | 1 | -1>(0),
  fileInput = ref<HTMLInputElement>()
const {
  data: rows,
  loading,
  error,
  refresh,
} = useDirectoryLoad<Product[]>(
  [],
  async () => (await api.get<Product[]>('/products', { params: { includeInactive: inactive.value } })).data,
)
const { dictionaries, refresh: refreshDicts, committed } = productDictionary()
watch(inactive, refresh, { immediate: true })
onMounted(() => {
  void refreshDicts()
  void api
    .get<string[]>('/customers')
    .then(({ data }) => {
      customers.value = data || []
    })
    .catch(() => {})
})
const stats = computed(() => {
  const m = new Map<string, number>()
  for (const p of rows.value) {
    const k = p.customer || '(未分配)'
    m.set(k, (m.get(k) || 0) + 1)
  }
  return [...m.entries()].sort(([a], [b]) => a.localeCompare(b))
})
const filtered = computed(() =>
  rows.value
    .filter(
      (p) =>
        (!customer.value || (p.customer || '(未分配)') === customer.value) &&
        [p.code, p.name, p.customer].join('').toLowerCase().includes(query.value.trim().toLowerCase()),
    )
    .sort((a, b) =>
      sort.value
        ? sort.value * a.code.localeCompare(b.code)
        : (a.customer || '').localeCompare(b.customer || '') || a.code.localeCompare(b.code),
    ),
)
const opened = ref(false),
  creating = ref(false),
  form = ref<Product>({ code: '' }),
  originalCode = ref(''),
  activeTab = ref('mold'),
  moldings = ref<Molding[]>([]),
  materials = ref<Material[]>([]),
  original = ref<Material[]>([])
const detailLoading = ref(false),
  detailError = ref(''),
  saving = ref(false),
  processing = ref(false),
  childrenPending = ref(0)
const dirty = ref(false)
const busy = computed(() => saving.value || processing.value || childrenPending.value > 0)
const locked = computed(() => !editable.value || busy.value || detailLoading.value || !!detailError.value)
const review = ref<{
  rows: Material[]
  pending: Material[]
  recommended: ImportChoice[]
  choices: ImportChoice[]
  existing: number
} | null>(null)
// The child editors also mutate nested parts and material rows in place.
watch([form, moldings, materials], () => {
  if (opened.value && editable.value && !detailLoading.value && !saving.value) dirty.value = true
}, { deep: true, flush: 'sync' })
useNavigationDraft(() => opened.value && dirty.value, busy)
if (!nexusBase()) {
  onBeforeRouteLeave(() => canDiscard())
  const beforeUnload = (event: BeforeUnloadEvent) => {
    if (!dirty.value && !busy.value) return
    event.preventDefault()
    event.returnValue = ''
  }
  window.addEventListener('beforeunload', beforeUnload)
  onScopeDispose(() => window.removeEventListener('beforeunload', beforeUnload))
}
let ticket = 0
onScopeDispose(() => {
  ticket++
})
function reset(p: Product, isNew: boolean, tab: string) {
  ticket++
  form.value = { code: p.code, name: p.name || '', customer: p.customer || '', hs_cn: p.hs_cn, hs_id: p.hs_id }
  originalCode.value = p.code
  creating.value = isNew
  activeTab.value = tab
  moldings.value = []
  materials.value = []
  original.value = []
  detailError.value = ''
  review.value = null
  detailLoading.value = false
  dirty.value = false
  opened.value = true
}
function fillDetail(p: ProductDetail) {
  // Older shipments can fall back to these product-level codes.
  if (p.hs_cn !== undefined) form.value.hs_cn = p.hs_cn
  if (p.hs_id !== undefined) form.value.hs_id = p.hs_id
  materials.value = p.materials || []
  original.value = materials.value.map((m) => ({ ...m }))
  moldings.value = p.moldings || []
}
async function loadDetail() {
  const request = ++ticket
  detailLoading.value = true
  detailError.value = ''
  try {
    const data = await loadImportProductDetail(originalCode.value)
    if (!data) throw new Error('找不到该货号，请刷新列表')
    if (request === ticket) {
      form.value.name = data.name ?? form.value.name
      form.value.customer = data.customer ?? form.value.customer
      fillDetail(data)
      dirty.value = false
    }
  } catch (e) {
    if (request === ticket) detailError.value = '未能读取货号详情，请重新加载后再保存。' + String(e)
  } finally {
    if (request === ticket) detailLoading.value = false
  }
}
function create() {
  if (editable.value && !busy.value && !opened.value) reset({ code: '' }, true, 'mold')
}
function edit(p: Product, tab = 'mold') {
  if (busy.value || opened.value) return
  reset(p, false, tab)
  void loadDetail()
}
async function canDiscard() {
  if (busy.value) {
    toast.info('正在处理，请完成后再离开')
    return false
  }
  if (!opened.value || !dirty.value) return true
  const current = ticket
  const discard = await askConfirm({
    title: '有未保存的修改',
    description: '离开会放弃本次货号、排模和外购物料修改。',
    confirmLabel: '放弃修改并关闭',
    cancelLabel: '继续编辑',
  })
  return discard && current === ticket && !busy.value
}
async function close(open: boolean) {
  if (open || !(await canDiscard())) return
  ticket++
  opened.value = false
  dirty.value = false
  review.value = null
}
async function save() {
  if (locked.value || !opened.value) return
  const code = form.value.code.trim()
  if (!code || code.length > 64 || /[\\?#%]/.test(code)) {
    toast.warning('请填写 64 字以内的编码，不能包含反斜线、?、# 或 %')
    return
  }
  saving.value = true
  try {
    await saveProductDetail(
      originalCode.value || code,
      { ...form.value, code },
      moldings.value,
      materials.value,
      original.value,
      dictionaries.value.suppliers,
      () => {
        originalCode.value = code
        form.value.code = code
        creating.value = false
      },
    )
    dirty.value = false
    await Promise.all([loadDetail(), refreshDicts(), refresh()])
  } catch {
    // Keep the new code after a successful rename, even when material persistence fails.
    dirty.value = true
  } finally {
    saving.value = false
  }
}
async function update(p: Product, action: '停用' | '启用' | '彻底删除') {
  if (!editable.value || busy.value) return
  if (
    action !== '启用' &&
    !(await askConfirm({
      title: action + '货号 ' + p.code,
      description: action === '停用' ? '可随时重新启用。' : '仅能删除未被任何单据引用的货号。',
      confirmLabel: action,
    }))
  )
    return
  processing.value = true
  try {
    if (action === '启用') await api.post('/products/by-code/restore?code=' + encodeURIComponent(p.code))
    else
      await api.delete(
        action === '停用'
          ? productEndpoint(p.code)
          : '/products/by-code?hard=true&code=' + encodeURIComponent(p.code),
      )
    toast.success('已' + action)
    await refresh()
  } catch {
  } finally {
    processing.value = false
  }
}
async function engineering(event: Event) {
  const input = event.target as HTMLInputElement,
    file = input.files?.[0]
  input.value = ''
  if (!file || !editable.value || busy.value || opened.value) return
  const request = ++ticket
  processing.value = true
  try {
    const r = await readEngineering(file, dictionaries.value)
    if (request !== ticket || !editable.value) return
    const existing = await loadImportProductDetail(r.code)
    if (request !== ticket || !editable.value) return
    await uploadEngineeringImages(r)
    if (request !== ticket || !editable.value) return
    reset(
      {
        code: r.code,
        name: r.name || existing?.name,
        customer: r.customer || existing?.customer || (customer.value === '(未分配)' ? '' : customer.value),
      },
      !existing,
      'mat',
    )
    dirty.value = true
    if (existing) {
      fillDetail(existing)
      const existingRows = materials.value.length
      const merged = mergeImportedMaterials(materials.value, r.materials, true)
      moldings.value = mergeImportedMoldings(moldings.value, r.moldings)
      materials.value = merged.rows
      if (merged.pending.length) {
        const targets = merged.rows.slice(0, existingRows),
          recommended = recommendMaterialChoices(targets, merged.pending)
        review.value = {
          rows: targets,
          pending: merged.pending,
          recommended,
          choices: [...recommended],
          existing: existingRows,
        }
      }
      toast.info(
        '物料匹配：更新 ' +
          merged.updated +
          ' 行，新增 ' +
          merged.added +
          ' 行，待核对 ' +
          merged.pending.length +
          ' 行',
      )
    } else {
      moldings.value = r.moldings
      materials.value = r.materials
    }
    toast.success('已识别 ' + r.moldings.length + ' 个模具、' + r.materials.length + ' 个物料，请核对后保存')
  } catch (e) {
    toast.error('工程资料导入失败：' + String(e))
  } finally {
    processing.value = false
  }
}
function applyReview() {
  const r = review.value
  if (!r) return
  try {
    materials.value = resolveMaterialImport(materials.value, r.pending, r.choices, r.existing)
    review.value = null
    toast.success('选择已应用，请检查物料后保存')
  } catch (e) {
    toast.error(String(e))
  }
}
</script>
<template>
  <section class="directory-page" aria-label="货号库">
    <IndoPageHeader :icon="Boxes" title="货号库" subtitle="按客户查阅货号、排模资料与外购物料。">
      <template #summary>
        <IndoBadge>{{ rows.length }} 个货号</IndoBadge>
      </template>
      <template #actions>
        <IndoButton variant="outline" :disabled="loading || busy" @click="refresh">
          <RefreshCw :size="14" />
          刷新
        </IndoButton>
        <ImportTemplateDownload kind="engineering" />
        <IndoButton variant="outline" :disabled="!editable || busy || loading" @click="fileInput?.click()">
          <Upload :size="14" />
          导入工程放产资料
        </IndoButton>
        <input
          name="product-engineering-import"
          ref="fileInput"
          type="file"
          hidden
          accept=".xls,.xlsx"
          @change="engineering"
        />
        <IndoButton :disabled="!editable || busy" @click="create">
          <Plus :size="15" />
          新建货号
        </IndoButton>
      </template>
    </IndoPageHeader>
    <div class="filter-line">
      <label class="search-field">
        <Search :size="16" />
        <input
          id="products-search"
          name="products-search"
          v-model="query"
          type="search"
          placeholder="搜索编码 / 名称 / 客户"
        />
      </label>
      <label>
        客户
        <select id="products-customer" name="products-customer" v-model="customer">
          <option value="">全部客户 ({{ rows.length }})</option>
          <option v-for="[n, count] in stats" :key="n" :value="n">{{ n }} ({{ count }})</option>
        </select>
      </label>
      <label class="switch-line">
        <input name="products-include-inactive" v-model="inactive" type="checkbox" role="switch" />
        含停用
      </label>
    </div>
    <IndoDirectoryTable
      :rows="filtered"
      :row-key="(p) => p.code"
      :loading="loading"
      :error="error"
      label="货号目录"
      @retry="refresh"
    >
      <template #head>
        <tr>
          <th>
            <button class="row-actions" @click="sort = sort === 1 ? -1 : 1">
              编码
              <ChevronsUpDown :size="13" />
            </button>
          </th>
          <th>名称</th>
          <th>客户</th>
          <th>物料（启用 / 全部）</th>
          <th>操作</th>
        </tr>
      </template>
      <template #default="{ row }">
        <tr :class="{ 'muted-row': row.active === false }">
          <td>
            <b>{{ row.code }}</b>
            <IndoBadge v-if="row.active === false" tone="slate">已停用</IndoBadge>
          </td>
          <td>
            <button class="data-link" @click="edit(row, 'mat')">{{ row.name || '(无名称)' }}</button>
          </td>
          <td>{{ row.customer || '未分配' }}</td>
          <td>
            <IndoBadge tone="emerald">{{ row.active_count ?? 0 }}</IndoBadge>
            / {{ row.total_count ?? 0 }}
          </td>
          <td>
            <div class="row-actions product-row-actions">
              <button class="data-link" :disabled="busy" @click="edit(row)">
                {{ editable ? '编辑' : '查看' }}
              </button>
              <button
                class="data-link"
                :disabled="!editable || busy"
                @click="update(row, row.active === false ? '启用' : '停用')"
              >
                {{ row.active === false ? '启用' : '停用' }}
              </button>
              <button class="data-link danger" :disabled="!editable || busy" @click="update(row, '彻底删除')">
                彻底删除
              </button>
            </div>
          </td>
        </tr>
      </template>
    </IndoDirectoryTable>
    <IndoDrawer
      :open="opened"
      side="right"
      size="wide"
      :title="creating ? '新建货号' : (editable ? '编辑货号 · ' : '货号详情 · ') + originalCode"
      @update:open="close"
    >
      <template #extra>
        <IndoBadge v-if="dirty" tone="amber">有未保存的修改</IndoBadge>
        <IndoButton :disabled="locked" :loading="saving" @click="save">
          <Save :size="15" />
          保存
        </IndoButton>
      </template>
      <fieldset class="form-grid" :disabled="locked">
        <label>
          编码
          <input name="product-code" v-model="form.code" maxlength="64" required placeholder="例如 LDH-23001" />
        </label>
        <label>
          名称
          <input name="product-name" v-model="form.name" />
        </label>
        <label>
          客户
          <input name="product-customer" v-model="form.customer" list="product-customers" />
        </label>
        <datalist id="product-customers"><option v-for="c in customers" :key="c" :value="c" /></datalist>
      </fieldset>
      <IndoSkeleton v-if="detailLoading" label="正在读取货号详情" />
      <div v-else-if="detailError" role="alert" class="notice-error">
        {{ detailError }}
        <IndoButton variant="outline" @click="loadDetail">重新加载详情</IndoButton>
      </div>
      <IndoTabs
        v-else
        :model-value="activeTab"
        :tabs="[
          { value: 'mold', label: '排模表 (' + moldings.length + ')' },
          { value: 'mat', label: '外购物料 (' + materials.length + ')' },
        ]"
        label="货号详情"
        @update:model-value="!busy && (activeTab = $event)"
      >
        <template #mold>
          <MoldingsEditor
            v-model="moldings"
            :dicts="dictionaries"
            :disabled="locked"
            @pending="childrenPending += $event"
          />
        </template>
        <template #mat>
          <MaterialsEditor
            v-model="materials"
            :dicts="dictionaries"
            :product-code="form.code.trim() || originalCode"
            :disabled="locked"
            @committed="committed"
            @pending="childrenPending += $event"
          />
        </template>
      </IndoTabs>
    </IndoDrawer>
    <IndoModal :open="!!review" title="核对工程物料导入" size="xl" @update:open="!$event && (review = null)">
      <MaterialImportReview
        v-if="review"
        :rows="review.rows"
        :pending="review.pending"
        :recommended="review.recommended"
        @change="review.choices = $event"
      />
      <template #footer>
        <IndoButton variant="outline" @click="review = null">本次待核对项全部跳过</IndoButton>
        <IndoButton @click="applyReview">确认并应用</IndoButton>
      </template>
    </IndoModal>
  </section>
</template>
