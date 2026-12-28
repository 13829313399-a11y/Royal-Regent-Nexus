import { toRaw } from 'vue'
import {
  getMailScheduleCandidates, getShippingMailCargo, type BulkTruckLine, type LoadingLine,
  type ShippingMailCargo, type ShippingMailCargoFields, type ShippingMailSoCandidate, type ShippingScheduleRow,
} from '@/api/shippingMail'
import { sourceProductNames } from './cabinetProductNames'
import { mappingLookupCode } from './mappingFilingCodes'
import { cartonCbmFromSpecification, preferredCartonSizes, readCartonDimensions } from './cartonDimensions'
import { loadWeightCatalog, type WeightCatalog } from './shipmentWeightMappings'
import {
  cartonsFromPacking, CUBIC_FEET_PER_CBM, initializeShipmentVolume, normalizeShipmentLine,
  roundShippingNumber, shipmentAutomaticCbm, shippingNumber,
} from './shipmentNumbers'
import { getApiErrorMessage } from '@/lib/http'
import { mailContractKey, mailSoByContract, sameMailContract } from './contractMailSo'

export type MailCargoLine = Pick<BulkTruckLine,
  'tradingHouse' | 'contract' | 'filingCode' | 'declareCode' | 'coefficient' | 'innerPack' |
  'quantity' | 'cartons' | 'grossWeight' | 'netWeight' | 'cbm' | 'cartonDimensions' | 'cartonVolume' |
  'cbmPerCarton' | 'grossPerCarton' | 'netPerCarton' | 'country' | 'brand' | 'so' | 'po' |
  'productNames' | 'cbmOverride'> & { name: string; headerOnly?: boolean }

export type MailCargoImport = { sourceFactoryId: string; lines: MailCargoLine[]; targetIndex: number; replaceCount: number }
type SheetRow = { contract: string } & Partial<LoadingLine & BulkTruckLine>

// Reuse only consecutive empty placeholders. A different contract, a manual edit
// or a merged cell starts the block of existing cargo that must move down intact.
function isPlaceholder(row: SheetRow, current: SheetRow, contract: string) {
  if (row.contract.trim() && !sameMailContract(row.contract, contract)) return false
  if (row.mailCargo || (row.category && row.category !== '塑胶') ||
      (row.country && ('tradingCompany' in row || (row.country !== '中国' && row.country !== current.country))) ||
      (row.tradingHouse && row.tradingHouse !== 'ZURU' && row.tradingHouse !== current.tradingHouse) ||
      (row.tradingCompany && row.tradingCompany !== 'DK' && row.tradingCompany !== current.tradingCompany)) return false
  if (row.sharedCells && Object.keys(row.sharedCells).length) return false
  if (row.tradingCompanyEdited || row.tradingHouseEdited || row.countryEdited || row.soEdited ||
      row.blankAfter || row.productNames || row.cartonDimensions || row.source || row.actualFactoryId) return false
  if (row.so) return false
  return ![row.filingCode, row.declareCode, row.cartonMark, row.po, row.name, row.description, row.brand,
    row.cabinetRemark, row.remark, row.extraRemark, row.shippingNote, row.boards, row.mailSo].some(value => value?.trim()) &&
    [row.quantity, row.coefficient, row.innerPack, row.cartons, row.grossWeight, row.netWeight,
      row.cbm, row.cbmOverride, row.grossPerCarton, row.netPerCarton, row.cartonVolume,
      row.cbmPerCarton, row.pallet].every(value => value == null)
}

// The footer has no current row. Use an untouched blank, or append without
// creating a draft row until the user confirms the preview.
export function firstEmptyMailRow(lines: readonly SheetRow[]) {
  return lines.findIndex(row => !row.contract.trim() && isPlaceholder(row, row, ''))
}

type IncomingRow = Pick<MailCargoLine, 'contract' | 'headerOnly'>

export function mailCargoAction(row: SheetRow | undefined, incoming: IncomingRow) {
  if (!row) return 'append'
  if (!incoming.headerOnly || isPlaceholder(row, row, incoming.contract)) return 'replace'
  if (sameMailContract(row.contract, incoming.contract) || (!row.contract.trim() && !row.sharedCells?.contract)) return 'fill'
  return 'insert'
}

