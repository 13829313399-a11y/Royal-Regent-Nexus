import type { ProductionFactoryContextId } from '@/data/enterpriseMock'
import { strFromU8, unzipSync, type Unzipped } from 'fflate'
import { applicationSheet, epLayout } from '../ep/report'
import { epWorkbookName } from '../ep/workbookName'
import { drawingPath, relPath, planRanges } from './testWorkbook'
import { buildApplicationSheet } from './applicationLayout'
import { basePlan, maxTestRows, extraRows, testRows, validTestPlan, type TestPlan, blankSignOff, currentApplication, validDepartment, isApplication, sourceSample, otherReliabilityId, otherSafetyId, safetyTests, stages, standards } from './application'

const wrongFormat = '请导入包含银辉申请表「首页」的 WPS .xlsx 文件。'
const maxFileSize = 32 * 1024 * 1024
const original = epLayout('02').sheets[0]!
const controlPaths = new Set(applicationSheet.controls.map(control => control.part))

function readParts(bytes: Uint8Array) {
  if (bytes.length > maxFileSize) throw new Error('文件过大，请只保留首页后再导入。')
  const paths = new Set(['xl/workbook.xml', 'xl/_rels/workbook.xml.rels', 'xl/worksheets/sheet1.xml',
    'xl/sharedStrings.xml', drawingPath, relPath, ...controlPaths])
  let remaining = 8 * 1024 * 1024
  const seen = new Set<string>()
  try {
    return unzipSync(bytes, { filter(entry) {
      if (!paths.has(entry.name) && !/^xl\/jdecontrols\/jdecontrol\d{1,3}\.xml$/.test(entry.name)) return false
      remaining -= entry.originalSize
      if (remaining < 0 || seen.has(entry.name)) throw new Error(wrongFormat)
      seen.add(entry.name)
      return true
    } })
  } catch { throw new Error(wrongFormat) }
}

function xml(part: Uint8Array | undefined) {
  if (!part) throw new Error(wrongFormat)
  const text = strFromU8(part)
  if (/<!DOCTYPE/i.test(text)) throw new Error(wrongFormat)
  const doc = new DOMParser().parseFromString(text, 'application/xml')
  if (doc.querySelector('parsererror')) throw new Error(wrongFormat)
  return doc
}

function dateValue(value: string, use1904: boolean) {
  if (!value) return ''
  const parts = /^(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})日?$/.exec(value)
  if (parts) return [parts[1], parts[2]!.padStart(2, '0'), parts[3]!.padStart(2, '0')].join('-')
  if (/^\d{1,7}(?:\.\d+)?$/.test(value)) {
    const serial = Math.trunc(Number(value))
    if (serial >= (use1904 ? 0 : 61) && serial <= (use1904 ? 2957003 : 2958465)) {
      return new Date((serial - (use1904 ? 24107 : 25569)) * 86400000).toISOString().slice(0, 10)
    }
  }
  throw new Error('首页的交办日期无法识别，请检查 B8。')
}

