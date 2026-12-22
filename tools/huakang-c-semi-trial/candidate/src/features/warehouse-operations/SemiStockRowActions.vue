<script setup lang="ts">
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import type { WarehouseBatch } from '@/api/warehouseOperations'
import SemiRowActionMenu from './SemiRowActionMenu.vue'

type Action = 'ISSUE' | 'TRANSFER' | 'LOCATION_BIND' | 'REWORK_SEND' | 'STOCK_HOLD' | 'STOCK_RELEASE'
const props = defineProps<{ row: WarehouseBatch; restricted: boolean; operate: boolean; bind: boolean; control: boolean; issue: boolean; transfer: boolean; busy: boolean }>()
const emit = defineEmits<{ action: [kind: Action]; detail: [] }>()
const unverified = computed(() => !props.row.location_verified && Number(props.row.quantity) > 0)
const release = computed(() => props.restricted && props.control && props.row.quality_status === 'HOLD')
const items = computed(() => [
  ...(props.operate && props.row.location_verified && Number(props.row.rework_available_quantity) > 0 ? [{ id: 'REWORK_SEND', label: '送修', disabled: props.busy }] : []),
  ...(!props.restricted && props.control ? [props.row.quality_status === 'HOLD' ? { id: 'STOCK_RELEASE', label: '解除暂停', disabled: props.busy } : { id: 'STOCK_HOLD', label: '暂停发料', disabled: props.busy }] : []),
  { id: 'detail', label: '详情' },
])
function choose(id: string) { if (id === 'detail') emit('detail'); else emit('action', id as Action) }
</script>
<template>
  <div class="semi-stock-slots">
    <span>
      <Button v-if="release" size="sm" :disabled="busy" @click="emit('action', 'STOCK_RELEASE')">解除暂停</Button>
      <Button v-else-if="restricted && operate" size="sm" :disabled="!transfer" @click="emit('action', 'TRANSFER')">调仓</Button>
      <Button v-else-if="unverified && bind" size="sm" :disabled="busy" @click="emit('action', 'LOCATION_BIND')">核实仓位</Button>
      <Button v-else-if="!restricted && operate && !unverified" size="sm" :disabled="!issue" :title="row.quality_status === 'HOLD' ? '按 QC 或主管通知解除暂停后可出库' : undefined" @click="emit('action', 'ISSUE')">出库</Button>
    </span>
    <span><Button v-if="operate && (!restricted || release)" size="sm" variant="outline" :disabled="!transfer" @click="emit('action', 'TRANSFER')">调仓</Button></span>
    <span><SemiRowActionMenu :items="items" direct-single @choose="choose" /></span>
  </div>
</template>
<style scoped>
.semi-stock-slots { display: grid; grid-template-columns: 4.8rem 3.3rem 4.2rem; align-items: center; justify-content: end; gap: 5px; }
.semi-stock-slots > span { display: grid; }
.semi-stock-slots :deep(button) { margin: 0; padding-inline: 5px; }
</style>
