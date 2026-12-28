<script setup lang="ts">
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import { type WarehouseDocument, type WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import { useAuthStore } from '@/stores/auth'
import { remaining, semiOperationLabel, sumQuantities } from './operations'
import { externalOutputProgress } from './semiProcessingChoices'
import { semiVoucher } from './semiPresentation'
import { semiBusinessRoute } from './semiWorkspaceHelpers'

const props = defineProps<{
  task: WarehouseDocument
  workspace: WarehouseOperationsWorkspace
  hideOutputProgress?: boolean
}>()
const emit = defineEmits<{ detail: [WarehouseDocument] }>()
const auth = useAuthStore()
const mayFee = computed(
  () =>
    auth.can?.('semi_operations:read', 'huakang-c', 'pmc-warehouse') &&
    (auth.can?.('semi_operations:master', 'huakang-c', 'pmc-warehouse') ||
      auth.can?.('semi_operations:correct', 'huakang-c', 'pmc-warehouse') ||
      auth.can?.('semi_operations:operate', 'huakang-c', 'pmc-warehouse')),
)
const ids = computed(() => new Map(props.workspace.documents.map((row) => [row.id, row])))
const release = computed(() => ids.value.get(props.task.data.release_id ?? ''))
const sends = computed(() =>
  props.workspace.documents.filter(
    (row) => row.kind === 'PROCESS_SEND' && row.data.task_id === props.task.id && !row.reversed,
  ),
)
const direct = computed(() => {
  const rows = props.workspace.documents,
    refs = new Set([props.task.id])
  // Link through genuine references only. Do not treat equal paper numbers
  // or equal item names as ownership.
  for (const row of [...rows].sort((a, b) => a.sequence - b.sequence)) {
    const d = row.data
    if (refs.has(row.id) || [d.task_id, d.original_id, d.arrival_id, d.batch_id].some((id) => id && refs.has(id)))
      refs.add(row.id)
  }
  return rows.filter((r) => r.id !== props.task.id && refs.has(r.id)).sort((a, b) => a.sequence - b.sequence)
})
const metrics = computed(() => {
  const buckets = new Map<string, typeof sends.value>()
  for (const row of sends.value) {
    const key = JSON.stringify([row.data.item_code, row.data.process_state, row.data.unit])
    buckets.set(key, [...(buckets.get(key) ?? []), row])
  }
  return [...buckets].map(([key, rows]) => ({
    key,
    item: rows[0]!.data.item_code,
    state: rows[0]!.data.process_state,
    unit: rows[0]!.data.unit,
    sent: sumQuantities(rows.map((r) => r.data.quantity)),
    used: sumQuantities(rows.map((r) => r.consumed_quantity || '0')),
    returned: sumQuantities(rows.map((r) => r.raw_returned_quantity || '0')),
    outside: sumQuantities(
      rows.map((r) => remaining(remaining(r.data.quantity, r.consumed_quantity), r.raw_returned_quantity)),
    ),
    pending: sumQuantities(rows.map((r) => r.input_pending_quantity || '0')),
  }))
})
const outputProgress = computed(() => externalOutputProgress(props.task, props.workspace.documents))
const receiptRows = computed(() =>
  direct.value.filter((r) => ['PROCESS_RETURN', 'PROCESS_LATE_RETURN'].includes(r.kind) && !r.reversed),
)
const currentInspection = computed(() => {
  const receipts = new Set(receiptRows.value.map((r) => r.id))
  return sumQuantities(
    props.workspace.stock
      .filter(
        (r) =>
          receipts.has(r.source_document || r.id) &&
          r.unit === props.task.data.unit &&
          r.quality_status === 'PENDING_INSPECTION',
      )
      .map((r) => r.quantity),
  )
})
const base = '/modules/pmc-warehouse/semi-finished-warehouse'
const closing = (view: string) => ({
  path: base + '/closing',
  query: {
    factory: 'huakang-c',
    view,
    month: props.task.business_date.slice(0, 7),
    ...(view === 'reconciliation'
      ? {
          fee_task: props.task.id,
          fee_processor: props.task.data.semi_processor_id,
          reconcile_lane: 'fees',
          fee_from: 'task',
        }
      : {}),
  },
})
const newestMovement = computed(() =>
  [...direct.value]
    .reverse()
    .find((r) => !r.reversed && ['PROCESS_SEND', 'PROCESS_RETURN', 'PROCESS_LATE_RETURN', 'RETURN'].includes(r.kind)),
)
const nextStep = computed(() => {
  if (props.task.output_only_closed && metrics.value.some((r) => Number(r.pending) > 0))
    return '产出已结差，仍须沿每笔原发办理原料退回或追收。'
  if (props.task.output_only_closed) return '已结案：投入已核清，原产出结差凭证保留。'
  if (props.task.closed) return '已结案；如依据变更，由有权岗位从原结案凭证办理撤结。'
  if (Number(currentInspection.value) > 0) return '已点收入仓的待检批先核实质量；仍按原单追余料和欠回。'
  if (Number(props.task.pending_output_quantity) > 0) return '按原单办理发出、登记到厂及实际点收，投入按原发追。'
  return metrics.value.some((r) => Number(r.pending) > 0) ? '产出已收齐，仍按原发追余料。' : '原投入与产出已核清。'
})
</script>
<template>
  <section
    class="processing-summary"
    :class="{ 'summary-inline': hideOutputProgress }"
    :aria-label="'加工原单进度 ' + semiVoucher(task.data.source_no)"
  >
    <header v-if="!hideOutputProgress">
      <strong>加工原单进度</strong
      ><Button size="sm" variant="outline" @click="emit('detail', task)">查看加工原单</Button>
    </header>
    <p v-if="!hideOutputProgress">
      计划 <b>{{ task.data.quantity }} {{ task.data.unit }}</b> · 已点收
      <b>{{ task.received_quantity || '0' }} {{ task.data.unit }}</b
      ><template v-if="task.data.task_origin === 'EXTERNAL'">
        · 已到未点 <b>{{ outputProgress.arrived }} {{ task.data.unit }}</b> · 尚未送到
        <b>{{ outputProgress.notArrived }} {{ task.data.unit }}</b
        ><template v-if="Number(outputProgress.excess) > 0">
          · 超计划量 {{ outputProgress.excess }} {{ task.data.unit }}</template
        ></template
      ><template v-else>
        · 仍欠 <b>{{ task.pending_output_quantity || '0' }} {{ task.data.unit }}</b></template
      ><template v-if="Number(task.settled_output_difference) > 0">
        · 已结产出差 {{ task.settled_output_difference }} {{ task.data.unit }}</template
      >
    </p>
    <p v-if="Number(currentInspection) > 0">入库批待检 {{ currentInspection }} {{ task.data.unit }}</p>
    <ul v-if="metrics.length" class="processing-inputs">
      <li v-for="r in metrics" :key="r.key">
        <strong>{{ r.item }} · {{ r.state }}</strong
        ><span
          >实发 {{ r.sent }} {{ r.unit }} · 实耗 {{ r.used }} {{ r.unit }} · 已退 {{ r.returned }} {{ r.unit }}</span
        ><span
          ><template v-if="!hideOutputProgress || r.pending !== r.outside"
            >账面仍在外 {{ r.outside }} {{ r.unit }} · </template
          ><template v-if="Number(r.pending) > 0">继续追收 {{ r.pending }} {{ r.unit }}</template
          ><template v-else>{{ Number(r.outside) === 0 ? '投入已核清' : '无待追量（查原结差依据）' }}</template></span
        >
      </li>
    </ul>
    <p v-if="!hideOutputProgress && metrics.length">{{ nextStep }}</p>
    <div class="processing-links">
      <RouterLink
        v-if="release"
        :to="{ path: base + '/receipts', query: { factory: 'huakang-c', view: 'pending', release: release.id } }"
        >原放产 {{ release.data.production_no }}</RouterLink
      >
      <RouterLink
        v-if="newestMovement"
        :to="{
          path: base + '/inventory',
          query: { factory: 'huakang-c', view: 'movements', record: newestMovement.id },
        }"
        >收发原凭证</RouterLink
      >
      <RouterLink :to="closing('monthly')">数量月报</RouterLink>
      <RouterLink v-if="mayFee && task.data.task_origin === 'EXTERNAL'" :to="closing('reconciliation')"
        >原单费用</RouterLink
      >
      <RouterLink :to="closing('records')">月结与签版</RouterLink>
    </div>
    <details v-if="direct.length">
      <summary>展开关联原凭证（{{ direct.length }}）</summary>
      <ul class="processing-docs">
        <li v-for="r in direct" :key="r.id">
          <RouterLink v-if="semiBusinessRoute(r, ids)" :to="semiBusinessRoute(r, ids)!"
            >{{ semiOperationLabel(r.kind) }} · {{ semiVoucher(r.data.source_no) || r.business_date
            }}{{ r.data.source_line ? ' / ' + r.data.source_line : '' }}</RouterLink
          >
          <Button v-else variant="link" size="sm" @click="emit('detail', r)"
            >{{ semiOperationLabel(r.kind) }} · {{ semiVoucher(r.data.source_no) || '未另填凭证' }}</Button
          >
          <small
            >{{ r.business_date }} · {{ r.data.quantity }} {{ r.data.unit
            }}<template v-if="r.reversed"> · 已冲销</template
            ><template v-if="r.data.responsible_person"> · {{ r.data.responsible_person }}</template></small
          >
        </li>
      </ul>
    </details>
  </section>
</template>
<style scoped>
.processing-summary {
  grid-column: 1/-1;
  display: grid;
  gap: 8px;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.processing-summary header,
.processing-links {
  display: flex;
  align-items: center;
  gap: 8px 14px;
  flex-wrap: wrap;
}
.processing-summary header {
  justify-content: space-between;
}
.processing-inputs,
.processing-docs {
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  gap: 6px;
}
.processing-inputs > li,
.processing-docs > li {
  display: grid;
  gap: 3px;
  padding: 7px;
  background: var(--muted);
  border-radius: 5px;
}
.processing-summary.summary-inline {
  padding: 6px 0 0;
  border: 0;
}
.processing-summary.summary-inline .processing-inputs > li {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 18px;
  padding: 8px 10px;
  font-variant-numeric: tabular-nums;
}
.processing-links a,
.processing-docs a {
  color: var(--primary);
  text-decoration: underline;
}
.processing-docs small {
  color: var(--muted-foreground);
}
.processing-summary summary {
  cursor: pointer;
  min-height: 32px;
  line-height: 32px;
}
</style>
