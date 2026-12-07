<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowUp, ArrowDown, Plus, Upload } from '@lucide/vue'
import type { Dictionaries, Material, SupplierDict } from '../../api/client'
import { MATERIAL_CATEGORIES, inferMaterialCategory } from '../../utils/engineeringImport'
import { resolveMaterialTranslation } from '../../utils/materialTranslate'
import { mergeImportedMaterials } from '../../utils/materialImportMerge'
import {
  materialCustomsCompany,
  supplierDisplayName,
  supplierProfileForName,
  supplierCustomsCompany,
  supplierAutocompleteOptions,
} from '../../utils/supplierProfiles'
import { askConfirm } from '../../components/ui/confirm'
import { toast } from '../../components/ui/toast'
import IndoBadge from '../../components/ui/IndoBadge.vue'
import IndoTableShell from '../../components/ui/IndoTableShell.vue'
import IndoEmptyState from '../../components/ui/IndoEmptyState.vue'
import IndoButton from '../../components/ui/IndoButton.vue'
import IndoNumber from '../../components/ui/IndoNumber.vue'
import SupplierProfileEditor from '../../components/SupplierProfileEditor.vue'
import ProductImageCell from './ProductImageCell.vue'
import { linkSavedProfile } from './productSupplierSync'
import { readMaterialWorkbook } from './productImport'
const rows = defineModel<Material[]>({ required: true })
const props = defineProps<{ dicts: Dictionaries; productCode: string; disabled: boolean }>()
const emit = defineEmits<{ committed: [profile: SupplierDict]; pending: [change: number] }>()
const fileInput = ref<HTMLInputElement>()
const supplierOptions = computed(() => supplierAutocompleteOptions(props.dicts.suppliers))
const nums = [
  ['usage_qty', '用量'],
  ['gross_per_pc', '单毛重'],
  ['net_per_pc', '单净重'],
  ['qty_per_carton', '件/箱'],
  ['weight_per_carton', '箱重'],
  ['length', '长'],
  ['width', '宽'],
  ['height', '高'],
] as const
const ids = new WeakMap<Material, number>()
let serial = 0
function rowKey(m: Material) {
  if (!ids.has(m)) ids.set(m, ++serial)
  return ids.get(m)!
}
function add() {
  rows.value.push({
    product_code: props.productCode,
    item_no: '',
    name_zh: '',
    name_en: '',
    spec: '',
    category: '',
    supplier: '',
    hs_cn: '',
    hs_id: '',
    gross_per_pc: 0,
    net_per_pc: 0,
    qty_per_carton: 0,
    weight_per_carton: 0,
    unit_kg: 'KGM',
    active: true,
  })
}
async function del(m: Material) {
  if (
    !props.disabled &&
    (await askConfirm({
      title: '删除该物料？',
      description: m.name_zh || '保存货号后生效。',
      confirmLabel: '删除',
    }))
  )
    rows.value = rows.value.filter((r) => r !== m)
}
function move(i: number, delta: number) {
  if (props.disabled || i + delta < 0 || i + delta >= rows.value.length) return
  const [m] = rows.value.splice(i, 1)
  rows.value.splice(i + delta, 0, m)
}
function patchName(m: Material, name: string) {
  m.name_zh = name
  if (!m.name_en?.trim()) m.name_en = resolveMaterialTranslation(name, props.dicts.translations)
}
function patchSupplier(m: Material, name: string) {
  m.supplier = name
  const profile = supplierProfileForName(name, props.dicts.suppliers)
  m.customs_company = profile ? supplierCustomsCompany(profile) : ''
}
function saved(m: Material, profile: SupplierDict) {
  Object.assign(m, linkSavedProfile(m, profile))
  emit('committed', profile)
}
function autoFillHs() {
  const dict = props.dicts.hs.filter((d) => d.keyword)
  if (!dict.length) {
    toast.warning('字典里没有 HS 关键字')
    return
  }
  let filled = 0
  const next = rows.value.map((m) => {
    const name = m.name_zh || ''
    if (!name) return m
    const hit = dict.find((d) => name.includes(d.keyword))
    if (!hit) return m
    // 字典即权威：命中即覆盖（含已填错的，如内置规则给的螺丝 HS）
    const newCn = hit.hsCN || m.hs_cn
    const newId = hit.hsID || m.hs_id
    if (newCn === m.hs_cn && newId === m.hs_id) return m
    filled++
    return { ...m, hs_cn: newCn, hs_id: newId }
  })
  rows.value = next
  toast.success(`HS 自动填充：${filled} 行`)
}
function autoFillSupplier() {
  const dict = props.dicts.suppliers.filter((d) => d.keyword)
  if (!dict.length) {
    toast.warning('供应商汇总里没有可用公司资料')
    return
  }
  let filled = 0
  const next = rows.value.map((m) => {
    const sup = (m.supplier || '').trim()
    if (!sup) return m
    const hit = dict.find((d) => sup.includes(d.keyword) || d.keyword === sup || (d.full && sup.includes(d.full)))
    const newSup = hit?.full || sup
    const newCustoms = hit ? supplierCustomsCompany(hit) : m.customs_company
    if (newSup === m.supplier && newCustoms === m.customs_company) return m
    filled++
    return { ...m, supplier: newSup, customs_company: newCustoms }
  })
  rows.value = next
  toast.success(`供应商及报关公司已关联：${filled} 行`)
}

