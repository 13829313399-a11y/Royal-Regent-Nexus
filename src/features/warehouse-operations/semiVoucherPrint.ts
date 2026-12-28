import type { WarehouseDocument } from '@/api/warehouseOperations'

import { semiVoucher } from './semiPresentation'

const escaped: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }
function display(value: unknown) {
  return semiVoucher(String(value ?? ''), '—')
}
const field = (value?: unknown) => (display(value) || '—').replace(/[&<>"']/g, (character) => escaped[character]!)
const number = (value: string) => field(value.includes('.') ? value.replace(/0+$/, '').replace(/\.$/, '') : value)
export const semiPrintLabel = (row: WarehouseDocument) =>
  row.kind === 'PACK_SEND' ? '打印交接单' : row.kind === 'PROCESS_SEND' ? '打印加工单' : ''
export function semiPaperNumber(row: WarehouseDocument) {
  return row.kind === 'PACK_SEND'
    ? '交接-' + row.business_date + '-' + row.sequence
    : row.kind === 'PROCESS_SEND'
      ? '加工发出-' + row.business_date + '-' + row.sequence
      : row.business_date + '-' + row.sequence
}

interface References {
  release?: WarehouseDocument
  task?: WarehouseDocument
}

export function semiVoucherHtml(row: WarehouseDocument, { release, task }: References = {}) {
  const { data, batch_snapshot: batch } = row
  const packaging = row.kind === 'PACK_SEND'
  const heading = packaging ? '半成品包装交接单' : '半成品加工发出单'
  const fallback = semiPaperNumber(row)
  const visibleNo = display(data.source_no).replace(/^—$/, '') || fallback
  const releaseSource = release ? [release.data.source_no, release.data.source_line].filter(Boolean).join(' / ') : ''
  const part = [release?.data.part || data.part, release?.data.label_code || data.label_code]
    .filter(Boolean)
    .join(' / ')
  const taskSource = task
    ? [task.data.source_no || semiPaperNumber(task), task.data.source_line].filter(Boolean).join(' / ')
    : ''
  const referenceFields = [
    ['业务凭证号', visibleNo],
    ['发出日期', row.business_date],
    [packaging ? '包装接收部门' : '加工方', data.counterparty],
    ['经办人', row.actor_name],
    ['生产单号', data.production_no || release?.data.production_no],
    ['放产来源', releaseSource],
    ...(!packaging
      ? [
          ['关联加工任务', taskSource],
          ['工序', task?.data.purpose || data.purpose],
          ['要求回期', task?.data.due_date || data.due_date],
        ]
      : []),
  ]
  const columns = ['产品编码', '产品名称', '部位 / 布标', '加工状态', '批号', '出库仓位', '原单位', '实发数量', '备注']
  const cells = [
    data.item_code || batch?.item_code,
    data.item_name || batch?.item_name,
    part,
    data.process_state || batch?.process_state,
    data.lot || batch?.lot,
    data.location || batch?.location,
    data.unit || batch?.unit,
    data.quantity,
    data.reason,
  ]
  return (
    '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>' +
    heading +
    ' ' +
    field(visibleNo) +
    '</title><style>' +
    styles +
    '</style></head><body><main class="sheet">' +
    '<p class="company">华康 C</p><h1>' +
    heading +
    '</h1>' +
    (row.reversed ? '<p class="reversed">已冲销，仅供存档</p>' : '') +
    '<div class="meta">' +
    referenceFields.map(([label, value]) => '<div><span>' + label + '</span>' + field(value) + '</div>').join('') +
    '</div>' +
    '<table><thead><tr>' +
    columns.map((label) => '<th scope="col">' + label + '</th>').join('') +
    '</tr></thead><tbody><tr>' +
    cells.map((value, index) => '<td>' + (index === 7 ? number(data.quantity) : field(value)) + '</td>').join('') +
    '</tr></tbody></table>' +
    (packaging
      ? '<section class="writeback"><div>实收数量 <span></span></div><div>差异说明 <span></span></div></section>'
      : '') +
    '<footer><div class="sign"><div>仓库发料人</div><div>' +
    (packaging ? '包装实点签收人' : '加工方领料人') +
    '</div><div>' +
    (packaging ? '签收日期' : '日期') +
    '</div></div>' +
    '<p class="foot">追溯码 ' +
    field(fallback) +
    ' · 实际交接以签收为准</p></footer></main></body></html>'
  )
}

const styles = [
  '@page{size:A4 portrait;margin:12mm}',
  '*{box-sizing:border-box}',
  'body{margin:0;color:#17252d;background:#fff;font:10pt/1.55 "Microsoft YaHei","Noto Sans CJK SC",sans-serif}',
  '.sheet{max-width:186mm;margin:0 auto}',
  '@media screen{body{padding:12mm 5mm;background:#f2f7f7}.sheet{background:#fff;padding:10mm 7mm;min-height:240mm}}',
  '.company{margin:0 0 2mm;font-size:13pt;font-weight:600;text-align:center}',
  'h1{margin:0;font-size:21pt;letter-spacing:1.2pt;text-align:center}',
  '.meta{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:2mm 5mm;margin:7mm 0 5mm}',
  '.meta span{display:inline-block;min-width:24mm;margin-right:2mm;color:#495a65}',
  'td,th,.meta div{overflow-wrap:anywhere;white-space:pre-wrap}',
  'table{width:100%;table-layout:fixed;border-collapse:collapse}',
  'thead{display:table-header-group}tr{break-inside:avoid}',
  'td,th{border:.25mm solid #7b8790;padding:2mm;text-align:left;vertical-align:top}',
  'th{background:#edf3f2;font-size:8.5pt;print-color-adjust:exact}',
  'td{font-variant-numeric:tabular-nums}',
  'th:nth-child(2){width:16%}th:nth-child(6){width:15%}th:nth-child(7){width:7%}',
  '.writeback{display:grid;grid-template-columns:1fr 2fr;gap:6mm;margin-top:7mm}.writeback div{display:flex;gap:2mm}',
  '.writeback span{flex:1;border-bottom:.25mm solid #7b8790}',
  '.reversed{margin:5mm 0 0;border:.6mm solid #b91c1c;padding:2mm;color:#b91c1c;font-size:15pt;font-weight:700;text-align:center;print-color-adjust:exact}',
  'footer{break-inside:avoid}.sign{display:grid;grid-template-columns:repeat(3,1fr);gap:7mm;margin-top:18mm}',
  '.sign>div{border-top:.25mm solid #7b8790;padding-top:1.5mm}',
  '.foot{margin:6mm 0 0;color:#495a65;font-size:9pt}',
].join('\n')

export function openSemiVoucher(row: WarehouseDocument, refs: References = {}) {
  const note = window.open('', '_blank', 'width=1000,height=880')
  if (!note) return '浏览器拦截了打印窗口，请允许本页弹窗后重试。'
  note.opener = null
  note.document.open()
  note.document.write(semiVoucherHtml(row, refs))
  note.document.close()
  note.focus()
  setTimeout(() => {
    if (!note.closed) note.print()
  }, 300)
  return ''
}

/** One print window, one page per selected dispatch; never merges actual quantities. */
export function openSemiVouchers(rows: { row: WarehouseDocument; refs: References }[]) {
  if (!rows.length) return ''
  const note = window.open('', '_blank', 'width=1000,height=880')
  if (!note) return '浏览器拦截了打印窗口，请允许本页弹窗后重试。'
  note.opener = null
  const pages = rows.map(({ row, refs }) => new DOMParser().parseFromString(semiVoucherHtml(row, refs), 'text/html'))
  const head = pages[0]!.head.innerHTML
  const body = pages.map((page) => page.body.innerHTML).join('')
  note.document.open()
  note.document.write(
    '<!doctype html><html lang="zh-CN"><head>' +
      head +
      '<style>.sheet+.sheet{break-before:page;page-break-before:always}</style></head><body>' +
      body +
      '</body></html>',
  )
  note.document.close()
  note.focus()
  setTimeout(() => {
    if (!note.closed) note.print()
  }, 300)
  return ''
}
