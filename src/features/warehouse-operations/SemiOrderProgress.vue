<script setup lang="ts">
import { computed, inject, nextTick, ref, watch } from 'vue'
import { SearchX } from '@lucide/vue'
import WarehouseProgressAxis from '@/features/warehouse-foundation/WarehouseProgressAxis.vue'
import { Button } from '@/components/ui/button'
import type {
  SemiOrderProgress,
  SemiProgressItem,
  SemiProgressQuantity,
  WarehouseDocument,
} from '@/api/warehouseOperations'
import { sumQuantities } from './operations'
import { associatedOpening } from './semiReceiptFacts'
import { semiDocumentSearch, semiReleaseFields, semiSearchKey, semiVoucher } from './semiPresentation'

type ReceiptFilter = 'pending' | 'all' | 'extra' | 'changed'
const props = defineProps<{
  progress: SemiOrderProgress[]
  releases: WarehouseDocument[]
  documents?: WarehouseDocument[]
  busy: boolean
  canOperate?: boolean
  filter: ReceiptFilter
}>()
const emit = defineEmits<{
  receive: [row: WarehouseDocument]
  open: [id: string, event: MouseEvent]
  filterChange: [filter: ReceiptFilter]
}>()

const headerSearch = inject(semiSearchKey, undefined)
const hasHeaderSearch = headerSearch !== undefined
const localSearch = ref('')
const filterGroup = ref<HTMLElement>()
let restoreFilterFocus = false
function broadenSearch(event: MouseEvent) {
  restoreFilterFocus = document.activeElement === event.currentTarget
  emit('filterChange', 'all')
}
watch(
  () => props.filter,
  async () => {
    if (!restoreFilterFocus) return
    restoreFilterFocus = false
    await nextTick()
    filterGroup.value?.querySelector<HTMLElement>('[aria-pressed="true"]')?.focus()
  },
)
const search = headerSearch ?? localSearch
const terms = computed(() => search.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean))
const filters = [
  { id: 'pending', label: '待收货' },
  { id: 'all', label: '全部放产' },
  { id: 'extra', label: '实收超计划' },
  { id: 'changed', label: '计划变更' },
] as const
const matches = computed(() => {
  const releases = new Map(props.releases.map((row) => [row.id, row]))
  const all = props.progress.flatMap((progress) => {
    const release = releases.get(progress.release_id)
    if (!release || !terms.value.every((term) => semiDocumentSearch(release).includes(term))) return []
    return [{ ...progress, release, opening: associatedOpening(progress, release, props.documents ?? []) }]
  })
  return {
    all,
    pending: all.filter((row) => Number(row.pending_receipt) > 0),
    extra: all.filter((row) => Number(row.extra_received) > 0),
    changed: all.filter((row) => row.previous_plan !== undefined || row.release.plan_changed),
  }
})
const visibleFilters = computed(() =>
  filters.filter((f) => f.id !== 'changed' || props.filter === 'changed' || matches.value.changed.length),
)
const hasOpening = computed(() => matches.value.pending.some((row) => !!row.opening))
const rows = computed(() => matches.value[props.filter])
const grouping = ref(false)
const openGroups = ref<string[]>([])
const orderGroups = computed(() => {
  const groups = new Map<string, typeof rows.value>()
  for (const row of rows.value) {
    const id = row.release.data.production_no || row.release_id
    groups.set(id, [...(groups.get(id) || []), row])
  }
  return [...groups].map(([id, items]) => ({
    id,
    items,
    totals: [...new Set(items.map((r) => r.release.data.unit))].map((unit) => {
      const rr = items.filter((r) => r.release.data.unit === unit)
      return {
        unit,
        hasOpening: rr.some((r) => !!r.opening),
        pending: sumQuantities(rr.map((r) => r.pending_receipt)),
        extra: sumQuantities(rr.map((r) => r.extra_received)),
        planned: sumQuantities(rr.map((r) => r.release.data.quantity)),
        received: sumQuantities(rr.map((r) => r.received)),
      }
    }),
  }))
})
function toggleGroup(id: string) {
  openGroups.value = openGroups.value.includes(id)
    ? openGroups.value.filter((x) => x !== id)
    : [...openGroups.value, id]
}
const page = ref(0)
const pageSize = 30
const visibleGroups = computed(() => orderGroups.value.slice(page.value * pageSize, (page.value + 1) * pageSize))
const visibleRows = computed(() =>
  grouping.value
    ? visibleGroups.value.filter((g) => openGroups.value.includes(g.id)).flatMap((g) => g.items)
    : rows.value.slice(page.value * pageSize, (page.value + 1) * pageSize),
)
const itemCount = computed(() => (grouping.value ? orderGroups.value.length : rows.value.length))
watch(grouping, () => {
  page.value = 0
  openGroups.value = []
})
watch(rows, () => {
  page.value = 0
})
const currentLabel = computed(() => filters.find((item) => item.id === props.filter)?.label)
const hiddenCount = computed(() => matches.value.all.length - rows.value.length)
const hasCompletedMatches = computed(() =>
  props.filter === 'pending'
    ? hiddenCount.value > 0
    : matches.value.all.some((row) => Number(row.pending_receipt) === 0 && Number(row.extra_received) === 0),
)

