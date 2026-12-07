<script setup lang="ts">
import { computed, ref, onMounted } from 'vue'
import { Wrench, Plus, Upload, Search, ScanLine } from '@lucide/vue'
import { api, type Material, type Dictionaries, type HsDict, type SupplierDict } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { useNavigationDraft } from '../auth/navigationState'
import { mergeToolMaterial, planToolImport, toolKinds, type ToolImportRow } from '../utils/toolMaterialImport'
import { fileToDataUrl } from '../utils/imageUpload'
import { fillMissingToolHs, toolHsCandidates } from '../utils/toolHsMatch'
import {
  filterToolMaterials,
  toolFilterFields,
  toolFilterOptions,
  type ToolFilters,
  type ToolFilterField,
} from '../utils/toolMaterialFilters'
import { toolCurrencies } from '../utils/toolPrice'
import { toolImportDefaults } from '../utils/toolImportDefaults'
import { HUASHENGYI_FULL_NAME, supplierCustomsCompany } from '../utils/supplierProfiles'
import SupplierProfileEditor from '../components/SupplierProfileEditor.vue'
import ImportTemplateDownload from '../components/ImportTemplateDownload.vue'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import IndoModal from '../components/ui/IndoModal.vue'
import IndoButton from '../components/ui/IndoButton.vue'
import IndoBadge from '../components/ui/IndoBadge.vue'
import IndoDirectoryTable from '../components/ui/IndoDirectoryTable.vue'
import IndoTableShell from '../components/ui/IndoTableShell.vue'
import IndoColumnFilter from '../components/ui/IndoColumnFilter.vue'
import { toast } from '../components/ui/toast'
import { useDirectoryLoad } from '../components/ui/useDirectoryLoad'
const textFields = [
  ['name_zh', '中文名称'],
  ['name_en', '英文名称'],
  ['material_code', '物料编码'],
  ['related_product_code', '关联货号（可空，不进入产品 BOM）'],
  ['spec', '规格'],
  ['supplier', '供应商'],
  ['hs_cn', '中国 HS CODE'],
  ['hs_id', '印尼 HS CODE'],
  ['customs_company', '报关公司'],
] as const
const numberFields = [
  ['gross_per_pc', '单件毛重（kg）'],
  ['net_per_pc', '单件净重（kg）'],
  ['length', '箱长（cm）'],
  ['width', '箱宽（cm）'],
  ['height', '箱高（cm）'],
  ['qty_per_carton', '每箱数量'],
  ['weight_per_carton', '每箱重量（kg）'],
] as const

const labels: Record<ToolFilterField, string> = {
  image: '图片',
  supplier: '供应商',
  customs_company: '报关公司',
  tool_kind: '类别',
  name_zh: '中文名称',
  material_code: '物料编码',
  spec: '规格',
  related_product_code: '关联货号',
  hs_cn: '中国 HS CODE',
  hs_id: '印尼 HS CODE',
  unit_kg: '单位',
  purchase_price: '采购单价',
  purchase_currency: '币种',
  active: '状态',
}
const auth = useAuth(),
  editable = computed(() => auth.canEdit('products'))
const {
  data: rows,
  refresh,
  loading,
  error,
} = useDirectoryLoad<Material[]>([], async () => (await api.get<Material[]>('/materials/tools')).data)
const names = ref<string[]>([]),
  query = ref(''),
  filters = ref<ToolFilters>({}),
  busy = ref(false),
  editing = ref<Material | null>(null),
  plans = ref<ToolImportRow[] | null>(null),
  warnings = ref<string[]>([]),
  hsPreview = ref<{ material: Material; candidates: HsDict[]; choice: number }[] | null>(null),
  fileInput = ref<HTMLInputElement>(),
  imageInput = ref<HTMLInputElement>(),
  previewImage = ref('')
