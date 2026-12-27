<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import type { WarehouseDocument, WarehouseDocumentInput } from '@/api/warehouseOperations'
import type { SemiMasterRecord } from '@/api/semiMaster'
import { semiMatches, semiVoucher } from './semiPresentation'
import SemiTaskPrice from './SemiTaskPrice.vue'
import SemiCatalogField from './SemiCatalogField.vue'
import SemiMasterChoice from './SemiMasterChoice.vue'

const draft = defineModel<WarehouseDocumentInput>({ required: true })
const props = defineProps<{
  releases: WarehouseDocument[]
  products: SemiMasterRecord[]
  units: SemiMasterRecord[]
  states: SemiMasterRecord[]
  partners: SemiMasterRecord[]
  canAdd: boolean
  disabled: boolean
  linked: boolean
  requiresReason?: boolean
}>()
watch(
  () => draft.value.task_origin,
  (kind) => {
    if (kind === 'EXTERNAL') {
      draft.value.semi_processor_id = ''
      draft.value.counterparty = ''
      draft.value.planned_inputs = [{ item_code: '', process_state: '', unit: '', quantity: '' }]
    } else {
      draft.value.semi_processor_id = ''
      delete draft.value.planned_inputs
      draft.value.counterparty = ''
    }
  },
)
function pickProcessor() {
  draft.value.counterparty = props.partners.find((p) => p.id === draft.value.semi_processor_id)?.name || ''
}
watch(
  () => [draft.value.task_origin, draft.value.counterparty, props.partners],
  () => {
    if (draft.value.task_origin !== 'INTERNAL' || draft.value.semi_processor_id || !draft.value.counterparty) return
    const matches = props.partners.filter(
      (p) => p.partner_type === 'INTERNAL_WORKSHOP' && p.name === draft.value.counterparty,
    )
    if (matches.length === 1) draft.value.semi_processor_id = matches[0]!.id
  },
  { deep: true },
)
const independent = computed(() => draft.value.task_origin === 'EXTERNAL' && !draft.value.release_id)
const selectedRelease = computed(() => props.releases.find((r) => r.id === draft.value.release_id))
const releaseQuery = ref('')
function releaseLabel(row: WarehouseDocument) {
  const r = row.data
  return [
    [semiVoucher(r.source_no) || '原放产单', r.source_line].filter(Boolean).join(' / '),
    r.item_code,
    r.item_name,
    r.part,
    r.process_state,
    [r.quantity, r.unit].filter(Boolean).join(' '),
    r.production_no,
    r.label_code || '无布标',
  ]
    .filter(Boolean)
    .join(' · ')
}
const matchingReleases = computed(() =>
  !releaseQuery.value || props.linked || props.releases.length <= 8
    ? props.releases
    : props.releases.filter((row) => semiMatches(releaseLabel(row), releaseQuery.value)),
)
const releaseChoices = computed(() => {
  const selected = selectedRelease.value
  const matches = matchingReleases.value
  return selected && !matches.includes(selected) ? [selected, ...matches] : matches
})
function chooseRelease() {
  releaseQuery.value = ''
  emit('release')
}

