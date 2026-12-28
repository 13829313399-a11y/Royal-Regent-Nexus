<script setup lang="ts">
import SemiFeeWorkspace from './SemiFeeWorkspace.vue'
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { MapPin } from '@lucide/vue'
import { AxiosError } from 'axios'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { warehouseOperationsApi, type WarehouseLocation } from '@/api/warehouseOperations'
import { semiMasterApi, type SemiCatalog, type SemiMasterKind, type SemiMasterRecord } from '@/api/semiMaster'
import { getApiErrorMessage } from '@/lib/http'
import SemiMasterEditor from './SemiMasterEditor.vue'
import { semiIdentityKey, semiMatches, semiMasterLabels, semiSearchKey } from './semiPresentation'
import { warehouseRequestId } from './requestIdentity'
import SemiBinGroups from './SemiBinGroups.vue'
import { useAuthStore } from '@/stores/auth'
import { Plus, RefreshCw } from '@lucide/vue'
import { semiPartnerLabels } from './semiPresentation'

const props = defineProps<{ view: string }>()
const route = useRoute(),
  router = useRouter()
const masterIds = computed(() =>
  typeof route.query.master_ids === 'string'
    ? new Set(route.query.master_ids.split(',').filter(Boolean))
    : new Set<string>(),
)
const masterScoped = computed(() => !!masterIds.value.size || route.query.master_unresolved === '1')
const focusedRecord = (id: string) => !masterScoped.value || masterIds.value.has(id)
function clearMasterScope() {
  void router.replace({ query: { ...route.query, master_ids: undefined, master_unresolved: undefined } })
}
const catalog = ref<SemiCatalog>(),
  loading = ref(true),
  error = ref(''),
  notice = ref('')
const search = inject(semiSearchKey, ref(''))
const status = ref('ACTIVE')
const editor = ref<{ kind: SemiMasterKind; record?: SemiMasterRecord }>()
const location = ref<WarehouseLocation>()
const locationForm = ref<{ request_id: string; warehouse: string; bins: string; status: 'ACTIVE' | 'INACTIVE' }>()
const newWarehouse = ref(false)
const discardLocation = ref(false)
const initialBins = ref('')
const allWarehouses = computed(() => [...new Set(catalog.value?.locations.map((r) => r.warehouse) || [])])
const selectedWarehouse = ref('')
const partyType = ref('')
const auth = useAuthStore()
const maySeeQuotes = computed(
  () =>
    auth.can?.('semi_operations:read', 'huakang-c', 'pmc-warehouse') &&
    (auth.can?.('semi_operations:master', 'huakang-c', 'pmc-warehouse') ||
      auth.can?.('semi_operations:correct', 'huakang-c', 'pmc-warehouse')),
)
const quoteLane = computed(
  () => props.view === 'partners' && maySeeQuotes.value && !masterScoped.value && route.query.master_lane === 'quotes',
)
const quoteFactory = ref('')
watch(
  () => route.query.quote_factory,
  (id) => {
    quoteFactory.value = typeof id === 'string' ? id : ''
  },
  { immediate: true },
)
const activeKind = computed<SemiMasterKind>(() =>
  props.view === 'items'
    ? route.query.master_lane === 'states'
      ? 'PROCESS_STATE'
      : 'PRODUCT'
    : props.view === 'units'
      ? 'UNIT'
      : 'PARTNER',
)
const activeGroups = computed(() =>
  masterScoped.value
    ? kinds.value.filter((k) => catalog.value?.records.some((r) => r.kind === k && focusedRecord(r.id)))
    : [activeKind.value],
)
const visibleCount = computed(() =>
  props.view === 'locations'
    ? locations.value.length
    : activeGroups.value.reduce((sum, k) => sum + records(k).length, 0),
)
const currentFilters = computed(
  () =>
    !!(
      search.value ||
      selectedWarehouse.value ||
      partyType.value ||
      status.value !== (props.view === 'locations' || masterScoped.value ? 'ALL' : 'ACTIVE')
    ),
)
function resetFilters() {
  status.value = props.view === 'locations' || masterScoped.value ? 'ALL' : 'ACTIVE'
  selectedWarehouse.value = partyType.value = search.value = ''
}
function showGroup(lane?: string, factory?: string) {
  void router.replace({
    query: {
      ...route.query,
      master_lane: lane,
      quote_factory: factory,
      master_ids: undefined,
      master_unresolved: undefined,
    },
  })
}
const plan = ref<Awaited<ReturnType<typeof semiMasterApi.previewLocations>>>()
const previewing = ref(false)
const duplicateWarehouse = computed(
  () =>
    newWarehouse.value &&
    !!locationForm.value?.warehouse &&
    allWarehouses.value.some((w) => semiIdentityKey(w) === semiIdentityKey(locationForm.value?.warehouse)),
)
watch(
  () => [locationForm.value?.warehouse, locationForm.value?.bins, newWarehouse.value],
  (_new, _old, cleanup) => {
    plan.value = undefined
    previewing.value = false
    if (location.value || !locationForm.value || saving.value || frozen.value) return
    formError.value = ''
    const { request_id, warehouse, bins } = locationForm.value
    if (!warehouse || !bins || duplicateWarehouse.value) return
    let current = true
    previewing.value = true
    const timer = setTimeout(async () => {
      try {
        const data = await semiMasterApi.previewLocations({ request_id, warehouse, bins })
        if (current) plan.value = data
      } catch (e) {
        if (current) formError.value = getApiErrorMessage(e)
      } finally {
        if (current) previewing.value = false
      }
    }, 260)
    cleanup(() => {
      current = false
      clearTimeout(timer)
    })
  },
  { flush: 'sync' },
)