function autoFillEnglish() {
  let filled = 0
  let unresolved = 0
  const next = rows.value.map((m) => {
    if ((m.name_en || '').trim()) return m
    const nameZh = (m.name_zh || '').trim()
    if (!nameZh) return m
    const nameEn = resolveMaterialTranslation(nameZh, props.dicts.translations)
    if (!nameEn) {
      unresolved++
      return m
    }
    filled++
    return { ...m, name_en: nameEn }
  })
  rows.value = next
  if (filled) toast.success(`英文名已补齐 ${filled} 行${unresolved ? `，另有 ${unresolved} 行需人工翻译` : ''}`)
  else if (unresolved) toast.warning(`${unresolved} 行未匹配到术语，请人工填写英文名`)
  else toast.info('没有需要补充的英文名')
}

async function importFile(e: Event) {
  const input = e.target as HTMLInputElement,
    file = input.files?.[0]
  input.value = ''
  if (!file || props.disabled) return
  emit('pending', 1)
  try {
    const imported = await readMaterialWorkbook(file, props.productCode, props.dicts)
    if (!imported.length) {
      toast.warning('未识别到有效物料行')
      return
    }
    const result = mergeImportedMaterials(rows.value, imported)
    rows.value = result.rows.map((m) => ({
      ...m,
      name_en: m.name_en || resolveMaterialTranslation(m.name_zh || '', props.dicts.translations),
      category: m.category || inferMaterialCategory([m.name_zh, m.spec].join(' ')),
    }))
    toast.success('已更新 ' + result.updated + ' 行，新增 ' + result.added + ' 行。请核对后保存')
    if (result.conflicts.length) toast.warning('已跳过匹配不唯一的物料：' + result.conflicts.join('、'))
  } catch (e) {
    toast.error('导入失败：' + String(e))
  } finally {
    emit('pending', -1)
  }
}
</script>
<template>
  <div class="action-line">
    <IndoButton size="sm" :disabled="disabled" @click="add">
      <Plus :size="14" />
      新增物料
    </IndoButton>
    <IndoButton size="sm" variant="outline" :disabled="disabled" @click="fileInput?.click()">
      <Upload :size="14" />
      Excel 导入
    </IndoButton>
    <input
      name="product-material-import"
      ref="fileInput"
      hidden
      type="file"
      accept=".xls,.xlsx"
      @change="importFile"
    />
    <IndoButton size="sm" variant="outline" :disabled="disabled" @click="autoFillEnglish">英文名翻译</IndoButton>
    <IndoButton size="sm" variant="outline" :disabled="disabled" @click="autoFillHs">HS 自动填充</IndoButton>
    <IndoButton size="sm" variant="outline" :disabled="disabled" @click="autoFillSupplier">供应商扩展</IndoButton>
    <span class="small-note">
      HS {{ dicts.hs.length }} · 供应商 {{ dicts.suppliers.length }} · 翻译 {{ dicts.translations.length }}
    </span>
  </div>
  <datalist id="material-categories"><option v-for="c in MATERIAL_CATEGORIES" :key="c" :value="c" /></datalist>
  <datalist id="material-suppliers">
    <option v-for="o in supplierOptions" :key="o.value" :value="o.value">{{ o.searchText }}</option>
  </datalist>
  <IndoEmptyState v-if="!rows.length" title="暂无外购物料" />
  <IndoTableShell v-else label="外购物料明细" class="sheet-table">
    <template #head>
      <tr>
        <th
          v-for="l in [
            '顺序',
            '图片',
            '料号',
            '中文名',
            '英文名',
            '规格',
            '类别',
            '物料编码',
            '供应商',
            '报关公司',
            '中国 HS',
            '印尼 HS',
            ...nums.map((n) => n[1]),
            '单位',
            '状态',
            '操作',
          ]"
          :key="l"
        >
          {{ l }}
        </th>
      </tr>
    </template>
    <tr v-for="(m, i) in rows" :key="rowKey(m)" :class="{ 'muted-row': m.active === false }">
      <td>
        {{ i + 1 }}
        <div class="row-actions">
          <button aria-label="上移物料" :disabled="disabled || i === 0" @click="move(i, -1)">
            <ArrowUp :size="13" />
          </button>
          <button aria-label="下移物料" :disabled="disabled || i === rows.length - 1" @click="move(i, 1)">
            <ArrowDown :size="13" />
          </button>
        </div>
      </td>
      <td><ProductImageCell v-model="m.image_id" :disabled="disabled" @pending="$emit('pending', $event)" /></td>
      <td><input name="material-item-no" v-model="m.item_no" aria-label="料号" :disabled="disabled" /></td>
      <td>
        <input
          name="material-chinese-name"
          :value="m.name_zh"
          aria-label="中文名"
          class="wide-field"
          :disabled="disabled"
          @input="patchName(m, ($event.target as HTMLInputElement).value)"
        />
      </td>
      <td>
        <input
          name="material-english-name"
          v-model="m.name_en"
          class="wide-field"
          aria-label="英文名"
          :disabled="disabled"
        />
      </td>
      <td><input name="material-spec" v-model="m.spec" aria-label="规格" :disabled="disabled" /></td>
      <td>
        <input
          name="material-category"
          v-model="m.category"
          list="material-categories"
          aria-label="类别"
          :disabled="disabled"
        />
      </td>
      <td><input name="material-code" v-model="m.material_code" aria-label="物料编码" :disabled="disabled" /></td>
      <td>
        <input
          name="material-supplier"
          :value="supplierDisplayName(m.supplier || '', dicts.suppliers)"
          class="wide-field"
          list="material-suppliers"
          aria-label="供应商"
          :disabled="disabled"
          @input="patchSupplier(m, ($event.target as HTMLInputElement).value)"
        />
        <SupplierProfileEditor :name="m.supplier || ''" :disabled="disabled" @saved="saved(m, $event)" />
      </td>
      <td>
        <input
          name="material-customs-company"
          :value="materialCustomsCompany(m, dicts.suppliers)"
          aria-label="报关公司"
          placeholder="随供应商档案带入"
          readonly
        />
      </td>
      <td><input name="material-hs-cn" v-model="m.hs_cn" aria-label="中国 HS" :disabled="disabled" /></td>
      <td><input name="material-hs-id" v-model="m.hs_id" aria-label="印尼 HS" :disabled="disabled" /></td>
      <td v-for="[k, l] in nums" :key="k">
        <IndoNumber
          :model-value="m[k] ?? (k === 'usage_qty' ? 1 : undefined)"
          :label="l"
          :disabled="disabled"
          @update:model-value="m[k] = $event"
        />
      </td>
      <td>
        <select
          name="material-unit"
          :value="m.unit_kg || 'KGM'"
          aria-label="单位"
          :disabled="disabled"
          @change="m.unit_kg = ($event.target as HTMLSelectElement).value"
        >
          <option v-for="u in ['PCE', 'KGM', 'MTR', 'SET', 'PAR', 'ROLL', 'TNE']" :key="u">{{ u }}</option>
        </select>
      </td>
      <td>
        <button
          :disabled="disabled"
          :aria-label="m.active === false ? '启用物料' : '停用物料'"
          @click="m.active = m.active === false"
        >
          <IndoBadge :tone="m.active === false ? 'slate' : 'emerald'">
            {{ m.active === false ? '停用' : '启用' }}
          </IndoBadge>
        </button>
      </td>
      <td><button class="data-link danger" :disabled="disabled" @click="del(m)">删除物料</button></td>
    </tr>
  </IndoTableShell>
</template>
