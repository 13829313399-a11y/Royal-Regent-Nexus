import { strFromU8, strToU8, unzipSync } from 'fflate'
import type { YinhuiProductImage } from './yinhuiTemplate'

export const relNs =
  'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
export const xmlDoc = (bytes: Uint8Array) =>
  new DOMParser().parseFromString(strFromU8(bytes), 'application/xml')
export const bytesOf = (doc: Document) =>
  strToU8(new XMLSerializer().serializeToString(doc))
export const elements = (root: Document | Element, name: string) =>
  Array.from(root.getElementsByTagNameNS('*', name))
type Package = Record<string, Uint8Array>

function related(zip: Package, part: string, id: string | null, type: string) {
  if (!id) return ''
  const slash = part.lastIndexOf('/') + 1
  const dir = part.slice(0, slash)
  const bytes = zip[dir + '_rels/' + part.slice(slash) + '.rels']
  if (!bytes) return ''
  const target = elements(xmlDoc(bytes), 'Relationship')
    .find(
      (r) =>
        r.getAttribute('Id') === id &&
        r.getAttribute('Type') === relNs + '/' + type &&
        r.getAttribute('TargetMode') !== 'External',
    )
    ?.getAttribute('Target')
  if (!target) return ''
  return new URL(target, 'https://workbook.invalid/' + part).pathname.slice(1)
}

export function eduLegacyPictures(buffer: ArrayBuffer) {
  const zip = unzipSync(new Uint8Array(buffer))
  const pictures: {
    product?: YinhuiProductImage
    supplies?: YinhuiProductImage
  } = {}
  const book = 'xl/workbook.xml'
  const sheet = elements(xmlDoc(zip[book]!), 'sheet').find(
    (e) => e.getAttribute('name') === '总表',
  )
  const part = related(
    zip,
    book,
    sheet?.getAttributeNS(relNs, 'id') ?? null,
    'worksheet',
  )
  if (!zip[part]) return pictures
  const draw = elements(xmlDoc(zip[part]!), 'drawing')[0]
  const drawing = related(
    zip,
    part,
    draw?.getAttributeNS(relNs, 'id') ?? null,
    'drawing',
  )
  if (!zip[drawing]) return pictures
  for (const anchor of Array.from(
    xmlDoc(zip[drawing]!).documentElement.children,
  )) {
    const start = elements(anchor, 'from')[0],
      blip = elements(anchor, 'blip')[0]
    if (!start || !blip) continue
    const col = Number(elements(start, 'col')[0]?.textContent),
      row = Number(elements(start, 'row')[0]?.textContent)
    const slot =
      col === 6 && (row === 10 || row === 11)
        ? 'product'
        : col === 4 && row === 17
          ? 'supplies'
          : undefined
    if (!slot) continue
    const path = related(
      zip,
      drawing,
      blip.getAttributeNS(relNs, 'embed'),
      'image',
    )
    const data = zip[path]
    if (!data) throw new Error('EDU 图片缺少数据')
    const extension =
      data[0] === 137 && data[1] === 80
        ? 'png'
        : data[0] === 255 && data[1] === 216
          ? 'jpg'
          : null
    if (!extension) throw new Error('EDU 客表图片须为 PNG 或 JPEG')
    pictures[slot] = { bytes: data, extension }
  }
  return pictures
}

// The trusted blank templates retain both original drawing geometries. Only the
// chosen product and customer-supplied pictures are placed into these slots.
export function fillEduPictures(
  zip: Package,
  product?: YinhuiProductImage,
  supplies?: YinhuiProductImage,
) {
  const types = xmlDoc(zip['[Content_Types].xml']!)
  for (const n of [1, 2]) {
    const path = 'xl/drawings/drawing' + n + '.xml'
    const relPath = 'xl/drawings/_rels/drawing' + n + '.xml.rels'
    const doc = xmlDoc(zip[path]!),
      rels = xmlDoc(zip[relPath]!)
    for (const anchor of Array.from(doc.documentElement.children)) {
      const blip = elements(anchor, 'blip')[0]
      if (!blip) continue
      const id = blip.getAttributeNS(relNs, 'embed')
      const rel = elements(rels, 'Relationship').find(
        (r) => r.getAttribute('Id') === id,
      )!
      const img = id === 'rId1' ? product : supplies
      if (!img) {
        anchor.remove()
        rel.remove()
        continue
      }
      const name = (id === 'rId1' ? 'product.' : 'supplies.') + img.extension
      zip['xl/media/' + name] = new Uint8Array(img.bytes)
      rel.setAttribute('Target', '../media/' + name)
      if (
        !elements(types, 'Default').some(
          (e) => e.getAttribute('Extension') === img.extension,
        )
      ) {
        const el = types.createElementNS(
          types.documentElement.namespaceURI,
          'Default',
        )
        el.setAttribute('Extension', img.extension)
        el.setAttribute(
          'ContentType',
          img.extension === 'jpg' ? 'image/jpeg' : 'image/png',
        )
        types.documentElement.appendChild(el)
      }
    }
    zip[path] = bytesOf(doc)
    zip[relPath] = bytesOf(rels)
  }
  delete zip['xl/media/blank.png']
  zip['[Content_Types].xml'] = bytesOf(types)
}
