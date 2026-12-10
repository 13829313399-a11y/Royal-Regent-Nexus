// Synthetic, in-memory gateway shared by the stage-two route tests and local visual QA.
import type { Material, ProductDetail, SupplierDict, Dictionaries } from '../../src/api/client'
import type { RequestRecord } from './requestRecord'
export function directoryGateway(readOnly = false) {
  const calls: RequestRecord[] = []
  const customers = [
    { name: '合成客户甲', active: true },
    { name: '合成客户乙', active: true },
    { name: '停用样本', active: false },
  ]
  const suppliers: SupplierDict[] = [
    {
      id: 7,
      keyword: '海岬五金',
      full: '合成海岬五金有限公司',
      customs: '合成报关甲',
      nameEn: 'Cape Industrial',
      contact: '测试联系人',
    },
    { id: 8, keyword: '远帆包装', full: '合成远帆包装有限公司', customs: '' },
  ]
  const dictionaries: Dictionaries = {
    hs: [{ keyword: '扳手', hsCN: '8204', hsID: '820410' }],
    translations: [{ keyword: '扳手', english: 'Wrench', active: true, source: 'dictionary' }],
    suppliers,
  }
  const sku = 'TEST/200/300'
  const products: ProductDetail[] = [
    {
      code: sku,
      name: '装配工具组',
      hs_cn: '00012345',
      hs_id: '000234',
      customer: '合成客户甲',
      active: true,
      total_count: 1,
      active_count: 1,
      materials: [
        {
          id: 41,
          name_zh: '扳手',
          supplier: '海岬五金',
          customs_company: '合成报关甲',
          unit_kg: 'SET',
          net_per_pc: 0.125,
          usage_qty: 2,
        },
      ],
      moldings: [
        {
          moldId: 'M-01',
          moldName: '手柄上模',
          setsPerShot: 1,
          workshop: '华兴',
          parts: [{ partName: '成型手柄', usage: 1 }],
        },
      ],
    },
    { code: 'KIT-008', customer: '合成客户乙', name: '周转箱附件', active: true, materials: [], moldings: [] },
    { code: 'LEGACY-01', name: '历史样本', active: false, materials: [], moldings: [] },
  ]
  const tools: Material[] = [
    {
      id: 12,
      revision: 3,
      tool_kind: '工具',
      name_zh: '扳手',
      unit_kg: 'PCE',
      active: true,
      supplier: '海岬五金',
      purchase_price: 12.5,
      purchase_currency: 'CNY',
    },
    {
      id: 14,
      revision: 1,
      tool_kind: '机器设备',
      name_zh: '封箱机',
      unit_kg: 'SET',
      active: true,
      supplier: '远帆包装',
    },
  ]
  let quotes = [
    { supplier: '海岬五金', productCode: sku, matName: '扳手', minQty: 100, unitPrice: 12.5, currency: '¥' },
    { supplier: '远帆包装', productCode: 'KIT-008', matName: '纸箱', minQty: 500, unitPrice: 3, currency: '¥' },
    { supplier: '海岬五金', productCode: sku, matName: '扳手', minQty: 1000, unitPrice: 9, currency: '¥' },
  ]
  let version = 4
  function request(method: string, url: URL, body: any, headers: Record<string, string> = {}) {
    const path = url.pathname,
      query = Object.fromEntries(url.searchParams)
    calls.push({ method, path, query, body, headers })
    const send = (data: unknown, status = 200, extra: Record<string, string> = {}) => ({
      data: structuredClone(data),
      status,
      headers: extra,
    })
    if (path === '/session')
      return send({
        nexus: true,
        identity: 'fixture-' + (readOnly ? 'r' : 'w'),
        factoryId: readOnly ? 'huadeng' : 'huaxing',
        displayName: '合成验收员',
        token: '',
        userbqrpower: '111111111',
        usereditpower: readOnly ? '000000000' : '111111111',
      })
    if (path === '/material-alerts/stats') return send({ pending_total: 0 })
    if (method !== 'GET' && readOnly) return send({ error: '合成只读账号' }, 403)
    if (path === '/customers') {
      if (method === 'GET') {
        const selected = customers.filter((r) => r.active || query.includeInactive === 'true')
        return send(query.detailed === 'true' ? selected : selected.map((r) => r.name))
      }
      if (method === 'POST') customers.push({ name: body.name, active: true })
      if (method === 'DELETE') {
        const i = customers.findIndex((r) => r.name === query.name)
        if (i >= 0) {
          if (query.hard === 'true') customers.splice(i, 1)
          else customers[i].active = false
        }
      }
      return send({})
    }
    if (path === '/customers/restore') {
      const r = customers.find((r) => r.name === query.name)
      if (r) r.active = true
      return send({})
    }
    if (path === '/products')
      return send(products.filter((p) => p.active !== false || query.includeInactive === 'true'))
    if (path === '/products/by-code') {
      const p = products.find((p) => p.code === query.code)
      if (method === 'GET') return p ? send(p) : send({ error: '未找到货号' }, 404)
      if (method === 'PUT') {
        if (p) Object.assign(p, body)
        else products.push({ ...body, materials: [] })
        return send({})
      }
      if (p && query.hard === 'true') return send({ error: '有单据引用' }, 409)
      if (p) p.active = false
      return send({})
    }
    if (path === '/products/by-code/restore') {
      const p = products.find((p) => p.code === query.code)
      if (p) p.active = true
      return send({})
    }
    if (path === '/materials/bulk/by-code') {
      const p = products.find((p) => p.code === query.code)
      if (p)
        p.materials = body.materials.map((m: any, i: number) => ({
          id: m.id ?? 100 + i,
          name_zh: m.nameZh,
          name_en: m.nameEn,
          supplier: m.supplier,
          customs_company: m.customsCompany,
          unit_kg: m.unitKg,
          net_per_pc: m.netPerPc,
          usage_qty: m.usage_qty,
        }))
      return send({})
    }
    if (path === '/materials/tools') {
      if (method === 'GET') return send(tools)
      for (const m of body) {
        const p = tools.find((r) => r.id === m.id)
        if (p) Object.assign(p, m)
        else tools.push({ ...m, id: tools.length + 25 })
      }
      return send({})
    }
    if (path === '/dictionaries') {
      if (method === 'PUT') Object.assign(dictionaries, body)
      return send(dictionaries)
    }
    if (path === '/dictionaries/hs/sync') return send({ updated: 2 })
    if (path === '/dictionaries/suppliers/sync') return send({ added: 0, conflicts: [] })
    if (path === '/dictionaries/suppliers' && method === 'POST') {
      suppliers.push({ ...body, id: Math.max(...suppliers.map((s) => s.id || 0)) + 1 })
      return send({})
    }
    if (path.startsWith('/dictionaries/suppliers/')) {
      const i = suppliers.findIndex((s) => s.id === Number(path.split('/').at(-1)))
      if (i < 0) return send({ error: '未找到' }, 404)
      if (method === 'PUT') Object.assign(suppliers[i], body)
      if (method === 'DELETE') {
        if (suppliers[i].id === 7)
          return send(
            {
              error: '占用',
              total: 1,
              truncated: false,
              usages: [{ id: 41, type: '货号物料', productCode: sku, materialName: '扳手' }],
            },
            409,
          )
        suppliers.splice(i, 1)
      }
      return send({})
    }
    if (path === '/quotes/blob') {
      if (method === 'PUT') {
        if (headers['x-expected-version'] !== 'v' + version) return send({ error: '版本冲突' }, 409)
        quotes = body
        version++
      }
      return send(quotes, 200, { 'x-blob-version': 'v' + version })
    }
    return send({ error: '未定义夹具路径 ' + path }, 404)
  }
  return {
    request,
    calls,
    advanceQuoteVersion: () => {
      version++
    },
  }
}
