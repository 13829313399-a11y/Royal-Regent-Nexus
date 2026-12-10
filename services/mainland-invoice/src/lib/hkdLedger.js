// 华康D台账自动填充：把系统生成的发票回填到台账工作簿右侧大陆发票区（I日期/J发票号/K金额/M备注）。
// 规则（沿用华康B 台账口径，2026-10-06）：
//   - 右侧日期、同号票号与金额齐全时保留；资料不全时只补空格，右侧票号不一致时提示人工核对
//   - 台账本按块标题「…2026年X月份(…大陆发票)」分月；检测到标题带其他厂区（华康A/B 等）直接拒绝，防止传错簿
//   - 金额口径：普通票 K=左D×折率（思信印尼 ×0.98，其余 ×0.967）；纯模款票 K=左D 全额（不打折）；
//     订金/预付票（尾款票、订金票）K=系统票面 TOTAL（折后小计−订金，同华康B 扣减票口径）；
//     左D 缺失时回退用系统票面 TOTAL
//   - N 列对账公式按金额口径同步：打折行 =E*rate-L，全额行 =E-L（思印尼 rate=0.98）
//   - 生成 TOTAL 与台账计算口径实质不符（>0.01）时提示人工核对（订金票除外）
//   - 跨月行（发票年月≠所在块年月）不填，记入 crossMonth 前端提示
//   - 系统未匹配的票默认留待核对，经勾选才允许沿用左侧全额
//   - 货号太多拆了续票的票（基号/基号-1…）：台账一行对应整张票，按基号匹配、填整票 TOTAL
//   - 同票号多候选（ZURU/富格勒重复票号）按金额最接近取舍，仍有疑义记入 anomalies
// 注意：SheetJS 写 .xls 会丢全部公式，因此输出为 .xlsx（同华康B）。
import * as XLSX from 'xlsx'
import { invoiceRows } from './invoiceRows.js'
import { HKD_CUSTOMERS, hkdInvoiceTotal } from './huakangD.js'
import { applyLedgerFill, invoiceKey, ledgerNumber, ledgerRightState, refreshLedgerHkdAmount, retainLedgerFormulaCells } from './ledgerRowState.js'

const r2 = (x) => Math.round(x * 100) / 100

// 右侧列位（I=8, J=9, K=10, M=12, N=13）与左侧（A=0 日期, B=1 客名, C=2 发票NO, D=3 金额USD, F=5 备注）
const COLS = { I: 8, J: 9, K: 10, M: 12, N: 13 }
const MONTH_TITLE_RE = /(\d{4})年(\d{1,2})月份/
const FACTORY_RE = /华康\s*([A-D])|華康\s*([A-D])/
const isInvoiceHeading = value => /^(?:(?:[发發]票(?:NO|[号號](?:[码碼])?|[编編][号號]))|INVOICENO)$/i.test(
  String(value ?? '').replace(/[\s.：:]/g, ''),
)
const hasLedgerColumns = (sheet, rows) => {
  if (!sheet['!ref']) return false
  const range = XLSX.utils.decode_range(sheet['!ref'])
  return range.s.c === 0 && range.e.c >= COLS.K && rows.some(row =>
    isInvoiceHeading(row[2]) && isInvoiceHeading(row[COLS.J]) && /金[额額]|USD|AMOUNT/i.test(String(row[COLS.K] ?? '')),
  )
}

/** 台账里出现过的月份（块标题「X年Y月份」），供前端月份筛选；返回 { months, factory, titles } */
export function scanHkdLedgerMonths(lwb) {
  const months = new Set()
  const factories = new Set()
  const titles = new Set()
  const excludedSheets = []
  for (const sn of lwb.SheetNames) {
    const ws = lwb.Sheets[sn]; if (!ws) continue
    const rows = invoiceRows(ws)
    if (!hasLedgerColumns(ws, rows)) {
      if (rows.some(row => row.some(cell => MONTH_TITLE_RE.test(String(cell ?? ''))))) excludedSheets.push(sn)
      continue
    }
    for (const r of rows) {
      if (!r) continue
      for (const c of r) {
        const s = String(c ?? '')
        const m = s.match(MONTH_TITLE_RE)
        if (m && s.length < 80) {
          months.add(+m[2])
          titles.add(s)
          const f = s.match(FACTORY_RE)
          if (f) factories.add(f[1] || f[2])
        }
      }
    }
  }
  return {
    months: [...months].sort((a, b) => a - b),
    factory: factories.size === 1 ? [...factories][0] : null,
    factories: [...factories].sort(), titles: [...titles], excludedSheets,
  }
}