const outputProduct = computed(() => props.products.find((r) => r.code === draft.value.item_code))
function catalogUnit(record: SemiMasterRecord) {
  const unit = props.units.find((r) => r.code === record.unit_code)
  return unit?.ledger_name || unit?.name || ''
}
function changeOutputCode(code: string) {
  const previous = outputProduct.value
  if (!code && previous) {
    if (draft.value.item_name === previous.name) draft.value.item_name = ''
    if (draft.value.unit === catalogUnit(previous)) draft.value.unit = ''
  }
  draft.value.item_code = code
}
const planKey = computed(() =>
  JSON.stringify([
    draft.value.task_origin,
    draft.value.source_no,
    draft.value.source_line,
    draft.value.source_version,
    draft.value.release_id,
    draft.value.production_no,
    draft.value.business_date,
    draft.value.due_date,
    draft.value.semi_processor_id,
    draft.value.item_code,
    draft.value.item_name,
    draft.value.process_state,
    draft.value.unit,
    draft.value.quantity,
    draft.value.planned_inputs,
    draft.value.purpose,
    draft.value.reason,
  ]),
)
watch(
  planKey,
  () => {
    if (!props.disabled) draft.value.confirmed = false
  },
  { flush: 'sync' },
)
type InputLine = NonNullable<WarehouseDocumentInput['planned_inputs']>[number]
function changeMaterialCode(line: InputLine, code: string) {
  const previous = props.products.find((r) => r.code === line.item_code)
  const release = selectedRelease.value?.data
  if (!code && previous) {
    if (line.unit === catalogUnit(previous) || (release?.item_code === previous.code && line.unit === release.unit))
      line.unit = ''
    if (release?.item_code === previous.code && line.process_state === release.process_state) line.process_state = ''
  }
  line.item_code = code
}
function chooseMaterial(line: InputLine, record: SemiMasterRecord) {
  line.unit = catalogUnit(record)
  line.process_state =
    selectedRelease.value?.data.item_code === record.code ? selectedRelease.value.data.process_state : ''
}
const purposeField = ref<HTMLInputElement>()
const dueField = ref<HTMLInputElement>()
function useQuotedPurpose(purpose: string) {
  if (!purpose || props.disabled) return
  draft.value.purpose = purpose
  void nextTick(() => (draft.value.due_date ? purposeField : dueField).value?.focus())
}
function useReleaseMaterial(line: InputLine) {
  const d = selectedRelease.value?.data
  if (d) {
    line.item_code = d.item_code
    line.process_state = d.process_state
    line.unit = d.unit
  }
}
function matchesRelease(line: InputLine, release = selectedRelease.value) {
  const d = release?.data
  return d && d.item_code === line.item_code && d.process_state === line.process_state && d.unit === line.unit
}
watch(
  [selectedRelease, () => draft.value.task_origin],
  ([selected, origin], [previous]) => {
    const lines = draft.value.planned_inputs
    if (props.disabled || origin !== 'EXTERNAL' || lines?.length !== 1) return
    const line = lines[0]!
    if (line.quantity) return
    const empty = !line.item_code && !line.process_state && !line.unit
    if (!empty && (!previous || !matchesRelease(line, previous))) return
    // Never treat the release quantity as a material quota or as expected output.
    if (selected) useReleaseMaterial(line)
    else if (previous) Object.assign(line, { item_code: '', process_state: '', unit: '' })
  },
  { immediate: true },
)
const emit = defineEmits<{
  release: []
  editLine: []
  add: [kind: SemiMasterRecord['kind']]
  product: [record: SemiMasterRecord]
}>()
</script>

