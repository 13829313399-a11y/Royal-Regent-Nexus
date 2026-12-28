<script setup lang="ts">
import type { FeeStatement } from '@/api/semiFees'
const props = defineProps<{
  bill: FeeStatement
  action: 'confirm' | 'revoke' | 'history'
  caption: (id: string) => string
}>()
type Row = FeeStatement['lines'][number]

function state(line: Row) {
  if (line.status === 'EXCESS_DISPUTED') {
    const action = props.action === 'confirm' ? '本次确认' : props.action === 'revoke' ? '本次撤销' : '原单认可'
    return action + ' ' + line.agreed_amount + ' 元，另挂多报差额 ' + line.held_excess + ' 元'
  }
  if (line.status === 'EXCESS_RESOLVED')
    return '已解除多报差额 ' + line.resolved_excess + ' 元的暂挂，仍按原额 ' + line.amount + ' 元核对'
  if (line.status === 'MATCHED') {
    if (props.action === 'confirm') return '本次确认'
    if (props.action === 'revoke') return '本次撤销'
    return '相符'
  }
  if (line.status === 'UNPRICED') return props.caption(line.id)
  if (line.status === 'DISPUTED') return '争议暂挂'
  if (line.status === 'DIFFERENCE') return '金额不同'
  if (line.status === 'UNMATCHED' || line.status === 'MISSING') return '厂方未报'
  return '待核'
}
</script>

<template>
  <div class="fee-breakdown">
    <table :aria-label="bill.source_no + ' 账单核对明细'">
      <thead>
        <tr>
          <th>委外单</th>
          <th>原凭证 / 行号</th>
          <th>应核（元）</th>
          <th>厂方报（元）</th>
          <th>核对结果</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="line in bill.lines" :key="line.id">
          <td data-label="委外单">{{ line.task_no || '原单待核' }}</td>
          <td data-label="原凭证 / 行号">
            {{ [line.source_no, line.source_line].filter(Boolean).join(' / ') || '未另填凭证' }}
          </td>
          <td data-label="应核（元）">{{ line.amount ?? caption(line.id) }}</td>
          <td data-label="厂方报（元）">{{ line.supplier_amount ?? '未报' }}</td>
          <td data-label="核对结果">
            <span :class="{ pending: !['MATCHED', 'EXCESS_RESOLVED'].includes(line.status) }">{{ state(line) }}</span>
            <small v-if="line.reason">{{ line.reason }}</small>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.fee-breakdown {
  min-width: 0;
  grid-column: 1/-1;
  font-variant-numeric: tabular-nums;
}
.fee-breakdown table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  table-layout: fixed;
}
.fee-breakdown th,
.fee-breakdown td {
  padding: 7px 9px;
  text-align: left;
  overflow-wrap: anywhere;
  vertical-align: top;
  border-bottom: 1px solid var(--border);
}
.fee-breakdown th {
  font-weight: 500;
  color: var(--muted-foreground);
  background: var(--muted);
}
.fee-breakdown :is(th, td):is(:nth-child(3), :nth-child(4)) {
  text-align: right;
}
.fee-breakdown .pending {
  color: #905304;
}
.fee-breakdown small {
  display: block;
  font-size: 12px;
  color: var(--muted-foreground);
}
@media (max-width: 680px) {
  .fee-breakdown thead {
    position: absolute;
    clip-path: inset(50%);
    height: 1px;
    width: 1px;
    overflow: hidden;
  }
  .fee-breakdown tbody,
  .fee-breakdown table {
    display: block;
  }
  .fee-breakdown tr {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    padding-block: 6px;
    border-bottom: 1px solid var(--border);
  }
  .fee-breakdown tr td:nth-child(n) {
    display: block;
    text-align: left;
    padding: 3px 6px;
    border: none;
  }
  .fee-breakdown td::before {
    content: attr(data-label);
    display: block;
    font-size: 12px;
    color: var(--muted-foreground);
  }
  .fee-breakdown td:last-child {
    grid-column: 1/-1;
  }
}
</style>
