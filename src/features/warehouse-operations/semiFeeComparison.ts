import type { FeeLine, FeeCommand, FeeStatement } from '@/api/semiFees'

// Parse an entered RMB amount as exact cents. Blank and zero have distinct business meanings.
export function cents(value?: string | null): bigint | undefined {
  const raw = value?.trim()
  if (!raw || raw.length > 32 || !/^-?(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(raw)) return undefined
  const [whole = '', fraction = ''] = raw.replace(/^-/, '').split('.')
  const amount = BigInt(whole || '0') * 100n + BigInt(fraction.padEnd(2, '0'))
  return raw.startsWith('-') ? -amount : amount
}

export function moneyText(value: bigint) {
  const abs = value < 0n ? -value : value
  return (value < 0n ? '-' : '') + abs / 100n + '.' + (abs % 100n).toString().padStart(2, '0')
}

const validAmount = (value: bigint | undefined, allowCredit: boolean) =>
  value !== undefined && (allowCredit || value >= 0n) && value >= -100000000000n && value <= 100000000000n

export function checkAmount(value: string | null, row: FeeLine) {
  if (!value?.trim()) return ''
  return validAmount(cents(value), row.kind === 'DEDUCTION')
    ? ''
    : row.kind === 'DEDUCTION'
      ? '请填有效的赔偿报数，精确到分'
      : '加工费请填非负金额，精确到分'
}

export function excessClaim(row: FeeLine | undefined, reported: string | null) {
  if (!row || row.kind !== 'NORMAL' || row.confirmed || row.reversed || row.disputed || checkAmount(reported,row)) return ''
  const supplier = cents(reported), basis = cents(row.amount)
  return supplier !== undefined && basis !== undefined && basis > 0n && supplier > basis ? moneyText(supplier - basis) : ''
}

export function billPreview(bill: FeeCommand, byId: Map<string, FeeLine>) {
  let total = 0n
  let matched = 0n
  let matchedCount = 0
  let held = 0n
  let invalid = false
  let issue = ''
  for (const [index, item] of (bill.statement_lines || []).entries()) {
    const source = byId.get(item.id)
    const amount = cents(item.supplier_amount)
    const row = '第 ' + (index + 1) + ' 行'
    if (!source || source.reversed || source.confirmed || source.processor_id !== bill.processor_id) {
      issue ||= row + '的原凭证已变化，请重新读取账单'
      continue
    }
    const error = checkAmount(item.supplier_amount, source)
    if (error) {
      invalid = true
      issue ||= row + error
    } else if (amount !== undefined) {
      total += amount
      if (item.agreed_amount != null) {
        const expected = cents(source.amount)
        if (!item.disputed || expected === undefined || !excessClaim(source,item.supplier_amount) || cents(item.agreed_amount) !== expected) {
          issue ||= row + '认可金额有变，请重新核对原单'
        } else {
          matched += expected
          matchedCount++
          held += amount - expected
        }
      } else if (!item.disputed && !source.disputed && cents(source.amount) === amount) {
        matched += amount
        matchedCount++
      }
    }
    if (item.agreed_amount != null && amount === undefined) issue ||= row + '请填写原报账后重新核对认可金额'
    if (source.disputed && !item.disputed) issue ||= row + '已暂挂，须由有权限的主管沿原单解除'
    if (item.disputed && !item.reason.trim()) issue ||= '请填写第 ' + (index + 1) + ' 行的争议依据'
  }
  const entered = cents(bill.supplier_total)
  if (!bill.source_no?.trim()) issue ||= '请填写加工厂原账单号'
  if (!validAmount(entered, true)) issue ||= '请按厂方原表填写合计，精确到分'
  else if (entered !== total)
    issue ||=
      '厂方总额比已填明细' +
      (entered! > total ? '多 ' : '少 ') +
      moneyText(entered! > total ? entered! - total : total - entered!) +
      ' 元'
  return { total: invalid ? undefined : moneyText(total), matched: moneyText(matched), matchedCount, held: held > 0n ? moneyText(held) : '', issue }
}

export const feeRowLocked = (row: Partial<Pick<FeeLine, 'business_date'>>, lockedThrough?: string) =>
  !!lockedThrough && !!row.business_date && row.business_date.slice(0, 7) <= lockedThrough

// A locked agreement stays read-only even when a later statement carries the credit.
export function carryOnBill(row: FeeLine | undefined, start: string, lockedThrough?: string) {
  return (
    !!row &&
    row.kind === 'DEDUCTION' &&
    row.deduction_disposition === 'AGREED_UNCOLLECTED' &&
    !row.confirmed &&
    !row.reversed &&
    (cents(row.amount) ?? 0n) < 0n &&
    !!start &&
    row.business_date < start &&
    start.slice(0, 7) > (lockedThrough || '')
  )
}

// Historical statements stay visible. Only the current effective check can be confirmed.
export function statementIssue(statement: FeeStatement, byId: Map<string, FeeLine>, lockedThrough?: string) {
  if (statement.status === 'REVOKED') return ''
  if (statement.partial_scope) return '跨期账单，请按完整起止日期核对整张'
  const checked = statement.status === 'CHECKED'
  const matched = statement.lines.filter((line) => ['MATCHED', 'EXCESS_DISPUTED'].includes(line.status))
  if (!matched.length) return '暂无相符行可确认'
  for (const line of checked ? statement.lines : matched) {
    const row = byId.get(line.id)
    if (feeRowLocked(row || line, lockedThrough) && !(checked && carryOnBill(row, statement.date_from, lockedThrough)))
      return '含已锁账凭证，原账单只读'
    if (!row) continue // A carried credit can fall outside this view. Server checks the entire bill.
    if (
      checked &&
      (row.reversed ||
        row.confirmed ||
        row.statement_check_id !== statement.id ||
        row.amount !== line.amount ||
        (row.supplier_amount ?? null) !== line.supplier_amount ||
        !!row.disputed !== ['DISPUTED', 'EXCESS_DISPUTED'].includes(line.status) ||
        (row.held_excess || '') !== (line.held_excess || '') ||
        (row.agreed_amount || '') !== (line.agreed_amount || ''))
    )
      return '原费用或核对已变化，请重新核对整张账单'
    if (!checked && (row.reversed || row.statement_confirm_id !== statement.confirmation_id))
      return '原确认已变化，请交财务核对'
  }
  return ''
}
