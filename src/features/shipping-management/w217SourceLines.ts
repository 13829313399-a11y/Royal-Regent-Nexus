import type { W217Line } from '@/api/shippingMail'
import { factoryAttribution } from './factoryAttribution'
import { formatBusinessDate } from '@/lib/dateTime'
import { CUBIC_FEET_PER_CBM, cartonsFromPacking, roundShippingNumber, shippingNumber } from './shipmentNumbers'
import { readCartonDimensions } from './cartonDimensions'

import type { MailSheetSource } from './mailScheduleChoice'

export type W217MailSource = MailSheetSource

type W217SourceTotals = {
  grossWeight: number | null
  netWeight: number | null
  cbm: number | null
  fromPackingList?: boolean
}
export type W217SourceRow = W217Line & { sourceTotals?: W217SourceTotals }

function firstText(...values: unknown[]) {
  for (const value of values) {
    if (typeof value !== 'string' && typeof value !== 'number') continue
    const text = String(value).trim()
    if (text) return text
  }
  return ''
}

export function w217FilingCode(item: Record<string, unknown>) {
  return firstText(item.filingCode, item.product_code)
}

export function w217MailHeaderFields(header: W217MailSource['header']) {
  const recipients = Array.isArray(header.toNames) ? header.toNames : []
  const vesselVoyage = [firstText(header.vessel), firstText(header.voyage)].filter(Boolean).join(' ')
  return {
    recipient: firstText(header.recipient, recipients[0], header.consignee),
    secondRecipient: firstText(header.secondRecipient, recipients[1]),
    truckHead: firstText(header.truckHead),
    soNo: header.booking_format === 'Delivery Order'
      ? firstText(header.containerSo)
      : firstText(header.containerSo, header.bookingNo, header.soNo),
    vesselVoyage: firstText(vesselVoyage, header.vesselVoyage),
    blNo: firstText(header.blNo, header.bl_no),
    sheetDate: formatBusinessDate(firstText(header.shipDate, header.plannedShipDate), ''),
    transportCompany: firstText(header.transportCompany),
    brand: firstText(header.brandNote, header.brandName),
    tradeTerm: firstText(header.tradeTerm),
    preparer: firstText(header.preparer, header.shippingClerk),
  }
}

function measure(...values: unknown[]) {
  for (const value of values) {
    if (typeof value !== 'number' && (typeof value !== 'string' || !value.trim())) continue
    const number = shippingNumber(value)
    if (number !== null && number >= 0) return number
  }
  return null
}

function perCarton(total: number | null, cartons: number | null) {
  return total !== null && cartons !== null && cartons > 0 ? measure(total / cartons) : null
}

export function w217CartonVolume(totals: W217SourceTotals, cartons: number | null, divisor = CUBIC_FEET_PER_CBM) {
  const volume = perCarton(totals.cbm, cartons)
  return volume === null ? null : measure(volume * divisor)
}

export function w217SourceDefaults(header: Record<string, unknown>) {
  return {
    tradingHouse: firstText(header.tradingHouse, header.customer, header.tradingCompany),
    contract: firstText(header.contractNo, header.contract_no),
    country: firstText(header.country, header.destinationCountry, header.destination_country),
    brand: firstText(header.brandName, header.brandNote, header.brand),
    so: firstText(header.soNo, header.so_number, header.bookingNo, header.booking_no),
    po: firstText(header.poNo, header.po_no, header.cartonMark),
  }
}

