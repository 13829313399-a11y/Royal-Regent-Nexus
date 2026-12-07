import { orderGateway } from './orderGateway.ts'
// Local synthetic examples only. The HTTP preview rejects every write before this dispatcher.
export function shipmentGateway(readOnly = false) {
  const orders = orderGateway(readOnly),
    summaries = ['draft', 'loaded', 'shipped', 'arrived'].map((status, i) => ({
      id: 11 + i,
      container_no: ['TEST-68-ROWS', 'TEST-LOAD-FAILURE', 'TEST-SLOW-MATERIALS', 'TEST-MERGED-CARTONS'][i],
      status,
      customer: i < 2 ? 'RRI' : 'RRM',
      item_count: [68, 1, 2, 4][i],
      bl_no: 'DEMO-SEAL-' + (i + 1),
      container_count: 1,
      rate: 0.93,
      ship_date: '2026-11-02',
      load_date: '2026-11-03',
    }))
  const mat = (id: number) => ({
    id,
    product_code: 'DEMO-' + String(id).padStart(3, '0'),
    name_zh: '合成包装件 ' + String(id).padStart(3, '0'),
    name_en: 'Fixture part ' + id,
    spec: '10 × 20 mm',
    unit_kg: 'KGM',
    category: '五金',
    net_per_pc: 0.2,
    weight_per_carton: 2,
    length: 10,
    width: 20,
    height: 5,
    hs_cn: '7318159090',
    hs_id: '73181590',
    supplier: '合成供应商',
  })
  const items = Array.from({ length: 68 }, (_, i) => ({
    id: i + 1,
    seq: i + 1,
    material_id: i + 1,
    material_snapshot: mat(i + 1),
    qty: 100 + i,
    kg: (100 + i) * 0.2,
    cartons: 2,
    weighing_qty: 10,
    qty_per_carton: '50',
    purchase_unit: '个',
    price: 0.5,
    currency: 'US$',
    supplier: '合成供应商',
    po_no: 'IRRIHS-DEMO-' + (1 + Math.floor(i / 20)),
    po_date: '2026-10-01',
    contract_no: 'CONTRACT-' + (1 + Math.floor(i / 20)),
  }))
  const balances = [60, 100].map((qty, i) => ({
    outbound_id: 101 + i,
    material_id: 1,
    po_item_id: 11 + i,
    code: mat(1).product_code,
    name_zh: mat(1).name_zh,
    spec: mat(1).spec,
    po_no: 'IRRIHS-DEMO-' + (i + 1),
    po_date: '2026-10-01',
    supplier: mat(1).supplier,
    allocatable_qty: qty,
    outbound_qty: qty,
    price: 0.5,
    purchase_unit: '个',
    currency: 'US$',
  }))
  const calls: { method: string; path: string; body: any }[] = []
  function request(method: string, url: URL, body?: any, headers: Record<string, string> = {}) {
    const path = url.pathname
    calls.push({ method, path, body })
    const send = (data: any, status = 200) => ({ data, status, headers: {} as Record<string, string> })
    if (method === 'GET') {
      if (path === '/shipments') return send(summaries)
      if (/^\/shipments\/\d+$/.test(path)) {
        const row = summaries.find((v) => v.id === Number(path.split('/').pop()))
        if (!row) return send({ error: '无此测试票' }, 404)
        if (row.id === 12) return send({ error: '合成加载失败' }, 503)
        const detail =
          row.id === 11
            ? items
            : row.id === 13
              ? items.slice(0, 2).map((r) => ({ ...r, material_snapshot: undefined }))
              : items.slice(0, 4).map((r, i) => ({
                  ...r,
                  carton_group: i === 1 || i === 2 ? 'SHARED' : undefined,
                  cartons: i === 1 || i === 2 ? 4 : 2,
                }))
        return send({ ...row, items: detail })
      }
      if (path === '/outbound/allocatable') return send(balances)
      if (path === '/materials/by-ids')
        return send(
          (url.searchParams.get('ids') || '')
            .split(',')
            .map(Number)
            .filter((id) => id > 0)
            .map(mat),
        )
      if (path === '/customers')
        return send(
          url.searchParams.get('detailed') === 'true'
            ? [
                { name: 'RRI', active: true },
                { name: 'RRM', active: true },
              ]
            : ['RRI', 'RRM'],
        )
      if (path === '/materials/tools') return send([{ ...mat(2), tool_type: '工具', active: true }])
      if (path === '/dictionaries')
        return send({
          suppliers: [{ id: 1, keyword: '合成供应商', full: '合成供应商', customs: '合成报关公司' }],
          hs: [{ keyword: '合成包装件', hsCN: '7318159090', hsID: '73181590' }],
          translations: [
            { keyword: '合成包装件', english: 'Fixture packing part', active: true, source: 'dictionary' },
          ],
        })
      if (path === '/quotes/blob')
        return {
          data: [100, 500].map((minQty, i) => ({
            supplier: '合成供应商',
            productCode: 'DEMO-001',
            matName: mat(1).name_zh,
            minQty,
            unitPrice: i ? 0.45 : 0.5,
            currency: 'US$',
            quoteDate: '2026-10-01',
          })),
          status: 200,
          headers: { 'x-blob-version': 'fixture-v1' },
        }
    } else if (path === '/shipments' || /^\/shipments\/\d+$/.test(path))
      return readOnly ? send({ error: '只读夹具' }, 403) : send({ id: 31 })
    return orders.request(method, url, body, headers)
  }
  return { request, calls, summaries, items, balances }
}
