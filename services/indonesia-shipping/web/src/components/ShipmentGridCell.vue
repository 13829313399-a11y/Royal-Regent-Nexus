<script setup lang="ts">
import { computed, ref } from 'vue'
import { Link2, Trash2 } from '@lucide/vue'
import ShipmentImportSource from './ShipmentImportSource.vue'
import ShipmentNumberCell from './ShipmentNumberCell.vue'
import ShipmentTextCell from './ShipmentTextCell.vue'
import { shipmentSheetFields } from '../utils/shipmentSheet'
import { MATERIAL_CATEGORIES } from '../utils/engineeringImport'
import { formatShipmentPallet } from '../utils/shipmentDisplay'
import { askConfirm } from './ui/confirm'
import {
  changeCategory,
  choices,
  dateCellValue,
  declarationCellPrecision,
  hsLimit,
  numberCellValue,
  numericField,
  packText,
  writeCell,
} from '../features/shipments/cellPolicy'
import ShipmentImages from './ShipmentImages.vue'
import { replaceShipmentRowImages, shipmentImages } from '../utils/shipmentImages'
import { shipmentChargeQuantity } from '../utils/shipmentPurchase'
import { sheetColumns } from '../features/shipments/columns'
import type { ShipmentContext } from '../features/shipments/types'
const p = defineProps<{ vm: ShipmentContext; row: number; col: number; active: boolean; editable: boolean }>()
const item = computed(() => p.vm.consolidatedItems[p.row]),
  mat = computed(() => p.vm.matMap.get(item.value?.material_id!)),
  field = computed<string>(() => shipmentSheetFields[p.col]),
  value = computed(() => p.vm.mergedCellValue(p.row, field.value)),
  opts = computed(() => choices(p.vm, field.value)),
  label = computed(() => '第 ' + (p.row + 1) + ' 行' + sheetColumns[p.col].title)
const commit = (v: string | number) => writeCell(p.vm, p.row, p.col, v)
const change = (e: Event) => (e.target as HTMLInputElement).value
const locked = computed(() => p.vm.readOnly || p.vm.saving || p.vm.sheetEditing || p.vm.editorLoad !== 'ready')
const photos = computed(() => [...new Set(item.value.sources.flatMap(source =>
  shipmentImages(p.vm.matMap.get(source.material_id!) || source.material_snapshot)))])
