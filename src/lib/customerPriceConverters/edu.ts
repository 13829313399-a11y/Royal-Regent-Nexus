import {
  parseXlsxWorkbook,
  columnIndexToName,
  type XlsxCellValue,
  type XlsxParsedSheet,
} from './xlsxLite'
import {
  parseP4InternalQuoteArtifact,
  type P4InternalQuoteArtifact,
} from './p4Artifact'
import {
  assertPricingCustomer,
  type CustomerPricingSettings,
} from './pricingSettings'
import {
  extractYinhuiProductImage,
  type YinhuiProductImage,
} from './yinhuiTemplate'
import { eduLegacyPictures } from './eduWorkbookMedia'

import { eduRoutes as routes, isEduCustomer } from '@/features/internal-quote/eduPricing'

export { isEduCustomer }
export const eduBuckets = {
  resin: '胶料',
  electronic: '电子',
  outsourced: '非包材外购',
  packaging: '包装材料',
  injection: '啤工',
  deco: '喷油工',
  assembly: '装配及包装人工',
}
export type EduBucket = keyof typeof eduBuckets
export interface EduCost {
  label: string
  amount: number
  bucket: EduBucket | ''
  review: boolean
  sourceCell?: string
}
export interface EduQuote {
  pricing: CustomerPricingSettings
  sourceFileName: string
  sourceVersion?: string
  costs: EduCost[]
  base: number
  routePrices: number[]
  internalFile?: ArrayBuffer
  internalSheet?: string
  routeCells?: string[]
  transport?: Array<{ freight: number | null; lift: number | null }>
  prices: number[]
  fields: Record<string, string>
  cbm: number | null
  date: string
  supplied: boolean
  picture?: YinhuiProductImage
  supplyPicture?: YinhuiProductImage
  confirmed: boolean
}
const txt = (v: unknown) => String(v ?? '').trim()
const obj = (v: unknown): Record<string, unknown> =>
  v && typeof v === 'object' && !Array.isArray(v)
    ? (v as Record<string, unknown>)
    : {}
const num = (v: unknown, label: string) => {
  if (typeof v !== 'number' || !Number.isFinite(v))
    throw new Error(label + ' 缺少有效的 Excel 计算值，请重新输出或重算源表')
  return v
}
const cent = (v: number) =>
  Math.round((v + Number.EPSILON * Math.max(1, Math.abs(v))) * 100) / 100
