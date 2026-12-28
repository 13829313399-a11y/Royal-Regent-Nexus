import { receiptChargeRatio, refreshShipmentPurchaseBasis, shipmentUsesDeclarationPrice } from '../../utils/shipmentPurchase'
import { shipmentDateOnly } from '../../utils/shipmentDates'
import { shipmentScope } from '../../utils/shipmentOrder'
import { shipmentQuantityUnit } from '../../utils/shipmentOutboundLink'
import { shipmentSheetCurrency } from '../../utils/shipmentSheet'
import type { PoItem, PoSummary } from '../purchase/PurchaseDomain'
import { isPaperRope, shipmentKgWeight, shipmentWeightQuantity } from '../../utils/shipmentWeight'
import { type ShipmentItem, type ShipmentSummary, type ShipmentContext } from './types'
export async function load(ctx: ShipmentContext) {
  const { setRows, setLoading, api } = ctx

  const request = ++ctx.listRequest.current
  ctx.setListError('')
  setLoading(true)
  try {
    const { data } = await api.get<ShipmentSummary[]>('/shipments')
    if (request === ctx.listRequest.current) setRows(Array.isArray(data) ? data : [])
  } catch (error) {
    if (request === ctx.listRequest.current) ctx.setListError((error as Error).message || '走货目录加载失败')
  } finally {
    if (request === ctx.listRequest.current) setLoading(false)
  }
}

export async function loadCustomers(ctx: ShipmentContext) {
  const { setCustomers, api } = ctx

  try {
    const { data } = await api.get<string[]>('/customers')
    setCustomers(data || [])
  } catch {}
}

export async function loadLatestSchedule(ctx: ShipmentContext) {
  const { setSchedRows, api } = ctx

  try {
    const { data } = await api.get<{ raw_rows?: string }>('/schedules/latest')
    const parsed = data.raw_rows ? JSON.parse(data.raw_rows) : []
    setSchedRows(Array.isArray(parsed) ? parsed : [])
  } catch {}
}

export async function buildMatToPo(ctx: ShipmentContext): Promise<Map<number, { po: any; it: any }>> {
  const { api } = ctx

  const matToPo = new Map<number, { po: any; it: any }>()
  try {
    const { data: poList } = await api.get<any[]>('/purchase')
    const recent = poList.filter(po => po.status !== 'cancelled' && po.merged_into_id == null).slice(0, 200)
    const dets = await Promise.all(
      recent.map((p) =>
        api
          .get<any>(`/purchase/${p.id}`, { params: { shipment_id: ctx.editing?.id ?? 0 } })
          .then((r) => r.data)
          .catch(() => null),
      ),
    )
    for (const po of dets) {
      if (!po || po.status === 'cancelled' || po.merged_into_id != null) continue
      for (const it of po.items ?? []) {
        if (!it.material_id) continue
        const cur = matToPo.get(it.material_id)
        if (!cur || (po.created_at && cur.po.created_at && po.created_at > cur.po.created_at)) {
          matToPo.set(it.material_id, { po, it })
        }
      }
    }
  } catch {}
  return matToPo
}

