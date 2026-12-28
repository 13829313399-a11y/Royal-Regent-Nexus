<script setup lang="ts">
import { computed, nextTick, ref, watch, useId } from 'vue'
import type { SemiMasterRecord } from '@/api/semiMaster'

const value = defineModel<string>({ default: '' })
const props = defineProps<{
  label: string
  inputId?: string
  records: SemiMasterRecord[]
  allowPaper?: boolean
  required?: boolean
  disabled?: boolean
  byCode?: boolean
  distinguish?: boolean
  selectedId?: string
  ledger?: boolean
  maxLength?: number
}>()
const emit = defineEmits<{ picked: [record: SemiMasterRecord] }>()
const manual = ref(false)
const input = ref<HTMLInputElement>()
const select = ref<HTMLSelectElement>()
const active = computed(() => props.records.filter((r) => r.status === 'ACTIVE'))
const key = (r: SemiMasterRecord) => (props.byCode ? r.code : props.ledger ? r.ledger_name || r.name : r.name)
const matches = (r: SemiMasterRecord) =>
  key(r) === value.value && (!props.distinguish || !props.selectedId || r.id === props.selectedId)
const choice = computed(() => (props.distinguish ? active.value.find(matches)?.id || value.value : value.value))
const unknown = computed(() => !!value.value && !active.value.some(matches))
const manualEntry = computed(() => props.allowPaper && (manual.value || !active.value.length || unknown.value))
const other = '__paper__' + useId()
async function choose(event: Event) {
  const raw = (event.currentTarget as HTMLSelectElement).value
  if (props.allowPaper && raw === other) {
    manual.value = true
    value.value = ''
    await nextTick()
    input.value?.focus()
    return
  }
  const match = active.value.find((r) => (props.distinguish ? r.id : key(r)) === raw)
  value.value = match ? key(match) : raw
  if (match) emit('picked', match)
}
async function back() {
  value.value = ''
  manual.value = false
  await nextTick()
  select.value?.focus()
}
watch(
  [unknown, select],
  () => {
    select.value?.setCustomValidity(unknown.value ? '原资料已不可用，请重新选择' : '')
  },
  { flush: 'post' },
)
</script>
<template>
  <span v-if="manualEntry" class="semi-paper-choice">
    <input
      ref="input"
      :id="inputId"
      v-model.trim="value"
      :aria-label="label"
      :required="required"
      :disabled="disabled"
      :maxlength="maxLength || 128"
      placeholder="按交接凭证填写"
    />
    <button v-if="active.length" type="button" :disabled="disabled" @click="back">改选档案</button>
  </span>
  <select
    v-else
    ref="select"
    :id="inputId"
    :value="choice"
    :aria-label="label"
    :required="required"
    :disabled="disabled"
    @change="choose"
  >
    <option value="">{{ active.length ? '请选择' : '暂无启用资料' }}</option>
    <option v-if="unknown" :value="value" disabled>{{ value }}（请重选）</option>
    <option v-for="r in active" :key="r.id" :value="distinguish ? r.id : key(r)">
      {{
        distinguish
          ? [r.name, r.partner_type_label, r.code].filter(Boolean).join(' · ')
          : byCode
            ? [r.code, r.name, r.part].filter(Boolean).join(' · ')
            : r.name
      }}{{ r.style_no ? ' · ' + r.style_no : '' }}
    </option>
    <option v-if="allowPaper" :value="other">其他 · 按纸单填写</option>
  </select>
</template>
<style scoped>
.semi-paper-choice {
  display: flex;
  gap: 6px;
  align-items: center;
  min-width: 0;
}
.semi-paper-choice button {
  color: var(--primary);
  white-space: nowrap;
  cursor: pointer;
  font-size: 12px;
}
.semi-paper-choice input,
select {
  width: 100%;
  min-width: 0;
  min-height: 36px;
  padding: 6px 9px;
  border: 1px solid var(--input);
  border-radius: 6px;
  background: var(--card);
  font-size: 14px;
  color: var(--foreground);
}
</style>
