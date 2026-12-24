import { listScheduleRows, type ShippingScheduleRow } from '@/api/shippingMail'
import { factoryAttribution } from './factoryAttribution'
import { factoryScheduleLineSource } from './shippingLoadingSources'
import { sourceProductNames } from './cabinetProductNames'

export type MailSheetSource = {
  sourceFactoryId?: string
  taskId: string
  filename: string
  header: Record<string, unknown>
  lines: Array<Record<string, unknown>>
  pickedSchedule?: boolean
}

export function choiceFields(rows: ShippingScheduleRow[], mailBrand: string) {
  const common = (read: (row: ShippingScheduleRow) => string | undefined) => {
    const values = new Set(rows.map(row => read(row)?.trim() || ''))
    return values.size === 1 ? [...values][0] || '' : ''
  }
  const brand = common(row => row.brand || mailBrand)
  return {
    contractNo: common(row => row.contract_no),
    filingCode: common(row => row.product_code),
    poNo: common(row => row.customer_po),
    brandName: brand,
    brandNote: brand,
    tradingHouse: common(row => row.trading_house ?? row.customer),
  }
}

// Do not let users select between rows indistinguishable in the picker.
export function visibleRowKey(row: ShippingScheduleRow) {
  return JSON.stringify([
    row.contract_no.trim(), row.product_code?.trim(), row.product_name, row.customer, row.customer_po,
    row.so_number || row.sales_order_no, row.port, row.requested_ship_date || row.planned_ship_date,
    row.quantity, row.cartons,
  ])
}

function cargoKey(row: ShippingScheduleRow) {
  return JSON.stringify([
    row.task_id, row.contract_no, row.product_code, row.declare_code, row.customer_po, row.trading_house,
    row.quantity, row.cartons, row.packing, row.inner_pack, row.cbm, row.gross_weight, row.net_weight, row.brand,
    row.country, row.destination_country, row.so_number, row.sales_order_no, row.port, row.shipping_note,
    row.planned_ship_date, row.requested_ship_date,
  ])
}

// The paired lookup adds actual factory information for W217 and trucks.
// Never use a substitute from another task, PO or split delivery.
export async function verifyChoice(factoryId: string, chosen: ShippingScheduleRow[], withFactories: boolean, isCurrent: () => boolean) {
  const first = chosen[0]
  if (!first) return null
  const results = new Map<string, ShippingScheduleRow[]>()
  const verified = []
  for (const row of chosen) {
    if (!isCurrent() || row.contract_no.trim() !== first.contract_no.trim()) return null
    const code = withFactories ? row.product_code.trim() : ''
    let candidates = results.get(code)
    if (!candidates) {
      const result = code
        ? await listScheduleRows(factoryId, { contract_no: row.contract_no.trim(), product_code: code })
        : await listScheduleRows(factoryId)
      candidates = result.rows.filter(item => item.contract_no.trim() === first.contract_no.trim())
      results.set(code, candidates)
    }
    const key = cargoKey(row)
    const matches = candidates.filter(item => cargoKey(item) === key)
    if (matches.length !== 1) return null
    const current = matches[0]!
    // Some schedule files supply a display-only customer and translated name
    // in the full list. The paired endpoint returns the original cargo fields.
    const displayAliases = withFactories && factoryId === 'huakang-a' && row.task_id.startsWith('task-file-')
    if (!displayAliases && visibleRowKey(row) !== visibleRowKey(current)) return null
    verified.push({ ...row, ...factoryAttribution(current) })
  }
  return verified
}

export function choiceLines(rows: ShippingScheduleRow[], fields: Record<string, string>, brand: string, includeProductNames: boolean) {
  return rows.map(row => {
    const line = factoryScheduleLineSource(row)
    const productNames = includeProductNames ? sourceProductNames(row) : undefined
    const po = fields.poNo?.trim() || row.customer_po?.trim() || ''
    return {
      ...factoryAttribution(row),
      contract: line.contract_no,
      filingCode: line.filingCode,
      product_code: line.product_code,
      declareCode: line.declareCode,
      name: row.product_name,
      description: row.product_name,
      ...(productNames ? { productNames } : {}),
      customer: row.customer,
      tradingHouse: row.trading_house ?? row.customer,
      brand: brand || row.brand || '',
      country: fields.country || line.country,
      so: fields.bookingNo || fields.soNo || row.so_number,
      po,
      cartonMark: po,
      quantity: row.quantity,
      cartons: row.cartons,
      coefficient: line.coefficient,
      innerPack: row.inner_pack,
      grossWeight: row.gross_weight,
      netWeight: row.net_weight,
      cbm: row.cbm,
      shippingNote: line.shippingNote,
      remark: row.remark,
    }
  })
}