export function makeItem(
  _ctx: ShipmentContext,
  m: any,
  qty: number,
  opts: { poInfo?: { po: any; it: any }; poNo?: string; productUse?: string; outboundId?: number } = {},
): ShipmentItem {
  const kg = shipmentKgWeight(m.unit_kg, qty, m.net_per_pc, m.name_zh)
  const qtyPerCarton = Number(m.qty_per_carton) || 0
  const cartons = qtyPerCarton > 0 ? Math.ceil(qty / qtyPerCarton) : 0
  const poInfo = opts.poInfo
  return {
    outbound_id: opts.outboundId,
    material_id: m.id,
    qty,
    kg,
    cartons,
    qty_per_carton: qtyPerCarton > 0 ? String(qtyPerCarton) : '',
    weighing_qty: shipmentWeightQuantity(m.name_zh, qtyPerCarton),
    purchase_unit: poInfo?.it?.purchase_unit || (isPaperRope(m.name_zh) ? '米' : '个'),
    price: poInfo?.it?.price ?? 0,
    purchase_charge_ratio: receiptChargeRatio(poInfo?.it),
    purchase_basis_id: poInfo?.it?.purchase_basis_id,
    purchase_charge_limit: poInfo?.it?.purchase_charge_limit,
    currency: poInfo?.it?.currency ?? 'US$',
    po_no: opts.poNo ?? poInfo?.po?.po_no ?? '',
    po_date: poInfo?.po?.order_date ?? '',
    supplier: poInfo?.po?.supplier ?? m.supplier ?? '',
    customs_company: m.customs_company ?? '',
    bl_head: '',
    contract_no: '',
    contract_date: '',
    invoice_no: '',
    invoice_date: '',
    invoice_price: poInfo?.it?.price ?? 0,
    product_use: opts.productUse ?? '',
    formula_name: m.name_zh ?? '',
  }
}

export async function loadMatsByCodes(ctx: ShipmentContext, codes: string[]): Promise<Map<string, any[]>> {
  const { api } = ctx

  const uniq = [...new Set(codes.filter(Boolean))]
  const map = new Map<string, any[]>()
  await Promise.all(
    uniq.map(async (code) => {
      try {
        const { data } = await api.get<any[]>('/materials', { params: { code } })
        map.set(code, Array.isArray(data) ? data.filter((m) => m.active !== false) : [])
      } catch {
        map.set(code, [])
      }
    }),
  )
  return map
}

export function appendItems(ctx: ShipmentContext, newItems: ShipmentItem[]) {
  const { setEditorDirty, setItems, loadMatsForItems } = ctx

  setItems((its) => {
    const merged = [...its, ...newItems].map((it, i) => ({ ...it, seq: i + 1 }))
    loadMatsForItems(merged.map((x) => x.material_id))
    return merged
  })
  setEditorDirty(true)
}

export async function loadMatsForItems(ctx: ShipmentContext, idsRaw: (number | undefined)[], force = false) {
  const { setMatMap, editorSession, api, matMap } = ctx

  const session = editorSession.current
  const ids = [...new Set(idsRaw.filter((x): x is number => x != null && x > 0))]
  const missing = force ? ids : ids.filter((id) => !matMap.has(id))
  if (!missing.length) return
  try {
    const { data } = await api.get<any[]>('/materials/by-ids', { params: { ids: missing.join(',') } })
    if (editorSession.current !== session) return
    setMatMap((prev) => {
      const next = new Map(prev)
      for (const m of data || []) if (m.id != null) next.set(m.id, m)
      return next
    })
  } catch {}
}

type PurchaseSource = PoSummary & {
  items: (PoItem & Pick<ShipmentItem, 'purchase_basis_id' | 'purchase_charge_limit'>)[]
}