const saving = ref(false),
  frozen = ref(false),
  editorBusy = ref(false),
  formError = ref('')
const presetsRequest = ref('')
const canManage = computed(() => catalog.value?.can_manage === true)
const missingStates = computed(() => {
  const states = catalog.value?.records.filter((r) => r.kind === 'PROCESS_STATE') || []
  return ['裁片回仓', '车缝完成', '充棉完成', '手工完成', '待包装', '返修件'].flatMap((name, index) => {
    if (states.some((r) => semiIdentityKey(r.name) === semiIdentityKey(name))) return []
    const code = 'GX-0' + (index + 1)
    return [{ code, name, conflict: states.find((r) => semiIdentityKey(r.code) === semiIdentityKey(code)) }]
  })
})
const presetConflict = computed(() => missingStates.value.find((r) => r.conflict))
const titles: Record<string, string> = {
  items: '产品与加工状态',
  units: '计量单位',
  partners: '往来单位',
  locations: '仓库与仓位',
}
const matches = (value: string, state: string) =>
  (status.value === 'ALL' || state === status.value) && semiMatches(value, search.value)
const kinds = computed<SemiMasterKind[]>(() =>
  props.view === 'items' ? ['PRODUCT', 'PROCESS_STATE'] : props.view === 'units' ? ['UNIT'] : ['PARTNER'],
)
const records = (kind: SemiMasterKind) =>
  (catalog.value?.records ?? []).filter(
    (row) =>
      row.kind === kind &&
      (!partyType.value || row.partner_type === partyType.value) &&
      focusedRecord(row.id) &&
      matches(
        [
          row.code,
          row.name,
          row.style_no,
          row.part,
          row.partner_type_label,
          row.contact,
          row.phone,
          ...(row.aliases || []),
        ]
          .filter(Boolean)
          .join(' '),
        row.status,
      ),
  )
const locations = computed(() =>
  (catalog.value?.locations ?? []).filter(
    (row) =>
      (!selectedWarehouse.value || row.warehouse === selectedWarehouse.value) &&
      focusedRecord(row.id) &&
      matches(`${row.warehouse} ${row.code}`, row.status),
  ),
)
function unitName(row: SemiMasterRecord) {
  return (
    catalog.value?.records.find((r) => r.kind === 'UNIT' && r.code === row.unit_code)?.name || row.unit_code || '未设置'
  )
}

let ticket = 0
async function load(clear = false) {
  const current = ++ticket
  loading.value = true
  error.value = ''
  if (clear) catalog.value = undefined
  try {
    const result = await semiMasterApi.catalog()
    if (current === ticket) catalog.value = result
  } catch (e) {
    if (current === ticket) {
      catalog.value = undefined
      error.value = getApiErrorMessage(e)
    }
  } finally {
    if (current === ticket) loading.value = false
  }
}
watch(
  [() => props.view, () => auth.currentUser?.id, () => auth.authorizationVersion],
  () => {
    status.value = masterScoped.value || props.view === 'locations' ? 'ALL' : 'ACTIVE'
    partyType.value = selectedWarehouse.value = ''
    notice.value = ''
    editor.value = undefined
    locationForm.value = undefined
    editorBusy.value = false
    void load(true)
  },
  { immediate: true, flush: 'sync' },
)
watch(
  () => route.query.master_lane,
  () => {
    resetFilters()
    notice.value = ''
  },
)

