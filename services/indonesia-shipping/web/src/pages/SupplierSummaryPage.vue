<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Building2, Plus, RefreshCw, Search } from '@lucide/vue'
import axios from 'axios'
import { api, type Dictionaries, type SupplierDict } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { useNavigationDraft } from '../auth/navigationState'
import { supplierSummaryRows, HUASHENGYI_FULL_NAME, supplierCustomsCompany } from '../utils/supplierProfiles'
import { supplierEditableFields } from '../utils/supplierProfileEdit'
import {
  sortSuppliersByDisplayName,
  supplierFilterOptions,
  supplierFilterValue,
  type SupplierFilterField,
} from '../utils/supplierFilters'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import IndoButton from '../components/ui/IndoButton.vue'
import IndoBadge from '../components/ui/IndoBadge.vue'
import IndoDirectoryTable from '../components/ui/IndoDirectoryTable.vue'
import IndoColumnFilter from '../components/ui/IndoColumnFilter.vue'
import IndoModal from '../components/ui/IndoModal.vue'
import { askConfirm } from '../components/ui/confirm'
import { toast } from '../components/ui/toast'
import { useDirectoryLoad } from '../components/ui/useDirectoryLoad'
interface Usage {
  type: string
  id: number
  document: string | null
  productCode: string | null
  materialCode: string | null
  materialName: string | null
  supplier: string | null
}
interface UsageReport {
  name: string
  total: number
  usages: Usage[]
  truncated: boolean
}
const auth = useAuth(),
  editable = computed(() => auth.canEdit('products'))
const {
  data: rows,
  loading,
  error,
  refresh,
} = useDirectoryLoad<SupplierDict[]>(
  [],
  async () => (await api.get<Dictionaries>('/dictionaries')).data.suppliers || [],
)
onMounted(refresh)
const query = ref(''),
  filters = ref<Partial<Record<SupplierFilterField, string[]>>>({}),
  busy = ref(false),
  original = ref<SupplierDict | null>(null),
  draft = ref<SupplierDict | null>(null),
  usage = ref<UsageReport | null>(null)
