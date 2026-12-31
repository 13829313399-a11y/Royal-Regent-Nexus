// Read only the saved cover on a worker thread so parsing cannot delay WPS save notifications.
const { parentPort, workerData } = require('node:worker_threads')
const { createHash } = require('node:crypto')
const { readFileSync } = require('node:fs')
const { posix } = require('node:path')
const { unzipSync, strFromU8 } = require('fflate')
const { JSDOM } = require('jsdom')

const bytes = readFileSync(workerData)
const dom = new JSDOM('')
try {
  const parser = new dom.window.DOMParser()
  const parse = part => parser.parseFromString(strFromU8(part), 'application/xml')
  const refs = ['xl/workbook.xml', 'xl/_rels/workbook.xml.rels', 'xl/sharedStrings.xml']
  const meta = unzipSync(bytes, { filter: f => refs.includes(f.name) })
  const book = parse(meta[refs[0]])
  const sheets = [...book.getElementsByTagNameNS('*', 'sheet')]
  const hasSaltRequest = [...book.getElementsByTagNameNS('*', 'definedName')].some(n => n.getAttribute('name') === '_RR_SaltReport01')
  const saltSheet = !hasSaltRequest && sheets.find(s => s.getAttribute('name').trim() === '测试报告首页')
  const sheet = saltSheet || sheets.find(s => s.getAttribute('name') === '首页')
  if (!sheet) throw new Error('无法识别报告首页。')
  const id = sheet.getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships', 'id')
  const rel = [...parse(meta[refs[1]]).documentElement.children].find(el => el.getAttribute('Id') === id)
  const target = rel.getAttribute('Target')
  const path = target.startsWith('/') ? target.slice(1) : posix.join('xl', target)
  const cover = parse(unzipSync(bytes, { filter: f => f.name === path })[path])
  const strings = meta[refs[2]] ? parse(meta[refs[2]]).getElementsByTagNameNS('*', 'si') : []
  const cell = addr => {
    const c = cover.querySelector('c[r="' + addr + '"]')
    if (!c) return ''
    const value = c.querySelector('v')?.textContent
    if (c.getAttribute('t') === 's') return strings[Number(value)]?.textContent.trim() || ''
    return (value ?? c.querySelector('is')?.textContent ?? '').trim()
  }
  parentPort.postMessage({ digest: createHash('sha256').update(bytes).digest('hex'), cover: saltSheet ? { name: cell('A6').replace(/^产品名称\s*[:：]\s*/, ''), sku: cell('C6'), customer: cell('H6'), quantity: cell('C8'), source: cell('M8') } : { name: cell('B6'), sku: cell('E6'), customer: cell('H6'), quantity: cell('E8'), source: cell('K8') } })
} finally { dom.window.close() }
