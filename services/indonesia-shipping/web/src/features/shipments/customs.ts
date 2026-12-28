import { type Dictionaries } from '../../api/client'
import { getSessionGeneration } from '../../auth/permissions'
import { validateExportSession } from '../../auth/validateExportSession'
import { publicAsset } from '../../deployment'
import { detachedShipmentPackingTotals } from '../../utils/shipmentOutboundBatchLink'
import { parseShipmentPacking, shipmentGrossPerPc } from '../../utils/shipmentWeight'
import { type ShipmentContext } from './types'
export async function computeValidation(ctx: ShipmentContext): Promise<{ hard: string[]; warn: string[] }> {
  const { form, api, matMap, items, consolidatedItems, decimals, effectiveWeighingQty } = ctx

  const v = form.getFieldsValue()
  const hard: string[] = [],
    warn: string[] = []
  if (!(v.container_no || '').trim()) hard.push('整柜信息：柜号必填')
  if (!v.ship_date) hard.push('整柜信息：走柜日期必填')
  if (!v.load_date) warn.push('整柜信息：未填写装柜日期，导出文件名将标注“未填装柜日期”')
  if (!v.rate || v.rate <= 0) hard.push('整柜信息：汇率必须 > 0')
  if (!items.length) warn.push('没有任何明细行（对应旧系统“未勾选需填物料”）')
  // 警告需要物料毛/净重：按 material_id 批量取
  const ids = [...new Set(items.map((it) => it.material_id).filter((x): x is number => x != null && x > 0))]
  const matById = new Map<number, any>(matMap)
  if (ids.length) {
    try {
      const { data } = await api.get<any[]>('/materials/by-ids', { params: { ids: ids.join(',') } })
      for (const m of data || []) if (m.id != null) matById.set(m.id, m)
    } catch {}
  }
  const physicalBySource = new Map(
    consolidatedItems.flatMap((group) => group.sources.map((source) => [source._rowKey, group] as const)),
  )
  const detachedPacking = detachedShipmentPackingTotals(items, matMap)
  items.forEach((it, i) => {
    const tag = `行${i + 1}（物料#${it.material_id ?? '-'} ${it.formula_name ?? ''}）：`
    const physical = detachedPacking.get(it._rowKey) ||
      (it.material_snapshot?.shipment_outbound_link_group ? physicalBySource.get(it._rowKey) || it : it)
    if (!it.outbound_id) warn.push(tag + '未关联具体出库记录，不参与出库余额校验')
    if (!(Number(physical.kg) > 0)) hard.push(tag + '申报数量必须 > 0（按申报单位）')
    if (!(Number(it.qty) > 0)) hard.push(tag + '送货数量必须 > 0')
    if (!(Number(it.cartons) > 0)) hard.push(tag + '箱数必须 > 0')
    const packing = parseShipmentPacking(it.qty_per_carton)
    if (packing.mode === 'invalid') hard.push(tag + '每箱数量格式不合法（例如“3000”或“1-2/3000 3/4000”）')
    if (
      packing.mode === 'ranges' &&
      Number(physical.qty) > 0 &&
      Math.abs(packing.totalQty - Number(physical.qty)) > 0.0001
    )
      warn.push(tag + `每箱数量分段合计 ${packing.totalQty} 与送货数量 ${physical.qty} 不一致`)
    if (!(Number(it.price) > 0)) hard.push(tag + '采购单价必须 > 0')
    if (decimals(it.kg) > 4) hard.push(tag + '申报数量小数超过 4 位')
    // Per-piece purchase prices may need more than four decimal places.
    // Display precision must not reject or round the source PO price.
    if (it.pallet && !/^\d+-\d+\/.+/.test(it.pallet) && !/^\d+-\d+$/.test(it.pallet))
      hard.push(tag + '卡板格式不合法（"1-22/2卡" 或 "1-22"）')
    const m = it.material_id != null ? matById.get(it.material_id) : null
    if (
      m &&
      shipmentGrossPerPc(m.weight_per_carton, effectiveWeighingQty(it, m)) > 0 &&
      Number(m.net_per_pc) &&
      shipmentGrossPerPc(m.weight_per_carton, effectiveWeighingQty(it, m)) < Number(m.net_per_pc)
    )
      warn.push(tag + '单个毛重 < 单个净重')
    if (!it.supplier) warn.push(tag + '供应商为空')
    if (!it.po_no) warn.push(tag + '采购单号为空')
    if (!it.contract_no) warn.push(tag + '合同号为空')
  })
  return { hard, warn }
}

export async function runValidation(ctx: ShipmentContext) {
  const { setValOpen, setValReport, computeValidation } = ctx

  const rep = await computeValidation()
  setValReport(rep)
  setValOpen(true)
}

export function customsTemplateName(customer?: string) {
  return String(customer || '').toUpperCase().includes('RRI')
    ? 'template-customs-rri.xlsx'
    : 'template-customs-rrm.xlsx'
}

