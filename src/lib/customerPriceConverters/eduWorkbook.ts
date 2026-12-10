import { unzipSync, zipSync } from 'fflate'
import { eduIssue, eduTotals, type EduQuote } from './edu'
import { bytesOf, elements, fillEduPictures, xmlDoc } from './eduWorkbookMedia'
import { pricingRate } from './pricingSettings'

const ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
type Value = string | number | null | undefined
function writer(doc: Document) {
  const cells = new Map(elements(doc, 'c').map((c) => [c.getAttribute('r'), c]))
  return (address: string, value: Value, formula?: string) => {
    let c = cells.get(address)
    if (!c) {
      const n = address.match(/\d+$/)![0]
      const row = elements(doc, 'row').find((r) => r.getAttribute('r') === n)
      if (!row) throw new Error('EDU 模板缺少第 ' + n + ' 行')
      c = doc.createElementNS(ns, 'c')
      c.setAttribute('r', address)
      row.insertBefore(
        c,
        Array.from(row.children).find(
          (e) => (e.getAttribute('r') ?? '') > address,
        ) ?? null,
      )
    }
    const inline = elements(c, 'is')[0]
    if (!formula && inline && typeof value === 'string') {
      const runs = elements(inline, 't')
      const original = runs.map((r) => r.textContent).join('')
      if (original && value.startsWith(original)) {
        if (value !== original)
          runs[runs.length - 1]!.textContent += value.slice(original.length)
        return
      }
    }
    c.replaceChildren()
    c.removeAttribute('t')
    const child = (tag: string, text: string, parent: Element = c!) => {
      const el = doc.createElementNS(ns, tag)
      el.textContent = text
      parent.appendChild(el)
      return el
    }
    if (formula) child('f', formula)
    if (typeof value === 'number') child('v', String(value))
    else if (value) {
      if (formula) {
        c.setAttribute('t', 'str')
        child('v', value)
      } else {
        c.setAttribute('t', 'inlineStr')
        child('t', value, child('is', '')).setAttributeNS(
          'http://www.w3.org/XML/1998/namespace',
          'xml:space',
          'preserve',
        )
      }
    }
  }
}
export function createEduWorkbook(q: EduQuote, template: ArrayBuffer, linkInternal = false) {
  const issue = eduIssue(q)
  if (issue || !q.confirmed) throw new Error(issue || '请核对并确认 EDU 客表')
  const zip = unzipSync(new Uint8Array(template))
  const docs = [1, 2].map((n) =>
    xmlDoc(zip['xl/worksheets/sheet' + n + '.xml']!),
  )
  const bom = writer(docs[0]!),
    cover = writer(docs[1]!)
  const f = q.fields
  const date = Date.parse(q.date + 'T00:00:00Z') / 86400000 + 25569
  cover('B12', f.item)
  bom('B3', f.item, '总表!B12')
  cover('H7', date)
  bom('B6', date, '总表!H7')
  bom('B4', f.description)
  bom('B5', f.packing)
  const totals = eduTotals(q)
  if (linkInternal && (!q.internalSheet || q.routeCells?.length !== 3 || q.costs.some(c => !c.sourceCell))) {
    throw new Error('内部报价缺少成本或报客路线的来源单元格，请重新导入。')
  }
  const sheetRef = "'" + (q.internalSheet ?? '').replace(/'/g, "''") + "'!"
  const buckets = { B12: 'resin', B13: 'electronic', B14: 'outsourced', B15: 'packaging', B16: 'injection', B17: 'deco', B19: 'assembly' } as const
  for (const [address, bucket] of Object.entries(buckets)) {
    const refs = q.costs.filter(c => c.bucket === bucket).map(c => sheetRef + c.sourceCell)
    bom(address, totals[bucket], linkInternal && refs.length ? refs.join('+') : undefined)
  }
  const scrap = pricingRate(q.pricing, 'scrap_rate', 0.02),
    markup = pricingRate(q.pricing, 'markup_rate', 0.2)
  bom('B21', q.base, 'SUM(B12:B20)')
  bom('B23', scrap)
  bom('B24', markup)
  bom('B25', q.base * (1 + scrap + markup), 'B21*B23+B21*B24+B21')
  const targets = ['B14', 'C14', 'D14']
  q.prices.forEach((v, i) => {
    cover(targets[i]!, v, linkInternal ? `ROUND(${sheetRef}${q.routeCells![i]},2)` : undefined)
    bom('B' + (33 + 2 * i), v, '总表!' + targets[i])
  })
  for (const [addr, v] of Object.entries({
    C8: f.attn,
    C9: f.from,
    H8: f.rev,
    C12: f.units,
    E12: f.color,
    F12: f.carton,
    B17: f.weightNote,
    B18: f.packingNote,
    B19: f.freight,
    B20: f.payment,
    B21: f.material1 || f.material2 ? '按现如下料价报价(HK$/LB)：' : '',
    B23: f.material1,
    C23: f.price1,
    B24: f.material2,
    C24: f.price2,
  })) {
    cover(
      addr,
      /^C2[34]$/.test(addr) && v?.trim() && Number.isFinite(Number(v))
        ? Number(v)
        : v,
    )
  }
  cover('D12', q.cbm)
  if (q.supplied) {
    bom('B43', 'EDU客供以下物料：' + (f.supply || ''))
    cover('F17', 'EDU客供以下物料：' + (f.supply || ''))
  } else cover('B26', f.supply)
  docs.forEach((d, i) => {
    zip['xl/worksheets/sheet' + (i + 1) + '.xml'] = bytesOf(d)
  })
  fillEduPictures(zip, q.picture, q.supplied ? q.supplyPicture : undefined)
  return zipSync(zip)
}
