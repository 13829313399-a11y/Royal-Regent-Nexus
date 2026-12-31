<script setup lang="ts">
import type { ApplicationScope } from './factory'
import { computed, ref } from 'vue'
import { applicationSheet } from '../ep/report'
import { extraRows, fields, requestsTransportReport, stages, standards, type ApplicationForm, type ToyType } from './application'
import ApplicationVerdict from './ApplicationVerdict.vue'
import ApplicationOptionField from './ApplicationOptionField.vue'
import ApplicationTestItems from './ApplicationTestItems.vue'
import ToyTypePicker from './ToyTypePicker.vue'
import type { FunctionalExtras } from './functionalToyExtras'

const props = defineProps<{ scope: ApplicationScope; numberPreview: string }>()
const emit = defineEmits<{
  selectToyType: [type: ToyType, savedExtras?: FunctionalExtras]
  closeToyMenu: [event: Event]
  removedToyTypes: [count: number]
  removedPrefixes: [ids: string[]]
}>()
const form = defineModel<ApplicationForm>({ required: true })
const includeTransport = computed(() => requestsTransportReport(form.value.description))
const reportPrefix = defineModel<string>('reportPrefix', { required: true })
const reportNumber = computed({
  get: () => props.numberPreview || form.value.reportNumber,
  set: (value: string) => { form.value.reportNumber = value },
})
const typeMenuOpen = ref(false)
const extra = computed(() => extraRows(form.value.testPlan))
const cells = applicationSheet.cells
const inputs = (Object.keys(fields) as (keyof typeof fields)[]).map(key => {
  const cell = cells.find(c => c.ref === fields[key])!
  return {
    key, label: cell.label!, type: cell.kind === 'date' ? 'date' : 'text',
    style: { gridRow: cell.y, gridColumn: cell.x + ' / span ' + (key === 'reportNumber' ? 2 : cell.w || 1) },
  }
})
const header = inputs.filter(input => input.style.gridRow <= 10)
const signatures = computed(() => inputs.filter(input => input.style.gridRow === 50)
  .map(input => ({ ...input, style: { ...input.style, gridRow: 50 + extra.value } })))
const placeholders = {
  customer: '填写客户名称', applicant: '填写申请人姓名', age: '例如 3+', department: '填写申请部门名称',
  tester: '填写测试员姓名', reviewer: '填写审核人姓名',
}

function clearStage(stage: string) {
  if (form.value.stage === stage) form.value.stage = ''
}

function clearStandard(standard: string) {
  form.value.standards = form.value.standards.filter(value => value !== standard)
}
</script>

<template>
  <div class="entries">
    <template v-for="{ key, label, style, type } in header" :key="key">
      <ApplicationOptionField v-if="key === 'customer' || key === 'applicant' || key === 'age' || key === 'department'"
        v-model="form[key]" :field="key" :label="label" :placeholder="placeholders[key]"
        :scope="scope" :style="style" />
      <template v-else-if="key === 'product'">
        <input v-model="form.product" :aria-label="label" :style="style" placeholder="填写产品名称"
          maxlength="32767" autocomplete="off" @keydown.alt.down.prevent="typeMenuOpen = true">
        <ToyTypePicker v-model:open="typeMenuOpen" :scope="scope" :selected="form.toyType"
          :position="{ ...style, gridRow: style.gridRow - 1 }"
          @removed="emit('removedToyTypes', $event)"
          @select="(choice, tests) => emit('selectToyType', choice, tests)" @close-menu="emit('closeToyMenu', $event)" />
      </template>
      <ApplicationOptionField v-else-if="key === 'description'" v-model="form.description" :scope="scope" :style="style"
        field="description" class="description-field" :label="label" placeholder="填写样办描述，可换行">
        <template #input="{ id, open, toggle }">
          <textarea :id="id" v-model="form.description" :aria-label="label" aria-describedby="qa-description-note"
            rows="2" maxlength="32767" aria-haspopup="menu" :aria-expanded="open" aria-keyshortcuts="Alt+ArrowDown"
            @keydown.alt.down.prevent="toggle(true)" />
        </template>
      </ApplicationOptionField>
      <ApplicationOptionField v-else-if="key === 'reportNumber'" v-model="reportPrefix" :scope="scope" :style="style"
        field="reportPrefix" label="报告编号前缀" :input-label="label" placeholder="例如 QAT、Q、E、W"
        @removed="emit('removedPrefixes', $event)">
        <template #input="{ id, open, toggle }">
          <input :id="id" v-model="reportNumber" :aria-label="label" maxlength="32767" autocomplete="off"
            aria-haspopup="menu" :aria-expanded="open" @keydown.down.prevent="toggle(true)"
            :title="numberPreview ? '预计编号，生成时按北京时间自动取号，也可手填' : reportNumber || '手填编号或选择前缀'"
            @focus="numberPreview && ($event.target as HTMLInputElement).select()">
        </template>
      </ApplicationOptionField>
      <input v-else v-model="form[key]" :type="type" :aria-label="label" :style="style" maxlength="32767"
        :placeholder="key === 'sku' ? '填写产品货号' : ''">
    </template>
    <small id="qa-description-note" class="description-note" aria-live="polite">
      <template v-if="includeTransport">
        <strong>将附运输报告</strong>
        <span class="transport-note">{{ form.items.length ? '已选 ' + form.items.length + ' 项' : '请勾选测试项目' }}<span class="examples">，可在右侧填写实测内容，点击「拍照上传」添加照片。</span></span>
      </template>
      <template v-else>
        <strong>备注</strong><span>描述越详细越好<span class="examples">，可写明样办的材质、功能、改动部位和测试要求</span>。</span>
      </template>
    </small>
    <div class="choices" role="radiogroup" aria-label="样办阶段" style="grid-area: 13 / 3 / 14 / 13">
      <label v-for="stage in stages" :key="stage" title="单击选择，双击取消勾选" @dblclick.prevent="clearStage(stage)">
        <input v-model="form.stage" type="radio" name="stage" :value="stage"
          aria-keyshortcuts="Delete Backspace" @keydown.delete.prevent="clearStage(stage)">{{ stage }}
      </label>
    </div>
    <div class="choices" role="group" aria-label="测试标准" style="grid-area: 15 / 3 / 16 / 13">
      <label v-for="standard in standards" :key="standard" title="双击取消勾选" @dblclick.prevent="clearStandard(standard)">
        <input v-model="form.standards" type="checkbox" :value="standard">{{ standard }}
      </label>
    </div>
    <ApplicationTestItems v-model="form" :scope="scope" />
    <label class="remarks" :style="{ gridRow: (45 + extra) + ' / span 2' }">
      <span>Remarks备注:</span>
      <textarea v-model="form.remarks" aria-label="备注" placeholder="填写备注" rows="2" maxlength="32767" />
    </label>
    <ApplicationVerdict v-model="form" :style="{ gridRow: (47 + extra) + ' / span 2' }" />
    <template v-for="{ key, label, style, type } in signatures" :key="key">
      <ApplicationOptionField v-if="key === 'tester' || key === 'reviewer'"
        v-model="form[key]" :field="key" :label="label" :placeholder="placeholders[key]"
        :scope="scope" :style="style" />
      <input v-else v-model="form[key]" :style="style" :type="type" :aria-label="label" maxlength="32767">
    </template>
  </div>
