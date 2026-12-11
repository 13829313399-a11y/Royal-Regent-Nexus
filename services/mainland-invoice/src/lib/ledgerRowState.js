// A populated invoice number alone does not make a completed ledger row.
const present = value => value != null && String(value).trim() !== ''

export const ledgerNumber = value => Number.isFinite(value) ? value : null
export const invoiceKey = value => String(value ?? '').trim().toUpperCase()

export function ledgerRightState(row, invNo) {
  const rightInvoice = invoiceKey(row[9])
  const conflict = rightInvoice !== '' && rightInvoice !== invoiceKey(invNo)
  return {
    hasAny: [8, 9, 10, 12].some(col => present(row[col])),
    complete: ledgerNumber(row[8]) != null && rightInvoice !== '' && !conflict && ledgerNumber(row[10]) != null,
    conflict,
  }
}

export function applyLedgerFill(fill, row, overwrite) {
  const write = {
    I: fill.I != null && (overwrite || !present(row[8])),
    J: overwrite || !present(row[9]),
    K: fill.K != null && (overwrite || !present(row[10])),
    M: Boolean(fill.M) && (overwrite || !present(row[12])),
    N: false,
  }
  write.N = write.K
  return { ...fill, write }
}

// Preserve the existing HKD formula and refresh its cached value when K changes.
export function refreshLedgerHkdAmount(sheet, row, amount) {
  const cell = sheet['L' + row]
  const formula = cell?.f?.replace(/[\s+$]/g, '').toUpperCase()
  if (formula !== `K${row}*7.75` && formula !== `7.75*K${row}`) return
  sheet['L' + row] = { ...cell, t: 'n', v: amount * 7.75 }
  delete sheet['L' + row].w
}

// A formula returning an empty string is still existing content in the source file.
export function retainLedgerFormulaCells(sheet, row, rowNumber, overwrite) {
  if (overwrite) return row
  const formulas = [[8, 'I'], [9, 'J'], [10, 'K'], [12, 'M']].filter(([index, letter]) =>
    !present(row[index]) && sheet[letter + rowNumber]?.f)
  if (!formulas.length) return row
  const cells = [...row]
  for (const [index] of formulas) cells[index] = '已有公式，结果为空'
  return cells
}