// A booking with no goods can supply missing identifiers but cannot replace existing cargo.
export function fillMailHeader(row: LoadingLine | BulkTruckLine, mail: MailCargoLine) {
  row.mailCargo = true
  if (!row.contract.trim()) row.contract = mail.contract
  const source = 'source' in row ? row.source : undefined
  if (!row.brand?.trim() && !source?.brand?.trim() && mail.brand) row.brand = mail.brand
  if (!row.country?.trim() && !source?.country?.trim() && !row.sharedCells?.country && mail.country) row.country = mail.country
  if ('tradingCompany' in row) {
    if (!row.tradingCompany?.trim() && mail.tradingHouse) row.tradingCompany = mail.tradingHouse
    if (!row.cartonMark?.trim() && mail.po) row.cartonMark = mail.po
  } else {
    if (!row.tradingHouse?.trim() && mail.tradingHouse) row.tradingHouse = mail.tradingHouse
    if (!row.po?.trim() && mail.po) row.po = mail.po
  }
}

// Track only the pending rows of this editor. Neither the marker nor a draft
// reference belongs in the saved workbook.
export function createPendingMailRows() {
  const pending = new WeakMap<object, string>()
  function track(row: LoadingLine | BulkTruckLine) {
    pending.set(toRaw(row), mailContractKey(row.contract))
  }
  function beforeLookup(row: LoadingLine | BulkTruckLine, schedule: ShippingScheduleRow) {
    const raw = toRaw(row)
    if (!pending.has(raw) || pending.get(raw) !== mailContractKey(row.contract)) return
    const po = 'tradingCompany' in row ? row.cartonMark : row.po
    if (mailContractKey(po) && mailContractKey(schedule.customer_po) && !sameMailContract(po, schedule.customer_po)) {
      throw new Error('排期的客户 PO 与待补行不一致，已保留原行，请核对。')
    }
    if (['cancelled', 'completed'].includes(schedule.status)) throw new Error('该排期已取消或完成，请核对。')
    const saved = { ...row }
    return () => {
      // The schedule supplies missing cargo fields. Explicit values, including
      // numeric zero, the booking and any edits made before lookup take priority.
      for (const [key, value] of Object.entries(saved)) {
        if (value != null && (typeof value !== 'string' || value.trim())) Object.assign(row, { [key]: value })
      }
      pending.delete(raw)
    }
  }
  return { track, beforeLookup }
}

export function mailCargoReplaceCount(lines: readonly SheetRow[], index: number, incoming: readonly IncomingRow[]) {
  const current = lines[index]
  const first = incoming[0]
  if (!current || !first || !mailContractKey(first.contract) || mailCargoAction(current, first) === 'insert') return 0
  let count = 1
  while (count < incoming.length && index + count < lines.length &&
    isPlaceholder(lines[index + count]!, current, incoming[count]!.contract)) count++
  return count
}

export function validMailCargoImport(rows: readonly SheetRow[], factoryId: string, data: MailCargoImport) {
  const { sourceFactoryId, targetIndex, lines, replaceCount } = data
  return !!sourceFactoryId && sourceFactoryId === factoryId && Number.isInteger(targetIndex)
    && targetIndex >= 0 && targetIndex <= rows.length && !!mailSoByContract(lines)
    && replaceCount === mailCargoReplaceCount(rows, targetIndex, lines)
}

type Source = ShippingMailCargoFields
type CargoPair = { item: Source; schedule?: ShippingScheduleRow; repeated?: boolean; scheduleOnly?: boolean; headerOnly?: boolean }
export type CargoPreview = { contracts: Map<string, string>; lines: MailCargoLine[]; warnings: string[] }

const text = (...values: unknown[]) => values.map(value => String(value ?? '').trim()).find(Boolean) ?? ''
const number = (value: unknown) => typeof value === 'number' || (typeof value === 'string' && value.trim())
  ? shippingNumber(value) : null
const matchesSo = (row: ShippingScheduleRow, so: string) =>
  [row.mail_so, row.so_number, row.sales_order_no].some(value => sameMailContract(value, so))

function hasProductIdentifier(item: Source) {
  return !!text(item.product_code, item.product_name, item.product_name_zh, item.product_name_en, item.declare_code)
}

function hasProduct(item: Source) {
  return hasProductIdentifier(item) ||
    [item.quantity, item.cartons, item.gross_weight, item.net_weight, item.cbm].some(value => number(value) !== null)
}

