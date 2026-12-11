import { strFromU8, strToU8, unzipSync, zipSync } from 'fflate'
import { CUBIC_FEET_PER_CBM, shippingNumber } from './shipmentNumbers'
import { mappingDimensionFields, type CodeRow } from './shippingCodeMappings'

const spreadsheet = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
const worksheetPart = 'xl/worksheets/sheet1.xml'
const mimeType = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

function readText(value?: string) {
  const text = value?.trim()
  return !text || text === '-' || text === '—' ? null : text
}

function readNumber(value?: string) {
  const text = readText(value)
  return shippingNumber(text) ?? text
}

function escapeXml(value: string) {
  return value.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFE\uFFFF]/g, '')
    .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')
}

function layoutAttributes(element: Element) {
  return Array.from(element.attributes)
    .filter(attribute => attribute.name !== 'r' && attribute.name !== 't')
    .map(attribute => ` ${attribute.name}="${escapeXml(attribute.value)}"`).join('')
}

function readRowLayout(row: Element) {
  const number = Number(row.getAttribute('r'))
  const prefix = row.prefix ? `${row.prefix}:` : ''
  const rowReferences = new RegExp(`\\b([A-Z]+)${number}\\b`, 'g')
  const cells = Array.from(row.children, cell => ({
    column: cell.getAttribute('r')?.replace(/\d+$/, ''),
    attrs: layoutAttributes(cell),
    formula: cell.getElementsByTagNameNS(spreadsheet, 'f')[0]?.textContent,
  }))
  return { number, prefix, rowReferences, cells, attrs: layoutAttributes(row) }
}

function rowValues(row: CodeRow) {
  const inches = mappingDimensionFields.map(({ key, rawKey, inchAllowance }) => {
    const raw = shippingNumber(row[rawKey])
    if (raw !== null && raw > 0) return raw
    const saved = shippingNumber(row[key])
    const converted = saved === null ? 0 : saved / 2.54 - inchAllowance
    return converted > 0 ? converted : null
  })
  const centimeters = inches.map((inch, index) => {
    if (inch === null) return null
    const cm = (inch + mappingDimensionFields[index]!.inchAllowance) * 2.54
    return Number.isFinite(cm) ? cm : null
  })
  const cbm = [...centimeters].reverse().reduce<number>((total, size) => total * (size ?? 0), 1) / 1_000_000
  const cuft = cbm * CUBIC_FEET_PER_CBM
  return [
    row.code, readNumber(row.cartons), readNumber(row.perCarton?.replace(/\s*个$/, '')), readText(row.name),
    ...inches, Number.isFinite(cuft) && cuft > 0 ? cuft : null, readNumber(row.gross), readNumber(row.net),
    ...centimeters, Number.isFinite(cbm) && cbm > 0 ? cbm : null, readText(row.category),
    readText(row.source), readText(row.country), readText(row.customer), readText(row.note),
  ]
}

function renderDataRow(layout: ReturnType<typeof readRowLayout>, row: CodeRow, number: number) {
  const values = rowValues(row)
  const { prefix, cells, attrs, rowReferences } = layout
  let xml = `<${prefix}row r="${number}"${attrs}>`
  for (const [index, cell] of cells.entries()) {
    const value = values[index]
    const opening = `<${prefix}c r="${cell.column}${number}"${cell.attrs}`
    if (cell.formula) {
      const formula = cell.formula.replace(rowReferences, (_, column) => `${column}${number}`)
      const result = value == null ? '' : `<${prefix}v>${value}</${prefix}v>`
      xml += `${opening} t="${value == null ? 'str' : 'n'}"><${prefix}f>${escapeXml(formula)}</${prefix}f>${result}</${prefix}c>`
    } else if (typeof value === 'number') {
      xml += `${opening} t="n"><${prefix}v>${value}</${prefix}v></${prefix}c>`
    } else if (value != null) {
      xml += `${opening} t="inlineStr"><${prefix}is><${prefix}t>${escapeXml(value)}</${prefix}t></${prefix}is></${prefix}c>`
    } else {
      xml += `${opening}/>`
    }
  }
  return `${xml}</${prefix}row>`
}

export function createCodeMappingWorkbook(template: Uint8Array, rows: readonly CodeRow[]) {
  const files = unzipSync(template)
  const worksheet = files[worksheetPart]
  if (!worksheet) throw new Error('下载模板缺少货号映射工作表')

  const document = new DOMParser().parseFromString(strFromU8(worksheet), 'application/xml')
  const data = document.getElementsByTagNameNS(spreadsheet, 'sheetData')[0]
  const filter = document.getElementsByTagNameNS(spreadsheet, 'autoFilter')[0]
  const templateRows = Array.from(data?.children ?? []).slice(3, -1)
  const model = templateRows[0]
  const lastRow = data?.lastElementChild
  if (!data || !model || !filter || !lastRow) throw new Error('下载模板缺少明细行或筛选区域')
  const layouts = templateRows.map(readRowLayout)
  const firstLayout = layouts[0]!
  const finalNumber = firstLayout.number + rows.length - 1
  if (finalNumber + 1 > 1_048_576) throw new Error('记录超出单张 Excel 工作表的行数限制，请缩小筛选范围')

  // Expand the template rows as XML to keep full-history exports out of the DOM.
  const marker = document.createComment('code-mapping-data-rows')
  data.insertBefore(marker, model)
  for (const row of templateRows.slice(0, rows.length)) row.remove()
  const contents = rows.map((row, index) => renderDataRow(layouts[index] ?? firstLayout, row, firstLayout.number + index))

  if (rows.length > templateRows.length) {
    lastRow.setAttribute('r', String(finalNumber + 1))
    for (const cell of lastRow.children) {
      cell.setAttribute('r', cell.getAttribute('r')!.replace(/\d+$/, String(finalNumber + 1)))
    }
    filter.setAttribute('ref', filter.getAttribute('ref')!.replace(/\d+$/, String(finalNumber)))
    const dimension = document.getElementsByTagNameNS(spreadsheet, 'dimension')[0]
    if (dimension) dimension.setAttribute('ref', dimension.getAttribute('ref')!.replace(/\d+$/, String(finalNumber + 1)))
  }
  const xml = new XMLSerializer().serializeToString(document)
  files[worksheetPart] = strToU8(xml.replace('<!--code-mapping-data-rows-->', () => contents.join('')))
  return new Blob([zipSync(files, { level: 3 })], { type: mimeType })
}
