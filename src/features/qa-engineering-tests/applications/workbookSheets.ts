import { strFromU8, strToU8, unzipSync, zipSync, type Unzipped } from 'fflate'

export type XmlRuntime = Pick<typeof globalThis, 'DOMParser' | 'XMLSerializer'>
const relNs = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
const contentTypes = '[Content_Types].xml'
const workbook = 'xl/workbook.xml'
const relationships = 'xl/_rels/workbook.xml.rels'
const stylesPath = 'xl/styles.xml'
const props = 'docProps/app.xml'
const sheetPath = (n: number) => 'xl/worksheets/sheet' + n + '.xml'

export function append(parent: Element, name: string, attrs: Record<string, string> = {}) {
  const node = parent.ownerDocument.createElementNS(parent.namespaceURI, name)
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value)
  parent.append(node)
  return node
}

// Compose only the bundled QA templates. The application owns sheet 1, its print
// range and all of its controls. No file supplied by a user goes through this path.
export function applicationBook(parts: Unzipped, runtime: XmlRuntime) {
  const parser = new runtime.DOMParser()
  const serializer = new runtime.XMLSerializer()
  const read = (source: Unzipped, path: string) => {
    const doc = parser.parseFromString(strFromU8(source[path]!), 'application/xml')
    if (doc.querySelector('parsererror')) throw new Error('工作表模板格式有误。')
    return doc
  }
  const write = (path: string, doc: Document) => { parts[path] = strToU8(serializer.serializeToString(doc)) }
  const book = read(parts, workbook)
  const rels = read(parts, relationships)
  const types = read(parts, contentTypes)
  const styles = read(parts, stylesPath)
  const sheets = book.querySelector('sheets')!
  const names = book.querySelector('definedNames')!
  const cover = read(parts, sheetPath(1))
  const title = cover.querySelector('c[r="A3"]')!
  title.setAttribute('t', 'inlineStr')
  title.replaceChildren()
  append(append(title, 'is', {}), 't', {}).textContent = 'QA 测试申请单    Q.A Test Report'
  const view = cover.querySelector('sheetView')!
  view.setAttribute('zoomScale', '100')
  view.setAttribute('tabSelected', '1')

  function addSheet(name: string, sheet: Document) {
    const id = String(sheets.children.length + 1)
    const path = sheetPath(Number(id))
    const entry = append(sheets, 'sheet', { name, sheetId: id })
    entry.setAttributeNS(relNs, 'r:id', 'rId' + id)
    append(rels.documentElement, 'Relationship', { Id: 'rId' + id, Type: relNs + '/worksheet', Target: path.slice(3) })
    append(types.documentElement, 'Override', {
      PartName: '/' + path, ContentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml',
    })
    sheet.querySelector('sheetView')?.removeAttribute('tabSelected')
    write(path, sheet)
  }

  // The blank request template has a sample customer in the string table.
  // After the cover is filled, keep only strings the actual sheet still uses.
  function compactCoverStrings() {
    const key = 'xl/sharedStrings.xml'
    const strings = read(parts, key)
    const cells = cover.querySelectorAll('c[t="s"] v')
    const used = new Set(Array.from(cells, node => Number(node.textContent)))
    const indexes = new Map<number, number>()
    const items = strings.querySelectorAll('si')
    const heading = items[Number(cover.querySelector('c[r="A1"] v')!.textContent)]!.querySelector('t')!
    // The WPS template ends the two-line heading with a spare line break.
    heading.textContent = heading.textContent.trimEnd()
    items.forEach((item, i) => {
      if (used.has(i)) indexes.set(i, indexes.size)
      else item.remove()
    })
    for (const cell of cells) cell.textContent = String(indexes.get(Number(cell.textContent)))
    strings.documentElement.setAttribute('count', String(cells.length))
    strings.documentElement.setAttribute('uniqueCount', String(indexes.size))
    write(key, strings)
    return heading.textContent
  }

  function finish() {
    const info = read(parts, props)
    const titles = info.getElementsByTagNameNS('*', 'TitlesOfParts')[0]!.firstElementChild!
    const title = titles.firstElementChild!
    const count = String(sheets.children.length)
    titles.setAttribute('size', count)
    info.getElementsByTagNameNS('*', 'i4')[0]!.textContent = count
    for (const entry of Array.from(sheets.children).slice(1)) {
      const node = title.cloneNode() as Element
      node.textContent = entry.getAttribute('name')
      titles.append(node)
    }
    write(props, info)
    write(sheetPath(1), cover)
    write(workbook, book)
    write(relationships, rels)
    write(contentTypes, types)
    write(stylesPath, styles)
    return zipSync(parts)
  }

  function addReport(bytes: Uint8Array, salt: boolean) {
    const source = unzipSync(bytes)
    const original = read(source, workbook)
    const originalTypes = read(source, contentTypes)
    const strings = read(source, 'xl/sharedStrings.xml').querySelectorAll('si')
    const offset = mergeStyles(styles, read(source, stylesPath))
    // EP and paper already have a shorter request on sheet 1. Salt stores
    // both printed pages, its own controls and a drawing on one worksheet.
    const shift = salt ? 1 : 0
    for (const name of original.querySelectorAll('definedName')) {
      const index = name.getAttribute('localSheetId')
      if (!salt && index === '0') continue
      if (index !== null) name.setAttribute('localSheetId', String(Number(index) + shift))
      names.append(name)
    }
    const copy = (from: string, to = from) => {
      parts[to] = source[from]!
      const type = originalTypes.querySelector('[PartName="/' + from + '"]')
      if (type) append(types.documentElement, 'Override', { PartName: '/' + to, ContentType: type.getAttribute('ContentType')! })
    }
    if (salt) {
      append(names, 'definedName', { name: '_RR_SaltReport01', hidden: '1' }).textContent = '"01"'
      types.documentElement.prepend(originalTypes.querySelector('Default[Extension="vml"]')!)
      for (const key of Object.keys(source)) if (/^xl\/ctrlProps\/.+\.xml$/.test(key)) copy(key)
      copy('xl/drawings/vmlDrawing1.vml')
    }
    for (const [i, entry] of Array.from(original.querySelectorAll('sheet')).entries()) {
      if (!salt && i === 0) continue
      const from = i + 1
      const to = from + shift
      const sheet = read(source, sheetPath(from))
      for (const cell of sheet.querySelectorAll('c[t="s"]')) {
        const inline = sheet.createElementNS(cell.namespaceURI, 'is')
        const text = strings[Number(cell.textContent)]!
        for (const child of text.children) inline.append(child.cloneNode(true))
        cell.setAttribute('t', 'inlineStr')
        cell.replaceChildren(inline)
      }
      if (salt) linkSaltSample(sheet)
      for (const node of sheet.querySelectorAll('c, row[s], col[style]')) {
        const key = node.localName === 'col' ? 'style' : 's'
        node.setAttribute(key, String(Number(node.getAttribute(key)) + offset))
      }
      addSheet(entry.getAttribute('name')!, sheet)
      const sheetRels = read(source, 'xl/worksheets/_rels/sheet' + from + '.xml.rels')
      sheetRels.querySelector('[Type$="/drawing"]')!.setAttribute('Target', '../drawings/drawing' + to + '.xml')
      write('xl/worksheets/_rels/sheet' + to + '.xml.rels', sheetRels)
      copy('xl/drawings/drawing' + from + '.xml', 'xl/drawings/drawing' + to + '.xml')
      if (salt) continue
      // The appendix and cover can both use image48 and jdecontrol48.
      const drawingPath = 'xl/drawings/_rels/drawing' + from + '.xml.rels'
      const drawingRels = read(source, drawingPath)
      for (const link of drawingRels.documentElement.children) {
        const target = link.getAttribute('Target')!
        const dest = target.replace(/\/(\w+\.\w+)$/, '/report-$1')
        copy('xl/' + target.slice(3), 'xl/' + dest.slice(3))
        link.setAttribute('Target', dest)
      }
      write(drawingPath, drawingRels)
    }
  }
  return { addSheet, addReport, styles, cover, names, compactCoverStrings, finish }
}

