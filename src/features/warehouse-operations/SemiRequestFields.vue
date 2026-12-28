<script setup lang="ts">
import { computed } from 'vue'
import type { WarehouseDocumentInput } from '@/api/warehouseOperations'
import type { SemiMasterRecord } from '@/api/semiMaster'
import SemiMasterChoice from './SemiMasterChoice.vue'

const draft = defineModel<WarehouseDocumentInput>({ required: true })
const props = defineProps<{
  products: SemiMasterRecord[]
  units: SemiMasterRecord[]
  states: SemiMasterRecord[]
  partners: SemiMasterRecord[]
  departments: SemiMasterRecord[]
  canAdd: boolean
  disabled: boolean
}>()
const emit = defineEmits<{
  product: [record: SemiMasterRecord]
  add: [kind: SemiMasterRecord['kind']]
  addDepartment: []
  editLine: []
}>()

const product = computed(() => props.products.find((r) => r.code === draft.value.item_code))
function updateCode(code: string) {
  const previous = product.value
  // Returning to a paper-only product must not silently reuse the old product's name.
  if (!code && previous) {
    if (draft.value.item_name === previous.name) draft.value.item_name = ''
    const unit = props.units.find((r) => r.code === previous.unit_code)
    if (unit && (unit.ledger_name || unit.name) === draft.value.unit) draft.value.unit = ''
  }
  draft.value.item_code = code
}
</script>

<template>
  <fieldset class="warehouse-operation-fields semi-request-fields" :disabled="disabled">
    <div class="request-number">
      <label
        >领料单号
        <input v-model.trim="draft.source_no" required maxlength="128" aria-label="来源单号" placeholder="按纸单填写" />
      </label>
      <label
        >行号
        <input
          v-model.trim="draft.source_line"
          required
          maxlength="128"
          aria-label="纸单行号"
          @input="emit('editLine')"
        />
      </label>
    </div>
    <label>业务日期<input v-model="draft.business_date" type="date" required aria-label="业务日期" /></label>
    <SemiMasterChoice
      :model-value="draft.item_code"
      label="产品编码"
      accessible-label="物料产品编码"
      :options="products"
      by-code
      required
      :can-add="canAdd"
      @add="emit('add', 'PRODUCT')"
      @picked="emit('product', $event)"
      @update:model-value="updateCode"
    />
    <SemiMasterChoice
      v-model="draft.process_state"
      label="加工状态"
      :options="states"
      required
      :maxlength="64"
      :can-add="canAdd"
      @add="emit('add', 'PROCESS_STATE')"
    />
    <label
      v-if="!products.length || (draft.item_code && !product) || (product && draft.item_name !== product.name)"
      class="request-wide"
    >
      名称规格<input
        v-model.trim="draft.item_name"
        required
        maxlength="255"
        aria-label="名称规格"
        placeholder="按纸单填写产品名称"
      />
    </label>
    <SemiMasterChoice
      v-model="draft.counterparty"
      label="领用方"
      accessible-label="往来单位"
      :options="partners"
      required
      :maxlength="255"
      :can-add="canAdd"
      @add="emit('add', 'PARTNER')"
    />
    <div class="request-amount">
      <label
        >申请数量
        <input
          v-model.trim="draft.quantity"
          inputmode="decimal"
          required
          maxlength="32"
          aria-label="本次数量"
          placeholder="按申请填写"
        />
      </label>
      <SemiMasterChoice
        v-model="draft.unit"
        label="原单位"
        :options="units"
        required
        :maxlength="32"
        :can-add="canAdd"
        @add="emit('add', 'UNIT')"
      />
    </div>
    <label
      >生产 / 放产单号（选填）
      <input
        v-model.trim="draft.production_no"
        maxlength="128"
        aria-label="生产放产单号"
        placeholder="有指定生产单时填写"
      />
    </label>
    <label>领用用途（选填）<input v-model.trim="draft.purpose" maxlength="255" aria-label="用途工序" /></label>
    <details class="request-wide">
      <summary>来单部门和备注（选填）<span v-if="draft.requesting_department || draft.reason"> · 已填写</span></summary>
      <div class="request-extra">
        <SemiMasterChoice
          v-model="draft.requesting_department"
          label="来单部门"
          accessible-label="来单部门"
          :options="departments"
          :can-add="canAdd"
          @add="emit('addDepartment')"
        />
        <label>备注<textarea v-model.trim="draft.reason" maxlength="1000" rows="2" aria-label="业务依据" /></label>
      </div>
    </details>
  </fieldset>
</template>

<style scoped>
.warehouse-operation-fields.semi-request-fields,
.request-extra,
.request-number,
.request-amount {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 16px;
  border: 0;
}
.request-number {
  grid-template-columns: minmax(0, 1fr) 6rem;
  gap: 10px;
}
.request-amount {
  grid-template-columns: minmax(0, 1fr) minmax(118px, 0.9fr);
  gap: 10px;
}
.request-wide {
  grid-column: 1/-1;
}
.semi-request-fields label {
  display: grid;
  align-content: start;
  min-width: 0;
  gap: 6px;
  font-size: 13px;
  color: var(--foreground);
}
.semi-request-fields label > :is(input, textarea) {
  width: 100%;
  min-width: 0;
  min-height: 36px;
  padding: 6px 10px;
  border: 1px solid var(--input);
  border-radius: var(--radius);
  background: var(--card);
  font-size: 14px;
}
.semi-request-fields :is(input, textarea, summary):focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}
.semi-request-fields details {
  border-top: 1px solid var(--border);
  padding-top: 8px;
}
.semi-request-fields summary {
  width: fit-content;
  min-height: 30px;
  cursor: pointer;
  color: var(--primary);
  font-size: 13px;
}
.semi-request-fields:disabled {
  opacity: 0.7;
}
@media (max-width: 700px) {
  .warehouse-operation-fields.semi-request-fields,
  .request-extra {
    grid-template-columns: minmax(0, 1fr);
    gap: 10px;
  }
  .request-number {
    grid-template-columns: minmax(0, 1fr) 4.5rem;
  }
}
@media (max-width: 440px) {
  .request-amount:has(.semi-paper-choice) {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
