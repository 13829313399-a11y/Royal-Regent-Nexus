<script setup lang="ts">
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import type { WarehouseDocument, WarehouseOperationKind } from '@/api/warehouseOperations'
import { semiHandoffActions } from './operations'
import { semiPrintLabel } from './semiVoucherPrint'
import SemiRowActionMenu from './SemiRowActionMenu.vue'

const props = defineProps<{ row: WarehouseDocument; operate: boolean; correct: boolean; busy: boolean }>()
const emit = defineEmits<{ detail: []; print: []; action: [kind: WarehouseOperationKind] }>()
const available = computed(() => (props.operate ? semiHandoffActions(props.row) : []))
const primary = computed(() =>
  available.value.find((action) => ['PROCESS_RETURN', 'REWORK_RETURN'].includes(action.kind)),
)
const printLabel = computed(() => semiPrintLabel(props.row))
const items = computed(() => [
  ...available.value
    .filter((action) => action !== primary.value)
    .map((action) => ({ id: action.kind, label: action.label })),
  ...(printLabel.value ? [{ id: 'print', label: printLabel.value }] : []),
  ...(primary.value ? [{ id: 'detail', label: '查看详情' }] : []),
  ...(props.correct ? [{ id: 'CORRECTION', label: '冲销' }] : []),
])
function choose(id: string) {
  if (id === 'detail') emit('detail')
  else if (id === 'print') emit('print')
  else emit('action', id as WarehouseOperationKind)
}
</script>

<template>
  <Button
    v-if="primary"
    size="sm"
    :disabled="busy"
    :data-semi-focus="primary.kind + ':' + row.id"
    @click="emit('action', primary.kind)"
    >{{ primary.label }}</Button
  >
  <Button v-else size="sm" variant="outline" :data-semi-focus="'detail:' + row.id" @click="emit('detail')">{{
    operate || correct ? '查看详情' : '详情'
  }}</Button>
  <SemiRowActionMenu v-if="operate || correct" :items="items" :disabled="busy" @choose="choose" />
  <Button v-else-if="printLabel" size="sm" variant="outline" @click="emit('print')">{{ printLabel }}</Button>
</template>