watch(masterScoped, (v) => {
  if (v) {
    status.value = 'ALL'
    search.value = ''
  }
})
onBeforeUnmount(() => {
  ticket++
})
const canLeave = () => !saving.value && !frozen.value && !editorBusy.value && !presetsRequest.value
function guardLeaving() {
  if (!canLeave()) return false
  if (locationForm.value) {
    closeLocation()
    return !locationForm.value
  }
  if (editor.value) {
    editorPanel.value?.requestClose()
    return !editor.value
  }
  return true
}
const editorPanel = ref<InstanceType<typeof SemiMasterEditor>>()
const cannotSaveLocation = computed(
  () =>
    saving.value ||
    !locationForm.value ||
    (!frozen.value &&
      (location.value
        ? locationForm.value.status === location.value.status
        : !plan.value?.additions.length || previewing.value || duplicateWarehouse.value)),
)
onBeforeRouteLeave(guardLeaving)
onBeforeRouteUpdate(guardLeaving)
const stateLabel = (state: string) => (state === 'ACTIVE' ? '启用' : '停用')
function openLocation(row?: WarehouseLocation, warehouse?: string, create = false) {
  if (!canManage.value || saving.value) return
  newWarehouse.value = !row && (create || !allWarehouses.value.length)
  discardLocation.value = false
  plan.value = undefined
  location.value = row
  frozen.value = false
  formError.value = ''
  locationForm.value = {
    request_id: warehouseRequestId(),
    warehouse:
      row?.warehouse || warehouse || (!create && allWarehouses.value.length === 1 ? allWarehouses.value[0] : '') || '',
    bins: row?.code || '',
    status: row?.status === 'INACTIVE' ? 'INACTIVE' : 'ACTIVE',
  }
  initialBins.value = JSON.stringify(locationForm.value)
}
function closeLocation() {
  if (!canLeave()) return
  if (locationForm.value && JSON.stringify(locationForm.value) !== initialBins.value) {
    discardLocation.value = true
    return
  }
  locationForm.value = undefined
}
async function saveLocation() {
  const input = locationForm.value
  if (!input || cannotSaveLocation.value) return
  saving.value = true
  formError.value = ''
  try {
    if (location.value) {
      const { id, revision, warehouse, code } = location.value
      await warehouseOperationsApi.saveLocation({
        factory_id: 'huakang-c',
        request_id: input.request_id,
        id,
        expected_revision: revision,
        warehouse,
        code,
        status: input.status,
      })
      notice.value = '仓位状态已保存。'
    } else {
      const { request_id, warehouse, bins } = input
      const result = await semiMasterApi.addLocations({ request_id, warehouse, bins })
      notice.value = `新增 ${result.created} 个仓位，已有 ${result.skipped} 个。`
    }
    frozen.value = false
    locationForm.value = undefined
    resetFilters()
    await load()
  } catch (e) {
    const code = e instanceof AxiosError ? e.response?.status : undefined
    frozen.value = !code || code === 408 || code >= 500
    formError.value = frozen.value ? '保存结果待确认。请用原内容重试。' : getApiErrorMessage(e)
  } finally {
    saving.value = false
  }
}
async function presets() {
  if (saving.value) return
  presetsRequest.value ||= warehouseRequestId()
  saving.value = true
  error.value = ''
  try {
    const result = await semiMasterApi.presets(presetsRequest.value)
    presetsRequest.value = ''
    notice.value = `新增 ${result.records.length} 个加工状态，已有 ${result.skipped} 个。`
    await load()
  } catch (e) {
    const code = e instanceof AxiosError ? e.response?.status : undefined
    if (code && code < 500 && code !== 408) presetsRequest.value = ''
    error.value = presetsRequest.value ? '尚未确认是否建档成功。请用原内容重试。' : getApiErrorMessage(e)
  } finally {
    saving.value = false
  }
}

function afterMasterSaved() {
  editor.value = undefined
  editorBusy.value = false
  notice.value = '资料已保存。'
  void load()
}
</script>