function only<T>(items: T[], name: string): T {
  if (items.length !== 1)
    throw new Error(
      '请核对' + name + '，需要唯一匹配，实际 ' + items.length + ' 项',
    )
  return items[0]!
}
function indexOf(
  rows: XlsxCellValue[][],
  predicate: (r: XlsxCellValue[]) => boolean,
  name: string,
) {
  return only(
    rows.flatMap((r, i) => (predicate(r) ? [i] : [])),
    name,
  )
}
function cell(sheet: XlsxParsedSheet, address: string) {
  const match = /^([A-Z]+)(\d+)$/.exec(address)
  if (!match) throw new Error('无效的 EDU 映射地址')
  const col = [...match[1]!].reduce(
    (n, char) => n * 26 + char.charCodeAt(0) - 64,
    0,
  )
  return sheet.rows[Number(match[2]) - 1]?.[col - 1]
}
const groups: Record<string, EduBucket> = {
  料价: 'resin',
  啤工: 'injection',
  装配工: 'assembly',
  喷油工: 'deco',
  电子: 'electronic',
  五金: 'outsourced',
  油漆: 'outsourced',
  胶水: 'outsourced',
  '彩盒/内卡': 'packaging',
  '彩盒/内咭': 'packaging',
  纸箱: 'packaging',
  '利宝/说明书': 'packaging',
  吸塑: 'packaging',
}
function cost(category: string, label: string, amount: number, sourceCell?: string): EduCost {
  let bucket: EduBucket | '' = groups[category] || ''
  if (category === '其他外购') {
    if (/扎带|雪梨纸|拷贝纸|包装辅料|^辅料(?:$|[（(])/.test(label))
      bucket = 'packaging'
    else if (/胶水|胶浆/.test(label)) bucket = 'outsourced'
  }
  return {
    label: category + ' · ' + label,
    amount,
    bucket,
    review: !groups[category],
    sourceCell,
  }
}
function dimensions(values: unknown[]) {
  return values.every((v) => typeof v === 'number' && v > 0)
    ? values.map((v) => Number(Number(v).toFixed(3))).join('*')
    : ''
}
export function eduTotals(q: EduQuote) {
  const totals: Record<EduBucket, number> = {
    resin: 0,
    electronic: 0,
    outsourced: 0,
    packaging: 0,
    injection: 0,
    deco: 0,
    assembly: 0,
  }
  for (const line of q.costs)
    if (line.bucket) totals[line.bucket] += line.amount
  return totals
}
export function eduIssue(q: EduQuote) {
  if (q.costs.some((c) => !c.bucket)) return '请为待核对的成本行选择 BOM 项目'
  if (
    Math.abs(Object.values(eduTotals(q)).reduce((a, b) => a + b, 0) - q.base) >
    0.00001
  )
    return 'BOM 分类合计与内部未含运输的成本小计不一致'
  if (!q.fields.item?.trim() || !q.fields.packing?.trim())
    return '请补齐货号／品名及包装方式'
  if (!q.date || !/^\d{4}-\d{2}-\d{2}$/.test(q.date)) return '请填写报价日期'
  if (
    q.cbm != null &&
    (typeof q.cbm !== 'number' || !Number.isFinite(q.cbm) || q.cbm < 0)
  )
    return '请填写有效的外箱 CBM'
  for (const slot of [1, 2]) {
    const material = txt(q.fields['material' + slot]),
      price = txt(q.fields['price' + slot])
    if (
      Boolean(material) !== Boolean(price) ||
      (price && (!Number.isFinite(Number(price)) || Number(price) < 0))
    )
      return '请成对填写料型及有效的港币料价'
  }
  if (q.supplied && !q.supplyPicture && !q.fields.supply?.trim())
    return '请填写本款客供物料'
  return ''
}
export function convertEduQuote(
  buffer: ArrayBuffer,
  name: string,
  pricing: CustomerPricingSettings,
  artifact?: P4InternalQuoteArtifact,
  trustedHandoff = false,
) {
  assertPricingCustomer(pricing, 'edu')
  const headers = parseXlsxWorkbook(buffer, {
    maxRows: 2,
    valuesOnly: true,
  }).sheets
  if (headers[0]?.name === 'EDU三档对比')
    throw new Error('这是内部包装对比表。请从交接池选择单个包装方案，或上传该方案的独立报价，分别确认 BOM 和三档货价。')
  const isP4 = headers.some(
    (s) => s.name === '审批与版本' || s.name === '结构化数据',
  )
  if (artifact && !isP4) throw new Error('交接文件缺少 P4 审批清单')
  if (isP4) {
    const source = artifact ?? parseP4InternalQuoteArtifact(buffer, {}, true)
    const map = source.customerMapping
    if (!isEduCustomer(source.customer) || (map
      ? map.factory_id !== 'huaxing' || map.version !== 'edu-v1'
      : !trustedHandoff)) {
      throw new Error('需要华兴 EDU 的受控报价；早期无客户标记的文件请从交接池接收')
    }
    return mapEduDeskQuote(buffer, name, pricing, source)
  }
  const q = emptyEduQuote(name, pricing)
  readLegacy(q, buffer, headers.map((s) => s.name))
  return setEduPrices(q)
}

function emptyEduQuote(name: string, pricing: CustomerPricingSettings): EduQuote {
  return {
    pricing,
    sourceFileName: name,
    costs: [],
    base: 0,
    routePrices: [],
    prices: [],
    fields: {
      attn: pricing.texts.attention ?? '',
      from: pricing.texts.prepared_by ?? '',
      payment: pricing.texts.payment_terms ?? '',
    },
    cbm: null,
    date: '',
    supplied: false,
    confirmed: false,
  }
}

export function eduFileName(q: EduQuote, internal: boolean, hasHandoffIdentity: boolean) {
  const prefix = internal ? 'EDU-内部报价及附件-' : 'EDU-'
  const version = !hasHandoffIdentity && q.sourceVersion ? '-' + q.sourceVersion : ''
  const units = q.fields.units?.trim()
  const packing = units ? '-装箱' + units.replace(/\//g, 'x') : ''
  return (prefix + q.fields.item + version + packing + '-' + q.date).replace(/[<>:"/\\|?*\x00-\x1f]/g, '_') + '.xlsx'
}

function setEduPrices(q: EduQuote) {
  q.prices = q.routePrices.map(cent)
  if (q.prices.some((p) => p <= 0))
    throw new Error('盐田三档港币报价必须大于零')
  return q
}

export function readEduDeskRoutes(s: XlsxParsedSheet, header: number, map?: Record<string, unknown>, cells?: string[]) {
  const amounts = obj(map?.amount_cells)
  return routes.map((route) => {
    const headings = s.rows[header]!.map(value => txt(value).replace(/\s/g, ''))
    let columns = headings.flatMap((value, i) => route.label.test(value) ? [i] : [])
    const offer = indexOf(
      s.rows,
      (r) =>
        r[2] !== '成本' && txt(r[1]).normalize('NFKC') === '报价(MOQ' + route.moq / 1000 + 'K)',
      'MOQ ' + route.moq,
    )
    if (map && !columns.length) {
      const refs = obj(map.offer_cells)[String(route.moq)]
      const ref = only(Array.isArray(refs) ? refs : [], route.moq + ' 对应路线')
      columns = headings.flatMap((value, index) =>
        value && !routes.some(other => other.label.test(value)) && columnIndexToName(index) + (offer + 1) === ref ? [index] : [])
    }
    const col = only(columns, route.moq + ' 盐田路线')
    const address = columnIndexToName(col) + (offer + 1)
    if (map) {
      const refs = obj(map.offer_cells)[String(route.moq)]
      if (only(Array.isArray(refs) ? refs : [], route.moq + ' 对应路线') !== address)
        throw new Error(route.moq + ' 的报价行、盐田路线列与签发记录不一致')
    }
    cells?.push(address)
    const value = s.rows[offer]?.[col]
    return num(value === '' || value == null ? amounts[address] : value, route.moq + ' 港币报价')
  })
}

// Read only the exact columns already verified by readEduDeskRoutes. Old
// workbooks without cached fees remain usable, with no invented zero amount.
export function eduTransport(s: XlsxParsedSheet, header: number, cells: string[], map?: Record<string, unknown>) {
  const amounts = obj(map?.amount_cells)
  const feeRow = (label: string) => {
    const rows = s.rows.flatMap((row, i) => i > header && row[1] === label && row[2] === label ? [i + 1] : [])
    return rows.length === 1 ? rows[0] : undefined
  }
  const freight = feeRow('运费')
  const lift = feeRow('吊柜费')
  return cells.map(ref => {
    const read = (row?: number) => {
      if (!row || row >= Number(ref.replace(/^[A-Z]+/, ''))) return null
      const address = ref.replace(/\d+$/, String(row))
      const cached = cell(s, address)
      const value = cached === '' || cached == null ? amounts[address] : cached
      return typeof value === 'number' && Number.isFinite(value) ? value : null
    }
    return { freight: read(freight), lift: read(lift) }
  })
}

export function addEduCostGroups(q: EduQuote, s: XlsxParsedSheet, subtotal: number, amounts: Record<string, unknown>) {
  // An independent markup moves a cost out of the main D subtotal. Read
  // the cost rows above each subsequent subtotal, never the marked-up price.
  let previous = subtotal
  for (let i = subtotal; i < s.rows.length; i++) {
    const row = s.rows[i]
    if (!row) continue
    if (!txt(row[2]) && /^报价\(MOQ[\d,]+K?\)$/.test(txt(row[1]).normalize('NFKC'))) break
    if (row[2] !== '成本') continue
    const ref = 'D' + (i + 1)
    const formula = s.cellFormulas?.[ref] ?? ''
    const match = /^=?SUM\(\$?D\$?(\d+):\$?D\$?(\d+)\)$/i.exec(formula)
    if (!match || Number(match[1]) <= previous || Number(match[1]) > i || Number(match[2]) !== i)
      throw new Error('独立倍率成本范围异常，请重新输出该包装方案')
    const read = (address: string) =>
      num(Object.prototype.hasOwnProperty.call(amounts, address) ? amounts[address] : cell(s, address),
        '独立倍率成本 ' + address)
    const group = []
    for (let n = Number(match[1]); n <= i; n++) {
      const entry = s.rows[n - 1]
      group.push(cost(txt(entry?.[1]), txt(entry?.[2]), read('D' + n), 'D' + n))
    }
    const sum = read(ref)
    if (Math.abs(group.reduce((total, line) => total + line.amount, 0) - sum) > .00001)
      throw new Error('独立倍率明细与成本小计不一致，请核对原包装方案')
    q.costs.push(...group)
    q.base += sum
    previous = i + 1
  }
}

// Map an already validated internal quote. Import / handoff authorization stays at the entry point.
export function mapEduDeskQuote(
  buffer: ArrayBuffer,
  name: string,
  pricing: CustomerPricingSettings,
  a: P4InternalQuoteArtifact,
) {
  assertPricingCustomer(pricing, 'edu')
  const q = emptyEduQuote(name, pricing)
  const map = a.customerMapping
  const s = parseXlsxWorkbook(buffer, {
    sheetNames: ['报价明细'],
    valuesOnly: true,
    includeFormulas: true,
  }).sheets[0]!
  const start = indexOf(s.rows, (r) => r[2] === '模具合计', '模具合计')
  const header = indexOf(s.rows, (r) => r[1] === '运输方案', '运输方案')
  const amounts = obj(map?.amount_cells)
  const amount = (ref: string, label: string) =>
    num(Object.prototype.hasOwnProperty.call(amounts, ref) ? amounts[ref] : cell(s, ref), label)
  for (let i = start + 1; i < header; i++) {
    const row = s.rows[i]
    if (!row) continue
    if (row[1] || (row[3] !== undefined && row[3] !== '')) {
      if (!row[1] && !row[3]) continue
      q.costs.push(cost(txt(row[1]), txt(row[2]), amount('D' + (i+1), txt(row[2])), 'D' + (i+1)))
    }
  }
  const candidates = Object.entries(s.cellFormulas ?? {}).filter(
    ([ref, f]) =>
      /^D\d+$/.test(ref) &&
      Number(ref.slice(1)) > header &&
      /^SUM\(\$?D\d+:\$?D\d+\)$/i.test(f.replace(/^=/, '')),
  )
  const first = candidates.sort(
    ([a], [b]) => Number(a.slice(1)) - Number(b.slice(1)),
  )[0]
  if (!first) throw new Error('缺少出厂成本小计')
  q.base = amount(first[0], '出厂成本小计')
  addEduCostGroups(q, s, Number(first[0].slice(1)), amounts)
  q.internalFile = buffer
  q.internalSheet = s.name
  q.routeCells = []
  q.routePrices = readEduDeskRoutes(s, header, map, q.routeCells)
  q.transport = eduTransport(s, header, q.routeCells, map)
  const sales = a.sections.sales.payload
  const carton = obj(Array.isArray(sales.cartons) ? sales.cartons[0] : null)
  const dims = [carton.length_in, carton.width_in, carton.height_in].map((v) =>
    Number(v),
  )
  q.fields.item = /^F\d+-[a-z0-9]+-[a-z0-9]+$/i.test(a.quoteNo) && !a.productName.includes(a.quoteNo)
    ? a.quoteNo + ' ' + a.productName : a.productName
  q.sourceVersion = a.versionLabel
  q.fields.rev = a.versionLabel
  const packCounts = s.rows.flatMap((row) => row.flatMap((value, i) =>
    /^装箱[：:]?$/.test(txt(value)) && /^\d+\/\d+$/.test(txt(row[i + 1])) ? [txt(row[i + 1])] : [],
  ))
  q.fields.units = packCounts.length === 1 ? packCounts[0]!
    : Number(carton.qty_per_carton) > 0 ? '1/' + carton.qty_per_carton : ''
  const packingItems = Array.isArray(sales.packaging_materials)
    ? [...new Set(sales.packaging_materials.map((row) => obj(row)).filter((row) => Number(row.quantity) > 0)
      .map((row) => txt(row.item)).filter(Boolean))] : []
  const colorBoxes = packingItems.filter((item) => item.includes('彩盒'))
  if (colorBoxes.length === 1) q.fields.packing = colorBoxes[0]!
  if (packingItems.length) q.fields.packingNote = '包装材料：' + packingItems.join('、') + '。'
  const lines = a.sections.molding.calculation.line_breakdown
  const resinRates = new Map<string, Set<number>>()
  for (const entry of Array.isArray(lines) ? lines : []) {
    const line = obj(entry)
    const resin = txt(line.material)
    if (!resin) continue
    const rates = resinRates.get(resin) ?? new Set<number>()
    rates.add(Number(line.material_price_hkd_lb))
    resinRates.set(resin, rates)
  }
  if (resinRates.size <= 2) [...resinRates].forEach(([resin, rates], index) => {
    const [rate] = rates
    if (rates.size === 1 && rate !== undefined && Number.isFinite(rate) && rate > 0) {
      q.fields['material' + (index + 1)] = resin
      q.fields['price' + (index + 1)] = String(rate)
    }
  })
  q.fields.carton = dimensions(dims)
  q.cbm = q.fields.carton ? dims.reduce((a, b) => a * b, 1) * 0.0254 ** 3 : null
  const color = obj(sales.color_box_size_in)
  q.fields.color = dimensions(
    [color.length, color.width, color.height].map((v) => Number(v)),
  )
  const weight = Number(amounts['E' + (start+1)] ?? s.rows[start]?.[4])
  q.fields.weightNote =
    weight > 0
      ? '此份报价预计胶料重量为' +
        Number(weight.toFixed(2)) +
        'g，如有变更，则需更新价钱'
      : ''
  q.fields.freight =
    obj(sales.freight_calc).lifting_enabled === false ? '报价未含吊柜费。' : ''
  const supplies = Array.isArray(sales.customer_supplied_materials)
    ? sales.customer_supplied_materials
        .map((v) => txt(obj(v).item))
        .filter(Boolean)
    : []
  q.supplied = supplies.length > 0
  q.fields.supply = supplies.join('、')
  q.date = txt(a.quoteDate).slice(0, 10)
  q.picture = extractYinhuiProductImage(buffer, '报价明细')
  return setEduPrices(q)
}

function readLegacy(q: EduQuote, buffer: ArrayBuffer, names: string[]) {
  const source = parseXlsxWorkbook(buffer, {
    sheetNames: ['BOM', '总表'],
    valuesOnly: true,
    includeFormulas: true,
  }).sheets
  const bom = source.find((s) => s.name === 'BOM'),
    cover = source.find((s) => s.name === '总表')
  if (
    !bom ||
    !cover ||
    !isEduCustomer(txt(cell(cover, 'C7'))) ||
    !txt(cell(bom, 'A12')).includes('Resin Cost')
  )
    throw new Error('需要 EDU 配对明细或线上 P4 文件')
  const link = /^=?'((?:[^']|'')+)'!\$?D\$?\d+$/i.exec(
    bom.cellFormulas?.B12 ?? '',
  )
  const sheetName = link?.[1]?.replace(/''/g, "'")
  if (!sheetName || !names.includes(sheetName))
    throw new Error('BOM 胶料价格缺少对应内部明细')
  const s = parseXlsxWorkbook(buffer, {
    sheetNames: [sheetName],
    valuesOnly: true,
  }).sheets[0]!
  const first = indexOf(s.rows, (r) => r[3] === '出厂价', '明细出厂价')
  const freight = indexOf(
    s.rows,
    (r) => r[1] === '运费' && r[2] === '运费',
    '明细运费',
  )
  const subtotal = freight + 1
  q.base = num(s.rows[subtotal]?.[3], '明细成本小计')
  q.internalFile = buffer
  q.internalSheet = sheetName
  q.routeCells = []
  for (let i = first + 1; i < freight; i++) {
    const r = s.rows[i]
    if (!r) continue
    const cat = txt(r[1])
    if (['料价', '电子', '啤工', '喷油工', '装配工'].includes(cat))
      q.costs.push(cost(cat, txt(r[2]), num(r[3], cat), 'D' + (i + 1)))
  }
  for (const [label, bucket] of [
    ['Outsourced material cost', 'outsourced'],
    ['Packaging material cost', 'packaging'],
  ] as const) {
    const matches = s.rows.flatMap((row, i) =>
      row.flatMap((v, j) => (txt(v).includes(label) ? [{ i, j }] : [])),
    )
    const { i, j } = only(matches, label)
    q.costs.push({
      label,
      bucket,
      review: false,
      amount: num(s.rows[i + 2]?.[j], label),
      sourceCell: columnIndexToName(j) + (i + 3),
    })
  }
  const priceRow =
    indexOf(s.rows, (r) => txt(r[2]).includes('汇率÷'), '汇率行') - 1
  q.routePrices = routes.map((route) => {
    const col = only(
      s.rows
        .slice(first, freight)
        .flatMap((row) =>
          row.flatMap((v, j) =>
            route.label.test(txt(v).replace(/\s/g, '')) ? [j] : [],
          ),
        ),
      route.moq + ' 运输路线',
    )
    q.routeCells!.push(columnIndexToName(col) + (priceRow + 1))
    return num(s.rows[priceRow]?.[col], route.moq + ' 港币报价')
  })
  const fields: Record<string, string> = {
    item: 'B12',
    units: 'C12',
    color: 'E12',
    carton: 'F12',
    attn: 'C8',
    from: 'C9',
    rev: 'H8',
    weightNote: 'B17',
    packingNote: 'B18',
    freight: 'B19',
    payment: 'B20',
    material1: 'B23',
    price1: 'C23',
    material2: 'B24',
    price2: 'C24',
  }
  for (const [key, ref] of Object.entries(fields))
    q.fields[key] = txt(cell(cover, ref))
  q.fields.packing = txt(cell(bom, 'B5'))
  q.fields.description = txt(cell(bom, 'B4'))
  q.cbm = num(cell(cover, 'D12'), '外箱 CBM')
  const serial = num(cell(cover, 'H7'), '总表日期')
  q.date = new Date(Date.UTC(1899, 11, 30) + serial * 86400000)
    .toISOString()
    .slice(0, 10)
  const supplyNotes = [txt(cell(cover, 'F17')), txt(cell(bom, 'B43'))]
  const supplyHeading = /^EDU\s*客供以下物料\s*[：:]/i
  q.supplied = supplyNotes.some((note) => supplyHeading.test(note))
  q.fields.supply = q.supplied
    ? [...new Set(supplyNotes.map((note) => note.replace(supplyHeading, '').trim()).filter(Boolean))].join('\n')
    : txt(cell(cover, 'B26'))
  const pics = eduLegacyPictures(buffer)
  q.picture = pics.product
  q.supplyPicture = pics.supplies
  if (
    Math.abs(Object.values(eduTotals(q)).reduce((a, b) => a + b, 0) - q.base) >
    0.00001
  )
    throw new Error('旧表 BOM 汇总与明细出厂小计不符，请核对分类')
}