// Keep the two original printed salt pages in sync with edits on the request.
// The cached text also lets non-calculating readers display the initial values.
function linkSaltSample(sheet: Document) {
  const links = {
    A6: 'B6', C6: 'E6', H6: 'H6', M8: 'K8', A8: 'B8', A10: 'B10',
    C8: 'E8', L34: 'E8', D52: 'E8',
  }
  const labels: Record<string, string> = { A6: '产品名称:', A8: '交办日期:', A10: '样办描述:' }
  for (const [address, ref] of Object.entries(links)) {
    const cell = sheet.querySelector('c[r="' + address + '"]')!
    const cached = cell.textContent
    const source = "'首页'!" + ref
    const value = address === 'A8' ? 'TEXT(' + source + ',"yyyy.mm.dd")' : source
    const label = labels[address] ?? ''
    cell.replaceChildren()
    cell.setAttribute('t', 'str')
    append(cell, 'f', {}).textContent = 'IF(' + source + '="","' + label + '",' + (label ? '"' + label + ' "&' : '') + value + ')'
    append(cell, 'v', {}).textContent = cached
  }
}

// All four source templates share built-in formats 41–44 and named styles
// with the application. Only the EP appendices add custom PCS/CTN formats.
function mergeStyles(styles: Document, original: Document) {
  function merge(name: string) {
    const target = styles.querySelector(name)!
    const start = target.children.length
    for (const node of Array.from(original.querySelector(name)!.children)) {
      if (name === 'numFmts' && Number(node.getAttribute('numFmtId')) < 164) continue
      target.append(node)
    }
    target.setAttribute('count', String(target.children.length))
    return start
  }
  merge('numFmts')
  for (const kind of ['font', 'fill', 'border']) {
    const offset = merge(kind + 's')
    const key = kind + 'Id'
    for (const format of original.querySelectorAll('cellXfs > xf')) {
      format.setAttribute(key, String(offset + Number(format.getAttribute(key))))
    }
  }
  return merge('cellXfs')
}
