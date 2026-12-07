import { receiptChargeRatio } from '../../utils/shipmentPurchase'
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
    const recent = poList.slice(0, 200)
    const dets = await Promise.all(
      recent.map((p) =>
        api
          .get<any>(`/purchase/${p.id}`)
          .then((r) => r.data)
          .catch(() => null),
      ),
    )
    for (const po of dets.filter(Boolean)) {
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

  setEditorDirty(true)
  setItems((its) => {
    const merged = [...its, ...newItems].map((it, i) => ({ ...it, seq: i + 1 }))
    loadMatsForItems(merged.map((x) => x.material_id))
    return merged
  })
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
