<script setup lang="ts">
import SemiStatementBreakdown from './SemiStatementBreakdown.vue'
import { computed, ref, watch } from 'vue'
import type { FeeStatement } from '@/api/semiFees'
import { Button } from '@/components/ui/button'

const props = defineProps<{
  entries: FeeStatement[]
  canConfirm: boolean
  readOnly: boolean
  busy: boolean
  processorName: (s: FeeStatement) => string
  blocked: (s: FeeStatement) => string
  caption: (id: string) => string
}>()
const emit = defineEmits<{ confirm: [entry: FeeStatement]; revoke: [entry: FeeStatement]; original: [id: string] }>()
const all = ref(false)
const statements = computed(() =>
  props.entries.map((bill) => ({
    bill,
    issue: props.readOnly ? '' : props.blocked(bill),
  })),
)
const waiting = computed(() => statements.value.filter(({ bill, issue }) => bill.status === 'CHECKED' && !issue))
const limited = computed(() => (props.readOnly ? statements.value : waiting.value).slice(0, 2))
const visible = computed(() => (all.value ? statements.value : limited.value))
watch(
  () => props.entries,
  () => {
    all.value = false
  },
)
</script>

<template>
  <div v-if="entries.length" class="statement-history">
    <div class="statement-title">
      <strong v-if="!readOnly && waiting.length">待主管确认 {{ waiting.length }} 张</strong>
      <span v-else>{{ readOnly ? '签时账单' : '核对记录' }} {{ entries.length }} 张</span>
      <button v-if="entries.length > limited.length" type="button" :aria-expanded="all" @click="all = !all">
        {{ all ? '收起记录' : '查看全部 ' + entries.length + ' 张账单' }}
      </button>
    </div>
    <article v-for="{ bill: s, issue } in visible" :key="s.id" class="statement">
      <div class="statement-head">
        <strong
          >{{ processorName(s) }} · {{ s.source_no
          }}<template v-if="s.replaced_by || s.replaces_statement_id">
            · 第 {{ s.statement_version || 1 }} 版</template
          ></strong
        >
        <span>{{ s.date_from }} 至 {{ s.date_to }}</span>
        <span>厂方报 {{ s.supplier_total }} 元</span>
        <b v-if="s.status === 'CONFIRMED'">{{ s.partial_scope ? '整单已确认' : '已确认' }} {{ s.confirmed_amount }} 元</b>
        <span v-else-if="s.status === 'REVOKED'">{{
          s.replaced_by ? '已被新版替代 · 原确认 ' + s.confirmed_amount + ' 元已失效' : '原确认已撤销'
        }}</span>
        <span v-else-if="!issue">{{ readOnly ? '签时未确认' : '待主管确认' }}</span>
        <span v-if="s.partial_scope">本期涉及 {{ s.scope_count }} 笔<template v-if="s.status==='CONFIRMED'"> · 本期应付 {{ s.scope_confirmed_amount }} 元</template></span>
        <span v-if="issue">{{ issue }}</span>
        <Button v-else-if="canConfirm && s.status === 'CHECKED'" size="sm" :disabled="busy" @click="emit('confirm', s)"
          >一次确认本张应付</Button
        >
      </div>
      <details>
        <summary
          :aria-label="
            s.source_no +
            (s.replaced_by || s.replaces_statement_id
              ? ' 第 ' + (s.statement_version || 1) + ' 版'
              : ' 厂方报 ' + s.supplier_total + ' 元') +
            ' 原账单明细及版本'
          "
        >
          原账单明细及版本
        </summary>
        <div v-if="s.supplier_import" class="statement-head">
          <span
            >{{ s.supplier_import.filename }} · {{ s.supplier_import.sheet }} ·
            {{ s.supplier_import.rows.length }} 行</span
          >
          <Button type="button" size="sm" variant="outline" @click="emit('original', s.id)">下载厂方原始账单</Button>
        </div>
        <SemiStatementBreakdown :bill="s" action="history" :caption="caption" />
        <Button
          v-if="canConfirm && s.status === 'CONFIRMED' && !issue"
          type="button"
          size="sm"
          variant="destructive"
          :disabled="busy"
          @click="emit('revoke', s)"
          >整张撤销原确认</Button
        >
      </details>
    </article>
  </div>
</template>

<style scoped>
.statement-history {
  overflow-wrap: anywhere;
}
.statement-title,
.statement-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 16px;
}
.statement-title {
  padding-top: 6px;
  color: var(--muted-foreground);
}
.statement-title strong,
.statement b {
  color: var(--primary);
}
.statement-title button {
  color: var(--primary);
  min-height: 28px;
  font-weight: 600;
}
.statement-title button:hover {
  text-decoration: underline;
}
.statement {
  padding: 8px 0 0;
  margin-top: 6px;
  border-top: 1px solid var(--border);
  font-variant-numeric: tabular-nums;
}
.statement-head button {
  margin-left: auto;
}
.statement summary {
  width: fit-content;
  cursor: pointer;
  color: var(--muted-foreground);
  padding-block: 6px;
}
.statement details[open] {
  padding: 0 10px 10px;
  background: var(--muted);
  border-radius: var(--radius);
}
.statement details p {
  margin-block: 5px;
}
@media (max-width: 620px) {
  .statement-title button,
  .statement summary {
    min-height: 36px;
  }
  .statement-head button {
    margin-left: 0;
  }
}
</style>
