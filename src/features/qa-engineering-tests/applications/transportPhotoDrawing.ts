import { strFromU8, strToU8, type Unzipped } from 'fflate'
import { drawingPath, relPath } from './testWorkbook'
import type { transportLayout } from './transportLayout'
import { photoBaseHeight, photoBox } from './photoPlacement'
import { validTransportPhotos } from './transportPhotos'
import { append, type XmlRuntime } from './workbookSheets'

const xdr = 'http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing'
const art = 'http://schemas.openxmlformats.org/drawingml/2006/main'
const rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
const emu = (pixels: number) => String(Math.round(pixels * 9525))

function marker(sizes: number[], distance: number) {
  let index = 0
  while (index + 1 < sizes.length && distance >= sizes[index]!) {
    distance -= sizes[index++]!
  }
  return { index, offset: emu(distance) }
}

// DrawingML rotates around the centre of the original rectangle. Its unrotated
// corner can sit in an earlier cell, or even above row 1 for a tall sideways photo.
function pictureAnchor(root: Element, columns: number[], rows: number[], left: number, top: number) {
  if (left < 0 || top < 0) {
    const anchor = append(root, 'xdr:absoluteAnchor')
    append(anchor, 'xdr:pos', { x: emu(left), y: emu(top) })
    return anchor
  }
  const x = marker(columns, left)
  const y = marker(rows, top)
  const anchor = append(root, 'xdr:oneCellAnchor')
  const from = append(anchor, 'xdr:from')
  append(from, 'xdr:col').textContent = String(x.index)
  append(from, 'xdr:colOff').textContent = x.offset
  append(from, 'xdr:row').textContent = String(y.index)
  append(from, 'xdr:rowOff').textContent = y.offset
  return anchor
}

// Add ordinary floating pictures to the cover drawing alongside the WPS controls.
// Use the actual tracks after split columns and the cover's variable row heights.
export function addTransportPhotos(parts: Unzipped, runtime: XmlRuntime, strips: ReturnType<typeof transportLayout>['strips'],
  widths: number[], rows: Element[]) {
  if (!strips.length) return
  if (!validTransportPhotos(strips.flatMap(strip => strip.photos))) throw new Error('请检查包装产品图。')
  const parser = new runtime.DOMParser()
  const drawing = parser.parseFromString(strFromU8(parts[drawingPath]!), 'application/xml')
  const rels = parser.parseFromString(strFromU8(parts[relPath]!), 'application/xml')
  let id = 0
  for (const node of drawing.getElementsByTagNameNS(xdr, 'cNvPr')) id = Math.max(id, Number(node.getAttribute('id')))
  const pixels = widths.map(width => Math.round(width * 7))
  const width = pixels.reduce((a, b) => a + b)
  const cover = Array<number>(12).fill(0)
  for (const col of rows[0]!.ownerDocument.querySelectorAll('cols > col')) {
    const start = Number(col.getAttribute('min')) - 1
    if (start < cover.length) cover.fill(Math.round(Number(col.getAttribute('width')) * 7), start, Number(col.getAttribute('max')))
  }
  const columns = [...cover, ...pixels]
  const reportLeft = cover.reduce((a, b) => a + b, 0)
  const heights = new Map(rows.map(row => [Number(row.getAttribute('r')), Number(row.getAttribute('ht')) * 4 / 3]))
  const lastRow = Math.max(...strips.map(strip => strip.row + strip.rows - 1))
  const rowPixels = Array.from({ length: lastRow }, (_, i) => heights.get(i + 1) || 28)
  for (const { row, rows: span, baseRows, indices, photos } of strips) {
    const stripTop = rowPixels.slice(0, row - 1).reduce((a, b) => a + b, 0)
    const lines = rowPixels.slice(row - 1, row - 1 + span)
    const height = lines.reduce((a, b) => a + b)
    const slot = width / photos.length
    for (const [i, photo] of photos.entries()) {
      const number = indices[i]! + 1
      const name = 'transport' + number + '.jpeg'
      const rid = 'rIdTransport' + number
      parts['xl/media/' + name] = Uint8Array.from(atob(photo.src.split(',')[1]!), char => char.charCodeAt(0))
      append(rels.documentElement, 'Relationship', { Id: rid, Type: rel + '/image', Target: '../media/' + name })

      const baseHeight = photoBaseHeight(lines, 0, photo.fitVersion === 2 ? baseRows : undefined)
      const box = photoBox(photo, slot, baseHeight, height, photos.length)
      const left = reportLeft + i * slot + box.left
      const top = stripTop + box.top
      const anchor = pictureAnchor(drawing.documentElement, columns, rowPixels, left, top)
      const size = { cx: emu(box.width), cy: emu(box.height) }
      append(anchor, 'xdr:ext', size)
      const pic = append(anchor, 'xdr:pic')
      const props = append(pic, 'xdr:nvPicPr')
      append(props, 'xdr:cNvPr', { id: String(++id), name: '包装产品图 ' + number })
      append(props, 'xdr:cNvPicPr')
      const fill = append(pic, 'xdr:blipFill')
      const blip = drawing.createElementNS(art, 'a:blip')
      blip.setAttributeNS(rel, 'r:embed', rid)
      const stretch = drawing.createElementNS(art, 'a:stretch')
      append(stretch, 'a:fillRect')
      fill.append(blip, stretch)
      const properties = append(pic, 'xdr:spPr')
      if (box.rotation) {
        const transform = drawing.createElementNS(art, 'a:xfrm')
        transform.setAttribute('rot', String(Math.round(box.rotation * 60000) % 21600000))
        append(transform, 'a:off', { x: emu(left), y: emu(top) })
        append(transform, 'a:ext', size)
        properties.append(transform)
      }
      const shape = drawing.createElementNS(art, 'a:prstGeom')
      shape.setAttribute('prst', 'rect')
      append(shape, 'a:avLst')
      properties.append(shape)
      append(anchor, 'xdr:clientData')
    }
  }
  const serializer = new runtime.XMLSerializer()
  parts[drawingPath] = strToU8(serializer.serializeToString(drawing))
  parts[relPath] = strToU8(serializer.serializeToString(rels))
}