function matchingSchedule(schedule: ShippingScheduleRow[], code: string, po: string) {
  const byCode = schedule.filter(row => !code || text(row.product_code) === code)
  if (!po) return byCode
  const exactPo = byCode.filter(row => sameMailContract(po, row.customer_po))
  return exactPo.length ? exactPo : byCode.filter(row => !text(row.customer_po))
}

// A header can describe a whole packing list. Never repeat its totals on each line.
function pairCargo(mail: ShippingMailCargo, schedule: ShippingScheduleRow[], warnings: Set<string>): CargoPair[] {
  const fields = mail.fields
  const items = mail.items.filter(item => hasProduct(item) || text(item.customer_po, item.po_no))
  if (!items.length) {
    const code = text(fields.product_code)
    const po = text(fields.customer_po, fields.po_no)
    const rows = matchingSchedule(schedule, code, po)
    if (rows.length === 1) return [{ item: fields, schedule: rows[0], scheduleOnly: !hasProduct(fields) }]
    if (rows.length && (!code || !hasProduct({ ...fields, product_code: '' }))) {
      warnings.add('邮件未列出逐项货物，已按本厂排期展开，请核对批次和数量。')
      return rows.map(row => ({ item: {}, schedule: row, scheduleOnly: true }))
    }
    // A shipment total on a booking notice does not identify an individual product.
    if (!hasProductIdentifier(fields)) {
      return [{ item: mail.items.length === 1 ? mail.items[0]! : fields, headerOnly: true }]
    }
    return [{ item: fields }]
  }

  return items.map((item): CargoPair => {
    const code = text(item.product_code, items.length === 1 ? fields.product_code : '')
    const po = text(item.customer_po, item.po_no, fields.customer_po, fields.po_no)
    const rows = matchingSchedule(schedule, code, po)
    if (rows.length > 1) warnings.add('部分明细匹配到多条排期，未自动选取，请核对空白字段。')
    const scheduleRow = rows.length === 1 && (code || po || items.length === 1) ? rows[0] : undefined
    const identified = hasProductIdentifier(item) || (items.length === 1 && hasProductIdentifier(fields))
    return { item, schedule: scheduleRow, headerOnly: !scheduleRow && !identified }
  })
}

// A forwarded notice may expand the same schedule twice. Never copy a whole
// shipment's totals onto each partial packing line, even across separate emails.
function checkRepeatedSchedule(groups: { contract: string; pairs: CargoPair[] }[]) {
  const used = new Map<string, { group: number; pair: CargoPair }>()
  groups.forEach(({ contract, pairs }, group) => {
    for (const pair of pairs) {
      const row = pair.schedule
      if (!row) continue
      const key = JSON.stringify([mailContractKey(contract), row.task_id, text(row.product_code), mailContractKey(row.customer_po)])
      const prior = used.get(key)
      if (!prior) {
        used.set(key, { group, pair })
        continue
      }
      if (prior.group !== group && (prior.pair.scheduleOnly || pair.scheduleOnly)) {
        throw new Error(`合同 ${contract} 的多封邮件重复匹配了同一条排期，请取消勾选重复的邮件。`)
      }
      if (pair.scheduleOnly) continue
      pair.repeated = true
      prior.pair.repeated = true
    }
  })
}