<template>
  <fieldset class="warehouse-operation-fields semi-task-fields" :disabled="disabled">
    <label
      >加工类型<select v-model="draft.task_origin" required aria-label="加工类型">
        <option :value="undefined">请选择</option>
        <option value="INTERNAL">内部加工</option>
        <option value="EXTERNAL">外发原单</option>
      </select></label
    >
    <div v-if="releases.length || draft.task_origin === 'EXTERNAL'" class="semi-task-release release-picker">
      <label v-if="releases.length > 8 && !linked"
        >找放产原单
        <input v-model="releaseQuery" type="search" placeholder="放产单号、产品或部位" aria-label="查找关联放产明细" />
      </label>
      <label
        >关联原料放产明细（有原单时选择）
        <select v-model="draft.release_id" aria-label="关联放产明细" :disabled="linked" @change="chooseRelease">
          <option value="">暂无放产，按独立方案办理</option>
          <option v-for="row in releaseChoices" :key="row.id" :value="row.id">{{ releaseLabel(row) }}</option>
        </select>
      </label>
      <small v-if="releaseQuery && !matchingReleases.length" role="status"
        >没有相符明细，请核对单号或清空查找。{{ selectedRelease ? '已选原单不变。' : '' }}</small
      >
      <small v-if="selectedRelease" class="chosen-release">已选原料 · {{ releaseLabel(selectedRelease) }}</small>
      <small v-else>{{
        independent
          ? '独立方案须经主管批准才能备料。只可实发同一归属且符合原料计划的库存。'
          : '选择投入原料对应的放产行。下方另填加工后的产出。'
      }}</small>
    </div>
    <label>业务日期<input v-model="draft.business_date" type="date" required aria-label="业务日期" /></label>
    <label
      >加工单 / 来源单号<input v-model.trim="draft.source_no" required maxlength="128" aria-label="来源单号"
    /></label>
    <label v-if="draft.task_origin === 'EXTERNAL'"
      >外发加工方<select v-model="draft.semi_processor_id" required aria-label="外发加工方" @change="pickProcessor">
        <option value="">请选择</option>
        <option
          v-for="party in partners.filter((p) => p.partner_type === 'EXTERNAL_PROCESSOR')"
          :key="party.id"
          :value="party.id"
        >
          {{ party.code }} · {{ party.name }}
        </option></select
      ><Button v-if="canAdd" variant="link" type="button" @click="emit('add', 'PARTNER')">新增加工厂</Button></label
    >
    <label v-else
      >内部加工方<select v-model="draft.semi_processor_id" required aria-label="往来单位" @change="pickProcessor">
        <option value="">请选择内部加工方</option>
        <option
          v-for="party in partners.filter((p) => p.partner_type === 'INTERNAL_WORKSHOP')"
          :key="party.id"
          :value="party.id"
        >
          {{ party.code }} · {{ party.name }}
        </option></select
      ><Button v-if="canAdd" variant="outline" type="button" @click="emit('add', 'PARTNER')">新增往来单位</Button
      ><small v-if="draft.counterparty && !draft.semi_processor_id"
        >放产资料建议：{{ draft.counterparty }}，请先选择已建档的内部加工方身份。</small
      ></label
    >
    <SemiMasterChoice
      :model-value="draft.item_code"
      @update:model-value="changeOutputCode"
      add-label="建产品"
      label="产出产品编码"
      accessible-label="物料产品编码"
      :options="products"
      :can-add="canAdd"
      by-code
      required
      @add="emit('add', 'PRODUCT')"
      @picked="emit('product', $event)"
    />
    <label
      v-if="
        !products.length ||
        (draft.item_code && !outputProduct) ||
        (outputProduct && draft.item_name !== outputProduct.name)
      "
      >产出名称规格<input v-model.trim="draft.item_name" required maxlength="255" aria-label="名称规格"
    /></label>
    <SemiMasterChoice
      v-model="draft.process_state"
      label="计划产出加工状态"
      add-label="建状态"
      accessible-label="加工状态"
      :options="states"
      :can-add="canAdd"
      :maxlength="64"
      required
      @add="emit('add', 'PROCESS_STATE')"
    />
    <SemiMasterChoice
      v-model="draft.unit"
      label="产出单位"
      add-label="建单位"
      :options="units"
      :can-add="canAdd"
      :maxlength="32"
      required
      @add="emit('add', 'UNIT')"
    />
    <label
      >计划产出数量<input v-model.trim="draft.quantity" inputmode="decimal" required aria-label="本次数量"
    /></label>
    <label
      >加工工序 / 返工说明<input
        ref="purposeField"
        v-model.trim="draft.purpose"
        required
        maxlength="255"
        aria-label="用途工序"
    /></label>
    <label v-if="draft.task_origin === 'EXTERNAL'"
      >要求回期（必填）<input
        ref="dueField"
        v-model="draft.due_date"
        type="date"
        :min="draft.business_date"
        required
        aria-label="要求回货日期"
    /></label>
    <template v-if="draft.task_origin === 'EXTERNAL'">
      <SemiTaskPrice :plan="draft" :disabled="disabled" editable @purpose="useQuotedPurpose" />
      <div class="semi-task-release input-plan">
        <header>
          <h3>计划投入原料</h3>
          <small>批准方案后按实际发出扣库存</small>
        </header>
        <div v-for="(line, index) in draft.planned_inputs" :key="index" class="raw-line">
          <label
            >原料产品<SemiCatalogField
              :model-value="line.item_code"
              @update:model-value="changeMaterialCode(line, $event)"
              :records="products"
              :label="'投入原料码' + (index + 1)"
              required
              by-code
              allow-paper
              @picked="chooseMaterial(line, $event)"
          /></label>
          <label
            >原料加工状态<SemiCatalogField
              v-model="line.process_state"
              :records="states"
              :label="'投入状态' + (index + 1)"
              required
              allow-paper
              :max-length="64"
          /></label>
          <label
            >原单位<SemiCatalogField
              v-model="line.unit"
              :records="units"
              :label="'投入单位' + (index + 1)"
              required
              ledger
              allow-paper
              :max-length="32"
          /></label>
          <label
            >计划量<input
              v-model.trim="line.quantity"
              inputmode="decimal"
              required
              :aria-label="'投入计划量' + (index + 1)"
          /></label>
          <Button
            v-if="(draft.planned_inputs?.length || 0) > 1"
            type="button"
            variant="outline"
            @click="draft.planned_inputs?.splice(index, 1)"
            >移除</Button
          >
          <Button
            v-else-if="selectedRelease && !matchesRelease(line)"
            type="button"
            variant="outline"
            @click="useReleaseMaterial(line)"
            >带入放产原料</Button
          >
        </div>
        <Button
          type="button"
          variant="link"
          @click="draft.planned_inputs?.push({ item_code: '', process_state: '', unit: '', quantity: '' })"
          >＋ 增加原料明细</Button
        >
      </div>
    </template>
    <label v-if="requiresReason || independent" class="semi-task-notes"
      >{{ requiresReason ? '申请依据（提交主管审批）' : '独立方案批准依据'
      }}<textarea v-model.trim="draft.reason" required maxlength="1000" rows="2" aria-label="业务依据" />
    </label>
    <details class="semi-task-more">
      <summary>
        凭证行 {{ draft.source_line || '待填' }}{{ draft.source_version ? ' · ' + draft.source_version : '' }} ·
        更多资料
      </summary>
      <div>
        <label
          >纸单行号（自动带出）<input
            v-model.trim="draft.source_line"
            required
            maxlength="128"
            :aria-label="draft.task_origin === 'EXTERNAL' ? '外发原单行号' : '纸单行号'"
            @input="emit('editLine')"
        /></label>
        <label v-if="draft.task_origin === 'EXTERNAL'"
          >纸单版本（有版本时填）<input v-model.trim="draft.source_version" maxlength="128" aria-label="外发原单版本"
        /></label>
        <label v-else>要求回期（选填）<input v-model="draft.due_date" type="date" aria-label="要求回货日期" /></label>
        <label v-if="!requiresReason && !independent"
          >业务依据（选填）<textarea v-model.trim="draft.reason" maxlength="1000" rows="2" aria-label="业务依据" />
        </label>
        <label v-if="!draft.release_id"
          >生产单号（有单时填）<input v-model.trim="draft.production_no" maxlength="128" aria-label="生产放产单号"
        /></label>
      </div>
    </details>
    <label v-if="independent && !requiresReason" class="semi-task-release approve-plan"
      ><input
        type="checkbox"
        v-model="draft.confirmed"
        required
      />已核对独立方案的加工方、产出和原料计划，同意按此方案发料</label
    >
  </fieldset>