export function w217SourceLine(
  item: Record<string, unknown>, defaults: Partial<ReturnType<typeof w217SourceDefaults>> = {}, divisor = CUBIC_FEET_PER_CBM,
): W217SourceRow {
  const details = item.source && typeof item.source === 'object' ? item.source as Record<string, unknown> : {}
  const rawQuantity = measure(item.quantity)
  const coefficient = measure(item.piecesPerCarton, item.coefficient, item.pieces_per_carton, item.pack_qty)
  const rawCartons = measure(item.cartons, item.carton_count) ?? cartonsFromPacking(rawQuantity, coefficient)
  const grossWeight = measure(item.grossWeight, item.gross_weight)
  const netWeight = measure(item.netWeight, item.net_weight)
  const cbmOverride = measure(item.cbmOverride)
  const cartonDimensions = readCartonDimensions(item.cartonDimensions)
  const cartons = roundShippingNumber(rawCartons)
  const originalTotals = {
    grossWeight: measure(details.grossWeight, grossWeight),
    netWeight: measure(details.netWeight, netWeight),
    cbm: measure(item.cartonVolume) === null ? measure(details.cbm, item.cbm) : null,
  }
  const requiresCartonCount = !cartons && [item.cartonVolume, ...Object.values(originalTotals)].some(value => (measure(value) ?? 0) > 0)
  const quantity = roundShippingNumber(rawQuantity ?? (coefficient !== null && rawCartons !== null ? rawCartons * coefficient : null))
  const pieces = coefficient ?? perCarton(quantity, cartons)
  // A partial carton must keep its actual shipped quantity, even with a known packing size.
  const piecesPerCarton = pieces !== null && Number.isInteger(pieces) && pieces > 0
    && (quantity === null || (cartons !== null && cartons * pieces === quantity)) ? pieces : null
  const filingCode = w217FilingCode(item)
  return {
    ...factoryAttribution(item),
    ...(item.blankAfter === true ? { blankAfter: true } : {}),
    tradingHouse: firstText(details.tradingHouse, item.tradingHouse, item.trading_house, item.trading_company, item.client, item.customer, defaults.tradingHouse, item.tradingCompany),
    contract: firstText(details.contract, item.contract, item.contract_no, defaults.contract),
    filingCode,
    declareCode: firstText(item.declareCode, filingCode),
    piecesPerCarton,
    quantity,
    cartons: requiresCartonCount ? null : cartons,
    boards: measure(item.boards, item.pallet),
    country: firstText(details.country, item.country, item.destination_country, defaults.country),
    grossPerCarton: null,
    netPerCarton: null,
    cartonVolume: measure(item.cartonVolume) ?? w217CartonVolume(originalTotals, cartons, divisor),
    ...(cartonDimensions === undefined ? {} : { cartonDimensions }),
    ...(cbmOverride === null ? {} : { cbmOverride }),
    brand: firstText(details.brand, item.brand, item.brandName, item.brand_name, defaults.brand),
    so: firstText(details.so, item.so, item.so_number, item.soNo, item.booking_no, item.bookingNo, defaults.so),
    po: firstText(item.po, item.customer_po, item.cartonMark, item.poNo, defaults.po),
    shippingNote: firstText(details.shippingNote, item.shippingNote, item.shipping_note, item.closing),
    remark: firstText(details.remark, item.remark, item.factory),
    ...(requiresCartonCount ? { sourceTotals: originalTotals } : {}),
  }
}

export function reconcileW217MailLines(
  imported: W217SourceRow[], scheduled: W217SourceRow[], { attributionOnly = false } = {},
) {
  const keyOf = (line: W217SourceRow) => {
    const contract = line.contract.trim().toUpperCase()
    const code = line.filingCode.trim()
    return contract && code ? `${contract}|${code}` : ''
  }
  const byCargo = new Map<string, W217SourceRow[]>()
  for (const line of scheduled) {
    const key = keyOf(line)
    if (key) byCargo.set(key, [...(byCargo.get(key) ?? []), line])
  }
  const matches = imported.map(line => {
    if (line.factoryReview) return undefined
    const possible = (byCargo.get(keyOf(line)) ?? []).filter(candidate =>
      !line.actualFactoryId || !candidate.actualFactoryId || line.actualFactoryId === candidate.actualFactoryId)
    const po = line.po.trim().toUpperCase()
    const matching = po ? possible.filter(candidate => candidate.po.trim().toUpperCase() === po) : possible
    return matching.length === 1 ? matching[0] : undefined
  })
  const uses = new Map<W217SourceRow, number>()
  for (const match of matches) {
    if (match) uses.set(match, (uses.get(match) ?? 0) + 1)
  }
  return imported.map((line, index) => {
    const match = matches[index]
    if (!match || uses.get(match) !== 1) return line
    // Multi-contract imports keep their verified mail quantities and order.
    if (attributionOnly) return line.actualFactoryId ? line : { ...line, ...factoryAttribution(match) }
    return {
      ...match,
      ...factoryAttribution(line),
      blankAfter: line.blankAfter ?? match.blankAfter,
      ...(line.cbmOverride == null ? {} : { cbmOverride: line.cbmOverride }),
      ...(line.cartonDimensions === undefined ? {} : { cartonDimensions: line.cartonDimensions }),
      declareCode: line.declareCode || match.declareCode,
      tradingHouse: match.tradingHouse || line.tradingHouse,
      boards: match.boards ?? line.boards,
      country: line.country || match.country,
      brand: match.brand || line.brand,
      so: match.so || line.so,
      shippingNote: match.shippingNote || line.shippingNote,
      remark: match.remark || line.remark,
    }
  })
}