export async function exportShipmentExcel(ctx: ShipmentContext) {
  const {
    editing,
    creating,
    setValReport,
    dirtyMatIds,
    setExporting,
    form,
    message,
    api,
    matMap,
    items,
    computeValidation,
  } = ctx

  const exportGeneration = getSessionGeneration()
  if (ctx.editorLoadState.current !== 'ready' || ctx.sheetWritePending.current) return
  if (!editing) {
    message.warning('请先打开一票走货')
    return
  }
  if (!(await validateExportSession(exportGeneration))) return
  const v = form.getFieldsValue()
  if (!String(v.customer || '').trim()) {
    message.warning('请在“走货基本资料”中选择客户／合同发票主体')
    return
  }
  const rep = await computeValidation()
  if (rep.hard.length || rep.warn.length) {
    setValReport(rep)
    message.warning(`发现 ${rep.hard.length + rep.warn.length} 项待核对问题，仍将导出；正式报关前请运行核对`)
  }

  setExporting(true)
  try {
    const { buildCustomsWorkbook, customsFileName, dataUrlToBytes, isIndonesiaDocument } =
      await import('../../utils/customsExport')
    // 1) RRI/RRM 模板本身已按顺序预留多份合同、发票和装箱单；整票只生成一个工作簿。
    const templateName = customsTemplateName(v.customer)
    const [tplResp, indonesiaTplResp] = await Promise.all([
      fetch(publicAsset(import.meta.env.BASE_URL, templateName)),
      fetch(publicAsset(import.meta.env.BASE_URL, 'template-customs.xlsx')),
    ])
    if (!tplResp.ok) throw new Error(`模板加载失败 ${templateName} (HTTP ${tplResp.status})`)
    if (!indonesiaTplResp.ok) throw new Error(`印尼单据模板加载失败 (HTTP ${indonesiaTplResp.status})`)
    const [templateBuffer, indonesiaTemplateBuffer] = await Promise.all([
      tplResp.arrayBuffer(),
      indonesiaTplResp.arrayBuffer(),
    ])
    // 2) 物料富化：products → materials by code → material_id 映射
    const { data: prods } = await api.get<any[]>('/products')
    const productHs = new Map<string, { hsCN?: string; hsID?: string }>()
    for (const p of prods) productHs.set(p.code, { hsCN: p.hs_cn, hsID: p.hs_id })
    const materials = new Map<number, any>()
    const { data: usedMaterials } = await api.get<any[]>('/materials/by-ids', {
      params: {
        ids: [...new Set(items.map((it) => it.material_id).filter((id) => id != null && id > 0))].join(','),
      },
    })
    for (const m of usedMaterials) if (m.id != null) materials.set(m.id, m)
    for (const id of dirtyMatIds) if (id > 0 && matMap.has(id)) materials.set(id, matMap.get(id))
    for (const it of items)
      if (it.material_snapshot && it.material_id != null) materials.set(it.material_id, matMap.get(it.material_id))
    // 3) 图片：对用到的物料按 image_id 拉 dataURL → bytes
    const images = new Map<number, { bytes: Uint8Array; ext: string }>()
    for (const it of items) {
      const image = it.material_snapshot && matMap.get(it.material_id!)?.image
      if (image && it.material_id != null) {
        const parsed = dataUrlToBytes(image)
        if (parsed) images.set(it.material_id, parsed)
      }
    }
    const withImg = items
      .map((it) => (it.material_id != null ? materials.get(it.material_id) : null))
      .filter((m: any) => m && m.image_id && items.some((it) => !it.material_snapshot && it.material_id === m.id))
    await Promise.all(
      withImg.map(async (m: any) => {
        try {
          const { data } = await api.get<{ data_url?: string }>(`/images/${m.image_id}`)
          const parsed = data?.data_url ? dataUrlToBytes(data.data_url) : null
          if (parsed) images.set(m.id, parsed)
        } catch {}
      }),
    )
    const exportItems = items.some((item) => Number(item.purchase_basis_id) > 0)
      ? await ctx.readPurchaseBasis(items, creating ? undefined : editing.id)
      : items
    // 4) 生成
    const form2 = {
      customer: v.customer,
      containerNo: v.container_no,
      containerCount: v.container_count,
      shipDate: v.ship_date,
      loadDate: v.load_date,
      blNo: v.bl_no,
      rate: v.rate,
    }
    const { documentSellerForLine, supplierForLine } = await import('../../utils/supplierProfiles')
    const { data: dictionaries } = await api.get<Dictionaries>('/dictionaries')
    const sellerKeys = new Set<string>()
    for (const item of items) {
      const material = materials.get(item.material_id!)
      const seller = isIndonesiaDocument(item)
        ? supplierForLine(item.supplier || material?.supplier || '', dictionaries.suppliers || [], true)
        : documentSellerForLine(
            item.supplier || material?.supplier || '',
            item.customs_company || material?.customs_company || '',
            dictionaries.suppliers || [],
            true,
          )
      sellerKeys.add(String(seller.id || seller.full || seller.keyword || '未填卖方'))
    }
    const fname = customsFileName(form2)
    const blob = await buildCustomsWorkbook({
      templateBuffer,
      indonesiaTemplateBuffer,
      items: exportItems,
      materials,
      productHs,
      images,
      form: form2,
      supplierProfiles: dictionaries.suppliers || [],
    })
    if (!(await validateExportSession(exportGeneration))) return
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = fname
    document.body.appendChild(a)
    a.click()
    setTimeout(() => {
      URL.revokeObjectURL(a.href)
      a.remove()
    }, 1000)
    message.success(`已生成 1 个工作簿（${sellerKeys.size} 家卖方）：${fname}`)
  } catch (e: any) {
    // 模板 fetch / 生成工作簿 抛的是普通 Error（非 axios），拦截器不覆盖，需自行提示
    message.error('导出失败：' + (e?.response?.data?.error ?? e?.message ?? e))
  } finally {
    setExporting(false)
  }
}
