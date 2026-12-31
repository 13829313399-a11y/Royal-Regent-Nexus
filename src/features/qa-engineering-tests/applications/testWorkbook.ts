import { strFromU8, strToU8, type Unzipped } from 'fflate'
import checkedIcon from './item-checked.png?inline'
import uncheckedIcon from './item-unchecked.png?inline'
import { extraRows, shiftedRef, testRows, type TestPlan } from './application'

const relNS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
const emu = 9525
const rowHeight = 28 * emu
export const planRanges = ['_QA_Safety', '_QA_Reliability'] as const
export const drawingPath = 'xl/drawings/drawing1.xml'
export const relPath = 'xl/drawings/_rels/drawing1.xml.rels'
const configPath = (id: number) => 'xl/jdecontrols/jdecontrol' + id + '.xml'
const imagePath = (id: number) => 'xl/media/image' + id + '.png'
const first = (el: Element, tag: string) => el.getElementsByTagNameNS('*', tag)[0]!

// Extend the test grid before writing any values. Move the entire footer, including
// its merged cells, print area and the three WPS verdict controls.
function extendSheet(sheet: Document, book: Document, plan: TestPlan) {
  const extra = extraRows(plan)
  const names = book.querySelector('definedNames')!
  for (const [side, name] of planRanges.entries()) {
    const node = book.createElementNS(names.namespaceURI, 'definedName')
    const col = side ? 'G' : 'A'
    node.setAttribute('name', name)
    node.setAttribute('hidden', '1')
    node.textContent = '首页!$' + col + '$18:$' + col + '$' + (18 + plan[side]!.length)
    names.append(node)
  }
  if (!extra) return
  const print = names.querySelector('[name="_xlnm.Print_Area"]')!
  print.textContent = '首页!$A$1:$L$' + (51 + extra)
  sheet.querySelector('dimension')!.setAttribute('ref', 'A1:L' + (52 + extra))
  const footer = sheet.querySelector('row[r="45"]')!
  for (const row of sheet.querySelectorAll('sheetData row')) {
    const n = Number(row.getAttribute('r'))
    if (n < 45) continue
    row.setAttribute('r', String(n + extra))
    for (const c of row.children) c.setAttribute('r', shiftedRef(c.getAttribute('r')!, extra))
  }
  const merges = sheet.querySelector('mergeCells')!
  for (const merge of merges.children) {
    merge.setAttribute('ref', merge.getAttribute('ref')!.split(':').map(ref => shiftedRef(ref, extra)).join(':'))
  }
  const source = sheet.querySelector('row[r="19"]')!
  for (let i = 45; i < 45 + extra; i++) {
    const row = source.cloneNode(true) as Element
    row.setAttribute('r', String(i))
    for (const cell of row.children) cell.setAttribute('r', cell.getAttribute('r')![0]! + i)
    footer.before(row)
    for (const [from, to] of [['A', 'D'], ['G', 'J']] as const) {
      const merge = sheet.createElementNS(merges.namespaceURI, 'mergeCell')
      merge.setAttribute('ref', from + i + ':' + to + i)
      merges.append(merge)
    }
  }
  merges.setAttribute('count', String(merges.children.length))
}

function moveControl(anchor: Element, config: Document, delta: number) {
  for (const n of anchor.getElementsByTagNameNS('*', 'row')) n.textContent = String(Number(n.textContent) + delta)
  const off = first(anchor, 'off')
  const top = Number(off.getAttribute('y')) + rowHeight * delta
  off.setAttribute('y', String(top))
  config.querySelector('top')!.textContent = String(top)
}