const itemKey = (item: SemiProgressItem) =>
  JSON.stringify([item.item_code, item.item_name, item.part || '', item.process_state, item.unit])
function progressProduct(item: SemiProgressItem) {
  return [item.item_code, item.item_name, item.part].filter(Boolean).join(' · ')
}
function distinctProduct(item: SemiProgressItem, release: WarehouseDocument) {
  const d = release.data
  return item.item_code !== d.item_code || item.item_name !== d.item_name || (!!item.part && item.part !== d.part)
}
function inventoryByState(row: SemiOrderProgress, initialState: string) {
  const states = new Map<
    string,
    { state: string; unit: string; stock: SemiProgressQuantity[]; processing: SemiProgressQuantity[] }
  >()
  for (const kind of ['stock', 'processing'] as const) {
    for (const item of row[kind]) {
      const key = JSON.stringify([item.process_state, item.unit])
      const group = states.get(key) ?? { state: item.process_state, unit: item.unit, stock: [], processing: [] }
      group[kind].push(item)
      states.set(key, group)
    }
  }
  return Array.from(states, ([key, group]) => ({
    key,
    ...group,
    hasSeveralItems: new Set([...group.stock, ...group.processing].map(itemKey)).size > 1,
  })).sort((a, b) => Number(b.state === initialState) - Number(a.state === initialState))
}
function steps(row: SemiOrderProgress) {
  const hasReceipt = Number(row.received) > 0
  const pending = Number(row.pending_receipt) > 0
  const packaged = row.packaging.length > 0
  const active = row.stock.length > 0 || row.processing.length > 0
  return [
    { label: '放产计划', state: 'complete' },
    { label: '实收入仓', state: pending ? 'current' : 'complete' },
    { label: '加工 / 在库', state: active ? (pending ? 'waiting' : 'current') : packaged ? 'complete' : 'waiting' },
    {
      label: '交去包装',
      state: packaged
        ? row.packaging.some((item) => Number(item.pending) > 0)
          ? hasReceipt && !pending && !active
            ? 'current'
            : 'waiting'
          : 'complete'
        : 'waiting',
    },
  ] as const
}
function defects(row: SemiOrderProgress) {
  return (row.rework ?? []).filter((item) =>
    [
      item.defect_returned,
      item.defect_stock,
      item.rework_sent,
      item.rework_returned,
      item.rework_closed,
      item.rework_pending,
      item.defect_to_normal,
      item.defect_scrapped,
    ].some((value) => Number(value) > 0),
  )
}
</script>

