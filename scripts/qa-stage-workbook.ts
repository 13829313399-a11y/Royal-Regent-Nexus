/// <reference lib="dom" />
import { posix } from 'node:path'
import { strFromU8, strToU8, unzipSync, zipSync, type Unzipped } from 'fflate'
import type { QaEngineeringTestStage } from '../src/features/qa-engineering-tests/types'

const relNs = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
type XmlTools = Pick<typeof globalThis, 'DOMParser' | 'XMLSerializer'>
const elements = (root: Document | Element, name: string) => Array.from(root.getElementsByTagNameNS('*', name))

/** Follow the saved workbook's relationships: WPS may renumber its drawings and pictures. */
export function readStageWorkbook(source: Uint8Array, dom: XmlTools, allowSpecialReports = false) {
  let expanded = 0
  const parts = unzipSync(source, { filter(entry) {
    expanded += entry.originalSize
    if (expanded > 256 * 1024 * 1024) throw new Error('工作簿解压后过大')
    return true
  } })
  function xml(path: string) {
    if (!parts[path]) throw new Error('缺少工作簿部件')
    return new dom.DOMParser().parseFromString(strFromU8(parts[path]!), 'application/xml')
  }
  function relations(part: string) {
    const directory = posix.dirname(part)
    const doc = xml(posix.join(directory, '_rels', posix.basename(part) + '.rels'))
    const targets = new Map(elements(doc, 'Relationship').filter(el => el.getAttribute('TargetMode') !== 'External')
      .map(el => {
        const target = el.getAttribute('Target') || ''
        return [el.getAttribute('Id'), posix.normalize(target.startsWith('/') ? target.slice(1) : posix.join(directory, target))]
      }))
    return (el: Element, attr = 'id') => targets.get(el.getAttributeNS(relNs, attr)) || ''
  }
  const book = 'xl/workbook.xml'
  const sheetPath = relations(book)
  const workbook = xml(book)
  const sheets = elements(workbook, 'sheet')
  function sheet(name: string) {
    const entry = sheets.find(el => el.getAttribute('name') === name)
    if (!entry) throw new Error('请选择 01 或 02 全面测试工作簿')
    return sheetPath(entry)
  }
  const strings = parts['xl/sharedStrings.xml'] ? elements(xml('xl/sharedStrings.xml'), 'si') : []
  function cell(doc: Document, address: string) {
    const c = doc.querySelector(`c[r="${address}"]`)
    if (!c) return ''
    if (c.getAttribute('t') === 's') return strings[Number(c.textContent)]?.textContent?.trim() || ''
    return (elements(c, 'v')[0]?.textContent ?? c.textContent ?? '').trim()
  }
  const saltSheet = sheets.find(s => s.getAttribute('name')?.trim() === '测试报告首页')
  if (saltSheet && allowSpecialReports) {
    const page = xml(sheetPath(saltSheet))
    if (cell(page, 'A52') !== '盐雾') throw new Error('请选择盐雾 01 或 EP 全面测试报告。')
    const request = elements(workbook, 'definedName').some(n => n.getAttribute('name') === '_RR_SaltReport01')
      ? xml(sheet('首页')) : undefined
    return {
      kind: 'salt-spray' as const, stage: 'EP' as const, format: '01' as const,
      name: request ? cell(request, 'B6') : cell(page, 'A6').replace(/^产品名称\s*[:：]\s*/, ''),
      sku: request ? cell(request, 'E6') : cell(page, 'C6'), customer: cell(request ?? page, 'H6'),
      quantity: request ? cell(request, 'E8') : cell(page, 'C8'), source: request ? cell(request, 'K8') : cell(page, 'M8'),
      copy() { throw new Error('盐雾测试报告无阶段转换。') },
    }
  }
  const coverPath = sheet('首页')
  const cover = xml(coverPath)
  const appendix = xml(sheet('附页'))
  const markedPaper = elements(workbook, 'definedName').some(n => n.getAttribute('name') === '_RR_PaperReport01')
  if (markedPaper || (sheets.length === 2 && cell(appendix, 'A15') === '跌落' && cell(appendix, 'A20') === '老化测试')) {
    if (!allowSpecialReports) throw new Error('水溶模胶纸老化/跌落报告不支持阶段转换。')
    return {
      kind: 'paper' as const, stage: 'EP' as const, format: '01' as const,
      name: cell(cover, 'B6'), sku: cell(cover, 'E6'), customer: cell(cover, 'H6'),
      quantity: cell(cover, 'E8'), source: cell(cover, 'K8'),
      copy() { throw new Error('水溶模胶纸老化/跌落报告不支持阶段转换。') },
    }
  }
  const drawingRef = elements(cover, 'drawing')[0]
  if (!drawingRef) throw new Error('缺少首页阶段选项')
  const drawing = relations(coverPath)(drawingRef)
  const targetOf = relations(drawing)
  const stages = ['EP', 'FEP', 'PP', 'PS', '其它']
  const controls = new Map<string, { path: string; media: string; doc: Document; value: Element }>()
  for (const pic of elements(xml(drawing), 'pic')) {
    const ref = elements(pic, 'jdecontrolRef')[0]
    const blip = elements(pic, 'blip')[0]
    if (!ref || !blip) continue
    const path = targetOf(ref)
    const doc = xml(path)
    const caption = elements(doc, 'caption')[0]?.textContent?.trim() || ''
    const name = elements(doc, 'name')[0]?.textContent
    if (!stages.includes(caption) || (caption === '其它' && name !== 'CheckBox5')) continue
    const value = elements(doc, 'value')[0]
    const media = targetOf(blip, 'embed')
    if (!value || !parts[media] || controls.has(caption)) throw new Error('无法识别首页阶段选项')
    controls.set(caption, { path, media, doc, value })
  }
  if (controls.size !== stages.length) throw new Error('请选择含完整阶段选项的 01 或 02 工作簿')
  const checked = [...controls].filter(([, c]) => c.value.textContent === 'true')
  const stage = checked.length === 1 ? checked[0]![0] : ''
  if (stage !== 'EP' && stage !== 'FEP' && stage !== 'PP') throw new Error('请先在 WPS 首页勾选一个 EP、FEP 或 PP 阶段并保存')
  const format = /玩法/.test(cell(appendix, 'A27')) || /RX/i.test(cell(appendix, 'A15')) ? '02' as const : '01' as const
  return {
    stage: stage as QaEngineeringTestStage, format, name: cell(cover, 'B6'), sku: cell(cover, 'E6'), customer: cell(cover, 'H6'),
    quantity: cell(cover, 'E8'), source: cell(cover, 'K8'),
    copy(target: QaEngineeringTestStage, template: Unzipped, variants: Unzipped) {
      const output = { ...parts }
      // WPS remembers the last viewed tab. A stage copy opens on its request,
      // even if the source was saved with its appendix or force diagram selected.
      const index = sheets.findIndex(entry => sheetPath(entry) === coverPath)
      const view = elements(workbook, 'workbookView')[0]
      if (view && (Number(view.getAttribute('activeTab')) !== index || Number(view.getAttribute('firstSheet')) > index)) {
        const updated = workbook.cloneNode(true) as Document
        const active = elements(updated, 'workbookView')[0]!
        active.setAttribute('activeTab', String(index))
        active.setAttribute('firstSheet', String(index))
        output[book] = strToU8(new dom.XMLSerializer().serializeToString(updated))
        for (const entry of sheets) {
          const path = sheetPath(entry)
          const page = xml(path)
          const pageView = elements(page, 'sheetView')[0]
          if (!pageView || (path !== coverPath && !pageView.hasAttribute('tabSelected'))) continue
          if (path === coverPath) pageView.setAttribute('tabSelected', '1')
          else pageView.removeAttribute('tabSelected')
          output[path] = strToU8(new dom.XMLSerializer().serializeToString(page))
        }
      }
      for (const [i, label] of stages.entries()) {
        const c = controls.get(label)!
        const selected = label === target
        if (c.value.textContent === String(selected)) continue
        const control = c.doc.cloneNode(true) as Document
        elements(control, 'value')[0]!.textContent = String(selected)
        output[c.path] = strToU8(new dom.XMLSerializer().serializeToString(control))
        const img = (selected === (i === 0) ? template : variants)[`xl/media/image${i + 1}.png`]
        if (!img) throw new Error('缺少阶段勾选图')
        output[c.media] = img
      }
      return Buffer.from(zipSync(output))
    },
  }
}