export function applyTestPlan(parts: Unzipped, sheet: Document, plan: TestPlan, checked: Set<number>,
  runtime: Pick<typeof globalThis, 'DOMParser' | 'XMLSerializer'>) {
  const parser = new runtime.DOMParser()
  const writer = new runtime.XMLSerializer()
  const read = (path: string) => parser.parseFromString(strFromU8(parts[path]!), 'application/xml')
  const write = (path: string, doc: Document) => { parts[path] = strToU8(writer.serializeToString(doc)) }
  const book = read('xl/workbook.xml')
  extendSheet(sheet, book, plan)
  write('xl/workbook.xml', book)
  const drawing = read(drawingPath)
  const rels = read(relPath)
  const types = read('[Content_Types].xml')
  const anchors = new Map<number, Element>()
  for (const anchor of drawing.documentElement.children) {
    const rel = first(anchor, 'jdecontrolRef')?.getAttributeNS(relNS, 'id')
    if (rel) anchors.set(Number(rel.slice(3)) / 2, anchor)
  }
  const relation = (n: number) => rels.querySelector('[Id="rId' + n + '"]')!
  const override = (id: number) => types.querySelector('[PartName="/' + configPath(id) + '"]')!
  const tests = testRows(plan).flat()
  // Leave room for the checkbox at the start of a user-named cell. Reuse the
  // template's two border styles and keep long names within the merged cell.
  const styles = read('xl/styles.xml')
  const formats = styles.querySelector('cellXfs')!
  const nameStyles = [116, 117].map(index => {
    const style = formats.children[index]!.cloneNode(true) as Element
    const alignment = style.querySelector('alignment')!
    alignment.setAttribute('horizontal', 'left')
    alignment.setAttribute('indent', '2')
    alignment.setAttribute('shrinkToFit', '1')
    formats.append(style)
    return String(formats.children.length - 1)
  })
  formats.setAttribute('count', String(formats.children.length))
  write('xl/styles.xml', styles)
  // Use the original A19/G19 controls as geometry donors before removing any originals.
  for (const test of tests) {
    if (test.other) sheet.querySelector('c[r="' + test.titleRef + '"]')!.setAttribute('s', test.side ? '131' : '127')
    if (!test.custom) continue
    const { id, side, row } = test
    sheet.querySelector('c[r="' + test.titleRef + '"]')!.setAttribute('s', nameStyles[side]!)
    const sourceId = side ? 29 : 57
    const anchor = anchors.get(sourceId)!.cloneNode(true) as Element
    const config = read(configPath(sourceId))
    const name = 'QAItem' + id
    first(anchor, 'cNvPr').setAttribute('id', String(1000 + id))
    first(anchor, 'cNvPr').setAttribute('name', name)
    first(anchor, 'jdecontrolRef').setAttributeNS(relNS, 'r:id', 'rId' + (id * 2))
    first(anchor, 'blip').setAttributeNS(relNS, 'r:embed', 'rId' + (id * 2 - 1))
    // A checkbox-only control leaves the merged cell available for the new name.
    const to = first(anchor, 'to')
    first(to, 'col').textContent = side ? '6' : '0'
    first(to, 'colOff').textContent = String(23 * emu)
    first(anchor, 'ext').setAttribute('cx', String(20 * emu))
    config.querySelector('name')!.textContent = name
    config.querySelector('caption')!.textContent = ''
    config.querySelector('width')!.textContent = String(20 * emu)
    config.querySelector('value')!.textContent = String(checked.has(id))
    moveControl(anchor, config, row - 19)
    drawing.documentElement.append(anchor)
    write(configPath(id), config)
    const icon = checked.has(id) ? checkedIcon : uncheckedIcon
    parts[imagePath(id)] = Uint8Array.from(atob(icon.split(',')[1]!), c => c.charCodeAt(0))
    for (const [n, path] of [[0, configPath(id)], [1, imagePath(id)]] as const) {
      const link = relation(sourceId * 2 - n).cloneNode(true) as Element
      link.setAttribute('Id', 'rId' + (id * 2 - n))
      link.setAttribute('Target', '../' + path.slice(3))
      rels.documentElement.append(link)
    }
    const type = override(sourceId).cloneNode(true) as Element
    type.setAttribute('PartName', '/' + configPath(id))
    types.documentElement.append(type)
  }
  const positions = new Map(tests.map(test => [test.id, test.row]))
  for (const [id, anchor] of anchors) {
    if (id <= 10) continue
    const verdict = id >= 13 && id <= 15
    const target = positions.get(id)
    if (!target && !verdict) {
      anchor.remove()
      relation(id * 2).remove()
      relation(id * 2 - 1).remove()
      override(id).remove()
      delete parts[configPath(id)]
      delete parts[imagePath(id)]
      continue
    }
    const delta = verdict ? extraRows(plan) : target! - Number(first(anchor, 'row').textContent) - 1
    if (!delta) continue
    const config = read(configPath(id))
    moveControl(anchor, config, delta)
    write(configPath(id), config)
  }
  write(drawingPath, drawing)
  write(relPath, rels)
  write('[Content_Types].xml', types)
}