</template>

<style scoped>
.entries { display: contents; }
.entries > * { position: relative; z-index: 2; min-width: 0; min-height: 0; margin: 1px 2px 2px; }
.entries :deep(input:not([type="checkbox"], [type="radio"])),
.entries textarea, .entries :deep(.department-picker) {
  display: block;
  box-sizing: border-box;
  border: 0;
  border-radius: 0;
  padding: 1px 3px;
  min-width: 0;
  min-height: 0;
  font: inherit;
  color: var(--sheet-blue);
  text-align: center;
  background: #f6f9ff;
  scroll-margin-block: 115px 48px;
}
.entries textarea { resize: none; text-align: left; line-height: 22px; }
.description-note {
  grid-area: 11 / 1 / 12 / 13;
  position: sticky;
  left: 2px;
  justify-self: start;
  display: flex;
  align-items: center;
  gap: 8px;
  padding-inline: 4px;
  background: #fff;
  color: var(--qae-red);
  font-size: 16px;
}
.description-note strong { color: var(--qae-teal-deep); }
.transport-note { color: var(--qae-teal-deep); }
@media (max-width: 540px) {
  .description-note .examples { display: none; }
}
.entries input[type="date"] { padding-inline: 1px; }
.entries input[type="date"]::-webkit-datetime-edit { text-align: center; }
.entries input[type="date"]::-webkit-calendar-picker-indicator { padding: 0; margin: 0; cursor: pointer; }
.entries :deep(input::placeholder) { color: transparent; }
.entries :deep(.item input::placeholder), .entries :deep(input:focus::placeholder) { color: #45576a; font-size: 15px; }
.entries :deep(.qae-field) { display: block; margin: 1px 2px 2px; }
.entries :deep(.qae-field > label) { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
.entries :deep(.qae-field .relative) { height: 100%; }
.entries :deep(.qae-field input) { width: 100%; height: 100%; padding-inline: 3px 22px; }
.entries :deep(.qae-field button) { width: 22px; }
.entries :deep(.description-field > .relative) { display: flex; }
.entries .description-field textarea { flex: 1; height: 100%; }
.entries :deep(.description-field button) {
  position: static;
  flex: 0 0 34px;
  border-radius: 0;
  background: #edf7f5;
}
.entries :deep(.description-field button:hover) { background: #d5eee8; }
.entries :deep(.qae-field .department-picker) {
  width: 100%;
  height: 100%;
  padding-inline: 3px 22px;
  cursor: pointer;
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
}
.entries :deep(input:not([type="checkbox"], [type="radio"]):focus),
.entries textarea:focus, .entries :deep(.department-picker:focus) {
  outline: 2px solid #007466;
  outline-offset: -2px;
  background: #fff;
  box-shadow: none;
}
.choices { display: grid; grid-template-columns: 137fr 174fr 136fr 153fr 168fr; user-select: none; }
.entries :deep(label) { display: flex; gap: 5px; align-items: center; cursor: pointer; }
.entries :deep(label:hover) { background: #eef7f5; }
.entries label.remarks {
  grid-column: 1 / 13;
  padding-left: 2px;
  background: white;
  cursor: text;
}
.remarks span { align-self: flex-start; line-height: 26px; font-size: 16px; }
.remarks textarea { flex: 1; align-self: stretch; padding: 3px 6px; }
.remarks textarea::placeholder { color: #45576a; }
.entries :deep(input:is([type="checkbox"], [type="radio"])) {
  width: 17px;
  height: 17px;
  margin: 0;
  flex-shrink: 0;
  accent-color: #2469ce;
  cursor: pointer;
  scroll-margin-block: 115px 48px;
}
.choices input[type="radio"] { appearance: none; border: 1px solid #858585; border-radius: 2px; }
.choices input[type="radio"]:checked { background: #2469ce; border-color: #2469ce; }
.choices input[type="radio"]:checked::after {
  display: block; content: ""; width: 6px; height: 11px; margin: 1px 0 0 5px;
  border: solid white; border-width: 0 2px 2px 0; transform: rotate(45deg);
}
</style>