// The two named ranges mark a customized form. A WPS save may renumber parts,
// so resolve each checkbox from its drawing relationship and physical row.
function readPlan(workbook: Document, parts: Unzipped, cell: (ref: string) => string, checked: Set<number>, expandedSafety: boolean) {
  const ranges = planRanges.map(name => workbook.querySelector('definedName[name="' + name + '"]'))
  const customized = ranges.some(Boolean)
  if (!customized && !expandedSafety) return
  const counts = !customized ? basePlan.map(rows => rows.length) : ranges.map((range, side) => {
    const match = /^'?首页'?!\$([AG])\$18:\$\1\$(\d+)$/.exec(range?.textContent ?? '')
    const count = Number(match?.[2]) - 18
    if (!match || match[1] !== (side ? 'G' : 'A') || count < 0 || count > maxTestRows) throw new Error(wrongFormat)
    return count
  })
  const rels = xml(parts[relPath])
  const drawing = xml(parts[drawingPath])
  const targets = new Map<string, string>()
  for (const link of rels.documentElement.children) {
    const match = /^(?:\.\.\/|\/xl\/)(jdecontrols\/jdecontrol\d{1,3}\.xml)$/.exec(link.getAttribute('Target') ?? '')
    if (!match || link.getAttribute('TargetMode') === 'External') continue
    const key = link.getAttribute('Id') ?? ''
    if (targets.has(key)) throw new Error(wrongFormat)
    targets.set(key, 'xl/' + match[1])
  }
  const plan: TestPlan = [[], []]
  const catalog = testRows()
  const seen = new Set<number>()
  const used = new Set<string>()
  const verdictRow = 47 + Math.max(26, ...counts) - 26
  const top = applicationSheet.controls.filter(c => c.id <= 10)
  for (const anchor of drawing.documentElement.children) {
    const control = anchor.getElementsByTagNameNS('*', 'jdecontrolRef')[0]
    if (!control) continue
    const key = control.getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships', 'id')
    const path = targets.get(key ?? '')
    if (!path || used.has(path)) throw new Error(wrongFormat)
    used.add(path)
    const cfg = xml(parts[path])
    const flag = cfg.querySelector('value')?.textContent
    const caption = cfg.querySelector('caption')?.textContent ?? ''
    if (flag !== 'true' && flag !== 'false') throw new Error(wrongFormat)
    const row = Number(anchor.getElementsByTagNameNS('*', 'row')[0]?.textContent) + 1
    const col = Number(anchor.getElementsByTagNameNS('*', 'col')[0]?.textContent)
    let id: number
    if (row === 13 || row === 15) {
      const header = top.find(c => (c.id <= 5) === (row === 13) && c.label === caption)
      if (!header) throw new Error(wrongFormat)
      id = header.id
    } else if (row === verdictRow) {
      continue // Report conclusions and signatures are never imported.
    } else {
      const side = col === 0 ? 0 : 1
      const index = row - 19
      if (![0, 6].includes(col) || !Number.isInteger(index) || index < 0 || index >= counts[side]! || plan[side][index] !== undefined) {
        throw new Error(wrongFormat)
      }
      const test = catalog[side]!.find(test => test.caption === caption)
      if (test) {
        id = test.id
        plan[side][index] = id
      } else {
        const custom = /^QAItem(\d+)$/.exec(cfg.querySelector('name')?.textContent ?? '')
        if (caption || !custom) throw new Error(wrongFormat)
        id = Number(custom[1])
        plan[side][index] = { id, name: cell((side ? 'G' : 'A') + row) }
      }
    }
    if (!customized && path !== 'xl/jdecontrols/jdecontrol' + id + '.xml') throw new Error(wrongFormat)
    if (seen.has(id)) throw new Error(wrongFormat)
    seen.add(id)
    if (flag === 'true') checked.add(id)
  }
  if (!validTestPlan(plan) || seen.size !== 10 + counts[0]! + counts[1]!) throw new Error(wrongFormat)
  // A damaged/custom sheet must never silently fall back to the fixed cell mapping.
  if (!customized) {
    if (plan.some((group, side) => group.some((entry, i) => entry !== basePlan[side]![i]))) throw new Error(wrongFormat)
    return
  }
  return plan
}

