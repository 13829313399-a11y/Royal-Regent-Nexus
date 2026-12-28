import { getMailScheduleCandidates, type GeneratedDocDetail, type ShippingScheduleRow } from '@/api/shippingMail'
import { choiceFields, choiceLines } from './mailScheduleChoice'

type Line = Record<string, unknown>
type Fields = Record<string, string>
type Reason = '合同号' | '逐行合同号' | '订舱号' | 'PO' | '备案货号'
type Match = { reason: Reason; rows: ShippingScheduleRow[]; cargo: Line[] }
export type MailDraftMatch = Match | { warning: string; missing?: boolean }

const text = (value: unknown) => String(value ?? '').trim()
// Keep leading zeroes, slashes and line suffixes. Never compare a substring of an identifier.
function key(value: unknown) {
  const id = text(value).normalize('NFKC').replace(/[\s\u200b\ufeff]+/g, '').replace(/[‐‑‒–—−]/g, '-').toUpperCase()
  return ['-', '/', '未填合同号'].includes(id) ? '' : id
}

function lineCode(line: Line) {
  return text(line.filingCode || line.product_code || line.declareCode)
}

function linePo(line: Line) {
  return text(line.po || line.cartonMark || line.customer_po || line.poNo)
}

// Generated truck documents have one empty placeholder containing the SO and defaults.
// An incomplete *real* row still needs to be accounted for, even without any quantities.
function hasCargo(line: Line) {
  return !!(key(lineCode(line)) || key(lineContract(line)) || key(linePo(line)) ||
    text(line.description || line.name || line.product_name) || line.quantity != null || line.cartons != null ||
    line.grossWeight != null || line.netWeight != null || line.cbm != null)
}

export function lineContract(line: Line) {
  // DK's formatted contract can be the header repeated on every row.
  const source = line.source && typeof line.source === 'object' ? line.source as Line : {}
  return text(source.contract || line.contract_no || line.contract || line.contractNo)
}

export function mailIdentifiers(doc: GeneratedDocDetail) {
  const h = doc.header ?? {}
  const contracts = [...new Set((doc.lines ?? []).map(lineContract).filter(key))]
  const bookings = [...new Set((doc.lines ?? []).map(line => text(line.so || line.so_number)).filter(key))]
  const soNo = text(h.soNo || h.so_number) || (bookings.length === 1 ? bookings[0]! : '')
  const contract = text(h.contractNo || h.contract_no || h.contract)
  return {
    contractNo: key(contract) ? contract : contracts.length === 1 ? contracts[0]! : '',
    filingCode: text(h.filingCode || h.product_code),
    poNo: text(h.poNo || h.po_no || h.cartonMark || h.customer_po),
    bookingNo: text(h.bookingNo || h.booking_no) || soNo,
    soNo,
  }
}

export function draftBooking(doc: GeneratedDocDetail, fields: Fields) {
  const original = mailIdentifiers(doc)
  const bookingNo = text(fields.bookingNo)
  const followBooking = (value: unknown) => key(value) === key(original.bookingNo) ? bookingNo : text(value)
  return {
    bookingNo,
    soNo: followBooking(fields.soNo) || bookingNo,
    containerSo: doc.header?.containerSo ? followBooking(doc.header.containerSo) : '',
  }
}

const manual = '请点「从排单选择」核对实际合同和明细。'
const ambiguous = { warning: '匹配到多个合同、客户或出货批次，' + manual }
const conflict = { warning: '邮件的合同号、订舱号、PO 或备案货号与排单不一致，' + manual }

