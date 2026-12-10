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
import { shipmentUsesDeclarationPrice } from '../utils/shipmentPurchase'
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
    <span v-if="item.outbound_ids?.length" class="ship-batch">
      {{ item.outbound_ids.map((n) => 'OUT-' + n).join(' / ') }}
    </span>
    <span v-else class="ship-outbound-source">
      <small>未关联</small>
      <button v-if="!vm.readOnly" type="button" class="data-link" @click="vm.openOutboundLink(item)">
        <Link2 :size="12" />
        关联出库
      </button>
    </span>
  </template>
  <template v-else-if="col === 2">
    <img v-if="mat?.image" :src="mat.image" alt="物料图片" loading="lazy" />
    <span v-else>—</span>
  </template>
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
    v-else-if="col === 46 && !vm.readOnly"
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
      :title="
        field === 'price'
          ? item.sources.length > 1
            ? '按计费数量加权；调整后各来源批次统一单价，备品不收费'
            : shipmentUsesDeclarationPrice(item)
              ? '导入单价按送货重量或申报数量计价'
              : '原采购单价按计费数量计价，备品不收费'
          : undefined
      "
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
