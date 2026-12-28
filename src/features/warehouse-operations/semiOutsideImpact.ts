import { ref, shallowRef, watch } from 'vue'
import { getApiErrorMessage, http } from '@/lib/http'
import { cents, moneyText } from './semiFeeComparison'

type Progress = {
  paper: string
  line: string
  planned: string
  before: string
  after: string
  due: string
  excess: string
}
type Balance = { location: string; quantity: string; unit: string }
export interface OutsideImpact {
  previous: Progress
  target: Progress
  product: string
  item_code: string
  processor: string
  issued: string
  on_hand: string
  before_billable: string
  movements: (Balance & { kind: string; paper: string; line: string; day: string })[]
  balances: Balance[]
}

// Historical requests may predate the impact snapshot. The unpriced history
// and the read-only role deliberately omit the rate and amount fields.
export interface StatementChange {
  statement_id: string
  paper: string
  date_from: string
  date_to: string
  version: number
  count: number
  held: number
  held_excess?: string
  resolved_excess?: string
  before: string
  after: string
  unchanged: string
  supplier_total: string
}
export interface OutsideFacts {
  replacement?: StatementChange
  quantity?: string
  unit?: string
  before_rate?: string
  rate?: string
  before_amount?: string
  new_amount?: string
  billable_quantity?: string
  impact?: OutsideImpact
}
export function differenceText(facts: OutsideFacts) {
  const before = cents(facts.before_amount)
  const after = cents(facts.new_amount)
  if (before === undefined || after === undefined) return ''
  const change = after - before
  return change === 0n ? '金额不变' : '差额 ' + (change > 0n ? '+' : '') + moneyText(change) + ' 元'
}

type Query = { business_date: string; original_id: string; target_task_id: string; revision: number }
type Preview = Query & Required<Omit<OutsideFacts, 'replacement'>> & { replacement?: StatementChange }
export function useOutsideImpact(query: () => Query | undefined, onRevisionChange: () => void) {
  const facts = shallowRef<Preview>()
  const loading = ref(false)
  const message = ref('')
  const refresh = ref(0)
  watch(
    [query, refresh],
    async ([current], _, onCleanup) => {
      facts.value = undefined
      message.value = ''
      loading.value = !!current
      if (!current) return
      const { revision, ...params } = current
      const abort = new AbortController()
      onCleanup(() => abort.abort())
      try {
        const { data } = await http.get<Preview>('/warehouse-operations/semi/receipt-flow/outside-check', {
          params: { factory_id: 'huakang-c', ...params },
          signal: abort.signal,
        })
        if (abort.signal.aborted) return
        if (
          data?.original_id !== params.original_id ||
          data.target_task_id !== params.target_task_id ||
          data.business_date !== params.business_date ||
          !data.impact?.previous ||
          !data.impact.target ||
          !Array.isArray(data.impact.movements) ||
          !Array.isArray(data.impact.balances) ||
          (data.replacement &&
            (!data.replacement.statement_id ||
              !data.replacement.paper ||
              cents(data.replacement.supplier_total) === undefined ||
              cents(data.replacement.after) === undefined ||
              cents(data.replacement.before) === undefined)) ||
          !data.quantity ||
          !data.unit ||
          !data.billable_quantity ||
          !data.before_rate ||
          !data.rate ||
          !differenceText(data)
        ) {
          message.value = '没有取得本单的完整核对结果，请重新核对。'
        } else if (data.revision !== revision) {
          onRevisionChange()
        } else {
          facts.value = data
        }
      } catch (e) {
        if (!abort.signal.aborted) message.value = getApiErrorMessage(e) || '委外影响未核对，请重试。'
      } finally {
        if (!abort.signal.aborted) loading.value = false
      }
    },
    { flush: 'sync' },
  )
  return {
    facts,
    loading,
    message,
    retry: () => {
      refresh.value++
    },
  }
}