const filtered = computed(() => filterToolMaterials(rows.value, filters.value, query.value))
const companies = computed(() =>
  [
    ...new Set(
      [
        HUASHENGYI_FULL_NAME,
        ...names.value,
        editing.value?.supplier,
        editing.value?.customs_company,
        ...rows.value.flatMap((r) => [r.customs_company, r.supplier]),
        ...(plans.value || []).flatMap((p) => [p.incoming.customs_company, p.incoming.supplier]),
      ]
        .map((v) => v?.trim())
        .filter((v): v is string => !!v),
    ),
  ].sort((a, b) => a.localeCompare(b, 'zh-CN')),
)
useNavigationDraft(() => !!((editing.value && editable.value) || plans.value || hsPreview.value), busy)
onMounted(() => {
  void refresh()
  void api
    .get<Dictionaries>('/dictionaries')
    .then(({ data }) => {
      names.value = data.suppliers.flatMap((s) => [s.full || '', s.customs || ''])
    })
    .catch(() => toast.warning('公司字典未加载，仍可选择已有公司'))
})
function edit(m: Material) {
  if (busy.value) return
  editing.value = {
    ...m,
    unit_kg: m.unit_kg || 'PCE',
    tool_kind: m.tool_kind || '工具',
    active: m.active !== false,
  }
}
async function save(materials: Material[]) {
  if (!editable.value || busy.value) return
  if (materials.some((m) => m.purchase_price != null && !m.purchase_currency)) {
    toast.warning('有采购单价的物料必须选择币种')
    return
  }
  busy.value = true
  try {
    await api.put(
      '/materials/tools',
      materials.map((m) => ({
        ...m,
        ...Object.fromEntries(textFields.map(([key]) => [key, m[key] ?? ''])),
        ...Object.fromEntries(numberFields.map(([key]) => [key, m[key] ?? 0])),
        purchase_price: m.purchase_price ?? null,
        purchase_currency: m.purchase_currency || null,
        image: m.image === rows.value.find((r) => r.id === m.id)?.image ? undefined : m.image,
      })),
    )
    try {
      await api.post('/dictionaries/suppliers/sync', {
        entries: materials
          .filter(
            (m) =>
              m.supplier?.trim() &&
              (m.id == null || rows.value.find((row) => row.id === m.id)?.supplier?.trim() !== m.supplier.trim()),
          )
          .map((m) => ({ supplier: m.supplier!.trim(), customs: m.customs_company || '' })),
      })
    } catch {
      toast.warning('物料已保存，但供应商汇总同步失败；请重试保存')
    }

    editing.value = null
    plans.value = null
    hsPreview.value = null
    toast.success('已保存 ' + materials.length + ' 条工具及非生产物料')
    await refresh()
  } catch {
  } finally {
    busy.value = false
  }
}
function saveEdit() {
  const m = editing.value
  if (!m) return
  if (!m.name_zh?.trim() || !m.tool_kind || !m.unit_kg) {
    toast.warning('请填写中文名称、类别及走货单位')
    return
  }
  void save([m])
}
async function matchHs() {
  if (!editable.value || busy.value) return
  const ids = new Set(filtered.value.map((r) => r.id))
  busy.value = true
  try {
    const [current, dictionary] = await Promise.all([refresh(), api.get<Dictionaries>('/dictionaries')])
    if (!current) return
    const targets = current.filter(
      (m) => ids.has(m.id) && m.active !== false && (!m.hs_cn?.trim() || !m.hs_id?.trim()),
    )
    if (!targets.length) {
      toast.info('当前列表没有需要补充 HS CODE 的启用物料')
      return
    }
    hsPreview.value = targets.map((material) => {
      const candidates = toolHsCandidates(material, dictionary.data.hs || [])
      return { material, candidates, choice: candidates.length === 1 ? 0 : -1 }
    })
  } catch {
  } finally {
    busy.value = false
  }
}
function confirmHs() {
  const selected = (hsPreview.value || []).filter((p) => p.choice >= 0 && p.candidates[p.choice])
  if (!selected.length || selected.length > 500) {
    toast.warning(selected.length ? '每次最多保存 500 条，请缩小搜索范围' : '请选择候选编码')
    return
  }
  void save(selected.map((p) => fillMissingToolHs(p.material, p.candidates[p.choice])))
}
async function importFile(e: Event) {
  const input = e.target as HTMLInputElement,
    file = input.files?.[0]
  input.value = ''
  if (!file || busy.value || !editable.value) return
  if (file.size > 20 * 1024 * 1024) {
    toast.error('文件超过 20MB，请分批导入')
    return
  }
  busy.value = true
  try {
    const current = await refresh()
    if (!current) return
    const { importIndonesiaMaterialFile } = await import('../utils/indonesiaMaterialImport')
    const parsed = await importIndonesiaMaterialFile(file, true)
    const { data: dictionaries } = await api.get<Dictionaries>('/dictionaries')
    const notices = [...parsed.warnings]
    plans.value = planToolImport(
      current,
      parsed.groups.flatMap((g) => g.materials),
    ).map((p) => {
      const merged = mergeToolMaterial(
        current.find((m) => m.id === p.choice),
        p.incoming,
      )
      const enriched = toolImportDefaults(merged, dictionaries)
      notices.push(...enriched.warnings)
      // Only fill missing incoming values; preserve existing records on blank imports.
      return {
        ...p,
        incoming: {
          ...p.incoming,
          customs_company:
            p.incoming.customs_company ||
            (!merged.customs_company ? enriched.material.customs_company : undefined),
          name_en: p.incoming.name_en || (!merged.name_en ? enriched.material.name_en : undefined),
          hs_cn: p.incoming.hs_cn || (!merged.hs_cn ? enriched.material.hs_cn : undefined),
          hs_id: p.incoming.hs_id || (!merged.hs_id ? enriched.material.hs_id : undefined),
        },
      }
    })

    warnings.value = notices
  } catch (e) {
    toast.error('导入识别失败：' + String(e))
  } finally {
    busy.value = false
  }
}
function merged(p: ToolImportRow) {
  return mergeToolMaterial(
    rows.value.find((r) => r.id === p.choice),
    p.incoming,
  )
}
function applyImport() {
  const selected = (plans.value || []).filter((p) => p.choice !== 'skip'),
    ids = selected.map((p) => p.choice).filter((v) => typeof v === 'number')
  if (!selected.length) {
    toast.warning('没有选择要导入的物料')
    return
  }
  if (new Set(ids).size !== ids.length) {
    toast.warning('同一旧物料被重复选中，请调整')
    return
  }
  const materials = selected.map(merged)
  if (materials.some((m) => !m.tool_kind)) {
    toast.warning('请先确认每条物料的类别')
    return
  }
  void save(materials)
}
function bulkCurrency(e: Event) {
  const input = e.target as HTMLSelectElement
  if (!input.value) return
  for (const p of plans.value || []) if (!merged(p).purchase_currency) p.incoming.purchase_currency = input.value
  input.value = ''
}
async function imageFile(e: Event) {
  const input = e.target as HTMLInputElement,
    file = input.files?.[0],
    record = editing.value
  input.value = ''
  if (!file || !record || !editable.value) return
  if (file.size > 5 * 1024 * 1024) {
    toast.error('图片不能超过 5MB')
    return
  }
  busy.value = true
  try {
    record.image = await fileToDataUrl(file)
  } catch (e) {
    toast.error(String(e))
  } finally {
    busy.value = false
  }
}
function saved(profile: SupplierDict) {
  if (!editing.value) return
  editing.value.supplier = profile.full || profile.keyword
  editing.value.customs_company = supplierCustomsCompany(profile)
  names.value.push(profile.full || '', supplierCustomsCompany(profile))
  void refresh()
}
function numeric(m: Material, k: (typeof numberFields)[number][0] | 'purchase_price', ev: Event) {
  const s = (ev.target as HTMLInputElement).value
  const n = Number(s)
  if (n < 0 || n > 999999999 || !Number.isFinite(n)) return
  if (k === 'purchase_price') m[k] = s === '' ? null : Number(n.toFixed(6))
  else m[k] = s === '' ? undefined : n
}
function clearFilters() {
  query.value = ''
  filters.value = {}
}
</script>
<template>
  <section class="directory-page" aria-label="工具及非生产物料">
    <IndoPageHeader
      :icon="Wrench"
      title="工具及非生产物料"
      subtitle="维护工具、机器设备的采购价格与装箱基准，关联货号仅供参考。"
    >
      <template #summary>
        <IndoBadge>{{ rows.length }} 条物料</IndoBadge>
      </template>
      <template #actions>
        <IndoButton variant="outline" :disabled="!editable || busy || loading" @click="matchHs">
          <ScanLine :size="15" />
          HS 自动匹配
        </IndoButton>
        <IndoButton variant="outline" :disabled="!editable || busy" @click="fileInput?.click()">
          <Upload :size="15" />
          Excel 导入
        </IndoButton>
        <input name="tool-import-file" ref="fileInput" hidden type="file" accept=".xlsx" @change="importFile" />
        <ImportTemplateDownload kind="tools" />
        <IndoButton :disabled="!editable || busy" @click="edit({})">
          <Plus :size="15" />
          新增物料
        </IndoButton>
      </template>
    </IndoPageHeader>
    <div class="filter-line">
      <label class="search-field">
        <Search :size="16" />
        <input
          id="tool-materials-search"
          name="tool-materials-search"
          v-model="query"
          type="search"
          placeholder="搜索名称 / 编码 / 关联货号 / 类别 / 供应商"
        />
      </label>
      <IndoColumnFilter
        v-for="k in ['tool_kind', 'supplier', 'active'] as const"
        :key="k"
        v-model="filters[k]"
        :label="labels[k]"
        :options="toolFilterOptions(rows, k)"
      />
      <IndoButton size="sm" variant="ghost" @click="clearFilters">重置筛选</IndoButton>
      <details class="tool-extra-filters">
        <summary>更多列筛选</summary>
        <div class="chip-line">
          <IndoColumnFilter
            v-for="k in toolFilterFields.filter((k) => !['tool_kind', 'supplier', 'active'].includes(k))"
            :key="k"
            v-model="filters[k]"
            :label="labels[k]"
            :options="toolFilterOptions(rows, k)"
          />
        </div>
      </details>
    </div>
    <IndoDirectoryTable
      class="tool-directory"
      :rows="filtered"
      :row-key="(r, i) => r.id ?? i"
      :loading="loading"
      :error="error"
      label="工具与设备目录"
      :page-size="10"
      @retry="refresh"
    >
      <template #head>
        <tr>
          <th v-for="k in toolFilterFields" :key="k">{{ labels[k] }}</th>
          <th class="tool-row-action">操作</th>
        </tr>
      </template>
      <template #default="{ row }">
        <tr :class="{ 'muted-row': row.active === false }">
          <td v-for="k in toolFilterFields" :key="k">
            <button v-if="k === 'image' && row.image" aria-label="预览图片" @click="previewImage = row.image">
              <img class="thumb" :src="row.image" alt="物料图" />
            </button>
            <IndoBadge v-else-if="k === 'active'" :tone="row.active === false ? 'slate' : 'emerald'">
              {{ row.active === false ? '停用' : '启用' }}
            </IndoBadge>
            <IndoBadge v-else-if="k === 'tool_kind'" :tone="row.tool_kind === '机器设备' ? 'blue' : 'teal'">
              {{ row.tool_kind || '—' }}
            </IndoBadge>
            <span v-else>{{ row[k] ?? '—' }}</span>
          </td>
          <td class="tool-row-action">
            <button class="data-link" @click="edit(row)">{{ editable ? '编辑' : '查看' }}</button>
          </td>
        </tr>
      </template>
    </IndoDirectoryTable>
    <IndoModal
      :open="!!editing"
      :title="editing?.id ? (editable ? '编辑工具及非生产物料' : '查看工具及非生产物料') : '新增工具及非生产物料'"
      size="lg"
      @update:open="!$event && !busy && (editing = null)"
    >
      <form v-if="editing" id="tool-record" @submit.prevent="saveEdit">
        <fieldset class="form-grid" :disabled="!editable || busy">
          <label>
            类别
            <select name="tool-kind" v-model="editing.tool_kind">
              <option v-for="k in toolKinds" :key="k">{{ k }}</option>
            </select>
          </label>
          <label>
            走货单位
            <select name="tool-unit" v-model="editing.unit_kg">
              <option v-for="u in ['PCE', 'SET', 'KGM', 'TNE', 'MTR']" :key="u">{{ u }}</option>
            </select>
          </label>
          <label>
            启用
            <input name="tool-active" v-model="editing.active" type="checkbox" role="switch" />
          </label>
          <label>
            采购单价
            <input
              name="tool-purchase-price"
              type="number"
              min="0"
              max="999999999"
              step="0.000001"
              :value="editing.purchase_price ?? ''"
              @input="numeric(editing, 'purchase_price', $event)"
            />
          </label>
          <label>
            币种
            <select name="tool-currency" v-model="editing.purchase_currency">
              <option :value="null">请选择币种</option>
              <option v-for="c in toolCurrencies" :key="c.value" :value="c.value">{{ c.label }}</option>
            </select>
          </label>
          <label v-for="[key, label] in textFields" :key="key">
            {{ label }}
            <input
              :name="'tool-' + key"
              v-model="editing[key]"
              :list="key === 'customs_company' ? 'tool-companies' : undefined"
              :maxlength="['related_product_code', 'material_code', 'hs_cn', 'hs_id'].includes(key) ? 64 : 256"
              :required="key === 'name_zh'"
            />
          </label>
          <label v-for="[key, label] in numberFields" :key="key">
            {{ label }}
            <input
              :name="'tool-' + key"
              type="number"
              min="0"
              max="999999999"
              step="any"
              :value="editing[key]"
              @input="numeric(editing, key, $event)"
            />
          </label>
        </fieldset>
        <div class="action-line">
          <button v-if="editing.image" type="button" aria-label="预览图片" @click="previewImage = editing.image">
            <img class="thumb" :src="editing.image" alt="物料图" />
          </button>
          <input
            name="tool-image-file"
            ref="imageInput"
            hidden
            type="file"
            accept="image/png,image/jpeg,image/gif,image/webp"
            @change="imageFile"
          />
          <IndoButton variant="outline" :disabled="!editable || busy" @click="imageInput?.click()">
            选择 / 更换图片
          </IndoButton>
          <SupplierProfileEditor :name="editing.supplier || ''" :disabled="!editable || busy" @saved="saved" />
        </div>
      </form>
      <template #footer>
        <IndoButton type="submit" form="tool-record" :disabled="!editable" :loading="busy">保存</IndoButton>
      </template>
    </IndoModal>
    <IndoModal
      :open="!!hsPreview"
      title="核对 HS 字典候选"
      description="只补启用物料的空白编码。多项匹配请逐条选择。"
      size="xl"
      @update:open="!$event && !busy && (hsPreview = null)"
    >
      <IndoTableShell label="HS 匹配预览">
        <template #head>
          <tr>
            <th>物料 / 规格</th>
            <th>当前中国 / 印尼编码</th>
            <th>字典关键词与候选编码</th>
            <th>保存后中国 / 印尼编码</th>
          </tr>
        </template>
        <tr v-for="p in hsPreview" :key="p.material.id">
          <td>{{ p.material.name_zh }} · {{ p.material.spec }}</td>
          <td>{{ p.material.hs_cn || '—' }} / {{ p.material.hs_id || '—' }}</td>
          <td>
            <select
              name="tool-hs-candidate"
              v-if="p.candidates.length"
              v-model="p.choice"
              :disabled="busy"
              aria-label="HS 候选"
            >
              <option :value="-1">跳过</option>
              <option v-for="(c, i) in p.candidates" :key="i" :value="i">
                {{ c.keyword }} · {{ c.hsCN }} / {{ c.hsID }}
              </option>
            </select>
            <span v-else>未匹配，请人工填写或维护字典</span>
          </td>
          <td>
            {{ (p.choice >= 0 ? fillMissingToolHs(p.material, p.candidates[p.choice]) : p.material).hs_cn || '—' }}
            /
            {{ (p.choice >= 0 ? fillMissingToolHs(p.material, p.candidates[p.choice]) : p.material).hs_id || '—' }}
          </td>
        </tr>
      </IndoTableShell>
      <template #footer>
        <IndoButton :loading="busy" :disabled="!editable" @click="confirmHs">确认填入并保存</IndoButton>
      </template>
    </IndoModal>
    <IndoModal
      :open="!!plans"
      title="核对工具物料导入"
      description="核对档案、包装基准、采购单价及币种。空白保留旧资料。"
      size="wide"
      @update:open="!$event && !busy && (plans = null)"
    >
      <template v-if="plans">
        <details v-if="warnings.length" class="notice-amber">
          <summary>{{ warnings.length }} 项提示</summary>
          <p v-for="(w, i) in warnings" :key="i">{{ w }}</p>
        </details>
        <div class="action-line">
          <IndoBadge>新增 {{ plans.filter((p) => p.choice === 'new').length }}</IndoBadge>
          <IndoBadge tone="blue">更新 {{ plans.filter((p) => typeof p.choice === 'number').length }}</IndoBadge>
          <IndoBadge tone="slate">跳过 {{ plans.filter((p) => p.choice === 'skip').length }}</IndoBadge>
          <IndoButton variant="outline" :disabled="busy" @click="plans.forEach((p) => (p.choice = 'skip'))">
            全部跳过
          </IndoButton>
          <IndoButton
            variant="outline"
            :disabled="busy"
            @click="
              plans = planToolImport(
                rows,
                plans.map((p) => p.incoming),
              )
            "
          >
            恢复自动匹配
          </IndoButton>
          <select
            name="tool-import-default-currency"
            :disabled="busy"
            aria-label="未注明币种统一设为"
            @change="bulkCurrency"
          >
            <option value="">未注明币种统一设为</option>
            <option v-for="c in toolCurrencies" :key="c.value" :value="c.value">{{ c.label }}</option>
          </select>
        </div>
        <IndoTableShell label="导入物料预览">
          <template #head>
            <tr>
              <th>图片</th>
              <th>物料 / 规格 / 关联货号 / 供应商</th>
              <th>单位 / 单毛重 / 单净重</th>
              <th>报关公司 / 英文名 / HS</th>
              <th>采购单价 / 币种</th>
              <th>类别</th>
              <th>处理方式</th>
            </tr>
          </template>
          <tr v-for="(p, i) in plans" :key="i">
            <td><img v-if="p.incoming.image" class="thumb" :src="p.incoming.image" alt="导入图片" /></td>
            <td>
              {{ p.incoming.name_zh }}
              <br />
              {{ p.incoming.spec || '未填规格' }} · {{ p.incoming.related_product_code || '无关联货号' }} ·
              {{ p.incoming.supplier }}
            </td>
            <td>
              {{ p.incoming.unit_kg || 'PCE' }} · {{ p.incoming.gross_per_pc ?? '—' }} /
              {{ p.incoming.net_per_pc ?? '—' }}
            </td>
            <td>
              <input
                name="tool-import-customs-company"
                v-model="p.incoming.customs_company"
                list="tool-companies"
                aria-label="报关公司"
                :disabled="busy"
              />
              <br />
              {{ p.incoming.name_en }} · {{ p.incoming.hs_cn }} / {{ p.incoming.hs_id }}
            </td>
            <td>
              {{ merged(p).purchase_price ?? '—' }}
              <select
                name="tool-import-currency"
                :value="merged(p).purchase_currency || ''"
                aria-label="采购币种"
                :disabled="busy"
                @change="p.incoming.purchase_currency = ($event.target as HTMLSelectElement).value"
              >
                <option value="">请选择币种</option>
                <option v-for="c in toolCurrencies" :key="c.value" :value="c.value">{{ c.label }}</option>
              </select>
            </td>
            <td>
              <select
                name="tool-import-kind"
                v-model="p.incoming.tool_kind"
                aria-label="物料类别"
                :disabled="busy"
              >
                <option v-for="k in toolKinds" :key="k">{{ k }}</option>
              </select>
            </td>
            <td>
              <select name="tool-import-choice" v-model="p.choice" aria-label="处理方式" :disabled="busy">
                <option value="skip">跳过</option>
                <option value="new">作为新物料添加</option>
                <option v-for="r in p.candidates" :key="r.id" :value="r.id">
                  更新 #{{ r.id }} {{ r.name_zh }} / {{ r.spec }} / {{ r.related_product_code }} / {{ r.supplier }}
                </option>
              </select>
            </td>
          </tr>
        </IndoTableShell>
      </template>
      <template #footer>
        <IndoButton :loading="busy" :disabled="!editable" @click="applyImport">确认并保存</IndoButton>
      </template>
    </IndoModal>
    <datalist id="tool-companies"><option v-for="n in companies" :key="n" :value="n" /></datalist>
    <IndoModal :open="!!previewImage" title="物料图片" size="lg" @update:open="!$event && (previewImage = '')">
      <img class="image-preview" :src="previewImage" alt="物料图片预览" />
    </IndoModal>
  </section>
</template>
