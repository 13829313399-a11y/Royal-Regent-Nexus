import dayjs from 'dayjs'
import { type Material } from '../../api/client'
import { numToChinese, PO_ENTITY_META, type PoEntity } from '../../utils/poNumber'
import {
  formatPurchaseContractFonts,
  formatPurchaseContractTotals,
  roundPurchaseContractAmount,
  setPurchaseContractLineAmounts,
} from '../../utils/purchaseContractWorkbook'
import { purchaseLineSourceKey } from '../../utils/purchaseOrderMerge'
import { normalizeToolCurrency } from '../../utils/toolPrice'
import {
  foreignPrice,
  isHsyOrder,
  contractUnitLabel,
  shipQuantity,
  shipQuantityDigits,
  type PoDetail,
  type PoItem,
} from './PurchaseDomain'
import { PurchaseState } from './PurchaseState'
type State = ReturnType<typeof PurchaseState>
export function createContract({
  editing,
  items,
  form,
  resolveProductCode,
  loadPurchaseMaterials,
  askContractEntity,
  api,
}: {
  editing: State['editing']
  items: State['items']
  form: State['form']
  resolveProductCode: (code?: string) => string
  loadPurchaseMaterials: (items: PoItem[]) => Promise<Map<number, Material>>
  askContractEntity: (poNo: string) => Promise<PoEntity | null>
  api: typeof import('../../api/client').api
}) {
  async function buildContractSheet(po?: PoDetail) {
    const XLSX = await import('xlsx-js-style')
    const v = po || form.getFieldsValue()
    const contractItems = po ? (po.items ?? []) : items
    const number = v.po_no?.trim() || ''
    const poNo = number || String(po?.id ?? editing?.id)
    const supplier = v.supplier || ''
    // 自定义编号不能依据前四位或数据库 ID 推断买方。确认只用于本次合同。
    let entity: PoEntity | null
    if (/^IRRM/i.test(number)) entity = 'HD_GLOBAL'
    else if (/^IRRI/i.test(number)) entity = 'HD_INDUSTRY'
    else if (isHsyOrder(number)) entity = 'HSY'
    else {
      if (contractItems.some((line) => Number(line.price) && !line.currency?.trim())) {
        throw new Error(`采购单 ${poNo} 的非零单价缺少币种，请先核对采购明细`)
      }
      entity = await askContractEntity(poNo)
      if (!entity) return null
      if (entity !== 'HSY' && contractItems.some(
        (line) => Number(line.price) && normalizeToolCurrency(line.currency ?? '') !== 'USD',
      )) {
        throw new Error(`采购单 ${poNo} 含非美元单价，请核对合同主体与币种`)
      }
    }
    if (entity === 'HSY' && contractItems.some(foreignPrice)) {
      throw new Error(`采购单 ${poNo} 含未核对的外币单价，请先套用人民币报价或修正币种`)
    }
    const meta = PO_ENTITY_META[entity]
    const today = po?.order_date && dayjs(po.order_date).isValid() ? dayjs(po.order_date).toDate() : new Date()
    const todayStr =
      today.getFullYear() +
      '/' +
      String(today.getMonth() + 1).padStart(2, '0') +
      '/' +
      String(today.getDate()).padStart(2, '0')
    const todayCN = today.getFullYear() + '年' + (today.getMonth() + 1) + '月' + today.getDate() + '日'
    const deliveryDay = v.delivery_date ? dayjs(v.delivery_date) : null
    const deliveryDateCN = deliveryDay?.isValid()
      ? deliveryDay.year() + '年' + (deliveryDay.month() + 1) + '月' + deliveryDay.date() + '日'
      : todayCN.replace(String(today.getFullYear()), String(today.getFullYear() + 1))

    // 导出时从货号库补全英文名称和物料编码。PO 明细只保存物料 ID，不重复存储这两个可维护字段。
    const productCodes = [
      ...new Set(contractItems.map((it) => resolveProductCode(it.product_code)).filter(Boolean)),
    ]
    const materials = (
      await Promise.all(
        productCodes.map((code) =>
          api.get<Material[]>('/materials', { params: { code } }).then((r) => r.data || []),
        ),
      )
    ).flat()
    materials.push(...(await loadPurchaseMaterials(contractItems)).values())
    const materialById = new Map(materials.filter((m) => m.id != null).map((m) => [Number(m.id), m]))
    const normalize = (value: unknown) =>
      String(value ?? '')
        .trim()
        .toUpperCase()
        .replace(/[×*]/g, 'X')
        .replace(/\s+/g, '')
    const findMaterial = (item: PoItem) => {
      if (item.material_id != null) {
        const exact = materialById.get(Number(item.material_id))
        if (exact) return exact
      }
      const code = normalize(resolveProductCode(item.product_code))
      const name = normalize(item.material_name)
      const spec = normalize(item.spec)
      return materials.find(
        (m) => normalize(m.product_code) === code && normalize(m.name_zh) === name && normalize(m.spec) === spec,
      )
    }

    // 按 (货号+物料+规格) 聚合：合同数量/单位/单价使用走货口径，金额保持与采购口径一致。
    const merged = new Map<string, any>()
    for (const it of contractItems) {
      const material = findMaterial(it)
      const k =
        (it.material_id || '') +
        '||' +
        (it.product_code || '') +
        '||' +
        (it.material_name || '') +
        '||' +
        (it.spec || '') +
        '||' +
        purchaseLineSourceKey(it)
      const cur = merged.get(k) || {
        code: it.product_code || '',
        matName: it.material_name || '',
        spec: it.spec || '',
        unit: it.ship_unit || 'PCE',
        nameEn: material?.name_en || '',
        materialCode: material?.material_code || '',
        totalShipQty: 0,
        totalAmount: 0,
        totalPurchaseQty: 0,
      }
      const purchaseQty = Number(it.purchase_qty ?? (it.material_qty || 0) + (it.spoilage_qty || 0)) || 0
      cur.totalShipQty += shipQuantity(it)
      cur.totalAmount += purchaseQty * (Number(it.price) || 0)
      cur.totalPurchaseQty += purchaseQty
      merged.set(k, cur)
    }
    const mergedRows = [...merged.values()]
    let totalCents = 0
    // 与 Excel 的逐行 ROUND(..., 2) 后求和一致，大写和合计共用此金额。
    mergedRows.forEach((m) => (totalCents += Math.round(roundPurchaseContractAmount(m.totalAmount || 0) * 100)))
    const totalAmount = roundPurchaseContractAmount(totalCents / 100)

    const PAD = (n: number) => Array(n).fill('')
    const rows: any[][] = []
    rows.push([meta.name, ...PAD(7)])
    rows.push([meta.addr, ...PAD(7)])
    rows.push([meta.tel, ...PAD(7)])
    rows.push(['购销合同', ...PAD(7)])
    rows.push(PAD(8))
    rows.push(['甲方：', meta.name, '', '', '', '合同编号：', poNo, ''])
    rows.push(['乙方：', supplier, '', '', '', '日期：', todayStr, ''])
    rows.push(PAD(8))
    const hdrRow = 8
    rows.push([
      '货 号',
      '货品名称',
      '规格型号',
      '数量',
      '单位',
      '单 价 (' + meta.currency + ')',
      '金额',
      '备 注',
      '英文名称',
      '物料编码',
    ])
    const itemStart = rows.length
    for (const m of mergedRows) {
      const contractUnit = contractUnitLabel(m.unit)
      // D/F/G 由下方统一写入：数量沿用单位精度，单价按原金额反算。
      const remark = '数量：' + Number(m.totalPurchaseQty.toFixed(2)) + 'pcs'
      rows.push([m.code, m.matName, m.spec, '', contractUnit, '', '', remark, m.nameEn, m.materialCode])
    }
    rows.push(['以下空白！', '按工程签板生产！', '', '', '', '', '', ''])
    const sumRow = rows.length
    rows.push(['', '', '', '', '合计', '', Number(totalAmount.toFixed(2)), ''])
    rows.push(['', '', '', '', '大写', meta.currency === 'RMB' ? '人民币' : '美金', numToChinese(totalAmount), ''])
    // 交货说明紧接大写金额，避免中间出现无边框的空白格。
    const notesStart = rows.length
    rows.push(['1.  ' + deliveryDateCN + '前交货', ...PAD(7)])
    rows.push([
      meta.priceIncludesVAT ? '2.单价已含 13 %增值税，月结 90 天；' : '2.单价为美金单价，月结 90 天；',
      ...PAD(7),
    ])
    rows.push(['3、货物及部件质量符合国外现行最新标准', ...PAD(7)])
    rows.push(PAD(8))
    rows.push(['注意事项：', ...PAD(7)])
    rows.push(['甲乙双方经过友好协商，就甲方项目中订购以上清单共同达成如下合同条款：', ...PAD(7)])
    const paymentTerms =
      entity === 'HSY'
        ? '一.付款及结算条件:需方在收到PT ROYAL REGENT INDONESIA货款后与供方结算货款;供方在出货后15天内开出 13 %的增值税发票'
        : '一.付款及结算条件:需方在收到PT ROYAL REGENT INDONESIA货款后与供方结算货款'
    rows.push([paymentTerms, ...PAD(7)])
    rows.push(['二.包装条款：纸箱打托', ...PAD(7)])
    rows.push(['三.解决合同纠纷的方式：如有异议，经双方协商同意之后，方可修改本合同。', ...PAD(7)])
    rows.push(['四.此合同传真件与正本具有相同法律效力', ...PAD(7)])
    if (meta.priceIncludesVAT) rows.push(['五.此单价含税及送货运费', ...PAD(7)])
    rows.push(PAD(8))
    rows.push(['甲方盖章：', meta.name, '', '', '乙方盖章：', supplier, '', ''])
    rows.push(['日期：', todayStr, '', '', '日期：', todayStr, '', ''])

    const ws = XLSX.utils.aoa_to_sheet(rows)
    const firstItemExcelRow = itemStart + 1
    const lastItemExcelRow = itemStart + mergedRows.length
    for (let r = itemStart; r < itemStart + mergedRows.length; r++) {
      const item = mergedRows[r - itemStart]
      setPurchaseContractLineAmounts(
        ws,
        r + 1,
        item.totalShipQty,
        item.totalAmount,
        shipQuantityDigits(item.unit),
        item.unit,
      )
    }
    const totalAddr = XLSX.utils.encode_cell({ r: sumRow, c: 6 })
    const totalFormula = mergedRows.length ? `ROUND(SUM(G${firstItemExcelRow}:G${lastItemExcelRow}),2)` : '0'
    ;(ws as any)[totalAddr] = {
      t: 'n',
      v: Number(totalAmount.toFixed(2)),
      f: totalFormula,
      z: meta.currencySymbol ? `"${meta.currencySymbol}"#,##0.00` : '#,##0.00',
    }
    ws['!merges'] = []
    const mg = (sR: number, sC: number, eR: number, eC: number) =>
      ws['!merges']!.push({ s: { r: sR, c: sC }, e: { r: eR, c: eC } })
    mg(0, 0, 0, 7)
    mg(1, 0, 1, 7)
    mg(2, 0, 2, 7)
    mg(3, 0, 3, 7)
    mg(5, 1, 5, 4)
    mg(5, 6, 5, 7)
    mg(6, 1, 6, 4)
    mg(6, 6, 6, 7)
    for (let r = notesStart; r < rows.length - 2; r++) {
      if (String(rows[r][0] || '')) mg(r, 0, r, 7)
    }
    mg(rows.length - 2, 1, rows.length - 2, 3)
    mg(rows.length - 2, 5, rows.length - 2, 7)
    mg(rows.length - 1, 1, rows.length - 1, 3)
    mg(rows.length - 1, 5, rows.length - 1, 7)
    // 反算单价可能带较长小数；保留数值精度并预留显示宽度，避免原生表格显示 ###。
    ws['!cols'] = [
      { wch: 12 },
      { wch: 22 },
      { wch: 16 },
      { wch: 10 },
      { wch: 8 },
      { wch: 20 },
      { wch: 13 },
      { wch: 18 },
      { wch: 32 },
      { wch: 16 },
    ]
    const rowH: any[] = [
      { hpt: 30 },
      { hpt: 18 },
      { hpt: 18 },
      { hpt: 24 },
      { hpt: 10 },
      { hpt: 22 },
      { hpt: 22 },
      { hpt: 10 },
      { hpt: 26 },
    ]
    // 所有物料明细行使用相同行高；多行名称/规格仍可完整换行显示。
    for (let r = itemStart; r < itemStart + mergedRows.length; r++) rowH[r] = { hpt: 45 }
    rowH[itemStart + mergedRows.length] = { hpt: 24 }
    ws['!rows'] = rowH

    const center = { horizontal: 'center', vertical: 'center', wrapText: true }
    const left = { horizontal: 'left', vertical: 'center', wrapText: true }
    const border = {
      top: { style: 'thin' },
      bottom: { style: 'thin' },
      left: { style: 'thin' },
      right: { style: 'thin' },
    }
    const setStyle = (r: number, c: number, st: any) => {
      const a = XLSX.utils.encode_cell({ r, c })
      if (!(ws as any)[a]) (ws as any)[a] = { t: 's', v: '' }
      ;(ws as any)[a].s = st
    }
    setStyle(0, 0, { font: { bold: true, sz: 22 }, alignment: center })
    setStyle(1, 0, { font: { sz: 12 }, alignment: center })
    setStyle(2, 0, { font: { sz: 12 }, alignment: center })
    setStyle(3, 0, { font: { bold: true, sz: 18 }, alignment: center })
    for (const r of [5, 6]) {
      setStyle(r, 0, { font: { sz: 12 }, alignment: { horizontal: 'right', vertical: 'center' } })
      setStyle(r, 1, { font: { sz: 12 }, alignment: left })
      setStyle(r, 5, { font: { sz: 12 }, alignment: { horizontal: 'right', vertical: 'center' } })
      setStyle(r, 6, { font: { sz: 12, bold: true }, alignment: left })
    }
    for (let c = 0; c < 10; c++)
      setStyle(hdrRow, c, {
        font: { bold: true, sz: 12 },
        alignment: center,
        border,
        ...(c >= 8 ? { fill: { patternType: 'solid', fgColor: { rgb: 'FFFF00' } } } : {}),
      })
    for (let r = itemStart; r <= sumRow + 1; r++)
      for (let c = 0; c < 8; c++) setStyle(r, c, { font: { sz: 11 }, alignment: center, border })
    for (let r = itemStart; r < itemStart + mergedRows.length; r++) {
      for (let c = 8; c < 10; c++)
        setStyle(r, c, {
          font: { sz: 11 },
          alignment: center,
          border,
          fill: { patternType: 'solid', fgColor: { rgb: 'FFFF00' } },
        })
    }
    for (let r = notesStart; r < rows.length - 2; r++) setStyle(r, 0, { font: { sz: 11 }, alignment: left })
    // 三条合同说明各自加完整格子边框，与上方明细表保持一致。
    for (let r = notesStart; r < notesStart + 3; r++) {
      for (let c = 0; c < 8; c++) setStyle(r, c, { font: { sz: 11 }, alignment: left, border })
    }
    for (const r of [rows.length - 2, rows.length - 1]) {
      setStyle(r, 0, { font: { sz: 12 }, alignment: { horizontal: 'right', vertical: 'center' } })
      setStyle(r, 1, { font: { sz: 12 }, alignment: left })
      setStyle(r, 4, { font: { sz: 12 }, alignment: { horizontal: 'right', vertical: 'center' } })
      setStyle(r, 5, { font: { sz: 12 }, alignment: left })
    }

    formatPurchaseContractTotals(ws, sumRow)
    formatPurchaseContractFonts(ws)
    return { ws, poNo, supplier, entity }
  }
  return { buildContractSheet }
}
