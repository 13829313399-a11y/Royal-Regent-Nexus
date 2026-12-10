// 华康B台账自动填充：把系统生成的发票回填到台账工作簿右侧（I日期/J发票号/K金额USD/M备注）。
// 金额规则（2026-09-23 与台账 1-7 月手工填写逐行核对确认）：
//   - 只写右半部分（I/J/K/M 列 + 对账公式），默认只补空格，右侧日期、票号、USD 完整时跳过
//   - N 列对账公式按金额口径同步：K=D×0.967 → =E*0.967-L；K=D 全额（模款/实业）→ =E-L
//   - 贸易/USC 普通票（货款/其它款/散件/扣减票/订金票）：K = 左D × 0.967（折后小计，
//     扣减票也填小计不填扣后 TOTAL——台账对账公式 =E*0.967-L 要求如此，1-7 月手工行全部如此）
//   - 模款/模款分期：K = 左D 全额（不打折，对账公式 =E-L）
//   - 实业：K = 左D 全额；左D 缺失时回退用生成票 TOTAL
//   - 生成 TOTAL 与上述规则值实质不符（>0.01）时记入 anomalies 提醒人工核对
//   - 跨月行（发票月份≠所在块月份）不填，记入 crossMonth 前端提示
// 注意：SheetJS 写 .xls 会丢全部公式（实测 12,631 个公式全丢），写 .xlsx 才保留，因此输出为 .xlsx。
import * as XLSX from 'xlsx'
import { invoiceRows } from './invoiceRows.js'
import { applyLedgerFill, invoiceKey, ledgerNumber, ledgerRightState, refreshLedgerHkdAmount, retainLedgerFormulaCells } from './ledgerRowState.js'

const KIND_RM = { trade_mold: '模款', intl_mold: '模款', intl_inst: '模款', trade_fee: '其他款', intl_fee: '其他款' }
const MOLD_KINDS = new Set(['trade_mold', 'intl_mold', 'intl_inst'])
const r2 = (x) => Math.round(x * 100) / 100

// 台账三个 sheet 的右侧列（I=8, J=9, K=10, M=12）
export const HKB_LEDGER_SHEETS = ['华登（贸易）', 'USC（国际）', '华登（实业）']

// 从生成的工作簿里取每张票 sheet 的 TOTAL 单元格数值
function sheetTotal(ws) {
  const ref = ws['!ref']; if (!ref) return null
  const range = XLSX.utils.decode_range(ref)
  let found = null
  for (let r = range.s.r; r <= range.e.r; r++) for (let c = range.s.c; c <= range.e.c; c++) {
    const cell = ws[XLSX.utils.encode_cell({ r, c })]
    if (cell && typeof cell.v === 'string' && cell.v.trim() === 'TOTAL')
      for (const cc of [9, 8]) { const v = ws[XLSX.utils.encode_cell({ r, c: cc })]; if (v && typeof v.v === 'number') found = v.v }
  }
  return found
}

// 台账 sheet 里出现过的月份（列 A 的「2026年X月份」表头），供前端月份筛选
export function scanLedgerMonths(lwb, { withInvoices = false } = {}) {
  const months = new Set()
  for (const sn of HKB_LEDGER_SHEETS) {
    const ws = lwb.Sheets[sn]; if (!ws) continue
    const rows = invoiceRows(ws)
    let currentMonth = null
    for (const r of rows) {
      const m = String(r?.[0] ?? '').match(/(\d+)年(\d+)月份/)
      if (m) {
        currentMonth = +m[2]
        if (!withInvoices) months.add(currentMonth)
      } else if (withInvoices && currentMonth && ledgerNumber(r[0]) != null && invoiceKey(r[2])) {
        months.add(currentMonth)
      }
    }
  }
  return [...months].sort((a, b) => a - b)
}

