<script setup lang="ts">
import { computed } from 'vue'
import { Search, PackagePlus } from '@lucide/vue'
import IndoModal from './ui/IndoModal.vue'
import IndoButton from './ui/IndoButton.vue'
import IndoBadge from './ui/IndoBadge.vue'
import IndoDirectoryTable from './ui/IndoDirectoryTable.vue'
import { useMaterialPicker, type MaterialPickerProps } from '../features/purchase/PurchaseMaterialPickerState'
import { materialColumns, materialKey } from '../features/purchase/PurchaseMaterialPickerView'
const props = defineProps<MaterialPickerProps>()
const scheduleCount = computed(
  () => props.groups?.reduce((sum, group) => sum + (group.scheduleCount || 1), 0) || 0,
)
const {
  code,
  search,
  visible,
  keys,
  quantities,
  loading,
  saving,
  error,
  selected,
  confirm,
  resetSelection,
  retry,
} = useMaterialPicker(props)
function selectPage(rows: { key: string }[], checked: boolean) {
  const page = new Set(rows.map((r) => r.key))
  keys.value = checked ? [...new Set([...keys.value, ...page])] : keys.value.filter((k) => !page.has(k))
}
function chooseCode(event: Event) {
  const input = event.target as HTMLInputElement
  const next = input.value.trim()
  if (next && !props.codes.includes(next)) {
    input.value = code.value
    error.value = '请选择货号库中的完整货号'
    return
  }
  code.value = next
}
function close(open: boolean) {
  if (!open && !saving.value) props.onCancel()
}
</script>
<template>
  <IndoModal
    :open="true"
    :title="groups ? '选择排期对应货号的物料' : '从物料库选择'"
    description="订单量乘以物料用量计算物料量，沿用采购损耗与报价规则。"
    size="wide"
    @update:open="close"
  >
    <div class="order-filter-strip">
      <label v-if="!groups" class="order-field">
        选择货号
        <input
          name="purchase-picker-product"
          class="order-input"
          type="search"
          list="purchase-sku-options"
          placeholder="输入或选择完整货号"
          :value="code"
          :disabled="saving"
          @change="chooseCode"
        />
        <datalist id="purchase-sku-options"><option v-for="sku in codes" :key="sku" :value="sku" /></datalist>
      </label>
      <label class="order-field">
        搜索物料
        <span class="work-stack">
          <Search :size="15" />
          <input
            name="purchase-picker-search"
            v-model="search"
            class="order-input"
            type="search"
            placeholder="名称 / 编码 / 规格 / 供应商 / 货号"
          />
        </span>
      </label>
      <IndoBadge v-if="groups">{{ scheduleCount }} 条排期 → {{ groups.length }} 组货号</IndoBadge>
      <IndoBadge tone="teal">已选 {{ selected.length }} 条</IndoBadge>
      <IndoButton size="xs" variant="ghost" :disabled="saving" @click="resetSelection">清空勾选</IndoButton>
    </div>
    <p class="order-note">
      <span v-if="groups && scheduleCount > groups.length"
        >同货号排期已汇总数量，物料只需勾选一次，保留全部订单号，走货期取最早日期。</span
      >
      {{
        generate
          ? '按客户、采购来源与供应商生成独立草稿。'
          : '可跨供应商批量下单。加入当前采购单限同一客户与供应商，加入后仍需保存。'
      }}
    </p>
    <p v-if="error" class="order-read-error" role="alert">
      {{ error }}
      <IndoButton :disabled="saving" size="xs" variant="outline" @click="retry">重新加载</IndoButton>
    </p>
    <IndoDirectoryTable
      :rows="visible"
      :row-key="materialKey"
      label="采购可选物料"
      :page-size="20"
      :loading="loading"
      :empty="!groups && !code ? '请先选择货号' : '当前没有可选或匹配的物料'"
    >
      <template #head="{ visible: page }">
        <tr>
          <th>
            <input
              name="purchase-picker-select-all"
              type="checkbox"
              aria-label="选择本页物料"
              :checked="page.length > 0 && page.every((r) => keys.includes(r.key))"
              :disabled="saving"
              @change="selectPage(page, ($event.target as HTMLInputElement).checked)"
            />
          </th>
          <th v-if="groups">排期 / TOMY PO</th>
          <th>货号</th>
          <th v-for="c in materialColumns" :key="c.key">{{ c.label }}</th>
          <th>用量</th>
          <th>订单量</th>
          <th>走货单位</th>
        </tr>
      </template>
      <template #default="{ row }">
        <tr>
          <td>
            <input
              name="purchase-picker-selected"
              v-model="keys"
              type="checkbox"
              :value="row.key"
              :disabled="saving"
              :aria-label="'选择 ' + (row.material.name_zh || row.key)"
            />
          </td>
          <td v-if="groups">{{ row.label }}</td>
          <td>{{ row.productCode }}</td>
          <td v-for="c in materialColumns" :key="c.key">{{ row.material[c.key] || '—' }}</td>
          <td>{{ row.material.usage_qty ?? 1 }}</td>
          <td>
            <input
              :name="'purchase-picker-qty-' + row.key"
              class="order-input"
              style="width: 7.5rem"
              type="number"
              step="any"
              min="0"
              :aria-label="'订单量 ' + (row.material.name_zh || row.key)"
              :value="quantities[row.key] ?? row.quantity"
              :disabled="saving"
              @input="quantities[row.key] = Number(($event.target as HTMLInputElement).value)"
            />
          </td>
          <td>{{ row.material.unit_kg }}</td>
        </tr>
      </template>
    </IndoDirectoryTable>
    <template #footer>
      <IndoButton variant="outline" :disabled="saving" @click="onCancel">取消</IndoButton>
      <IndoButton
        v-if="!generate"
        variant="soft"
        :disabled="saving || loading || !selected.length"
        @click="confirm()"
      >
        加入当前采购单
      </IndoButton>
      <IndoButton :loading="saving" :disabled="loading || !selected.length" @click="confirm(!generate)">
        <PackagePlus :size="15" />
        {{ generate ? '用所选物料生成采购单' : '批量下单' }}
      </IndoButton>
    </template>
  </IndoModal>
</template>
