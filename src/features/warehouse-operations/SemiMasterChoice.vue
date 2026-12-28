<script setup lang="ts">
import { useId } from 'vue'
import SemiCatalogField from './SemiCatalogField.vue'
import { Button } from '@/components/ui/button'
import type { SemiMasterRecord } from '@/api/semiMaster'

const value = defineModel<string>({ default: '' })
const props = defineProps<{
  label: string
  options: SemiMasterRecord[]
  distinguish?: boolean
  selectedId?: string
  accessibleLabel?: string
  byCode?: boolean
  canAdd?: boolean
  addLabel?: string
  required?: boolean
  maxlength?: number
}>()
const emit = defineEmits<{ add: []; picked: [record: SemiMasterRecord] }>()
const id = `semi-choice-${useId()}`
</script>

<template>
  <div class="semi-choice">
    <label :for="id">{{ label }}</label>
    <SemiCatalogField
      v-model="value"
      :input-id="id"
      :label="accessibleLabel || label"
      :records="options"
      :distinguish="distinguish"
      :selected-id="selectedId"
      :by-code="byCode"
      :ledger="options[0]?.kind === 'UNIT'"
      :required="required"
      :max-length="maxlength ?? 128"
      allow-paper
      @picked="emit('picked', $event)"
    />
    <Button
      v-if="canAdd"
      type="button"
      variant="link"
      size="sm"
      :aria-label="`快捷新增${label}`"
      @click="emit('add')"
      >{{ props.addLabel || '新增' }}</Button
    >
  </div>
</template>