// 生成票号 → { label, kind, date, total, hasDeduct } 映射（同一票号多客人时按 route 选）
// hasDeduct：票面是否含 Deduct/Deposit 扣减行——扣减票的票面 TOTAL 本来就 ≠ 源×0.967，
// 台账仍按左 D 小计折算；扣减票不做比例检查
// 快路径：生成侧已在 inv.ledgerTotal / inv.ledgerHasDeduct 附带元数据（等价口径），
// 直接采用，避免把 3,780 张生成 sheet 逐张 XLSX.read 回来扫描（原路径约 26 秒）。
function buildGenMap(files) {
  const genMap = new Map()
  for (const f of files) {
    let gwb = null // 懒加载：只有遇到缺元数据的票才读簿（兼容外部构造的 files）
    for (const inv of f.invoices) {
      let total = inv.ledgerTotal, hasDeduct = inv.ledgerHasDeduct
      if (total === undefined || hasDeduct === undefined) {
        if (!gwb) gwb = XLSX.read(f.buffer)
        const sn = inv.sheetName || String(inv.invNo).slice(0, 31)
        const ws = gwb.Sheets[sn]
        total = ws ? sheetTotal(ws) : null
        hasDeduct = false
        if (ws && ws['!ref']) {
          const range = XLSX.utils.decode_range(ws['!ref'])
          outer: for (let r = range.s.r; r <= range.e.r; r++) for (let c = range.s.c; c <= range.e.c; c++) {
            const cell = ws[XLSX.utils.encode_cell({ r, c })]
            if (cell && typeof cell.v === 'string' && /Deduct|Deposit/i.test(cell.v)) { hasDeduct = true; break outer }
          }
        }
      }
      // The last continuation page carries the whole invoice TOTAL.
      if (inv.pageCnt > 1 && inv.pageNo < inv.pageCnt - 1) continue
      const key = `${invoiceKey(inv.invNo)}|${inv.label}`
      const entries = genMap.get(key) ?? []
      entries.push({ kind: inv.kind, date: ledgerNumber(inv.date), total: ledgerNumber(total), hasDeduct, srcSheet: inv.sheet })
      genMap.set(key, entries)
    }
  }
  return genMap
}

function route(sheetName, cust) {
  if (sheetName === '华登（贸易）') return cust === '英特' ? ['INDEX'] : ['JP贸易', 'JP模款', 'JP其它款']
  if (sheetName === 'USC（国际）') return cust === '龙星客' ? ['龙星'] : cust === 'USC' ? ['USC'] : ['JAKKS']
  return ['USC', 'JAKKS']
}