useNavigationDraft(() => !!draft.value, busy)
const columns = [
  ['displayName', '供应商显示名称'],
  ['customsCompany', '报关公司'],
] as const
const sellerFields = supplierEditableFields.filter(([key]) => key !== 'keyword' && key !== 'customs')
const filtered = computed(() =>
  sortSuppliersByDisplayName(supplierSummaryRows(rows.value)).filter(
    (r) =>
      columns.every(([k]) => !filters.value[k]?.length || filters.value[k]!.includes(supplierFilterValue(r, k))) &&
      [
        r.keyword,
        r.full,
        r.nameEn,
        r.contact,
        supplierCustomsCompany(r),
        r.seller.full,
        r.seller.nameEn,
        r.seller.contact,
      ].some((v) => v?.toLowerCase().includes(query.value.trim().toLowerCase())),
  ),
)
const missing = computed(() => rows.value.filter((r) => !r.customs?.trim()).length)
function open(r?: SupplierDict) {
  if (!editable.value || busy.value) return
  original.value = r || null
  draft.value = r
    ? {
        ...Object.fromEntries(supplierEditableFields.map(([k]) => [k, r[k]])),
        keyword: r.keyword,
        customs: supplierCustomsCompany(r),
      }
    : { keyword: '' }
}
async function save() {
  const d = draft.value
  if (!d || !editable.value || busy.value) return
  const full = d.full?.trim(),
    customs = d.customs?.trim()
  if (!full || !customs) {
    toast.warning(!full ? '请填写公司中文名称' : '请选择或填写报关公司')
    return
  }
  const payload = { ...d, full, keyword: d.keyword.trim() || full, customs }
  busy.value = true
  try {
    if (original.value?.id) await api.put('/dictionaries/suppliers/' + original.value.id, payload)
    else await api.post('/dictionaries/suppliers', payload)
    draft.value = null
    toast.success('供应商资料已保存')
    await refresh()
  } catch {
  } finally {
    busy.value = false
  }
}
async function remove(r: SupplierDict) {
  if (
    !editable.value ||
    !r.id ||
    busy.value ||
    !(await askConfirm({
      title: '删除该供应商？',
      description: '被物料、采购单或走货资料引用时，将列出占用明细。',
      confirmLabel: '删除',
    }))
  )
    return
  busy.value = true
  try {
    await api.delete('/dictionaries/suppliers/' + r.id, {
      skipErrorToast: true,
    } as import('axios').AxiosRequestConfig)
    toast.success('已删除供应商')
    await refresh()
  } catch (e) {
    const resp = axios.isAxiosError(e) ? e.response : undefined
    if (resp?.status === 409 && Array.isArray(resp.data?.usages))
      usage.value = { ...resp.data, name: supplierFilterValue(r, 'displayName') }
    else toast.error(resp?.data?.error || '删除失败：' + String(e))
  } finally {
    busy.value = false
  }
}
function clearFilters() {
  query.value = ''
  filters.value = {}
}
</script>
<template>
  <section class="directory-page" aria-label="供应商汇总">
    <IndoPageHeader :icon="Building2" title="供应商汇总" subtitle="逐档核对报关公司与合同卖方资料。">
      <template #summary>
        <IndoBadge>{{ rows.length }} 家供应商</IndoBadge>
        <IndoBadge v-if="missing" tone="amber">{{ missing }} 家未填报关公司</IndoBadge>
      </template>
      <template #actions>
        <IndoButton variant="outline" :disabled="loading || busy" @click="refresh">
          <RefreshCw :size="14" />
          刷新
        </IndoButton>
        <IndoButton :disabled="!editable || busy" @click="open()">
          <Plus :size="15" />
          新增供应商
        </IndoButton>
      </template>
    </IndoPageHeader>
    <div class="filter-line">
      <label class="search-field">
        <Search :size="16" />
        <input
          id="supplier-summary-search"
          name="supplier-summary-search"
          v-model="query"
          type="search"
          placeholder="搜索供应商、报关公司、合同公司或联系人"
        />
      </label>
      <IndoColumnFilter
        v-for="[k, l] in columns"
        :key="k"
        v-model="filters[k]"
        :label="l"
        :options="supplierFilterOptions(rows, k)"
      />
      <IndoButton variant="ghost" size="sm" @click="clearFilters">重置筛选</IndoButton>
    </div>
    <p class="small-note">
      按显示名称拼音排序。华胜益报关时，合同使用华胜益卖方档案。其他报关方式使用本供应商档案。
    </p>
    <IndoDirectoryTable
      :rows="filtered"
      :row-key="(r) => r.id ?? r.keyword"
      :page-size="30"
      label="供应商汇总"
      :loading="loading"
      :error="error"
      @retry="refresh"
    >
      <template #head>
        <tr>
          <th>供应商显示名称</th>
          <th>对应报关公司</th>
          <th v-for="[k, l] in sellerFields" :key="k">合同{{ l }}</th>
          <th>合同资料</th>
          <th>操作</th>
        </tr>
      </template>
      <template #default="{ row }">
        <tr>
          <td>
            <b>{{ supplierFilterValue(row, 'displayName') }}</b>
          </td>
          <td>
            {{ supplierCustomsCompany(row) }}
            <IndoBadge v-if="!row.customs?.trim()" tone="amber">待补充</IndoBadge>
          </td>
          <td v-for="[k] in sellerFields" :key="k">{{ row.seller[k] || '—' }}</td>
          <td>
            <IndoBadge :tone="sellerFields.every(([k]) => row.seller[k]?.trim()) ? 'emerald' : 'amber'">
              {{ sellerFields.every(([k]) => row.seller[k]?.trim()) ? '齐全' : '待补充' }}
            </IndoBadge>
          </td>
          <td>
            <div class="row-actions">
              <button class="data-link" :disabled="!editable || busy" @click="open(row)">编辑</button>
              <button class="data-link danger" :disabled="!editable || busy" @click="remove(row)">删除</button>
            </div>
          </td>
        </tr>
      </template>
    </IndoDirectoryTable>
    <IndoModal
      :open="!!draft"
      :title="original ? '编辑供应商' : '新增供应商'"
      description="显示名称须唯一，留空时使用公司中文名称。"
      size="lg"
      @update:open="!$event && !busy && (draft = null)"
    >
      <fieldset v-if="draft" class="form-grid" :disabled="!editable || busy">
        <label v-for="[k, l] in supplierEditableFields" :key="k">
          {{ l }}
          <input
            :name="'supplier-' + k"
            v-model="draft[k]"
            :type="k === 'email' ? 'email' : 'text'"
            :required="k === 'full' || k === 'customs'"
            :maxlength="k === 'keyword' ? 128 : undefined"
            :list="k === 'customs' ? 'supplier-customs' : undefined"
          />
          <small
            v-if="k === 'email' && draft.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(draft.email)"
            class="small-note"
          >
            请核对邮箱格式
          </small>
        </label>
        <datalist id="supplier-customs">
          <option v-if="draft.full" :value="draft.full" />
          <option :value="HUASHENGYI_FULL_NAME" />
        </datalist>
      </fieldset>
      <template #footer>
        <IndoButton :loading="busy" :disabled="!editable" @click="save">保存</IndoButton>
      </template>
    </IndoModal>
    <IndoModal :open="!!usage" title="无法删除供应商" size="xl" @update:open="!$event && (usage = null)">
      <template v-if="usage">
        <p>{{ usage.name }} 共被 {{ usage.total }} 条资料占用，请先处理对应的供应商关联。</p>
        <p v-if="usage.truncated">每类最多显示前 100 条，处理后可重新查看。</p>
        <IndoDirectoryTable
          label="供应商占用明细"
          :rows="usage.usages"
          :page-size="10"
          :row-key="(r) => r.type + '-' + r.id"
        >
          <template #head>
            <tr>
              <th
                v-for="l in [
                  '占用位置',
                  '记录 ID',
                  '单号 / 柜号',
                  '货号',
                  '物料编码',
                  '物料名称',
                  '资料中的供应商',
                ]"
                :key="l"
              >
                {{ l }}
              </th>
            </tr>
          </template>
          <template #default="{ row }">
            <tr>
              <td
                v-for="k in [
                  'type',
                  'id',
                  'document',
                  'productCode',
                  'materialCode',
                  'materialName',
                  'supplier',
                ] as const"
                :key="k"
              >
                {{ row[k] ?? '—' }}
              </td>
            </tr>
          </template>
        </IndoDirectoryTable>
      </template>
      <template #footer><IndoButton @click="usage = null">知道了</IndoButton></template>
    </IndoModal>
  </section>
</template>
