import { getSessionGeneration } from '../../auth/permissions'
import { validateExportSession } from '../../auth/validateExportSession'
export interface Quote {
  supplier?: string
  productCode?: string
  matName?: string
  spec?: string
  minQty?: number
  unitPrice?: number
  currency?: string
  quoteDate?: string
  notes?: string
}

export interface QuoteFilters {
  supplier?: string
  productCode?: string
  matName?: string
  spec?: string
  currency?: string
}

export const CURR = [
  { value: '¥', label: '¥ 人民币' },
  { value: 'HK$', label: 'HK$ 港币' },
  { value: 'US$', label: 'US$ 美金' },
  { value: 'Rp', label: 'Rp 印尼盾' },
]

export function legacyProductCode(notes?: string): string {
  return notes?.match(/(?:^|\/)\s*货号\s*[:：]\s*([^/]+?)\s*$/)?.[1]?.trim() ?? ''
}

function inferCurrency(text: unknown): string {
  const t = String(text ?? '')
  if (/HK\$|HKD|港币|港元|港/i.test(t)) return 'HK$'
  if (/US\$|USD|美元|美金|\$/i.test(t)) return 'US$'
  if (/Rp|IDR|印尼盾|盾/i.test(t)) return 'Rp'
  if (/RMB|CNY|￥|¥|人民币|元/i.test(t)) return '¥'
  return ''
}

function parseTierQty(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) return value
  const text = String(value ?? '')
    .trim()
    .toUpperCase()
    .replace(/[,，\s]/g, '')
  const match = text.match(/^(\d+(?:\.\d+)?)(K|千)?(?:PCS?|PCE|个)?$/)
  if (!match) return null
  const qty = Number(match[1]) * (match[2] ? 1000 : 1)
  return Number.isFinite(qty) && qty > 0 ? qty : null
}

function parsePrice(value: unknown): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  const text = String(value ?? '').trim()
  if (!text) return null
  const price = Number(text.replace(/,/g, '').replace(/[^\d.-]/g, ''))
  return Number.isFinite(price) ? price : null
}

