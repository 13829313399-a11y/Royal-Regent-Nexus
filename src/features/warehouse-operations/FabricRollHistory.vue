<script setup lang="ts">
import { computed, shallowRef, ref } from 'vue'
import { getApiErrorMessage } from '@/lib/http'
import { Button } from '@/components/ui/button'
import { warehouseOperationsApi as api, type FabricRollHistory } from '@/api/warehouseOperations'
import { fabricQuantity } from './fabricDisplay'
import { fabricRecord, fabricRollStock } from './fabricRollIssue'
import { fabricOperationLabel, sumQuantities } from './operations'

const props = defineProps<{ batchId: string; lot: string; unit: string }>()
const history = shallowRef<FabricRollHistory>()
const busy = ref(false), error = ref('')
const rolls = computed(() => history.value?.batches.filter(row => row.roll_no && Number(row.quantity) > 0) ?? [])
async function load() {
  if (history.value || busy.value) return
  error.value = ''; busy.value = true
  try { history.value = await api.rollHistory(props.batchId) }
  catch (failure) { error.value = getApiErrorMessage(failure) }
  finally { busy.value = false }
}
</script>

<template>
  <details class="fabric-detail-section roll-history" @toggle="($event.target as HTMLDetailsElement).open && load()">
    <summary>本缸在库卷与流向</summary>
    <div v-if="history" class="roll-history-body">
      <h4>{{ lot }} · 在库 {{ rolls.length }} 支 · {{ fabricQuantity(sumQuantities(rolls.map(row => row.quantity))) }} {{ unit }}</h4>
      <ul v-if="rolls.length">
        <li v-for="row in rolls" :key="row.id">
          <RouterLink :to="fabricRollStock(row.id)">{{ row.roll_no }}</RouterLink>
          <span>{{ row.location }} · {{ fabricQuantity(row.quantity) }} {{ row.unit }}</span>
          <small v-if="row.valuation_segments">计价 {{ fabricQuantity(row.valuation_segments.priced_quantity) }} · 免费 {{ fabricQuantity(row.valuation_segments.free_quantity) }}</small>
        </li>
      </ul>
      <h4>逐卷流向</h4>
      <ul v-if="history.movements.length">
        <li v-for="row in history.movements" :key="row.id">
          <RouterLink :to="fabricRecord(row.id)">{{ fabricOperationLabel(row.kind) }} · {{ row.flow.roll_no }}</RouterLink>
          <span>{{ row.date }} · {{ row.flow.destination }} · {{ fabricQuantity(row.flow.moved_quantity) }} {{ unit }}{{ row.reversed ? ' · 已冲销' : '' }}</span>
        </li>
      </ul>
      <p v-else>本缸卷料暂无发出、调仓、退回或冲销流水。</p>
    </div>
    <p v-else-if="busy" role="status">正在读取缸内卷料。</p>
    <div v-else-if="error" role="alert">{{ error }} <Button variant="outline" size="sm" @click="load">重新读取</Button></div>
  </details>
</template>

<style scoped>
.roll-history summary{cursor:pointer;font-size:.875rem;font-weight:650}.roll-history-body{display:grid;gap:8px;padding-top:10px}.roll-history h4{font-weight:650}.roll-history ul{display:grid;gap:6px}.roll-history li{display:flex;flex-wrap:wrap;gap:4px 12px;padding:7px 9px;border:1px solid var(--border);border-radius:6px;overflow-wrap:anywhere}.roll-history li small{color:var(--muted-foreground)}.roll-history a{color:var(--primary);text-decoration:underline}
</style>