<template>
  <section class="semi-catalog">
    <div v-if="!masterScoped && view === 'items'" class="semi-section-tabs" role="group" aria-label="产品与加工状态">
      <button type="button" :aria-pressed="activeKind === 'PRODUCT'" @click="showGroup()">产品资料</button>
      <button type="button" :aria-pressed="activeKind === 'PROCESS_STATE'" @click="showGroup('states')">
        加工状态
      </button>
    </div>
    <div
      v-if="!masterScoped && view === 'partners' && maySeeQuotes"
      class="semi-section-tabs"
      role="group"
      aria-label="往来资料"
    >
      <button type="button" :aria-pressed="!quoteLane" @click="showGroup()">往来单位</button>
      <button type="button" :aria-pressed="!!quoteLane" @click="showGroup('quotes')">加工厂报价</button>
    </div>
    <div v-if="quoteLane" class="semi-price-pane">
      <h2>加工厂报价</h2>
      <SemiFeeWorkspace
        open-on-entry
        mode="quotes"
        :quote-search="search"
        :initial-processor="quoteFactory"
        @processor="(id) => (quoteFactory = id)"
      />
    </div>
    <template v-else>
      <header class="warehouse-table-heading" :class="{ 'semi-record-toolbar': !masterScoped }">
        <div class="semi-master-scope">
          <h2 :class="{ 'sr-only': !masterScoped }">
            {{
              view === 'items' && !masterScoped ? (activeKind === 'PRODUCT' ? '产品资料' : '加工状态') : titles[view]
            }}
          </h2>
          <div v-if="!masterScoped && catalog" class="semi-catalog-toolbar">
            <label v-if="view === 'locations'"
              ><span>仓库</span
              ><select v-model="selectedWarehouse">
                <option value="">全部仓库</option>
                <option v-for="w in allWarehouses" :key="w" :value="w">{{ w }}</option>
              </select></label
            >
            <label v-if="view === 'partners'"
              ><span>单位类型</span
              ><select v-model="partyType">
                <option value="">全部类型</option>
                <option v-for="(label, key) in semiPartnerLabels" :key="key" :value="key">{{ label }}</option>
              </select></label
            >
            <label
              ><span>资料状态</span
              ><select v-model="status" aria-label="筛选资料状态">
                <option value="ALL">全部状态</option>
                <option value="ACTIVE">启用</option>
                <option value="INACTIVE">停用</option>
              </select></label
            >
            <Button variant="ghost" :disabled="!currentFilters" @click="resetFilters">清空筛选</Button>
          </div>
          <span v-if="catalog" class="semi-catalog-count" role="status">{{
            view === 'locations' ? allWarehouses.length + ' 个仓库 · ' + visibleCount + ' 个仓位' : visibleCount + ' 条'
          }}</span>
        </div>
        <div class="warehouse-heading-actions">
          <Button variant="outline" :disabled="loading || saving" @click="load()"><RefreshCw :size="15" />刷新</Button>
          <template v-if="canManage && !masterScoped">
            <template v-if="view === 'locations'">
              <Button
                v-if="allWarehouses.length && !locations.length"
                variant="outline"
                @click="openLocation(undefined, selectedWarehouse)"
                >添加仓位</Button
              >
              <Button @click="openLocation(undefined, undefined, true)"><Plus :size="16" />添加仓库</Button>
            </template>
            <template v-else>
              <Button
                v-if="activeKind === 'PROCESS_STATE' && (missingStates.length || presetsRequest)"
                variant="outline"
                :disabled="saving || (!!presetConflict && !presetsRequest)"
                @click="presets"
                >{{ presetsRequest ? '重试预置建档' : '建立常用状态' }}</Button
              >
              <Button @click="editor = { kind: activeKind }"
                ><Plus :size="16" />新增{{ semiMasterLabels[activeKind] }}</Button
              >
            </template>
          </template>
        </div>
      </header>
      <p v-if="loading" class="semi-catalog-message" role="status">正在读取基础资料…</p>
      <p v-if="error" class="semi-catalog-message text-destructive" role="alert">{{ error }}</p>
      <p
        v-if="
          !loading && canManage && !masterScoped && activeKind === 'PROCESS_STATE' && presetConflict && !presetsRequest
        "
        class="semi-catalog-message"
        role="status"
      >
        常用状态「{{ presetConflict.name }}」的编码 {{ presetConflict.code }} 已用于「{{
          presetConflict.conflict?.name
        }}」。请核对原资料或用不同编码新增。
      </p>
      <p v-if="notice && !loading" class="semi-catalog-message" role="status">{{ notice }}</p>
      <template v-if="catalog">
        <div v-if="masterScoped" class="semi-catalog-message" role="status">
          <strong>{{ masterIds.size ? '本条日志对应现行原资料' : '本条历史日志未保存可定位的资料身份' }}</strong>
          <Button variant="link" size="sm" @click="clearMasterScope">查看全部资料</Button>
          <p
            v-if="
              masterIds.size &&
              !catalog.records.some((r) => masterIds.has(r.id)) &&
              !catalog.locations.some((r) => masterIds.has(r.id))
            "
          >
            未找到对应现行资料；不自动替换为同名档案。
          </p>
        </div>
        <SemiBinGroups
          v-if="view === 'locations'"
          :all="catalog.locations"
          :visible="locations"
          :manage="canManage"
          :allow-add="!masterScoped"
          @add="openLocation(undefined, $event)"
          @edit="openLocation($event)"
        />

        <section v-for="kind in view === 'locations' ? [] : activeGroups" :key="kind" class="semi-catalog-group">
          <header v-if="masterScoped">
            <h3>{{ semiMasterLabels[kind] }}</h3>
          </header>
          <div class="warehouse-table-scroll">
            <table :class="{ wide: ['PARTNER', 'PRODUCT'].includes(kind) }">
              <thead>
                <tr>
                  <th>编码</th>
                  <th>{{ kind === 'PRODUCT' ? '名称规格' : '名称' }}</th>
                  <template v-if="kind === 'PRODUCT'"
                    ><th>货号 / 款号</th>
                    <th>常用部位</th>
                    <th>默认单位</th></template
                  >
                  <th v-if="kind === 'PROCESS_STATE'">顺序</th>
                  <template v-if="kind === 'PARTNER'"
                    ><th>单位类型</th>
                    <th>联系人</th>
                    <th>电话</th></template
                  >
                  <th v-if="kind === 'UNIT'">原单引用</th>
                  <th>状态</th>
                  <th v-if="canManage || (kind === 'PARTNER' && maySeeQuotes)" class="semi-catalog-actions">操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in records(kind)" :key="row.id">
                  <td data-label="编码">{{ row.code }}</td>
                  <td data-label="名称">
                    <strong>{{ row.name }}</strong
                    ><small v-if="row.aliases?.length">曾用名 {{ row.aliases.join('、') }}</small>
                  </td>
                  <template v-if="kind === 'PRODUCT'"
                    ><td data-label="货号 / 款号">{{ row.style_no || '—' }}</td>
                    <td data-label="常用部位">{{ row.part || '—' }}</td>
                    <td data-label="默认单位">{{ unitName(row) }}</td></template
                  >
                  <td data-label="顺序" v-if="kind === 'PROCESS_STATE'">{{ row.position ?? 0 }}</td>
                  <template v-if="kind === 'PARTNER'"
                    ><td data-label="单位类型">{{ row.partner_type_label }}</td>
                    <td data-label="联系人">{{ row.contact || '—' }}</td>
                    <td data-label="电话">{{ row.phone || '—' }}</td></template
                  >
                  <td data-label="原单引用" v-if="kind === 'UNIT'">
                    {{ row.usage?.document_count ? row.usage.document_count + ' 笔' : '未引用' }}
                  </td>
                  <td data-label="状态" class="semi-nowrap">
                    <span :class="{ active: row.status === 'ACTIVE' }">{{ stateLabel(row.status) }}</span>
                  </td>
                  <td v-if="canManage || (kind === 'PARTNER' && maySeeQuotes)" class="semi-catalog-actions">
                    <Button
                      v-if="maySeeQuotes && row.partner_type === 'EXTERNAL_PROCESSOR'"
                      size="sm"
                      variant="link"
                      @click="showGroup('quotes', row.id)"
                      >报价</Button
                    >
                    <Button v-if="canManage" size="sm" variant="outline" @click="editor = { kind, record: row }"
                      >维护</Button
                    >
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-if="!records(kind).length" class="semi-catalog-message" role="status">
            {{ search || status !== 'ACTIVE' ? '没有匹配的资料。' : `暂无${semiMasterLabels[kind]}资料。` }}
          </p>
        </section>
      </template>
    </template>
    <SemiMasterEditor
      ref="editorPanel"
      v-if="editor && catalog"
      :kind="editor.kind"
      :record="editor.record"
      :records="catalog.records"
      @busy="editorBusy = $event"
      @close="editor = undefined"
      @saved="afterMasterSaved"
    />
    <WarehouseDetailDialog
      v-if="locationForm"
      :title="location ? '维护仓位状态' : newWarehouse ? '添加仓库' : '新增仓位'"
      :icon="MapPin"
      close-label="关闭仓位资料"
      @close="closeLocation"
    >
      <form id="semi-location-form" class="semi-editor-fields" @submit.prevent="saveLocation">
        <template v-if="location">
          <label>所属仓库<Input :model-value="location.warehouse" readonly /></label>
          <label>仓位编码<Input :model-value="location.code" readonly /></label>
        </template>
        <template v-else>
          <label v-if="newWarehouse"
            >新仓库名称<Input
              v-model.trim="locationForm.warehouse"
              required
              maxlength="64"
              :disabled="saving || frozen"
          /></label>
          <label v-else
            >所属仓库<select v-model="locationForm.warehouse" required :disabled="saving || frozen">
              <option value="">请选择仓库</option>
              <option v-for="w in allWarehouses" :key="w" :value="w">{{ w }}</option>
            </select></label
          >
          <label class="full"
            >{{ newWarehouse ? '首批仓位编码' : '仓位编码或区间'
            }}<Textarea
              v-model.trim="locationForm.bins"
              required
              :maxlength="33000"
              :disabled="saving || frozen"
              placeholder="例如 A01-A20、B01"
          /></label>
          <p v-if="duplicateWarehouse" role="alert" class="full text-destructive text-sm">
            已有同名仓库，请在原仓库添加仓位。
          </p>
          <p v-else-if="previewing" role="status" class="full text-sm">核对同仓已有仓位…</p>
          <div v-else-if="plan" role="status" class="full bin-plan">
            <strong
              >{{ plan.warehouse }} · 新增 {{ plan.additions.length }} 个，已有 {{ plan.existing.length }} 个</strong
            >
            <p v-if="plan.additions.length">
              将新增 {{ plan.additions.slice(0, 20).join('、') }}{{ plan.additions.length > 20 ? ' 等' : '' }}
            </p>
            <p v-if="plan.existing.length">
              跳过已有仓位 {{ plan.existing.slice(0, 20).join('、')
              }}{{ plan.existing.length > 20 ? ' 等' : '' }}，保留原状态。
            </p>
            <details v-if="plan.additions.length > 20">
              <summary>查看全部新增仓位</summary>
              {{ plan.additions.join('、') }}
            </details>
          </div>
          <p v-else class="full text-muted-foreground text-sm">
            可用逗号或换行分隔，一次最多 500 个。保存前会自动核对。
          </p>
        </template>

        <div v-if="location?.usage" class="full bin-plan">
          <p>现存 {{ location.usage.stock_batches }} 批，关联未完 {{ location.usage.unfinished_count }} 笔。</p>
          <p v-if="locationForm.status === 'INACTIVE'">停用不移动实物，允许调出、出库、盘点，禁止新入或调入。</p>
          <p v-for="q in location.usage.stock_totals" :key="q.unit">{{ q.quantity }} {{ q.unit }}</p>
          <p v-for="u in location.usage.unfinished" :key="u.id">
            {{ u.source_no || '未填原号' }} {{ u.quantity }} {{ u.unit }}
          </p>
        </div>
        <label v-if="location"
          >状态<Select v-model="locationForm.status" :disabled="saving || frozen"
            ><SelectTrigger aria-label="仓位状态"><SelectValue /></SelectTrigger
            ><SelectContent class="semi-modal-select z-[160]"
              ><SelectItem value="ACTIVE">启用</SelectItem><SelectItem value="INACTIVE">停用</SelectItem></SelectContent
            ></Select
          ></label
        >
      </form>
      <p v-if="formError" class="mt-3 text-sm text-destructive" role="alert">{{ formError }}</p>
      <template #actions
        ><template v-if="discardLocation"
          ><span role="alert" class="text-sm flex-1">仓位尚未保存。</span
          ><Button variant="outline" @click="discardLocation = false">继续填写</Button
          ><Button variant="destructive" @click="locationForm = undefined">放弃本次填写</Button></template
        >
        <template v-else
          ><Button variant="outline" :disabled="saving || frozen" @click="closeLocation">取消</Button
          ><Button
            type="submit"
            form="semi-location-form"
            :variant="locationForm.status === 'INACTIVE' ? 'destructive' : 'default'"
            :disabled="cannotSaveLocation"
            >{{
              frozen
                ? '重试保存'
                : location
                  ? '保存仓位状态'
                  : plan?.additions.length
                    ? '保存 ' + plan.additions.length + ' 个仓位'
                    : '保存仓位'
            }}</Button
          ></template
        ></template
      >
    </WarehouseDetailDialog>
  </section>