export async function readQuoteWorkbook(file: File) {
  const XLSX = await import('xlsx')
  const buf = await file.arrayBuffer()
  const wb = XLSX.read(buf, { type: 'array', cellNF: true })
  const today = new Date().toISOString().slice(0, 10) // 导入当天日期，Excel 未提供日期时使用
  const imported: Quote[] = []
  for (const sn of wb.SheetNames) {
    const ws = wb.Sheets[sn]
    if (!ws) continue
    const grid = XLSX.utils.sheet_to_json<any[]>(ws, { header: 1, defval: '' })
    if (!grid.length) continue
    // 格式化文本网格 + 数字格式(numFmt)网格 —— 用于从单价单元格识别 US$/¥ 等
    const wGrid = XLSX.utils.sheet_to_json<any[]>(ws, { header: 1, defval: '', raw: false })
    const zGrid: any[][] = []
    const ref = ws['!ref']
    if (ref) {
      const range = XLSX.utils.decode_range(ref)
      for (let r = range.s.r; r <= range.e.r; r++) {
        const row: any[] = []
        for (let c = range.s.c; c <= range.e.c; c++) {
          const cell = ws[XLSX.utils.encode_cell({ r, c })]
          row.push(cell ? cell.z || '' : '')
        }
        zGrid.push(row)
      }
    }
    // 表头行：含 名称/物料/品名 且 含 供应商/单价/价格
    let hdrRow = -1
    for (let i = 0; i < Math.min(8, grid.length); i++) {
      const j = (grid[i] || []).map((c: any) => String(c ?? '').replace(/\s+/g, '')).join('|')
      if (
        (j.includes('名称') || j.includes('物料') || j.includes('品名')) &&
        (j.includes('供应商') || j.includes('单价') || j.includes('价格'))
      ) {
        hdrRow = i
        break
      }
    }
    if (hdrRow < 0) hdrRow = 0
    const hdr = (grid[hdrRow] || []).map((c: any) => String(c ?? '').trim())
    const findCol = (...kws: string[]) => {
      for (let i = 0; i < hdr.length; i++) for (const k of kws) if (hdr[i].includes(k)) return i
      return -1
    }
    const cSup = findCol('供应商', '厂家', '卖方', 'Supplier')
    const cName = findCol('物料名', '物料名称', '名称', '品名', 'Material')
    const cSpec = findCol('规格', 'Spec')
    const cMinQty = findCol('起订量', '起订', 'MOQ', '最小')
    const cPrice = findCol('单价', '价格', 'Price')
    const cCurr = findCol('币种', '货币', '币别', 'Currency')
    const cDate = findCol('报价日期', '日期', 'Date')
    const cNotes = findCol('备注', 'Notes', 'Remark')
    const cCode = findCol('货号', '款号', 'Code')
    // 横向阶梯报价：在表头附近寻找 0.5K / 1K / 10K 等数量档位。
    let tierRow = -1
    let tierCols: Array<{ col: number; minQty: number }> = []
    for (let r = hdrRow; r < Math.min(grid.length, hdrRow + 4); r++) {
      const candidateRow = grid[r] || []
      const hasMaterialData =
        r > hdrRow &&
        ((cName >= 0 && String(candidateRow[cName] ?? '').trim()) ||
          (cSup >= 0 && String(candidateRow[cSup] ?? '').trim()))
      if (hasMaterialData) break
      const found = candidateRow
        .map((cell: any, col: number) => ({
          col,
          minQty: parseTierQty(cell),
        }))
        .filter((x): x is { col: number; minQty: number } => x.minQty !== null)
      if (found.length > tierCols.length) {
        tierRow = r
        tierCols = found
      }
    }
    // 至少两个数量表头才视为横向阶梯，避免把普通表头中的数字误判为档位。
    const hasHorizontalTiers = tierCols.length >= 2
    // 全表级推断：单价表头 → sheet 名 → 表头及之前任意单元格
    let inferred = inferCurrency(cPrice >= 0 ? hdr[cPrice] : '') || inferCurrency(sn)
    for (let r = 0; r <= hdrRow && !inferred; r++)
      for (const cell of grid[r] || []) {
        inferred = inferCurrency(cell)
        if (inferred) break
      }
    for (let i = Math.max(hdrRow, hasHorizontalTiers ? tierRow : hdrRow) + 1; i < grid.length; i++) {
      const row = grid[i] || []
      const matName = cName >= 0 ? String(row[cName] ?? '').trim() : ''
      if (!matName) continue
      let sup = cSup >= 0 ? String(row[cSup] ?? '').trim() : ''
      if (!sup)
        for (let j = i - 1; j > hdrRow; j--) {
          const s = cSup >= 0 ? String((grid[j] || [])[cSup] ?? '').trim() : ''
          if (s) {
            sup = s
            break
          }
        }
      // 行级币种：① 独立列 ② 单价格子的格式化文本/numFmt ③ 全表推断 ④ ¥
      let cur = cCurr >= 0 ? inferCurrency(row[cCurr]) : ''
      if (!cur && cPrice >= 0) {
        cur = inferCurrency((wGrid[i] || [])[cPrice]) || inferCurrency((zGrid[i] || [])[cPrice])
      }
      const currency = cur || inferred || '¥'
      // 单价：原始数字优先，否则从字符串里剥出数字
      let price = 0
      const raw = cPrice >= 0 ? row[cPrice] : 0
      if (typeof raw === 'number') price = raw
      else if (raw != null && raw !== '') price = Number(String(raw).replace(/[^\d.]/g, '')) || 0
      const code = cCode >= 0 ? String(row[cCode] ?? '').trim() : ''
      const noteBase = cNotes >= 0 ? String(row[cNotes] ?? '').trim() : ''
      const common = {
        supplier: sup,
        productCode: code,
        matName,
        spec: cSpec >= 0 ? String(row[cSpec] ?? '').trim() : '',
        quoteDate: (cDate >= 0 ? String(row[cDate] ?? '').trim() : '') || today,
        notes: noteBase,
      }
      if (hasHorizontalTiers) {
        for (const tier of tierCols) {
          const rawTierPrice = row[tier.col]
          const tierPrice = parsePrice(rawTierPrice)
          if (tierPrice === null || tierPrice <= 0) continue
          const tierCurrency =
            inferCurrency((wGrid[i] || [])[tier.col]) ||
            inferCurrency((zGrid[i] || [])[tier.col]) ||
            inferCurrency(rawTierPrice) ||
            (cCurr >= 0 ? inferCurrency(row[cCurr]) : '') ||
            inferred ||
            '¥'
          imported.push({
            ...common,
            minQty: tier.minQty,
            unitPrice: tierPrice,
            currency: tierCurrency,
          })
        }
        continue
      }
      imported.push({
        ...common,
        minQty: cMinQty >= 0 ? (parseTierQty(row[cMinQty]) ?? 0) : 0,
        unitPrice: price,
        currency,
      })
    }
  }
  const named = imported.filter((q) => q.supplier || q.matName)
  const valid = named.filter((q) => Number(q.minQty) > 0)
  const skippedNoMinQty = named.length - valid.length
  return { valid, skippedNoMinQty }
}
export function createQuoteWorkbook(XLSX: typeof import('xlsx'), rows: Quote[]) {
  const data = rows.map((q) => ({
    供应商: q.supplier ?? '',
    货号: q.productCode ?? '',
    物料名: q.matName ?? '',
    规格: q.spec ?? '',
    起订量: q.minQty ?? 0,
    单价: q.unitPrice ?? 0,
    币种: q.currency ?? '¥',
    日期: q.quoteDate ?? '',
    备注: q.notes ?? '',
  }))
  const ws = XLSX.utils.json_to_sheet(data)
  const wb = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(wb, ws, '报价')
  return wb
}
export async function exportQuoteWorkbook(rows: Quote[]) {
  const exportGeneration = getSessionGeneration()
  const XLSX = await import('xlsx')
  const wb = createQuoteWorkbook(XLSX, rows)
  if (await validateExportSession(exportGeneration))
    XLSX.writeFile(wb, `报价_${new Date().toISOString().slice(0, 10)}.xlsx`)
}