// files：generateHkbFiles 的返回（全量，未按月份/客人筛选）
// lwb：台账工作簿（XLSX.read 的结果，建议带 cellStyles:true 以保留数字格式）
// months：要填充的月份 Set；null/undefined = 全部月份
// opts.overwrite：true 时右侧已填的行也按规则重填（覆盖刷新）；默认 false 跳过已填行
// opts.sheets：要填充的工作表名 Set；null/undefined = 全部三个 sheet
export function computeHkbLedgerFills(files, lwb, months = null, opts = {}) {
  const { overwrite = false, sheets = null, allowLeftFallback = false } = opts
  const genMap = buildGenMap(files)
  const yearMonth = serial => {
    if (serial == null) return ''
    const d = XLSX.SSF.parse_date_code(serial)
    return d ? `${d.y}-${d.m}` : ''
  }
  const matchGen = (sheet, customer, invNo, leftDate, period) => {
    const candidates = route(sheet, customer).flatMap(label => genMap.get(`${invoiceKey(invNo)}|${label}`) ?? [])
    const preferred = candidates.filter(entry => Boolean(entry.srcSheet?.includes('印尼')) === (sheet === '华登（实业）'))
    const eligible = preferred.length || sheet === '华登（实业）' ? preferred : candidates
    const exact = leftDate == null ? [] : eligible.filter(entry => entry.date != null && Math.floor(entry.date) === Math.floor(leftDate))
    if (exact.length === 1) return { entry: exact[0] }
    const inPeriod = eligible.filter(entry => yearMonth(entry.date) === period)
    if (inPeriod.length === 1) return { entry: inPeriod[0] }
    return eligible.length > 1 ? { ambiguous: true } : { entry: eligible[0] }
  }

  const fills = [], reviewRows = [], anomalies = [], unfillable = [], crossMonth = []
  const stat = {}
  let skippedFilled = 0

  for (const sn of HKB_LEDGER_SHEETS) {
    if (sheets && !sheets.has(sn)) continue
    const ws = lwb.Sheets[sn]
    if (!ws) continue
    const st = stat[sn] = { gen: 0, left: 0, skip: 0, over: 0, repaired: 0, kept: 0, crossMonth: 0 }
    const rows = invoiceRows(ws)
    const startRow = XLSX.utils.decode_range(ws['!ref'] ?? 'A1').s.r
    let curMonth = null, period = ''
    for (let i = 0; i < rows.length; i++) {
      const rowN = startRow + i + 1
      const r = retainLedgerFormulaCells(ws, rows[i], rowN, overwrite)
      const m = String(r[0] ?? '').match(/(\d+)年(\d+)月份/)
      if (m) {
        curMonth = +m[2]
        period = `${+m[1]}-${curMonth}`
        continue
      }
      if (!period || (months && !months.has(curMonth))) continue
      const invNo = String(r[2] ?? '').trim()
      if (!invNo || /本页合计|^发\s*票\s*(?:NO[.:：]?|号码)/i.test(invNo)) continue
      const leftDate = ledgerNumber(r[0]), leftUsd = ledgerNumber(r[3])
      const leftRm = String(r[5] ?? '').trim()
      const right = ledgerRightState(r, invNo)
      const existingAmount = ledgerNumber(r[10])
      const item = { sheet: sn, row: rowN, invoiceNo: invNo, leftUsd, amount: existingAmount }
      const describe = (status, reason, extra = {}) => reviewRows.push({ ...item, status, reason, ...extra })
      const block = reason => {
        describe('blocked', reason)
        unfillable.push(`${sn} 第${rowN}行 发票${invNo}：${reason}`)
        st.skip++
      }

      if (right.conflict) {
        block(`右侧票号为 ${r[9]}，请先核对左右票号`)
        continue
      }
      if (right.complete && !overwrite) {
        skippedFilled++
        st.kept++
        describe('kept', '右侧日期、票号及 USD 金额已齐')
        continue
      }
      if (!overwrite && [8, 10].some(col => String(r[col] ?? '').trim() && ledgerNumber(r[col]) == null)) {
        block('右侧日期或 USD 金额已有非数值内容，请先核对')
        continue
      }

      const { entry: g, ambiguous } = matchGen(sn, String(r[1] ?? '').trim(), invNo, leftDate, period)
      if (ambiguous) {
        block('源记录有同号发票，无法确定对应票，请核对日期和客户')
        continue
      }
      const invoicePeriod = yearMonth(g?.date ?? leftDate)
      if (invoicePeriod && invoicePeriod !== period) {
        const reason = `票记录为 ${invoicePeriod.replace('-', '年')}月，台账列在 ${period.replace('-', '年')}月，未填`
        describe('blocked', reason, { total: g?.total })
        crossMonth.push(`${sn} 第${rowN}行 发票${invNo}：${reason}`)
        st.crossMonth++
        continue
      }

      const date = leftDate ?? g?.date
      const matched = g?.total != null
      const alt = /^(CN|DN)(\d+)$/i.exec(invNo)
      const nearby = !g && alt ? `${alt[1].toUpperCase() === 'CN' ? 'DN' : 'CN'}${alt[2]}` : null
      const alternative = nearby && leftDate != null ? matchGen(sn, String(r[1] ?? '').trim(), nearby, leftDate, period).entry : null
      const sameDayCandidate = alternative?.date != null && Math.floor(alternative.date) === Math.floor(leftDate)
      const missing = g ? '匹配票没有可用的票面合计'
        : sameDayCandidate ? `票记录未找到对应发票，同日有 ${nearby}，请核对前缀`
        : '票记录未找到对应发票'
      // A known date and amount are required. Preserve the option to use
      // the left amount, but treat it as a clerk decision, not a matched invoice.
      if ((date == null && (overwrite || ledgerNumber(r[8]) == null)) || (!matched && (!allowLeftFallback || leftUsd == null))) {
        block(matched ? '缺少可用的发票日期' : missing + (leftUsd == null ? '，左侧 USD 金额也为空' : '，请核对源票'))
        continue
      }

      const full = !matched || sn === '华登（实业）' || MOLD_KINDS.has(g.kind)
      const amount = leftUsd == null ? r2(g.total) : full ? leftUsd : r2(leftUsd * 0.967)
      const basis = leftUsd == null ? '取生成票合计' : full ? '取左侧 USD 原额' : '左侧 USD × 0.967'
      const dateDiffers = matched && leftDate != null && g.date != null && Math.floor(leftDate) !== Math.floor(g.date)
      const amountDiffers = matched && sn !== '华登（实业）' && leftUsd != null && (full || !g.hasDeduct) && Math.abs(g.total - amount) > 0.01
      const notes = []
      if (!matched) notes.push(missing)
      if (amountDiffers) {
        notes.push('与生成票合计有差异')
        anomalies.push(`${sn} 第${rowN}行 发票${invNo}：生成票合计 ${g.total}，台账金额 ${amount}`)
      }
      if (dateDiffers) {
        const showDate = serial => XLSX.SSF.format('yyyy-mm-dd', serial)
        notes.push(`源票日期 ${showDate(g.date)}，台账左侧 ${showDate(leftDate)}`)
      }
      const fill = applyLedgerFill({
        sheet: sn, row: rowN, I: date, J: invNo, K: amount, M: leftRm || KIND_RM[g?.kind] || '', nF: full ? 'full' : 'disc',
      }, r, overwrite)
      if (!fill.write.K && existingAmount != null && Math.abs(existingAmount - amount) > 0.01)
        notes.push(`已有 USD 金额与本次计算的 ${amount.toFixed(2)} 不同，请核对`)
      fills.push(fill)
      if (matched) st.gen++
      else st.left++
      if (!overwrite && right.hasAny) st.repaired++
      if (overwrite && right.hasAny) st.over++
      const status = !matched ? 'fallback' : overwrite && right.hasAny ? 'overwritten' : right.hasAny ? 'repaired' : 'generated'
      const reason = fill.write.K ? basis : '保留已有 USD 金额，补齐右侧空格'
      describe(status, [reason, ...notes].join('。'), {
        amount: fill.write.K ? amount : existingAmount, total: g?.total, needsReview: notes.length > 0,
      })
    }
  }
  return { fills, stat, reviewRows, anomalies, unfillable, crossMonth, skippedFilled }
}