<template>
  <div class="release-followup">
    <div ref="filterGroup" class="release-filters" role="group" aria-label="放产实收进度">
      <button
        v-for="item in visibleFilters"
        :key="item.id"
        type="button"
        :aria-pressed="filter === item.id"
        @click="$emit('filterChange', item.id)"
      >
        {{ item.id === 'pending' && hasOpening ? '待收货 / 历史待核' : item.label }}
        <span>{{ matches[item.id].length }}</span>
      </button>
      <Button
        class="semi-release-group-switch"
        size="sm"
        variant="outline"
        :aria-pressed="grouping"
        @click="grouping = !grouping"
        >{{ grouping ? '按部位明细' : '按生产单汇总' }}</Button
      >
      <input
        v-if="!hasHeaderSearch"
        v-model="localSearch"
        type="search"
        aria-label="搜索放产明细"
        placeholder="生产单号、产品、部位或布标"
      />
    </div>
    <div v-if="!busy && !rows.length" class="release-empty" role="status">
      <SearchX :size="23" aria-hidden="true" />
      <strong v-if="terms.length && hiddenCount"
        >当前「{{ currentLabel }}」中无匹配，但在「全部放产」中查到 {{ hiddenCount }} 条</strong
      >
      <strong v-else>{{ terms.length ? '未找到匹配的放产明细' : `暂无${currentLabel}明细` }}</strong>
      <Button v-if="terms.length && hiddenCount" size="sm" variant="outline" @click="broadenSearch"
        >切换至全部放产</Button
      >
    </div>
    <div v-if="grouping" class="release-groups">
      <article v-for="group in visibleGroups" :key="group.id" class="release-group-summary">
        <div>
          <strong>{{ group.id }}</strong
          ><small>{{ group.items.length }} 项部位 · {{ currentLabel }}</small>
        </div>
        <div v-for="t in group.totals" :key="t.unit" class="release-group-numbers">
          <span>计划 {{ t.planned }} {{ t.unit }}</span
          ><span>实收 {{ t.received }} {{ t.unit }}</span
          ><strong>{{ t.hasOpening ? '名义待收差额' : '尚欠' }} {{ t.pending }} {{ t.unit }}</strong
          ><small v-if="t.hasOpening">含关联期初，历史收货待核，不等于已证实欠交。</small
          ><strong>超计划 {{ t.extra }} {{ t.unit }}</strong>
        </div>
        <Button
          size="sm"
          variant="outline"
          :aria-expanded="openGroups.includes(group.id)"
          @click="toggleGroup(group.id)"
          >{{ openGroups.includes(group.id) ? '收起部位' : '查看部位' }}</Button
        >
      </article>
      <p v-if="openGroups.length" class="release-range-hint">
        下方显示已展开生产单的具体部位；超收不能抵扣其他部位欠量。
      </p>
    </div>
    <WarehouseProgressAxis
      v-for="row in visibleRows"
      :key="row.release_id"
      class="release-axis"
      :label="`放产进度 ${row.release.data.production_no} ${row.release.data.part || ''}`"
      :steps="steps(row)"
    >
      <template #identity>
        <strong>{{ row.release.data.production_no }}</strong>
        <span>{{ row.release.data.item_name }} · {{ row.release.data.item_code }}</span>
        <small
          >{{ row.release.data.part
          }}<template v-if="row.release.data.label_code"> · 布标 {{ row.release.data.label_code }}</template></small
        >
        <small v-for="[key, label] in semiReleaseFields.filter(([key]) => row.release.data[key])" :key="key"
          >{{ label }} {{ row.release.data[key] }}</small
        >
      </template>
      <template #step-0>
        <strong v-if="Number(row.release.data.quantity) === 0" class="plan-alert">计划已取消</strong>
        <strong v-else>{{ row.release.data.quantity }} {{ row.release.data.unit }}</strong>
        <small v-if="row.previous_plan" class="plan-alert"
          >原计划 {{ row.previous_plan }} {{ row.release.data.unit }} · {{ row.plan_change_date }} 变更</small
        >
        <small v-if="semiVoucher(row.release.data.source_no)"
          >{{ semiVoucher(row.release.data.source_no) }} / {{ row.release.data.source_line }}</small
        >
        <small v-if="row.release.data.due_date">应收 {{ row.release.data.due_date }}</small>
      </template>
      <template #step-1>
        <strong>{{ row.received }} {{ row.release.data.unit }}</strong>
        <template v-if="row.opening"
          ><small>有关联期初 {{ row.opening.quantity }} {{ row.release.data.unit }}，历史收货待核</small
          ><small v-if="Number(row.pending_receipt) > 0"
            >名义待收差额 {{ row.pending_receipt }} {{ row.release.data.unit }}（未证实欠交）</small
          ></template
        >
        <small v-else-if="Number(row.pending_receipt) > 0"
          >待收 {{ row.pending_receipt }} {{ row.release.data.unit }}</small
        >
        <small v-else-if="Number(row.extra_received) > 0"
          >超收 {{ row.extra_received }} {{ row.release.data.unit }}</small
        >
        <small v-else-if="Number(row.release.data.quantity) > 0">已收齐</small>
        <small v-if="Number(row.previous_plan) > Number(row.release.data.quantity)" class="plan-alert"
          >原订单未自动取消，凭有效原单按实收退</small
        >
      </template>
      <template #step-2>
        <small v-if="!row.stock.length && !row.processing.length">暂无在库或在外</small>
        <div
          v-for="group in inventoryByState(row, row.release.data.process_state)"
          :key="group.key"
          class="release-axis-group"
        >
          <strong>{{ group.state || '未填加工状态' }}</strong>
          <small v-for="item in group.stock" :key="itemKey(item)"
            >在库 {{ item.quantity }} {{ item.unit
            }}<template v-if="group.hasSeveralItems || distinctProduct(item, row.release)">
              · {{ progressProduct(item) }}</template
            ></small
          >
          <small v-for="item in group.processing" :key="itemKey(item)"
            >在外 {{ item.quantity }} {{ item.unit
            }}<template v-if="group.hasSeveralItems || distinctProduct(item, row.release)">
              · {{ progressProduct(item) }}</template
            ></small
          >
        </div>
        <small v-for="item in (row.tasks ?? []).filter((item) => Number(item.extra_received) > 0)" :key="itemKey(item)"
          ><template v-if="distinctProduct(item, row.release)">{{ progressProduct(item) }} · </template
          >{{ item.process_state }}超收 {{ item.extra_received }} {{ item.unit }}</small
        >
      </template>
      <template #step-3>
        <small v-if="!row.packaging.length">暂无交接</small>
        <div v-for="item in row.packaging" :key="itemKey(item)" class="release-axis-group">
          <strong
            ><template v-if="distinctProduct(item, row.release)">{{ progressProduct(item) }} · </template
            >{{ item.process_state }} · 签收 {{ item.received }} {{ item.unit }}</strong
          >
          <small>发出 {{ item.sent }} {{ item.unit }} · 待签 {{ item.pending }} {{ item.unit }}</small>
          <small v-if="Number(item.returned) > 0">未签退回 {{ item.returned }} {{ item.unit }}</small>
        </div>
      </template>
      <template #actions>
        <div class="release-actions">
          <Button
            v-if="canOperate && !row.release.read_only && !row.release.reversed && !row.release.closed && !row.opening"
            size="sm"
            :disabled="busy"
            :variant="Number(row.pending_receipt) > 0 ? 'default' : 'outline'"
            @click.stop="$emit('receive', row.release)"
            >登记实收</Button
          >
          <Button
            size="sm"
            variant="outline"
            class="release-open"
            :disabled="busy"
            @click="$emit('open', row.release_id, $event)"
            >查看进度</Button
          >
        </div>
      </template>
      <template v-if="defects(row).length" #branch>
        <strong>不良与返修</strong>
        <span v-for="item in defects(row)" :key="itemKey(item)"
          ><template v-if="distinctProduct(item, row.release)">{{ progressProduct(item) }} · </template
          >{{ item.process_state
          }}<template v-if="Number(item.defect_returned) > 0">
            · 不良退回 {{ item.defect_returned }} {{ item.unit }}</template
          ><template v-if="Number(item.defect_stock) > 0"> · 待处理 {{ item.defect_stock }} {{ item.unit }}</template
          ><template v-if="Number(item.rework_sent) > 0">
            · 送修 {{ item.rework_sent }} {{ item.unit }} · 回仓 {{ item.rework_returned }} {{ item.unit }} · 在修
            {{ item.rework_pending }} {{ item.unit }}</template
          ><template v-if="Number(item.rework_closed) > 0"> · 结案 {{ item.rework_closed }} {{ item.unit }}</template
          ><template v-if="Number(item.defect_to_normal) > 0">
            · 转回正常 {{ item.defect_to_normal }} {{ item.unit }}</template
          ><template v-if="Number(item.defect_scrapped) > 0">
            · 报废 {{ item.defect_scrapped }} {{ item.unit }}</template
          ></span
        >
      </template>
    </WarehouseProgressAxis>
    <p
      v-if="terms.length && rows.length && filter !== 'all' && hasCompletedMatches"
      class="release-range-hint"
      role="status"
    >
      「全部放产」还有 {{ hiddenCount }} 条匹配。
      <Button variant="link" size="sm" @click="broadenSearch">切换至全部放产</Button>
    </p>
    <footer v-if="itemCount > pageSize" class="release-pagination">
      <span aria-live="polite">第 {{ page + 1 }} 页，共 {{ Math.ceil(itemCount / pageSize) }} 页</span>
      <Button size="sm" variant="outline" :disabled="page === 0" @click="page--">上一页</Button>
      <Button size="sm" variant="outline" :disabled="(page + 1) * pageSize >= itemCount" @click="page++">下一页</Button>
    </footer>
  </div>
