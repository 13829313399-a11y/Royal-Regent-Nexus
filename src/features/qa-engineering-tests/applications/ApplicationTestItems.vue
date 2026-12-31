<script setup lang="ts">
import type { ApplicationScope } from './factory'
import { computed, onDeactivated, ref } from 'vue'
import { applicationCellColor, otherSafetyId, sampleQuantity, testGroups, testRows, type ApplicationForm } from './application'
import ApplicationOptionField from './ApplicationOptionField.vue'

defineProps<{ scope: ApplicationScope }>()
const form = defineModel<ApplicationForm>({ required: true })
const typing = ref<{ sample: string; text: string }>()
function stopEditing() {
  typing.value = undefined
}
onDeactivated(stopEditing)
const tables = computed(() => testRows(form.value.testPlan).map((rows, side) => ({
  title: testGroups[side]!.title,
  rows: rows.map(test => ({
    ...test, name: testGroups[side]!.title + ' ' + test.label,
    style: { gridRow: test.row, gridColumn: (side ? 7 : 1) + ' / span 6' },
  })),
})))
const selected = computed(() => new Set(form.value.items))
type TestRow = typeof tables.value[number]['rows'][number]

// Unchecking hides the draft name until the row is checked again or saved.
const safetyOtherName = computed({
  get: () => selected.value.has(otherSafetyId) ? form.value.safetyOtherText : '',
  set(value: string) {
    if (!selected.value.has(otherSafetyId)) {
      if (!value.trim()) return
      form.value.items = [...form.value.items, otherSafetyId]
    }
    form.value.safetyOtherText = value
  },
})

function enter(row: TestRow, field: 'sample' | 'result', value: string) {
  if (!selected.value.has(row.id)) return
  if (field === 'sample') {
    // Keep the caret after the digits while editing. Saves already include the unit.
    typing.value = { sample: row.sample, text: value }
    form.value.samples[row.sample] = sampleQuantity(value)
  } else {
    form.value.results[row.result] = value
  }
}
</script>

<template>
  <div class="test-tables">
    <section v-for="table in tables" :key="table.title" :aria-label="table.title + '测试项目'">
      <div v-for="row in table.rows" :key="row.id" class="item" :data-test-id="row.id" :style="row.style">
        <div class="checks">
          <label :class="{ other: row.other }">
            <input v-model="form.items" type="checkbox" :value="row.id" :aria-label="row.name" @change="stopEditing">
            <span :title="row.caption">{{ row.caption }}</span>
          </label>
          <input v-if="row.other === 'safetyOtherText'" v-model.trim="safetyOtherName" type="text"
            aria-label="安全性 其它项目名称" placeholder="填写项目" maxlength="32767"
            @keydown.enter="!$event.isComposing && $event.preventDefault()">
          <input v-else-if="row.other && selected.has(row.id)" type="text" v-model="form[row.other]"
            :aria-label="table.title + ' 其它项目名称'" placeholder="填写项目" maxlength="32767">
        </div>
        <input v-if="selected.has(row.id)" type="text" :aria-label="row.name + ' S/S 数量'"
          :value="typing?.sample === row.sample ? typing.text : form.samples[row.sample] ?? ''" maxlength="32767"
          @input="enter(row, 'sample', ($event.target as HTMLInputElement).value)" @blur="typing = undefined">
        <ApplicationOptionField v-if="selected.has(row.id)" field="result" label="测试结果"
          :input-label="row.name + ' Result 结果'" placeholder="填写测试结果" :scope="scope"
          :model-value="form.results[row.result] ?? ''" :color="applicationCellColor(row.result, form.results[row.result])"
          @update:model-value="value => enter(row, 'result', value)" />
      </div>
    </section>
  </div>
</template>

<style scoped>
.test-tables, section { display: contents; }
.item {
  display: grid;
  grid-template-columns: subgrid;
  z-index: 2;
  min-width: 0;
}
.checks {
  grid-column: span 4;
  display: flex;
  align-items: stretch;
  min-width: 0;
  min-height: 0;
  margin: 1px 2px 2px 4px;
  gap: 10px;
}
label { min-width: 0; }
label:only-child { width: 100%; }
label span { max-height: 100%; overflow: hidden; overflow-wrap: anywhere; }
label.other { min-width: 142px; }
.item > input, .item :deep(.result) { margin: 1px 2px 2px; min-width: 0; min-height: 0; }
.item :deep(.result input[role="combobox"]) { width: 100%; height: 100%; padding-inline: 3px 16px; }
.item > input[type="text"], .item :deep(.result input[role="combobox"]) { background-color: #eaf2ff; }
.item .checks input[type="text"] { width: 100%; text-align: right; color: black; }
</style>