/** 票号 → 候选票列表（同票号多客人/多票时按金额最接近取舍） */
function buildGenMap(parsed) {
  const genMap = new Map()
  for (const inv of parsed.invoices) {
    const key = invoiceKey(inv.invNo)
    if (!genMap.has(key)) genMap.set(key, [])
    genMap.get(key).push(inv)
  }
  return genMap
}

const lineKinds = (inv) => {
  const kinds = new Set(inv.lines.map((l) => l.kind))
  return {
    allMold: inv.lines.length > 0 && [...kinds].every((k) => k === 'mold' || k === 'descOnly'),
    hasFee: kinds.has('fee'),
    hasDeposit: kinds.has('deposit') || !!inv.depMode,
  }
}

/**
 * 计算填充计划。
 * @param parsed parseHkdRecords 的结果（纯计算，无需先生成发票工作簿，秒出）
 * @param lwb 台账工作簿（XLSX.read 结果，建议 cellStyles:true 保留数字格式）
 * @param months 要填充的月份 Set（数字）；null/undefined = 全部
 * @param opts.overwrite true 时右侧已填的行也按规则重填；默认 false 跳过
 * @param opts.allowLeftFallback true 时允许未匹配票沿用左侧全额；默认等人工核对
 */
export function computeHkdLedgerFills(parsed, lwb, months = null, opts = {}) {
  const { overwrite = false, allowLeftFallback = false } = opts
  const { factories } = scanHkdLedgerMonths(lwb)
  if (factories.some(factory => factory !== 'D'))
    throw new Error('工作簿包含其他厂区的双栏台账，请单独选用华康 D 台账。')
  const genMap = buildGenMap(parsed)
  const fills = []
  const unfillable = []
  const anomalies = []
  const crossMonth = []
  const reviewRows = []
  const stat = {}
  let skippedFilled = 0
  const seen = new Set()           // 勾选月份块里出现过的票号（含已填跳过/无法填充的行）
  const blocksSelected = new Set() // 勾选范围内的「年-月」块

  for (const sn of lwb.SheetNames) {
    const ws = lwb.Sheets[sn]; if (!ws) continue
    const rows = invoiceRows(ws)
    const startRow = XLSX.utils.decode_range(ws['!ref'] ?? 'A1').s.r
    // 只处理有月份块标题的 sheet（台账），普通 sheet 跳过
    if (!hasLedgerColumns(ws, rows) || !rows.some(r => r.some(c => MONTH_TITLE_RE.test(String(c ?? ''))))) continue
    stat[sn] = { gen: 0, left: 0, skip: 0, over: 0, repaired: 0, kept: 0 }
    let curYear = null, curMonth = null
    for (let i = 0; i < rows.length; i++) {
      const rowN = startRow + i + 1
      const r = retainLedgerFormulaCells(ws, rows[i], rowN, overwrite)
      const titleCell = (r || []).find((c) => MONTH_TITLE_RE.test(String(c ?? '')))
      if (titleCell) {
        const tm = String(titleCell).match(MONTH_TITLE_RE)
        curYear = +tm[1]; curMonth = +tm[2]
        if (!months || months.has(curMonth)) blocksSelected.add(`${curYear}-${String(curMonth).padStart(2, '0')}`)
        continue
      }
      if (curMonth == null || (months && !months.has(curMonth))) continue
      const invNo = String(r[2] ?? '').trim()
      if (!invNo || invNo.includes('本页合计') || isInvoiceHeading(invNo)) continue
      seen.add(invoiceKey(invNo))
      const leftDate = ledgerNumber(r[0])
      const leftUsd = ledgerNumber(r[3])
      const leftRm = r[5] != null && r[5] !== '' ? String(r[5]) : ''
      const st = stat[sn]
      const right = ledgerRightState(r, invNo)
      const review = (status, reason, amount = null, needsReview = false, total = null) => {
        reviewRows.push({ sheet: sn, row: rowN, invoiceNo: invNo, status, reason, leftUsd, amount, needsReview, total })
      }
      if (right.conflict) {
        const reason = `大陆区已有票号 ${r[9]}，与香港区 ${invNo} 不同，保留原行`
        unfillable.push(`${sn} 第${rowN}行：${reason}`)
        review('blocked', reason, ledgerNumber(r[10]), true)
        st.skip++
        continue
      }
      if (right.complete && !overwrite) {
        skippedFilled++
        st.kept++
        review('kept', '右侧日期、票号、金额已齐全，保留原值', ledgerNumber(r[10]))
        continue
      }

      const addFill = (values, source, reason, needsReview = false, total = null) => {
        const fill = applyLedgerFill({ sheet: sn, row: rowN, ...values }, r, overwrite)
        const after = [...r]
        for (const col of ['I', 'J', 'K']) if (fill.write[col]) after[COLS[col]] = fill[col]
        if (!ledgerRightState(after, invNo).complete) {
          const blockedReason = '右侧日期或金额缺失或格式无效，请核对原有资料'
          unfillable.push(`${sn} 第${rowN}行 发票${invNo}：${blockedReason}`)
          review('blocked', blockedReason, ledgerNumber(r[10]), true, total)
          st.skip++
          return
        }
        fills.push(fill)
        st[source]++
        if (right.complete && overwrite) st.over++
        if (right.hasAny && !right.complete) st.repaired++
        const status = source === 'left' ? 'fallback' : right.complete && overwrite ? 'overwritten' : right.hasAny ? 'repaired' : 'generated'
        const amount = fill.write.K ? fill.K : ledgerNumber(r[10])
        if (!fill.write.K && Math.abs(amount - fill.K) > 0.01) {
          needsReview = true
          anomalies.push(`${sn} 第${rowN}行 发票${invNo}：右侧已有金额 ${amount}，本次算得 ${fill.K}，保留原值，请核对`)
        }
        const basis = fill.write.K ? reason : source === 'left'
          ? '记录中未匹配到发票，补齐资料并保留已有金额，请核对原票'
          : '补齐右侧资料并保留已有金额'
        review(status, basis, amount, needsReview, total)
      }

      const cands = genMap.get(invoiceKey(invNo)) || []

      // 同票号多候选：按「左D 期望金额」最接近取舍
      const rateOf = (inv) => HKD_CUSTOMERS[inv.customer]?.rate ?? 0.967
      const expectOf = (inv) => {
        if (leftUsd == null) return hkdInvoiceTotal(inv)
        const { allMold } = lineKinds(inv)
        return allMold ? leftUsd : leftUsd * rateOf(inv)
      }
      let g = null
      let needsReview = false
      if (cands.length === 1) g = cands[0]
      else if (cands.length > 1) {
        g = [...cands].sort((a, b) => Math.abs(hkdInvoiceTotal(a) - expectOf(a)) - Math.abs(hkdInvoiceTotal(b) - expectOf(b)))[0]
        const totals = cands.map((c) => r2(hkdInvoiceTotal(c)))
        if (new Set(totals).size > 1) {
          needsReview = true
          anomalies.push(`${sn} 第${rowN}行 发票${invNo}：同票号 ${cands.length} 张（${cands.map((c) => `${c.customer}¥${r2(hkdInvoiceTotal(c))}`).join('、')}），已按金额最接近取 ${g.customer}，请人工核对`)
        }
      }

      // 跨月行：发票所属年月与所在块不一致 → 不填，仅提示
      const dateParts = (serial) => {
        const d = new Date(Math.round((serial - 25569) * 86400000))
        return [d.getUTCFullYear(), d.getUTCMonth() + 1]
      }
      const [invYear, invMonth] = g?.ym ? [+g.ym.split('-')[0], +g.ym.split('-')[1]]
        : (leftDate != null ? dateParts(leftDate) : [null, null])
      if (invMonth != null && curMonth != null && (invMonth !== curMonth || (invYear != null && curYear != null && invYear !== curYear))) {
        const reason = `${invYear}年${invMonth}月票列在${curYear}年${curMonth}月块，请确认所属月份`
        crossMonth.push(`${sn} 第${rowN}行 发票${invNo}：${reason}`)
        review('blocked', reason, ledgerNumber(r[10]), true)
        st.skip++
        continue
      }

      if (g) {
        const rate = rateOf(g)
        const total = hkdInvoiceTotal(g)
        const { allMold, hasFee, hasDeposit } = lineKinds(g)
        let k, nF, reason
        if (hasDeposit) {
          // 订金/尾款票：K=票面 TOTAL（同华康B 扣减票口径），不做比例检查
          k = r2(total)
          nF = 'disc'
          reason = '订金或尾款，采用生成票面总额'
        } else if (allMold) {
          k = leftUsd != null ? leftUsd : r2(total)
          nF = 'full'
          reason = leftUsd != null ? '模款全额，采用左侧金额' : '左侧金额缺失，采用生成票面总额'
          if (leftUsd != null && Math.abs(total - leftUsd) > 0.01) {
            needsReview = true
            anomalies.push(`${sn} 第${rowN}行 发票${invNo}：生成TOTAL=${r2(total)}、左D=${leftUsd}（模款不打折）→ 用左D，请人工核对`)
          }
        } else if (leftUsd != null) {
          k = r2(leftUsd * rate)
          nF = 'disc'
          reason = `匹配发票，左侧金额 × ${rate}`
          if (Math.abs(total - k) > 0.01) {
            needsReview = true
            anomalies.push(`${sn} 第${rowN}行 发票${invNo}：生成TOTAL=${r2(total)}、左D×${rate}=${k} → 用左D×${rate}，请人工核对`)
          }
        } else {
          k = r2(total)
          nF = allMold ? 'full' : 'disc'
          reason = '左侧金额缺失，采用生成票面总额'
        }
        const date = leftDate != null ? leftDate : g.date
        const rm = leftRm || (allMold ? '模款' : (!invHasGoods(g) && hasFee ? '其他款' : ''))
        addFill({ I: date, J: invNo, K: k, M: rm, nF, rate }, 'gen', reason, needsReview, total)
      } else if (allowLeftFallback && leftDate != null && leftUsd != null) {
        addFill({ I: leftDate, J: invNo, K: leftUsd, M: leftRm, nF: 'full', rate: 1 }, 'left', '记录中未匹配到发票，沿用左侧金额，请核对原票', true)
      } else {
        const reason = leftDate != null && leftUsd != null
          ? '记录中未匹配到发票，请核对原票或选择按左侧原额回填'
          : '记录中未匹配到发票，左侧日期或金额不全'
        unfillable.push(`${sn} 第${rowN}行 ${curMonth}月 发票${invNo}：${reason}`)
        review('blocked', reason, ledgerNumber(r[10]), true)
        st.skip++
      }
    }
  }
  // 系统有、台账勾选月份块里没有的票（续票按基号整张计，见 genMap 口径）
  const onlySys = []
  for (const inv of parsed.invoices) {
    if (!inv.ym || !blocksSelected.has(inv.ym)) continue
    if (seen.has(invoiceKey(inv.invNo))) continue
    onlySys.push(`${inv.customer} ${inv.invNo}（${inv.ym}，票面总额 ${r2(hkdInvoiceTotal(inv))}）`)
  }
  return { fills, stat, anomalies, unfillable, crossMonth, onlySys, skippedFilled, reviewRows }
}