</template>
<style scoped>
.semi-catalog-toolbar label {
  display: grid;
  gap: 4px;
  align-content: end;
  min-width: 0;
}
.semi-catalog-toolbar {
  background: transparent;
  align-items: end;
  border-top: 1px solid var(--border);
  padding-block: 12px;
}
.semi-catalog select,
.semi-editor-fields select {
  display: block;
  max-width: 100%;
  width: 100%;
  min-width: 150px;
  height: 36px;
  border: 1px solid var(--input);
  border-radius: 7px;
  background: var(--card);
  color: var(--foreground);
  padding: 0 10px;
  font-size: 14px;
}
.semi-catalog .warehouse-table-heading > div:first-child {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
.semi-catalog table {
  table-layout: auto;
}
.semi-catalog table.wide {
  min-width: 790px;
}
.semi-catalog small {
  display: block;
  color: var(--muted-foreground);
  font-size: 12px;
}
.semi-catalog td.active,
.semi-catalog .active {
  color: var(--primary);
}
.semi-price-pane {
  padding: 16px var(--semi-gutter);
}
.semi-price-pane h2 {
  font-size: 18px;
  font-weight: 650;
}
.semi-price-pane :deep(table) {
  table-layout: auto;
}
.full {
  grid-column: 1/-1;
}
.bin-plan {
  padding: 12px;
  font-size: 13px;
  line-height: 1.75;
  overflow-wrap: anywhere;
  border-radius: 6px;
  background: var(--muted);
  max-height: 180px;
  overflow: auto;
}
.semi-editor-fields :deep(input[readonly]) {
  background: var(--muted);
  color: var(--muted-foreground);
}
@media (max-width: 760px) {
  .semi-catalog-toolbar label {
    flex: 1 1 130px;
  }
  .semi-catalog select {
    min-width: 0;
  }
}

@media (max-width: 760px) {
  .semi-catalog .semi-catalog-group .warehouse-table-scroll {
    overflow: visible;
  }
  .semi-catalog .semi-catalog-group table,
  .semi-catalog .semi-catalog-group tbody {
    display: block;
    width: 100%;
    min-width: 0;
  }
  .semi-catalog .semi-catalog-group thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .semi-catalog .semi-catalog-group tr {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    align-items: start;
    gap: 10px 6px;
    padding: 12px var(--semi-gutter);
    border-top: 1px solid var(--border);
  }
  .semi-catalog .semi-catalog-group td {
    display: block;
    width: auto;
    max-width: 100%;
    min-width: 0;
    text-align: left;
    white-space: normal;
    overflow-wrap: anywhere;
    padding: 0;
    border: 0;
  }
  .semi-catalog .semi-catalog-group td:nth-child(2) {
    grid-column: 1/3;
    grid-row: 1;
  }
  .semi-catalog .semi-catalog-group td:first-child {
    grid-column: 3;
    grid-row: 1;
    text-align: right;
    color: var(--muted-foreground);
    font-size: 13px;
  }
  .semi-catalog .semi-catalog-group td:nth-child(n + 3)[data-label]::before {
    display: block;
    content: attr(data-label);
    font-size: 12px;
    color: var(--muted-foreground);
    margin-bottom: 3px;
  }
  .semi-catalog .semi-catalog-group td.semi-catalog-actions {
    grid-column: span 2;
    display: flex;
    justify-content: flex-end;
    align-self: end;
    gap: 6px;
    flex-wrap: wrap;
  }
  .semi-catalog .semi-catalog-group td.semi-catalog-actions:empty {
    display: none;
  }
  .semi-catalog .semi-catalog-group tr:not(:has(td:nth-child(6))) td.semi-catalog-actions {
    grid-column: 3;
  }
  .semi-catalog .semi-catalog-group tr:has([data-label='电话']) td[data-label='电话'] {
    font-variant-numeric: tabular-nums;
  }
}
</style>