export async function matchMailDraft(factoryId: string, doc: GeneratedDocDetail, fields: Fields, truck: boolean,
  lockContract: boolean, editedPo?: string): Promise<MailDraftMatch> {
  if (doc.sourceFactoryId && doc.sourceFactoryId !== factoryId) throw new Error('邮件厂区不一致，请重新选择本厂邮件。')
  const contract = key(fields.contractNo)
  const bookings = new Set(Object.values(draftBooking(doc, fields)).map(key).filter(Boolean))
  const cargo = (doc.lines ?? []).filter(hasCargo)
  if (cargo.length > 1 && cargo.some(line => !key(lineCode(line)))) {
    return { warning: '有邮件明细缺少备案货号，' + manual }
  }
  const contracts = new Set(cargo.map(lineContract).map(key).filter(Boolean))
  const multi = contracts.size > 1
  if (multi && lockContract && (!contracts.has(contract) || contract !== key(mailIdentifiers(doc).contractNo))) return conflict
  const details = (cargo.length ? cargo : [{}]).map(line => ({
    contract: key(lineContract(line)),
    code: key(lineCode(line) || fields.filingCode),
    po: key(editedPo ?? (linePo(line) || (multi ? '' : fields.poNo))),
  }))
  const pos = new Set(details.map(d => d.po).filter(Boolean))
  const codes = new Set(details.map(d => d.code).filter(Boolean))
  const missing = { missing: true, warning: (contract ? '未找到合同号 ' + fields.contractNo + ' 对应的本厂排单。' : '未能确定本厂排单合同号。') + manual }
  if (!contract && !bookings.size && !pos.size && !codes.size) return missing
  const candidates = await getMailScheduleCandidates(factoryId, {
    contract_no: contract, bookings: [...bookings], purchase_orders: [...pos], product_codes: [...codes], truck,
  })
  const valid = candidates.filter(row => key(row.contract_no) && row.status !== 'cancelled' && row.status !== 'completed')
  const exact = contract ? valid.filter(row => key(row.contract_no) === contract) : []
  const booked = new Set(valid.filter(row => bookings.has(key(row.so_number)) || bookings.has(key(row.sales_order_no))))
  const byPo = valid.filter(row => pos.has(key(row.customer_po)))
  if (multi) {
    // A packing list can span contracts. Validate the original pairs in order,
    // never project the first contract or PO onto another row.
    if (!valid.length) return missing
    const rows: ShippingScheduleRow[] = []
    for (const detail of details) {
      if (!detail.contract || !detail.code) return conflict
      const found = valid.filter(row => key(row.contract_no) === detail.contract && key(row.product_code) === detail.code
        && (!detail.po || !key(row.customer_po) || key(row.customer_po) === detail.po))
      if (!found.length) return conflict
      if (found.length !== 1) return ambiguous
      rows.push(found[0]!)
    }
    if (new Set(rows).size !== rows.length) return ambiguous
    return { reason: '逐行合同号', rows, cargo }
  }
  if (lockContract && !exact.length) return missing
  const originalRows = !lockContract && contracts.size && !contracts.has(contract)
    ? valid.filter(row => contracts.has(key(row.contract_no))) : []
  if (exact.length && originalRows.length) return conflict
  let reason: Reason
  let pool: ShippingScheduleRow[]
  if (exact.length || originalRows.length) {
    reason = '合同号'
    pool = exact.length ? exact : originalRows
  } else if (booked.size) {
    reason = '订舱号'
    pool = [...booked]
  } else if (byPo.length) {
    reason = 'PO'
    pool = byPo
  } else if (!contract && codes.size && !pos.size) {
    // A SKU on its own may fill a blank, never replace a supplied contract.
    reason = '备案货号'
    pool = valid.filter(row => codes.has(key(row.product_code)))
  } else return missing

  if (booked.size && reason === '合同号') pool = pool.filter(row => booked.has(row))
  if (!pool.length) return conflict
  const rows: ShippingScheduleRow[] = []
  for (const { code, po } of details) {
    let matches = pool.filter(row => !code || key(row.product_code) === code)
    if (po && (byPo.length || matches.some(row => key(row.customer_po)))) {
      matches = matches.filter(row => key(row.customer_po) === po)
    }
    if (!matches.length || matches.some(row => !key(row.product_code))) return conflict
    if (cargo.length && matches.length !== 1) return ambiguous
    rows.push(...matches)
  }
  // Never collapse distinct deliveries or infer additional quantities from a first hit.
  if (new Set(rows.map(row => row.contract_no.trim())).size !== 1 ||
      new Set(rows.map(row => text(row.customer))).size !== 1 ||
      new Set(rows.map(row => row.task_id)).size !== 1 ||
      new Set(rows.map(row => key(row.product_code))).size !== rows.length) return ambiguous
  return { reason, rows, cargo }
}