export function parseApplication(bytes: Uint8Array, filename: string, factoryId: ProductionFactoryContextId = 'huaxing') {
  const parts = readParts(bytes)
  const workbook = xml(parts['xl/workbook.xml'])
  const sheet = workbook.querySelector('sheet[name="首页"]')
  const relId = sheet?.getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships', 'id')
  const rels = xml(parts['xl/_rels/workbook.xml.rels'])
  const target = Array.from(rels.documentElement.children).find(rel => rel.getAttribute('Id') === relId)
  if (!relId || target?.getAttribute('TargetMode') === 'External'
    || !/^(?:\/xl\/)?worksheets\/sheet1\.xml$/.test(target?.getAttribute('Target') ?? '')) throw new Error(wrongFormat)
  const doc = xml(parts['xl/worksheets/sheet1.xml'])
  const strings = parts['xl/sharedStrings.xml']
    ? Array.from(xml(parts['xl/sharedStrings.xml']).querySelectorAll('si'), si => si.textContent ?? '') : []
  const cells = new Map<string, Element>()
  for (const el of doc.querySelectorAll('sheetData row c')) {
    const ref = el.getAttribute('r') ?? ''
    if (cells.has(ref)) throw new Error(wrongFormat)
    cells.set(ref, el)
  }
  function cell(ref: string) {
    const el = cells.get(ref)
    if (!el) return ''
    const type = el.getAttribute('t')
    const raw = el.querySelector('v')?.textContent
    if (type === 'e' || (el.querySelector('f') && raw == null)) throw new Error(`请先在 WPS 中核对首页 ${ref} 的值。`)
    if (type === 's') {
      if (!raw || strings[Number(raw)] === undefined) throw new Error(wrongFormat)
      return strings[Number(raw)]!
    }
    return el.querySelector('is')?.textContent ?? raw ?? ''
  }
  // Validate from the report number heading down before reading any editable cells.
  const checked = new Set<number>()
  const expandedSafety = !!doc.querySelector('mergeCell[ref="A23:D23"]')
  const plan = readPlan(workbook, parts, cell, checked, expandedSafety)
  const extra = extraRows(plan)
  const expanded = !!plan || !!doc.querySelector('mergeCell[ref="A45:L45"]')
  if (expandedSafety && !expanded) throw new Error(wrongFormat)
  const version = expanded ? (expandedSafety ? 3 : 2) : undefined
  if (plan && (!expandedSafety || !doc.querySelector('mergeCell[ref="A' + (45 + extra) + ':L' + (45 + extra) + '"]'))) {
    throw new Error(wrongFormat)
  }
  const cover = plan ? buildApplicationSheet(original, plan) : expanded ? applicationSheet : original
  const normalize = (value: string) => value.normalize('NFKC').replace(/\s/g, '').toLowerCase()
  for (const header of cover.cells) {
    if (header.y < 4 || !header.text || header.ref === 'G35') continue
    if (normalize(cell(header.ref)) !== normalize(header.text)) {
      throw new Error(`首页 ${header.ref} 与原申请表的「${header.text.trim()}」不符，未导入。请核对表头和栏位。`)
    }
  }
  const department = cell('K8').trim()
  if (!validDepartment(department)) throw new Error('请在首页申请部门（K8）填写单行部门名称后再导入。')

  // Control captions verify the original mapping. Never infer a checked test from its result.
  // A full report's control 48 is an appendix verdict. Only the intermediate
  // single-page template reserved J35 for a separate 温升 checkbox.
  let controls: { id: number; part: string; label: string }[] = cover.controls
  if (version === 2) {
    // The 26-row reliability sheet still had the original safety controls.
    const safetyIds = new Set<number>(safetyTests.map(([id]) => id))
    const old = new Map(original.controls.map(c => [c.id, c]))
    controls = applicationSheet.controls.filter(c => c.id <= 56)
      .map(c => safetyIds.has(c.id) ? old.get(c.id)! : c)
  } else if (!expanded && doc.querySelector('mergeCell[ref="G35:I35"]')) {
    controls = [...original.controls, { id: 48, label: '温升', part: 'xl/jdecontrols/jdecontrol48.xml' }]
  }
  for (const control of expandedSafety ? [] : controls) {
    if (control.id >= 13 && control.id <= 15) continue
    const cfg = xml(parts[control.part])
    const flag = cfg.querySelector('value')?.textContent
    if (cfg.querySelector('caption')?.textContent !== control.label || (flag !== 'true' && flag !== 'false')) {
      throw new Error('首页勾选框与申请表模板不一致，请使用原版 WPS 申请表。')
    }
    if (flag === 'true') checked.add(control.id)
  }
  const selectedStages = stages.filter((_, i) => checked.has(i + 1))
  if (selectedStages.length > 1) throw new Error('首页勾选了多个样办阶段，请只保留一个。')
  const items: number[] = []
  const samples: Record<string, string> = {}
  const tests = testRows(plan).flat()
  for (const { id, sample, sampleRef } of tests) {
    if (!checked.has(id)) continue
    items.push(id)
    const source = sourceSample(id, sample, version)
    const quantity = cell(plan ? sampleRef : source)
    if (quantity) samples[source] = quantity
  }
  const other = (id: number, originalRef: string) => checked.has(id)
    ? cell(plan ? tests.find(row => row.id === id)!.titleRef : originalRef) : ''
  const date1904 = workbook.querySelector('workbookPr')?.getAttribute('date1904')
  const data = {
    factoryId, layoutVersion: version, ...(plan ? { testPlan: plan } : {}),
    reportNumber: cell('K4'), ...blankSignOff,
    department, product: cell('B6'), sku: cell('E6'), customer: cell('H6'), applicant: cell('K6'),
    date: dateValue(cell('B8').trim(), date1904 === '1' || date1904 === 'true'),
    quantity: cell('E8'), age: cell('H8'), description: cell('B10'), remarks: cell(expanded ? 'A' + (46 + extra) : 'A37'),
    documentName: epWorkbookName(filename), stage: selectedStages[0] ?? '',
    standards: standards.filter((_, i) => checked.has(i + 6)), items, samples,
    safetyOtherText: other(otherSafetyId, version === 3 ? 'A43' : 'A34'),
    otherText: other(otherReliabilityId, expanded ? 'G44' : 'G35'), results: {},
  }
  if (!isApplication(data)) throw new Error('请检查文件名、首页日期和申请资料后重试。')
  return currentApplication(data)
}

export async function importApplication(file: File, factoryId: ProductionFactoryContextId) {
  if (!/\.xlsx$/i.test(file.name)) throw new Error(wrongFormat)
  if (file.size > maxFileSize) throw new Error('文件过大，请只保留首页后再导入。')
  return parseApplication(new Uint8Array(await file.arrayBuffer()), file.name, factoryId)
}