</template>

<style scoped>
.warehouse-operation-fields.semi-task-fields,
.semi-task-more > div {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px 12px;
}
.semi-task-fields {
  border: 0;
}
.semi-task-release,
.semi-task-more,
.semi-task-notes {
  grid-column: 1 / -1;
}
.release-picker {
  display: grid;
  gap: 6px 12px;
  grid-template-columns: minmax(0, 1fr);
}
.release-picker label {
  min-width: 0;
}
.release-picker small {
  grid-column: 1/-1;
  overflow-wrap: anywhere;
}
.semi-task-release .chosen-release {
  color: var(--foreground);
}
@media (min-width: 761px) {
  .release-picker:has(input) {
    grid-template-columns: minmax(155px, 1fr) minmax(0, 2.1fr);
  }
}
.semi-task-fields label {
  display: grid;
  align-content: start;
  gap: 6px;
  font-size: 13px;
}
.semi-task-fields label > :is(input, select, textarea) {
  min-width: 0;
  min-height: 35px;
  padding: 6px 10px;
  border: 1px solid var(--input);
  border-radius: var(--radius);
  color: var(--foreground);
  background: var(--card);
}
.semi-task-fields label > :is(input, select, textarea):focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}
.semi-task-more {
  border-top: 1px solid var(--border);
  padding-top: 8px;
}
.semi-task-more summary {
  width: fit-content;
  min-height: 30px;
  cursor: pointer;
  color: var(--primary);
  font-size: 13px;
}
.semi-task-more > div {
  margin-top: 8px;
}
@media (min-width: 761px) {
  .semi-task-fields :deep(.task-price) {
    grid-column: 2/-1;
    align-self: end;
    min-height: 40px;
  }
}
@media (max-width: 760px) {
  .warehouse-operation-fields.semi-task-fields,
  .semi-task-more > div {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 480px) {
  .warehouse-operation-fields.semi-task-fields,
  .semi-task-more > div {
    grid-template-columns: minmax(0, 1fr);
  }
}
.input-plan {
  border-block: 1px solid var(--border);
  padding: 8px 0;
}
.input-plan header {
  display: flex;
  align-items: baseline;
  gap: 12px;
  margin-bottom: 8px;
}
.input-plan h3 {
  font-weight: 600;
}
.input-plan small,
.semi-task-release small {
  color: var(--muted-foreground);
}
.raw-line {
  display: grid;
  align-items: end;
  gap: 8px;
  grid-template-columns: 1.8fr 1.3fr 0.8fr 0.9fr auto;
  margin: 6px 0;
}
.raw-line label {
  min-width: 0;
}
.semi-task-fields .approve-plan {
  display: flex;
  align-items: center;
}
.semi-task-fields .approve-plan input {
  width: 16px;
  min-height: 16px;
}
@media (max-width: 800px) {
  .raw-line {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 480px) {
  .raw-line {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
