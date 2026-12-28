<script setup lang="ts">
import { useId } from 'vue'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import type { SemiMasterRecord } from '@/api/semiMaster'

const value = defineModel<string>({ default: '' })
const props = defineProps<{ label: string; options: SemiMasterRecord[]; accessibleLabel?: string; byCode?: boolean; canAdd?: boolean; required?: boolean; maxlength?: number }>()
const emit = defineEmits<{ add: []; picked: [record: SemiMasterRecord] }>()
const id = `semi-choice-${useId()}`
const choice = (row: SemiMasterRecord) => props.byCode ? row.code : row.name
function pick(event: Event) {
  const text = (event.target as HTMLInputElement).value.trim()
  const record = props.options.find(row => choice(row) === text)
  if (record) emit('picked', record)
}
</script>

<template>
  <div class="semi-choice">
    <label :for="id">{{ label }}</label>
    <Input :id="id" v-model.trim="value" :aria-label="accessibleLabel || label" :list="`${id}-options`" :required="required" :maxlength="maxlength ?? 128" autocomplete="off" @change="pick" />
    <datalist :id="`${id}-options`"><option v-for="row in options" :key="row.id" :value="choice(row)" :label="byCode ? row.name : undefined" /></datalist>
    <Button v-if="canAdd" type="button" variant="link" size="sm" :aria-label="`快捷新增${label}`" @click="emit('add')">快捷新增</Button>
  </div>
</template>
