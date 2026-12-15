import { computed, onScopeDispose, shallowReactive } from 'vue'
import { listScheduleRows, type ShippingScheduleRow } from '@/api/shippingMail'
import { getApiErrorMessage } from '@/lib/http'

type ShipmentIdentifiers = { contract: string; filingCode: string }

export type ScheduleRowFeedback =
  | { kind: 'loading' | 'filled' | 'warning' | 'error'; message: string }
  | { kind: 'multiple'; message: string; rows: ShippingScheduleRow[] }

interface Lookup {
  factoryId: string
  contract: string
  filingCode: string
  feedback: ScheduleRowFeedback
}

const loadingFeedback: ScheduleRowFeedback = { kind: 'loading', message: '正在核对工厂排期…' }
const normalize = (value: string) => value.trim().toLowerCase()

export const scheduleRowLookupHint = '同一行填齐合同号和备案货号，按回车或离开输入框带入排期。'

export function useFactoryScheduleRowLookup<Line extends ShipmentIdentifiers>(options: {
  factoryId: () => string
  includeWeightsInSnapshot?: () => boolean
  lines: () => readonly Line[]
  apply: (line: Line, row: ShippingScheduleRow, canApply: () => boolean) => void | Promise<void>
}) {
  const lookups = shallowReactive(new WeakMap<Line, Lookup>())
  let disposed = false
  onScopeDispose(() => { disposed = true })

  // Mapping weights can resolve while the independent contract/filing-code request is running.
  function scheduleSnapshot(line: ShipmentIdentifiers) {
    if (options.includeWeightsInSnapshot?.()) return JSON.stringify(line)
    return JSON.stringify(line, (key, value) => ['grossWeight', 'netWeight', 'grossPerCarton', 'netPerCarton', 'cartonDimensions'].includes(key) ? undefined : value)
  }

  function lookupFor(line: Line) {
    const lookup = lookups.get(line)
    if (lookup?.factoryId === options.factoryId()
      && lookup.contract === normalize(line.contract) && lookup.filingCode === normalize(line.filingCode)) return lookup
  }

  function isCurrent(line: Line, lookup: Lookup) {
    return !disposed && lookupFor(line) === lookup && options.lines().includes(line)
  }

  function setFeedback(line: Line, lookup: Lookup, feedback: ScheduleRowFeedback) {
    if (isCurrent(line, lookup)) lookups.set(line, { ...lookup, feedback })
  }

  function canApply(line: Line, lookup: Lookup, snapshot: string) {
    if (!isCurrent(line, lookup)) return false
    if (scheduleSnapshot(line) === snapshot) return true
    setFeedback(line, lookup, { kind: 'warning', message: '该行已修改，按回车重新核对。' })
    return false
  }

  async function apply(line: Line, row: ShippingScheduleRow, lookup: Lookup, snapshot: string) {
    const isUnchanged = () => canApply(line, lookup, snapshot)
    try {
      if (!isUnchanged()) return
      await options.apply(line, row, isUnchanged)
      setFeedback(line, lookup, { kind: 'filled', message: '已带入工厂排期' })
    } catch (error) {
      setFeedback(line, lookup, { kind: 'error', message: `带入失败：${getApiErrorMessage(error)}` })
    }
  }

  async function match(line: Line) {
    const contract = line.contract.trim()
    const filingCode = line.filingCode.trim()
    if (!contract || !filingCode) return
    const current = lookupFor(line)?.feedback.kind
    if (current === 'loading' || current === 'filled' || current === 'multiple') return

    const lookup: Lookup = {
      factoryId: options.factoryId(), contract: normalize(contract), filingCode: normalize(filingCode), feedback: loadingFeedback,
    }
    const snapshot = scheduleSnapshot(line)
    lookups.set(line, lookup)
    try {
      const { rows } = await listScheduleRows(lookup.factoryId, { contract_no: contract, product_code: filingCode })
      if (!canApply(line, lookup, snapshot)) return
      const matches = rows.filter(row => normalize(row.contract_no) === lookup.contract && normalize(row.product_code) === lookup.filingCode)
      const first = matches[0]
      if (!first) setFeedback(line, lookup, { kind: 'warning', message: '未找到双号匹配的排期' })
      else if (matches.length > 1) setFeedback(line, lookup, { kind: 'multiple', message: '请选择匹配的排期', rows: matches })
      else await apply(line, first, lookup, snapshot)
    } catch (error) {
      setFeedback(line, lookup, { kind: 'error', message: `排期核对失败：${getApiErrorMessage(error)}` })
    }
  }

  function enter(event: KeyboardEvent, line: Line) {
    if (event.isComposing) return
    event.preventDefault()
    void match(line)
  }

  async function choose(line: Line, index: number) {
    const current = lookupFor(line)
    if (current?.feedback.kind !== 'multiple') return
    const row = current.feedback.rows[index]
    if (!row) return
    const lookup = { ...current, feedback: loadingFeedback }
    lookups.set(line, lookup)
    await apply(line, row, lookup, scheduleSnapshot(line))
  }

  const pending = computed(() => options.lines().some(line => lookupFor(line)?.feedback.kind === 'loading'))
  return { match, enter, choose, pending, clear: (line: Line) => lookups.delete(line), feedback: (line: Line) => lookupFor(line)?.feedback }
}