</template>

<style scoped>
.release-followup .plan-alert {
  color: var(--warehouse-warning, #8a4a0b);
  font-weight: 600;
}
.release-followup {
  display: grid;
  gap: 0.65rem;
  padding: 0.65rem 1.15rem 1.15rem;
}
.release-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.45rem;
  margin-bottom: 0.15rem;
}
.release-filters button {
  display: inline-flex;
  align-items: center;
  gap: 0.38rem;
  padding: 0.27rem 0.7rem;
  border: 1px solid var(--border);
  border-radius: 99px;
  color: var(--muted-foreground);
  background: var(--card);
  font-size: 0.8rem;
}
.release-filters button[aria-pressed='true'] {
  border-color: color-mix(in srgb, var(--primary) 45%, var(--border));
  color: var(--primary);
  background: color-mix(in srgb, var(--primary) 8%, var(--card));
  font-weight: 650;
}
.release-filters button span {
  padding: 0.04rem 0.34rem;
  border-radius: 99px;
  background: var(--muted);
  font-variant-numeric: tabular-nums;
}
.release-filters button:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
.release-filters input {
  min-width: 0;
  padding: 0.3rem 0.55rem;
  border: 1px solid var(--border);
  border-radius: 0.35rem;
  font-size: 0.8rem;
}
.release-axis-group {
  display: grid;
  gap: 0.12rem;
}
.release-axis-group + .release-axis-group {
  padding-top: 0.14rem;
  border-top: 1px solid var(--border);
}
.release-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  justify-content: flex-end;
}
.release-empty {
  display: grid;
  justify-items: center;
  gap: 0.65rem;
  padding: 2.3rem 1rem;
  text-align: center;
  color: var(--muted-foreground);
  background: var(--muted);
  border-radius: 0.65rem;
  font-size: 0.85rem;
}
.release-empty strong {
  color: var(--foreground);
}
.release-range-hint {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  color: var(--muted-foreground);
  font-size: 0.78rem;
}
.release-pagination {
  display: flex;
  flex-wrap: wrap;
  justify-content: end;
  align-items: center;
  gap: 0.45rem;
  font-size: 0.78rem;
  color: var(--muted-foreground);
}
@media (max-width: 640px) {
  .release-followup {
    padding-inline: 0.65rem;
  }
}
.release-groups {
  display: grid;
  gap: 6px;
}
.release-group-summary {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border: 1px solid var(--border);
  border-radius: 8px;
}
.release-group-summary small {
  display: block;
  color: var(--muted-foreground);
}
.release-group-numbers {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  align-items: center;
  font-size: 13px;
  flex: 1;
}
.release-group-numbers strong {
  color: var(--primary);
}
.release-group-summary button {
  margin-left: auto;
}
@media (max-width: 760px) {
  .release-group-numbers {
    flex-basis: 100%;
  }
}
</style>