function cargoLine(pair: CargoPair, mail: ShippingMailCargo, contract: string, single: boolean,
  catalog: WeightCatalog, warnings: Set<string>): MailCargoLine {
  const { item, schedule: row, repeated } = pair
  const header = mail.fields
  const detail = single ? header : {}
  const code = text(item.product_code, detail.product_code, row?.product_code)
  const lookup = mappingLookupCode(code)
  const product = catalog.productsByCode?.get(lookup)
  const weights = catalog.byCode.get(lookup) ?? []
  const sizes = catalog.incomplete ? [] : preferredCartonSizes(catalog.sizesByCode?.get(lookup) ?? [])
  if (weights.length > 1 || sizes.length > 1 || product?.packing === null || product?.name === null) {
    warnings.add('部分货号有多组映射，未自动选取有冲突的值。')
  }
  const mappedWeight = weights.length === 1 ? weights[0] : undefined
  const mappedSize = sizes.length === 1 ? sizes[0]?.dimensions : undefined
  const mailQuantity = number(item.quantity) ?? number(detail.quantity)
  const mailCartons = number(item.cartons) ?? number(detail.cartons)
  const mailPacking = number(item.coefficient) ?? number(detail.coefficient)
  const scheduledPacking = number(row?.packing)
  const coefficient = mailPacking ?? scheduledPacking ?? product?.packing ?? null
  const sameLot = !repeated && (mailQuantity == null || mailQuantity === number(row?.quantity)) &&
    (mailPacking === null || scheduledPacking === null || mailPacking === scheduledPacking) &&
    (mailCartons === null || mailCartons === number(row?.cartons))
  let quantity = mailQuantity ?? (sameLot ? number(row?.quantity) : null)
  const scheduledCartons = sameLot ? number(row?.cartons) : null
  const cartons = roundShippingNumber(mailCartons ?? scheduledCartons ?? cartonsFromPacking(quantity, coefficient))
  if (quantity === null && cartons !== null && coefficient !== null && coefficient > 0) {
    quantity = Math.round(cartons * coefficient * 1000) / 1000
  }
  const mailGross = number(item.gross_per_carton) ?? number(detail.gross_per_carton)
  const mailNet = number(item.net_per_carton) ?? number(detail.net_per_carton)
  const grossPerCarton = mailGross ?? mappedWeight?.grossPerCarton ?? null
  const netPerCarton = mailNet ?? mappedWeight?.netPerCarton ?? null
  const dimensions = {
    cartonLength: number(item.carton_length) ?? number(detail.carton_length),
    cartonWidth: number(item.carton_width) ?? number(detail.carton_width),
    cartonHeight: number(item.carton_height) ?? number(detail.carton_height),
  }
  const hasSize = Object.values(dimensions).some(value => value !== null)
  const mailCbm = number(item.cbm) ?? number(detail.cbm)
  const mailRate = number(item.carton_volume) ?? number(detail.carton_volume)
  const cbmPerCarton = number(item.cbm_per_carton) ?? number(detail.cbm_per_carton)
  const cubicFeet = mailRate ?? (cbmPerCarton == null ? null : cbmPerCarton * CUBIC_FEET_PER_CBM)
  const mappedVolume = cartonCbmFromSpecification(mappedSize)
  const conflictingRate = cubicFeet !== null && mappedVolume !== null &&
    Math.abs(mappedVolume * CUBIC_FEET_PER_CBM - cubicFeet) > 0.005
  if (!hasSize && conflictingRate) warnings.add('映射尺寸与邮件单箱体积不符，已保留邮件体积，未套用该尺寸。')
  const cartonDimensions = hasSize ? readCartonDimensions(dimensions)
    : mappedSize && !conflictingRate ? { ...mappedSize } : undefined
  const named = text(item.product_name, item.product_name_zh, item.product_name_en) ? item : detail
  const productName = text(named.product_name, named.product_name_zh, named.product_name_en)
  const line: MailCargoLine = {
    ...(pair.headerOnly ? { headerOnly: true } : {}),
    contract, filingCode: code, so: mail.so_number,
    tradingHouse: text(item.trading_house, item.client, item.customer, header.trading_house, header.client, header.customer,
      row?.trading_house, row?.customer),
    po: text(item.customer_po, item.po_no, header.customer_po, header.po_no, row?.customer_po),
    declareCode: text(item.declare_code, detail.declare_code, row?.declare_code, code),
    name: productName || text(row?.product_name, row?.product_name_en, product?.name),
    productNames: sourceProductNames(productName ? named : row ?? {}),
    country: text(item.country, item.destination_country, header.country, header.destination_country, row?.country, row?.destination_country),
    brand: text(item.brand, header.brand, row?.brand),
    innerPack: number(item.inner_pack) ?? number(detail.inner_pack) ?? number(row?.inner_pack),
    quantity, coefficient, cartons, grossPerCarton, netPerCarton, cartonDimensions,
    grossWeight: number(item.gross_weight) ?? number(detail.gross_weight) ?? (sameLot && mailGross == null ? number(row?.gross_weight) : null),
    netWeight: number(item.net_weight) ?? number(detail.net_weight) ?? (sameLot && mailNet == null ? number(row?.net_weight) : null),
    cbm: mailCbm ?? (sameLot ? number(row?.cbm) : null),
    cartonVolume: cubicFeet,
    cbmPerCarton,
  }
  normalizeShipmentLine(line)
  initializeShipmentVolume(line)
  const automatic = shipmentAutomaticCbm(line)
  if (mailCbm !== null && (automatic === null || Math.abs(automatic - mailCbm) > 1e-9)) line.cbmOverride = mailCbm
  return line
}