// 把 fills 写进台账工作簿（就地修改）。数字格式从各 sheet 第 3 行复制，与 LibreOffice 宏填充一致。
// 同时按金额口径同步 N 列对账公式：K=D×0.967 的行 N==E*0.967-L，K=D 全额的行（模款/实业）N==E-L
// ——台账原件 8/9 月块两种公式混用（文员复制），不改会一批差额≠0；1-7 月手工行 100% 符合此对应。
export function fillHkbLedgerWorkbook(lwb, fills) {
  const COLS = { I: 8, J: 9, K: 10, M: 12, N: 13 }
  const fmtBySheet = new Map()
  const ranges = new Map()
  for (const sn of HKB_LEDGER_SHEETS) {
    const ws = lwb.Sheets[sn]; if (!ws) continue
    const get = (c) => ws[XLSX.utils.encode_cell({ r: 2, c })]?.z
    fmtBySheet.set(sn, { I: get(COLS.I), J: get(COLS.J) || '@', K: get(COLS.K) || '#,##0.00', M: get(COLS.M) })
  }
  // 行内缺 N 单元格时，向上找最近一个 N 单元格的数字格式
  const nFmt = (ws, r) => {
    for (let up = r - 1; up >= Math.max(0, r - 60); up--) {
      const c = ws[XLSX.utils.encode_cell({ r: up, c: COLS.N })]
      if (c && c.z) return c.z
    }
    return '#,##0.0'
  }
  for (const f of fills) {
    const ws = lwb.Sheets[f.sheet]; if (!ws) continue
    const fmt = fmtBySheet.get(f.sheet) || {}
    if (!ranges.has(f.sheet)) ranges.set(f.sheet, XLSX.utils.decode_range(ws['!ref'] ?? 'A1'))
    const range = ranges.get(f.sheet)
    const put = (col, cell) => {
      ws[XLSX.utils.encode_cell({ r: f.row - 1, c: COLS[col] })] = cell
      range.e.c = Math.max(range.e.c, COLS[col])
    }
    if ((f.write?.I ?? true) && f.I != null) put('I', { t: 'n', v: f.I, z: fmt.I })
    if (f.write?.J ?? true) put('J', { t: 's', v: String(f.J), z: fmt.J })
    if ((f.write?.K ?? true) && f.K != null) put('K', { t: 'n', v: f.K, z: fmt.K })
    if ((f.write?.M ?? true) && f.M) put('M', { t: 's', v: f.M, z: fmt.M })
    if (f.write?.N === false) continue
    refreshLedgerHkdAmount(ws, f.row, f.K)
    const nRef = XLSX.utils.encode_cell({ r: f.row - 1, c: COLS.N })
    const nF = f.nF === 'full' ? `E${f.row}-L${f.row}` : `E${f.row}*0.967-L${f.row}`
    // 用工作簿实际保留的 L 值更新 N 缓存，不假定手填港币金额等于 K×7.75。
    const dCell = ws[XLSX.utils.encode_cell({ r: f.row - 1, c: 3 })]
    const eCell = ws[XLSX.utils.encode_cell({ r: f.row - 1, c: 4 })]
    const E = eCell && typeof eCell.v === 'number' ? eCell.v
      : (dCell && typeof dCell.v === 'number' ? dCell.v : 0) * 7.75
    const existingHkd = ledgerNumber(ws['L' + f.row]?.v)
    const nV = (f.nF === 'full' ? E : E * 0.967) - (existingHkd ?? 0)
    const old = ws[nRef]
    put('N', old ? { ...old, t: 'n', v: nV, f: nF } : { t: 'n', v: nV, f: nF, z: nFmt(ws, f.row - 1) })
  }
  for (const [sheet, range] of ranges) lwb.Sheets[sheet]['!ref'] = XLSX.utils.encode_range(range)
  return lwb
}
