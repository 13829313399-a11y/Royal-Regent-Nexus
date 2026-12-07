import dayjs from 'dayjs'
import type { RequestRecord } from './requestRecord'
// Only synthetic records are served. Each test or preview gets its own in-memory factory.
export function orderGateway(readOnly = false) {
  const calls: RequestRecord[] = [],
    today = dayjs().format('YYYY-MM-DD'),
    sku = 'FIX/430/12',
    supplier = '模拟包装厂',
    po = 'IRRIHS0405'
  const scheduleRow = {
    customer: '模拟客户',
    source: 'KIK',
    code: sku,
    productName: '模型船',
    orderNo: 'S-1',
    qty: 100,
    eta: today,
  }
  const week = {
    id: 8,
    week_label: 'W48',
    customer: '模拟客户',
    row_count: 1,
    upload_date: today,
    raw_rows: JSON.stringify([scheduleRow]),
    diff_from_prev: '{}',
  }
  const item = {
    id: 11,
    po_id: 4,
    po_no: po,
    supplier,
    product_code: sku,
    material_name: '纸盒',
    material_id: 21,
    tomy_po: 'S-1',
    qty: 100,
    purchase_qty: 100,
    received_qty: 60,
    spare_qty: 3,
    shortage_qty: 40,
    order_date: today,
    supplier_reply_date: null as string | null,
  }
  const stock = {
    po_item_id: 11,
    po_id: 4,
    po_no: po,
    supplier,
    product_code: sku,
    material_id: 21,
    material_name: '纸盒',
    received_qty: 60,
    total_out: 50,
    available_qty: 10,
  }
  const existing = { ...stock, id: 6, qty: 50, out_date: today },
    header = { id: 4, po_no: po, supplier, status: 'draft', order_date: today, shortage_qty: 40, item_count: 1 }
  const revision = { id: 8, week_label: 'W48', upload_date: today }
  const order = {
    key: 'k-order',
    order_no: 'S-1',
    product_code: sku,
    customer: '模拟客户',
    schedule_label: 'W48',
    accepted_date: today,
    status: '欠采购',
    required_qty: 100,
    ordered_qty: 100,
    received_qty: 60,
    outbound_qty: 50,
    manual_qty: 0,
    source_required_qty: 100,
    source_ordered_qty: 100,
    source_received_qty: 60,
    source_outbound_qty: 50,
    source_manual_qty: 0,
    adjustment_version: 3,
    supplier_reply_date: today,
    reply_delay_days: 2,
  }
  const alert = {
    key: 'k-item',
    product_code: sku,
    material_id: 21,
    material_name: '纸盒',
    category: '彩盒',
    supplier,
    order_count: 1,
    order_nos: ['S-1'],
    order_details: [order],
    lead_days: 5,
    accepted_date: today,
    due_date: today,
    required_qty: 100,
    ordered_qty: 100,
    received_qty: 60,
    outbound_qty: 50,
    available_qty: 10,
    purchase_shortage_qty: 0,
    receipt_shortage_qty: 40,
    outbound_shortage_qty: 50,
    shortage_qty: 50,
    workflow_status: '待出库',
    tracking_type: 'purchase',
    status: 'critical',
    days_remaining: -1,
  }
  const state = {
    version: 3,
    conflict: false,
    production: [
      {
        no: 'MP-01',
        customer: '模拟客户',
        workshop: '旧车间',
        category: '车缝',
        status: 'draft',
        items: [{ orderNo: 'S-1', qty: 2, unitPrice: 8 }],
      },
    ] as any[],
    adjusted: false,
  }
  function request(method: string, url: URL, body: any, headers: Record<string, string> = {}) {
    const path = url.pathname,
      query = Object.fromEntries(url.searchParams)
    calls.push({ method, path, body, headers, query })
    const send = (data: unknown, status = 200, headers: Record<string, string> = {}) => ({
      data: structuredClone(data),
      status,
      headers,
    })
    if (path === '/session')
      return send({
        nexus: true,
        identity: readOnly ? 'stage3-read' : 'stage3-edit',
        factoryId: readOnly ? 'huadeng' : 'huaxing',
        displayName: '本地模拟操作员',
        token: '',
        userbqrpower: '111111111',
        usereditpower: readOnly ? '000000000' : '111111111',
      })
    if (method !== 'GET' && readOnly) return send({ error: '只读样本' }, 403)
    if (path === '/material-alerts/stats')
      return send({
        pending_total: state.adjusted ? 0 : 1,
        pending_critical: state.adjusted ? 0 : 1,
        pending_warning: 0,
      })
    if (path === '/molding-pos/blob') {
      if (method === 'PUT') {
        if (state.conflict || headers['x-expected-version'] !== String(state.version)) {
          state.conflict = false
          state.version++
          return send({ error: '版本冲突' }, 409)
        }
        state.production = body
        state.version++
      }
      return send(state.production, 200, { 'x-blob-version': String(state.version) })
    }
    if (path === '/purchase/items/11/supplier-reply' && method === 'PUT') {
      item.supplier_reply_date = body.reply_date
      return send({ ok: true })
    }
    if (path === '/material-alerts/adjustment' && method === 'PUT') {
      state.adjusted = !body.reset
      return send({ ok: true })
    }
    if (path === '/outbound/6' && method === 'PUT') {
      const delta = body.qty - existing.qty
      existing.qty = body.qty
      stock.available_qty -= delta
      stock.total_out += delta
      Object.assign(existing, { total_out: stock.total_out, available_qty: stock.available_qty })
      return send(existing)
    }
    if (path === '/outbound/bulk' && method === 'POST') return send({ ok: true })
    if (method === 'GET') {
      const data: Record<string, unknown> = {
        '/customers': ['模拟客户'],
        '/schedules': [week],
        '/schedules/8': week,
        '/schedules/latest': week,
        '/products': [{ code: sku, customer: '模拟客户' }],
        '/products/by-code': { code: sku, moldings: [] },
        '/purchase/placed-keys': [],
        '/schedules/placed-manual': [],
        '/schedules/production-placed-manual': {},
        '/purchase/material-cost-by-code': [],
        '/purchase': [header],
        '/purchase/4': { ...header, items: [item] },
        '/purchase/items': [item],
        '/purchase/items/11/receipts': [],
        '/quotes/blob': [],
        '/dictionaries': { suppliers: [], hs: [], translations: [] },
        '/materials/by-ids': [],
        '/materials': [
          {
            id: 21,
            active: true,
            product_code: sku,
            name_zh: '纸盒',
            supplier,
            category: '彩盒',
            usage_qty: 2,
            unit_kg: 'PCE',
          },
        ],
        '/material-alerts': {
          items: [{ ...alert, has_adjustments: state.adjusted, status: state.adjusted ? 'covered' : 'critical' }],
          latest_revision_id: 8,
          schedule_label: 'W48',
          order_count: 1,
        },
        '/material-alerts/profiles': [
          { product_code: sku, product_name: '模型船', category: '彩盒', lead_days: 5, active: true },
        ],
        '/material-alerts/history': [revision],
        '/material-alerts/adjustment-history': { items: [], total: 0 },
        '/outbound': [existing],
        '/outbound/summary/by-po': [{ po_no: po, total_out: stock.total_out }],
        '/outbound/available': stock.available_qty > 0 ? [stock] : [],
        '/outbound/ledger': [],
        '/outbound/audit-logs': [],
      }
      if (path in data) return send(data[path])
    }
    return send({ error: '未定义的本地样本请求 ' + method + ' ' + path }, 404)
  }
  return { request, calls, state }
}
