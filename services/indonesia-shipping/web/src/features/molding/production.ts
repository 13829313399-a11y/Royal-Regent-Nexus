import dayjs from 'dayjs'
import { toast } from '../../components/ui/toast'
import { productionFactories } from '../../deployment'
import { earliestItemDelivery, missingUnitPrice, priceKeys, type Mpo, type MpoItem } from './MoldingPosDomain'
import { MoldingPosState } from './MoldingPosState'
type State = ReturnType<typeof MoldingPosState>
export function createProduction({
  message,
  rows,
  setRows,
  setLoading,
  setListReady,
  loadRequest,
  setDirty,
  schedRows,
  setPickerOpen,
  pickerSel,
  setPickerSel,
  fallbackFactory,
  blobVersion,
  api,
}: {
  message: typeof toast
  rows: State['rows']
  setRows: State['setRows']
  setLoading: State['setLoading']
  setListReady: State['setListReady']
  loadRequest: State['loadRequest']
  setDirty: State['setDirty']
  schedRows: State['schedRows']
  setPickerOpen: State['setPickerOpen']
  pickerSel: State['pickerSel']
  setPickerSel: State['setPickerSel']
  fallbackFactory: State['fallbackFactory']
  blobVersion: State['blobVersion']
  api: typeof import('../../api/client').api
}) {
  async function load() {
    const request = ++loadRequest.value
    setLoading(true)
    setListReady(false)
    try {
      const resp = await api.get<Mpo[]>('/molding-pos/blob')
      if (request !== loadRequest.value) return
      blobVersion.value = resp.headers['x-blob-version'] ?? ''
      const loaded = Array.isArray(resp.data) ? resp.data : []
      const needsNormalization = loaded.some(
        (m) =>
          (!m.deliveryDate && !!earliestItemDelivery(m.items)) ||
          (m.items ?? []).some((it) => Number(it.unitPrice) === 0),
      )
      setRows(
        loaded.map((m) => ({
          ...m,
          deliveryDate: m.deliveryDate || earliestItemDelivery(m.items),
          items: (m.items ?? []).map((it) => (missingUnitPrice(it) ? { ...it, unitPrice: undefined } : it)),
        })),
      )
      setDirty(needsNormalization)
      setListReady(true)
      if (needsNormalization) message.info('已补全生产交期并标记缺失单价，请点击“保存全部”完成数据升级')
    } finally {
      if (request === loadRequest.value) setLoading(false)
    }
  }
  async function generateFromPicked() {
    if (!pickerSel.length) {
      message.warning('请至少勾选一行排期')
      return
    }
    const picked = pickerSel.map((k) => schedRows[Number(k)]).filter(Boolean)
    if (!picked.length) return

    const historicalPrices = new Map<string, number>()
    for (const mpo of rows) {
      if (mpo.category === '车缝') continue // 排模加工的参考价不取车缝工价。
      for (const item of mpo.items ?? []) {
        if (missingUnitPrice(item)) continue
        for (const key of priceKeys(item)) {
          if (!historicalPrices.has(key)) historicalPrices.set(key, Number(item.unitPrice))
        }
      }
    }
    const historicalPriceFor = (item: MpoItem): number | undefined => {
      for (const key of priceKeys(item)) {
        const price = historicalPrices.get(key)
        if (price != null) return price
      }
      return undefined
    }

    type Group = { customer: string; category: string; workshop: string; items: MpoItem[] }
    const groups = new Map<string, Group>()

    // Fetch all involved products in parallel (with moldings)
    const codes = [...new Set(picked.map((p) => p.code).filter(Boolean) as string[])]
    const prodMap = new Map<string, any>()
    await Promise.all(
      codes.map(async (code) => {
        try {
          const { data } = await api.get<any>(`/products/by-code?code=${encodeURIComponent(code)}`)
          prodMap.set(code, data)
        } catch {}
      }),
    )

    for (const sched of picked) {
      const prod = prodMap.get(sched.code ?? '')
      if (!prod) continue
      const moldings = Array.isArray(prod.moldings) ? prod.moldings : []
      for (const md of moldings) {
        const firstPart = md.parts?.[0]
        const cat = firstPart?.category || (/搪胶/.test(md.materialName || '') ? '搪胶' : '塑胶')
        if (cat === '车缝') continue // 车缝按件手动开单，不占用塑胶或搪胶排产。
        const ws = productionFactories.includes(md.workshop) ? md.workshop : fallbackFactory
        if (!ws) {
          message.warning('请为未配置厂区的排模选择生产厂区')
          return
        }
        const customer = sched.customer || 'TOMY'
        const gk = JSON.stringify([customer, cat, ws])
        if (!groups.has(gk)) groups.set(gk, { customer, category: cat, workshop: ws, items: [] })
        const g = groups.get(gk)!
        const parts =
          md.parts && md.parts.length
            ? md.parts
            : [{ partCode: '', partName: md.moldName, usage: 1, ejections: 1, netPerPc: 0 }]
        const colorDisplay = md.colorCode ? `${md.colorName ?? ''}/${md.colorCode}` : (md.colorName ?? '')

        if (cat === '塑胶') {
          // 塑胶: 1 模具 1 行
          const qty = Number(sched.qty) || 0
          const ejections = Number(parts[0]?.ejections) || 1
          const item: MpoItem = {
            code: sched.code,
            productName: sched.productName ?? prod.name,
            orderNo: sched.orderNo,
            moldId: md.moldId ?? '',
            moldName: md.moldName ?? '',
            partCode: '',
            partName: md.moldName ?? '',
            partsSummary: parts.map((p: any) => stripMatPrefix(p.partName)).join(' / '),
            partsCount: parts.length,
            colorName: md.colorName ?? '',
            colorCode: md.colorCode ?? '',
            colorDisplay,
            materialName: md.materialName ?? '',
            pigmentCode: md.pigmentCode ?? '',
            netGramsPerShot: Number(md.netGramsPerShot) || 0,
            setsPerShot: Number(md.setsPerShot) || 1,
            ejections,
            usage: 1,
            qty,
            deliveryDate: sched.eta ?? '',
            notes: '',
          }
          item.unitPrice = historicalPriceFor(item)
          item.currency = 'HK$'
          g.items.push(item)
          continue
        }
        // 搪胶: 1 件 1 行
        for (const pt of parts) {
          const usage = Number(pt.usage) || 1
          const qty = (Number(sched.qty) || 0) * usage
          const item: MpoItem = {
            code: sched.code,
            productName: sched.productName ?? prod.name,
            orderNo: sched.orderNo,
            moldId: md.moldId ?? '',
            moldName: md.moldName ?? '',
            partCode: pt.partCode ?? '',
            partName: stripMatPrefix(pt.partName) || md.moldName || '',
            colorName: md.colorName ?? '',
            colorCode: md.colorCode ?? '',
            colorDisplay,
            materialName: md.materialName ?? '',
            pigmentCode: md.pigmentCode ?? '',
            netGramsPerShot: Number(md.netGramsPerShot) || 0,
            setsPerShot: Number(md.setsPerShot) || 1,
            ejections: Number(pt.ejections) || 1,
            usage,
            qty,
            deliveryDate: sched.eta ?? '',
            notes: '',
          }
          item.unitPrice = historicalPriceFor(item)
          item.currency = 'HK$'
          g.items.push(item)
        }
      }
    }

    if (!groups.size) {
      message.warning('无可生成的生产单：所选货号未配置模具（请先在货号库录入排模表）')
      return
    }

    // 合并：同 (货号 + 模号 + 件号/件名) 在同一张生产单内汇总数量
    for (const g of groups.values()) {
      const merged = new Map<string, MpoItem & { _etas?: Set<string>; _orderNos?: Set<string> }>()
      const order: string[] = []
      for (const it of g.items) {
        const k = `${it.code ?? ''}||${it.moldId ?? ''}||${it.partCode ?? ''}||${it.partName ?? ''}`
        if (!merged.has(k)) {
          merged.set(k, {
            ...it,
            _etas: new Set(it.deliveryDate ? [it.deliveryDate] : []),
            _orderNos: new Set(it.orderNo ? [it.orderNo] : []),
          })
          order.push(k)
        } else {
          const cur = merged.get(k)!
          cur.qty = (Number(cur.qty) || 0) + (Number(it.qty) || 0)
          if (it.orderNo) cur._orderNos!.add(it.orderNo)
          if (it.deliveryDate) cur._etas!.add(it.deliveryDate)
        }
      }
      g.items = order.map((k) => {
        const it = merged.get(k)!
        it.orderNo = [...(it._orderNos ?? [])].join('; ')
        it.deliveryDate = [...(it._etas ?? [])].sort()[0] || ''
        delete it._etas
        delete it._orderNos
        return it
      })
    }

    // 生成单号
    // 搪胶: YYYYMMDD + 2 位序号
    // 其他类别沿用三位流水号，各厂区共用本工作区当日的序列。
    const orderDate = dayjs().format('YYYY-MM-DD')
    const dateStr = orderDate.replace(/-/g, '')
    const existingNos = (rows ?? []).map((r) => r.no ?? '')
    function dailySeq(padN: number): number {
      const re = new RegExp(`^${dateStr}(\\d{${padN}})$`)
      let max = 0
      for (const n of existingNos) {
        const m = n.match(re)
        if (m) max = Math.max(max, parseInt(m[1], 10))
      }
      let next = max + 1
      while (existingNos.includes(dateStr + String(next).padStart(padN, '0'))) next++
      return next
    }
    const newMpos: Mpo[] = []
    for (const g of groups.values()) {
      const digits = g.category === '搪胶' ? 2 : 3
      const no = dateStr + String(dailySeq(digits)).padStart(digits, '0')
      existingNos.push(no)
      newMpos.push({
        no,
        customer: g.customer,
        category: g.category,
        workshop: g.workshop,
        status: 'draft',
        orderDate,
        deliveryDate: earliestItemDelivery(g.items),
        currency: 'HK$',
        notes: '',
        items: g.items,
      })
    }

    setRows((rs) => [...newMpos, ...rs])
    setDirty(true)
    setPickerOpen(false)
    setPickerSel([])
    const missingPriceCount = newMpos.flatMap((m) => m.items ?? []).filter(missingUnitPrice).length
    message.success(
      `已生成 ${newMpos.length} 张生产单（${newMpos.map((m) => m.category + ' ' + m.workshop).join(' · ')}）${missingPriceCount ? `，${missingPriceCount} 行待录单价` : ''}— 别忘点  保存全部`,
    )
  }
  function stripMatPrefix(s?: string): string {
    if (!s) return ''
    return s.replace(/^(塑胶件|搪胶件)-/, '').trim()
  }
  async function saveAll() {
    setLoading(true)
    try {
      const resp = await api.put('/molding-pos/blob', rows, {
        headers: { 'X-Expected-Version': blobVersion.value },
      })
      blobVersion.value = resp.headers['x-blob-version'] ?? blobVersion.value
      message.success('已保存')
      setDirty(false)
    } catch (e: any) {
      if ((e as any)?.response?.status === 409) {
        message.error('数据已被他人修改，正在刷新…')
        await load()
        return
      }
      message.error('保存失败: ' + (e?.message ?? e))
    } finally {
      setLoading(false)
    }
  }
  return { load, generateFromPicked, stripMatPrefix, saveAll }
}

export const productionUnavailable = (loading: boolean, listReady: boolean) => loading || !listReady