async function readCargo(factoryId: string, candidate: ShippingMailSoCandidate, fallback: string,
  truck: boolean, signal: AbortSignal) {
  const mail = await getShippingMailCargo(factoryId, candidate, signal)
  signal.throwIfAborted()
  let contract = mailContractKey(mail.contract_no) ? mail.contract_no.trim() : fallback.trim()
  const scheduled = await getMailScheduleCandidates(factoryId, {
    contract_no: contract, bookings: [mail.so_number], purchase_orders: [], product_codes: [], truck,
  }, signal)
  signal.throwIfAborted()
  const active = scheduled.filter(row => mailContractKey(row.contract_no) && !['cancelled', 'completed'].includes(row.status))
  if (!mailContractKey(contract)) {
    const bySo = active.filter(row => matchesSo(row, mail.so_number))
    if (new Set(bySo.map(row => mailContractKey(row.contract_no))).size !== 1) {
      throw new Error('邮件没有明确合同号，请在当前行填写合同号后单独选择这封邮件。')
    }
    contract = bySo[0]!.contract_no.trim()
  }
  const exact = active.filter(row => sameMailContract(row.contract_no, contract))
  const booked = exact.filter(row => matchesSo(row, mail.so_number))
  const warnings = new Set<string>()
  if (!mailContractKey(mail.contract_no)) warnings.add('邮件未标明合同号，请核对本次采用的合同。')
  const pairs = pairCargo(mail, booked.length ? booked : exact, warnings)
  if (pairs.some(pair => pair.headerOnly)) {
    warnings.add('待补明细的邮件没有可用的货物明细，也未匹配到本厂排期。可先导入合同号、SO 和已识别字段，稍后补填货物。')
  }
  if (!booked.length && pairs.some(({ schedule }) => schedule &&
    [schedule.mail_so, schedule.so_number, schedule.sales_order_no].some(value =>
      mailContractKey(value) && !sameMailContract(value, contract)))) {
    warnings.add('排期参考号与邮件 SO 不同，已按合同匹配，请核对批次和数量。')
  }
  return { contract, mail, pairs, warnings }
}

export async function previewMailCargo(factoryId: string, candidates: readonly ShippingMailSoCandidate[], fallback: string,
  truck: boolean, signal: AbortSignal): Promise<CargoPreview> {
  // Limit concurrent schedule lookups. Promise.all preserves the order the user checked.
  const groups = []
  for (let i = 0; i < candidates.length; i += 3) {
    signal.throwIfAborted()
    groups.push(...await Promise.all(candidates.slice(i, i + 3).map(async candidate => {
      try {
        // A blank contract in a mixed batch must never inherit the clicked row's contract.
        return await readCargo(factoryId, candidate, candidates.length === 1 ? fallback : '', truck, signal)
      } catch (error) {
        signal.throwIfAborted()
        throw new Error(`SO ${candidate.so_number} · ${getApiErrorMessage(error)}`)
      }
    })))
  }
  const contracts = mailSoByContract(groups.map(({ contract, mail }) => ({ contract, so: mail.so_number })))
  if (!contracts) throw new Error('同一合同只能对应一个 SO，请核对勾选的邮件。')
  checkRepeatedSchedule(groups)
  const catalog: WeightCatalog = groups.every(group => group.pairs.every(pair => pair.headerOnly))
    ? { byCode: new Map(), incomplete: false } : await loadWeightCatalog(factoryId)
  signal.throwIfAborted()
  const lines = groups.flatMap(({ pairs, mail, contract, warnings }) =>
    pairs.map(pair => cargoLine(pair, mail, contract, pairs.length === 1, catalog, warnings)))
  const warnings = new Set(groups.flatMap(group => [...group.warnings]))
  if (contracts.size < groups.length) warnings.add('多封邮件的合同和 SO 相同，请核对明细和数量是否重复。')
  if (catalog.incomplete) warnings.add('货号映射未完全读取，请核对规格和重量。')
  return { contracts, lines, warnings: [...warnings] }
}