const invHasGoods = (inv) => inv.lines.some((l) => l.kind === 'goods' || l.kind === 'adj')

/** 把 fills 写进台账工作簿（就地修改）。数字格式从各 sheet 第 3 行复制（同华康B）。 */
export function fillHkdLedgerWorkbook(lwb, fills) {
  const fmtBySheet = new Map()
  const ranges = new Map()
  for (const f of fills) {
    if (fmtBySheet.has(f.sheet)) continue
    const ws = lwb.Sheets[f.sheet]; if (!ws) continue
    ranges.set(f.sheet, XLSX.utils.decode_range(ws['!ref'] ?? 'A1'))
    const get = (c) => ws[XLSX.utils.encode_cell({ r: 2, c })]?.z
    fmtBySheet.set(f.sheet, { I: get(COLS.I), J: get(COLS.J) || '@', K: get(COLS.K) || '#,##0.00', M: get(COLS.M) })
  }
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
    const range = ranges.get(f.sheet)
    const put = (col, cell) => {
      ws[XLSX.utils.encode_cell({ r: f.row - 1, c: COLS[col] })] = cell
      range.e.c = Math.max(range.e.c, COLS[col])
    }
    if ((f.write?.I ?? true) && f.I != null) put('I', { t: 'n', v: f.I, z: fmt.I })
    if (f.write?.J ?? true) put('J', { t: 's', v: String(f.J), z: fmt.J })
    if ((f.write?.K ?? true) && f.K != null) {
      put('K', { t: 'n', v: f.K, z: fmt.K })
      refreshLedgerHkdAmount(ws, f.row, f.K)
    }
    if ((f.write?.M ?? true) && f.M) put('M', { t: 's', v: f.M, z: fmt.M })
    if (f.write?.N === false) continue
    const rate = f.rate ?? 0.967
    const nF = f.nF === 'full' ? `E${f.row}-L${f.row}` : `E${f.row}*${rate}-L${f.row}`
    // 使用工作簿实际保留的 L 值计算 N 缓存，尊重手填或自定义港币金额。
    const dCell = ws[XLSX.utils.encode_cell({ r: f.row - 1, c: 3 })]
    const eCell = ws[XLSX.utils.encode_cell({ r: f.row - 1, c: 4 })]
    const E = eCell && typeof eCell.v === 'number' ? eCell.v
      : (dCell && typeof dCell.v === 'number' ? dCell.v : 0) * 7.75
    const existingHkd = ledgerNumber(ws['L' + f.row]?.v)
    const nV = (f.nF === 'full' ? E : E * rate) - (existingHkd ?? 0)
    const nRef = XLSX.utils.encode_cell({ r: f.row - 1, c: COLS.N })
    const old = ws[nRef]
    put('N', old ? { ...old, t: 'n', v: nV, f: nF } : { t: 'n', v: nV, f: nF, z: nFmt(ws, f.row - 1) })
  }
  for (const [sheet, range] of ranges) lwb.Sheets[sheet]['!ref'] = XLSX.utils.encode_range(range)
  return lwb
}