export function draftFields(match: Match, fields: Fields) {
  const values = choiceFields(match.rows, '')
  const countries = new Set(match.rows.map(row => text(row.country || row.destination_country)))
  return {
    contractNo: match.reason === '逐行合同号'
      ? match.rows.find(row => key(row.contract_no) === key(fields.contractNo))?.contract_no || ''
      : values.contractNo,
    filingCode: values.filingCode,
    poNo: match.reason === '逐行合同号' ? values.poNo : fields.poNo || values.poNo,
    brandName: fields.brandName || values.brandName,
    brandNote: fields.brandNote || values.brandNote,
    tradingHouse: values.tradingHouse,
    country: fields.country || (countries.size === 1 ? [...countries][0] : '') || '',
  }
}

function detailSo(line: Line) {
  const source = line.source && typeof line.source === 'object' ? line.source as Line : {}
  return text(line.so ?? line.so_number ?? source.so)
}

export function draftLines(match: Match, fields: Fields, editedPo: string | undefined, target: 'bulk' | 'buzzbee' | { countryEdited: boolean }) {
  const cabinet = typeof target === 'object' ? target : undefined
  const hasDetailSo = target !== 'buzzbee' && match.cargo.some(line => !!detailSo(line))
  return choiceLines(match.rows, fields, fields.brandNote || fields.brandName || '', target !== 'buzzbee').map((row, i) => {
    const line = match.cargo[i]
    if (!line) return hasDetailSo ? { ...row, so: '' } : row
    // A partial shipment retains its own amounts. Do not copy totals for the entire order.
    const hasAmounts = line.quantity != null || line.cartons != null
    const name = text(line.description || line.name || line.product_name) || row.name
    const po = editedPo ?? (linePo(line) || row.po)
    const declared = text(line.declareCode || line.declare_code)
    const useScheduleCode = cabinet && key(declared) === key(lineCode(line))
    const country = cabinet && !cabinet.countryEdited ? text(line.country || line.destination_country) : ''
    return {
      ...row, ...line,
      contract: row.contract, contract_no: row.contract, filingCode: row.filingCode, product_code: row.product_code,
      customer: text(line.customer || line.customer_name) || row.customer,
      declareCode: useScheduleCode ? row.declareCode : declared || row.declareCode,
      description: name, name, po, cartonMark: po,
      brand: text(line.brand) || row.brand, country: country || fields.country || text(line.country) || row.country,
      so: target === 'buzzbee' ? fields.bookingNo || fields.soNo || text(line.so) || row.so
        : hasDetailSo ? detailSo(line) : fields.soNo || fields.bookingNo || row.so,
      coefficient: line.coefficient ?? row.coefficient,
      innerPack: row.innerPack ?? line.innerPack ?? line.inner_pack,
      quantity: hasAmounts ? line.quantity ?? null : row.quantity,
      cartons: hasAmounts ? line.cartons ?? null : row.cartons,
      grossWeight: line.grossWeight ?? line.gross_weight ?? (hasAmounts ? null : row.grossWeight),
      netWeight: line.netWeight ?? line.net_weight ?? (hasAmounts ? null : row.netWeight),
      cbm: line.cbm ?? (hasAmounts ? null : row.cbm),
    }
  })
}