// A persisted, unlinked row is matched by PO number + real material ID, not
// the editor-only purchase_basis_id. Resolve just the changed rows before
// committing the draft so display, save, export and reopen use the same line.
export async function resolveEditedPurchaseOrders(
  ctx: ShipmentContext, before: ShipmentItem[], proposed: ShipmentItem[],
  currencyEdits: Set<number | undefined>, checkCurrent: () => void,
) {
  const pending = new Map<string, ShipmentItem[]>()
  for (const [index, item] of proposed.entries()) {
    const number = item.po_no || ''
    if (number === (before[index].po_no || '')) continue
    // The sheet editor supplied private copies. Never touch the visible rows
    // until every changed source in the entire paste has been validated.
    item.purchase_basis_id = item.purchase_charge_limit = item.purchase_charge_ratio = undefined
    if (shipmentUsesDeclarationPrice(item)) continue
    if (!number) {
      item.po_date = ''
      item.price = 0
      item.invoice_price = undefined
      continue
    }
    if (!pending.has(number)) pending.set(number, [])
    pending.get(number)!.push(item)
  }
  if (!pending.size) return

  const shipmentId = ctx.editing?.id ?? 0
  const { data: orders } = await ctx.api.get<PoSummary[]>('/purchase')
  checkCurrent()
  const selected = new Map<string, number>()
  for (const order of orders) {
    if (!order.po_no || !pending.has(order.po_no)) continue
    if (selected.has(order.po_no)) throw new Error(`采购单号 ${order.po_no} 不唯一，请核对采购来源`)
    if (order.status === 'cancelled') throw new Error(`采购单 ${order.po_no} 已取消，请重新选择`)
    selected.set(order.po_no, order.id)
  }
  const requests = [...pending].map(([number, rows]) => {
    const id = selected.get(number)
    if (!id) throw new Error(`未找到有效采购单 ${number}，请核对采购单号`)
    return { number, rows, id }
  })
  // One detail request per distinct order, with bounded concurrency on paste.
  for (let start = 0; start < requests.length; start += 6) {
    await Promise.all(requests.slice(start, start + 6).map(async ({ number, rows, id }) => {
      const { data: po } = await ctx.api.get<PurchaseSource>(`/purchase/${id}`, { params: { shipment_id: shipmentId } })
      checkCurrent()
      if (po.po_no !== number || po.status === 'cancelled')
        throw new Error(`采购单 ${number} 已变化，请重新核对`)
      for (const row of rows) {
        const materialId = row.material_snapshot?.id ?? row.material_id
        const matches = po.items.filter(line => line.material_id === materialId)
        if (!materialId || materialId < 0 || matches.length !== 1)
          throw new Error(`采购单 ${number} 无法唯一匹配物料 #${materialId || '未选择'}，请核对采购来源`)
        const line = matches[0]
        const limit = line.purchase_charge_limit
        if (!Number.isInteger(line.purchase_basis_id) || !(Number(line.purchase_basis_id) > 0)
          || (limit !== null && (!Number.isFinite(limit) || Number(limit) < 0))
          || !Number.isFinite(line.price) || Number(line.price) < 0 || !line.currency)
          throw new Error(`采购单 ${number} 的计费资料不完整，请核对后重试`)
        const material = ctx.matMap.get(row.material_id!)
        const unit = line.purchase_unit || (isPaperRope(material?.name_zh) ? '米' : '个')
        if (Number(row.qty) > 0 && row.purchase_unit && shipmentQuantityUnit(row.purchase_unit) !== shipmentQuantityUnit(unit))
          throw new Error(`采购单 ${number} 的采购单位不一致，请先核对送货数量`)
        const currency = shipmentSheetCurrency(line.currency)
        if (currencyEdits.has(row._rowKey) && row.currency !== currency)
          throw new Error(`所填币种与采购单 ${number} 不一致，请核对后重试`)
        const supplier = po.supplier || material?.supplier || ''
        if (row.carton_group && shipmentScope(row, ctx.matMap) !== shipmentScope({ ...row, supplier }, ctx.matMap))
          throw new Error('采购单供应商发生变化，请先取消合并箱数再更换采购单')
        Object.assign(row, {
          supplier, po_date: shipmentDateOnly(po.order_date), purchase_unit: unit,
          price: line.price, currency, invoice_price: undefined,
          purchase_basis_id: line.purchase_basis_id, purchase_charge_limit: limit,
          purchase_charge_ratio: receiptChargeRatio(line),
        })
      }
    }))
  }
}

export async function readPurchaseBasis(ctx: ShipmentContext, values: ShipmentItem[], shipmentId?: number) {
  const ids = [...new Set(values.filter(item => Number(item.purchase_basis_id) > 0).map(item => item.purchase_basis_id!))]
  const requests = []
  for (let start = 0; start < ids.length; start += 500) {
    requests.push(ctx.api.get<Array<{ purchase_basis_id: number; purchase_charge_limit: number | null }>>(
      '/shipments/purchase-basis', { params: { ids: ids.slice(start, start + 500).join(','), shipment_id: shipmentId } },
    ))
  }
  return refreshShipmentPurchaseBasis(values, (await Promise.all(requests)).flatMap(r => r.data))
}