const photoEditor = computed(() => {
  if (locked.value) return undefined
  const sources = item.value.sources
  const keys = new Set(sources.map(source => source._rowKey!))
  return (images: string[]) => {
    if (locked.value) return false
    try {
      const updated = replaceShipmentRowImages(p.vm.items, p.vm.matMap, keys, images)
      p.vm.setItems(updated)
      p.vm.setMatMap(current => {
        const next = new Map(current)
        for (const source of sources) if (source.material_id != null && source.material_id < 0) next.delete(source.material_id)
        return next
      })
      p.vm.setEditorDirty(true)
      return true
    } catch (error) {
      p.vm.message.error(error instanceof Error ? error.message : '图片更新失败')
      return false
    }
  }
})
const sourcePrices = computed(() => [...new Set(item.value.sources.flatMap(source => {
  if (!source.outbound_id || source.price == null) return []
  const amount = source.price.toLocaleString('en-US', { minimumFractionDigits: 4, maximumFractionDigits: 8 })
  return [`${source.currency || ''}${amount} / ${source.purchase_unit || item.value.purchase_unit || '个'}`]
}))])
const chargeQty = computed(() => shipmentChargeQuantity(item.value))
const hasPrice = computed(() => item.value.sources.some(source => source.outbound_id && Number(source.price) > 0))
const materialInput = ref<HTMLInputElement>()
function material() {
  if (!p.editable) return
  const id = Number(materialInput.value?.value)
  if (!Number.isInteger(id) || id <= 0) {
    p.vm.message.warning('请输入有效物料 ID')
    return
  }
  p.vm.patchItem(p.row, 'material_id', id)
  void p.vm.loadMatsForItems([id])
}
async function remove() {
  if (
    await askConfirm({
      title: item.value.sources.length > 1 ? '删除合并行及其全部出库分配？' : '删除该行？',
      description: '删除后需保存走货单才会写入。',
      confirmLabel: '删除',
    })
  )
    p.vm.delItem(p.row)
}
</script>
<template>
  <template v-if="col === 1">
    <div v-if="item.outbound_ids?.length" class="batch-list">
      <div v-for="source in item.sources" :key="source._rowKey">
        <small>OUT-{{ source.outbound_id }} · {{ source.qty ?? 0 }}</small>
        <div v-if="!vm.readOnly">
          <button type="button" class="data-link" :disabled="locked" :title="'仅更换 OUT-' + source.outbound_id + '，其余批次不变'" @click="vm.openOutboundLink(source)">更换批次</button>
          <button type="button" class="data-link unlink" :disabled="locked" @click="vm.requestCancelOutboundLink(source)">取消关联</button>
        </div>
      </div>
    </div>
    <span v-else class="ship-outbound-source">
      <small>未关联</small>
      <button v-if="!vm.readOnly" type="button" class="data-link" :disabled="locked" @click="vm.openOutboundLink(item)">
        <Link2 :size="12" />
        关联出库
      </button>
    </span>
  </template>
  <template v-else-if="col === 2">
    <ShipmentImages :images="photos" :on-change="photoEditor" />
  </template>
  <div v-else-if="field === 'price'" class="price-detail" title="本次走货采购金额 ÷ 申报数量">
    {{ value }}
    <small v-for="price in sourcePrices" :key="price">原采购价 {{ price }}</small>
  </div>
  <div v-else-if="col === 32" class="price-detail" :title="'备品不收费，计费数量 ' + chargeQty">
    {{ vm.sheetDisplayValue(row, col) }}
    <small v-if="hasPrice && chargeQty === 0 && Number(item.qty) > 0">计费数量 0</small>
  </div>
  <template v-else-if="col === 3">
    <span v-if="item.material_snapshot">
      {{ item.material_snapshot.id || '导入' }}
      <ShipmentImportSource :source="mat?.import_source" />
    </span>
    <div v-else-if="active && editable" class="ship-material-id">
      <input
        name="shipment-material-id"
        ref="materialInput"
        :aria-label="label"
        placeholder="物料 ID"
        inputmode="numeric"
        @keydown.enter.stop="material"
      />
      <button type="button" aria-label="选用物料 ID" @click="material">选</button>
    </div>
    <span v-else>{{ item.material_id ?? '—' }}</span>
  </template>
  <button
    v-else-if="col === 47 && !vm.readOnly"
    type="button"
    aria-label="删除明细行"
    class="ship-delete"
    @click="remove"
  >
    <Trash2 :size="15" />
  </button>
  <select
    name="shipment-material-category"
    v-else-if="col === 11 && active && editable"
    :aria-label="label"
    :value="mat?.category"
    @change="changeCategory(vm, row, change($event))"
  >
    <option v-for="v in [...new Set([...MATERIAL_CATEGORIES, mat?.category].filter(Boolean))]" :key="v" :value="v">
      {{ v }}
    </option>
  </select>
  <template v-else-if="field && active && editable">
    <select :name="field" v-if="opts" :aria-label="label" :value="value ?? ''" @change="commit(change($event))">
      <option v-if="field === 'customs_company' || field === 'bl_head'" value="">未选择</option>
      <option v-for="v in opts" :key="v.value" :value="v.value">{{ v.label }}</option>
    </select>
    <input
      :name="field"
      v-else-if="field.endsWith('_date')"
      type="date"
      :aria-label="label"
      :value="dateCellValue(value)"
      @change="commit(change($event))"
    />
    <ShipmentNumberCell
      v-else-if="numericField(field)"
      :aria-label="label"
      :value="numberCellValue(vm, row, field)"
      :precision="field === 'kg' ? declarationCellPrecision(mat?.unit_kg) : undefined"
      :integer="field === 'cartons'"
      :name="field"
      :on-commit="commit"
    />
    <ShipmentTextCell
      v-else
      :aria-label="label"
      :value="String(value ?? '')"
      :multiline="field === 'qty_per_carton' || field === 'pallet'"
      :placeholder="
        field === 'qty_per_carton' ? '3000 或 1-2/3000 3/4000' : field === 'pallet' ? '1-3/4卡 8-9/9卡' : undefined
      "
      :title="
        field === 'qty_per_carton'
          ? '统一填写每箱数量，或按箱号分段填写'
          : field === 'pallet'
            ? '用空格分隔卡板，显示和导出时换行'
            : undefined
      "
      :format="field === 'qty_per_carton' ? packText : undefined"
      :maxlength="field.startsWith('snapshot:hs_') ? hsLimit(field) : undefined"
      :inputmode="field.startsWith('snapshot:hs_') ? 'numeric' : undefined"
      :name="field"
      :on-commit="commit"
    />
  </template>
  <span v-else class="sheet-preview">
    {{ field === 'pallet' ? formatShipmentPallet(String(value ?? '')) : vm.sheetDisplayValue(row, col) }}
  </span>
  <small v-if="col === 35 && vm.consolidatedCartons[row]?.span > 1">同箱合并</small>
</template>

<style scoped>
.batch-list, .price-detail { width: 100%; max-height: 42px; overflow: auto; line-height: 18px; scrollbar-width: thin; }
.batch-list small, .price-detail small { display: block; font-size: 11px; white-space: nowrap; }
.batch-list button { font-size: 12px; padding: 0 3px; }
.batch-list button:disabled { opacity: .5; }
.batch-list .unlink { color: var(--destructive, #a12e28); margin-left: 4px; }
</style>
