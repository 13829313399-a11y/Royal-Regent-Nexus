import dayjs from 'dayjs'
import { toast } from '../../components/ui/toast'
import { poDetermineEntity, poGenContractNo, poLineCurrency } from '../../utils/poNumber'
import {
  assertPurchaseCustomer,
  purchaseLineCustomers,
  purchaseScheduleCustomer,
} from '../../utils/purchaseCustomer'
import { purchaseItemCodes } from '../../utils/purchaseCustoms'
import {
  purchaseMaterialBucket,
  purchaseMaterialLine,
  purchaseSelectionSource,
  purchaseSelectionSupplier,
  type PurchaseMaterialChoice,
} from '../../utils/purchaseMaterialSelection'
import { purchaseOrderNumbers } from '../../utils/purchaseOrderMerge'
import { applyAutoSpoilage, applyQuotePrices, type QuoteRow, type SchedRow } from './PurchaseDomain'
import { PurchaseState } from './PurchaseState'
type State = ReturnType<typeof PurchaseState>
export function createSelection({
  message,
  rows,
  setEditing,
  setCreating,
  items,
  setItems,
  setMergeUndo,
  form,
  setDrawerFull,
  schedRows,
  productCodes,
  purchaseProducts,
  setSchedPickerOpen,
  materialSelection,
  setPickerSelKeys,
  load,
  resolveProductCode,
  confirmBatchOrder,
  api,
}: {
  message: typeof toast
  rows: State['rows']
  setEditing: State['setEditing']
  setCreating: State['setCreating']
  items: State['items']
  setItems: State['setItems']
  setMergeUndo: State['setMergeUndo']
  form: State['form']
  setDrawerFull: State['setDrawerFull']
  schedRows: State['schedRows']
  productCodes: State['productCodes']
  purchaseProducts: State['purchaseProducts']
  setSchedPickerOpen: State['setSchedPickerOpen']
  materialSelection: State['materialSelection']
  setPickerSelKeys: State['setPickerSelKeys']
  load: () => Promise<any>
  resolveProductCode: (code?: string) => string
  confirmBatchOrder: (suppliers: string[], orderCount: number, materialCount: number) => Promise<string | null>
  api: typeof import('../../api/client').api
}) {
  function materialChoiceCustomer(choice: PurchaseMaterialChoice) {
    const schedule = choice.groupKey == null ? undefined : materialSelection?.schedules?.[Number(choice.groupKey)]
    return schedule
      ? purchaseScheduleCustomer(schedule)
      : assertPurchaseCustomer(
          purchaseLineCustomers([{ product_code: choice.productCode }], [], purchaseProducts, resolveProductCode),
        )
  }
  async function confirmMaterials(choices: PurchaseMaterialChoice[]): Promise<boolean> {
    if (!materialSelection) return false
    if (materialSelection.mode !== 'append') return generateBySupplier(choices)
    const currentSupplier = String(form.getFieldValue('supplier') || '').trim()
    let supplier: string
    try {
      supplier = purchaseSelectionSupplier(choices, currentSupplier)
      assertPurchaseCustomer(
        choices.map(materialChoiceCustomer),
        purchaseLineCustomers(items, schedRows, purchaseProducts, resolveProductCode),
      )
      const existingSources = items.flatMap((item) =>
        String(item.tomy_po || '')
          .split(/\s*[;；]\s*/)
          .filter(Boolean)
          .flatMap((orderNo) => {
            const codes = purchaseItemCodes(item.product_code, productCodes)
            const matches = schedRows.filter(
              (row) =>
                row.orderNo?.trim() === orderNo.trim() &&
                codes.some((code) => resolveProductCode(row.code) === resolveProductCode(code)),
            )
            return matches.length ? matches.map((row) => row.source?.trim() || 'RRI') : [undefined]
          }),
      )
      purchaseSelectionSource(
        choices,
        Object.fromEntries((materialSelection.schedules || []).map((row, i) => [String(i), row.source])),
        String(form.getFieldValue('po_no') || ''),
        existingSources,
      )
    } catch (error) {
      message.warning((error as Error).message)
      return false
    }
    const first = choices[0]
    const source =
      first.groupKey == null ? undefined : materialSelection.schedules?.[Number(first.groupKey)]?.source
    const currency = poLineCurrency(
      String(form.getFieldValue('po_no') || ''),
      supplier,
      first.material.customs_company,
      source,
    )
    const added = choices.map((choice) => {
      const schedule = choice.groupKey == null ? undefined : materialSelection.schedules?.[Number(choice.groupKey)]
      return applyAutoSpoilage({
        ...purchaseMaterialLine(choice, currency),
        tomy_po: schedule?.orderNo,
        eta: schedule?.eta || '',
        notes: schedule?.customerPO ? 'CUST PO ' + schedule.customerPO : '',
      })
    })
    setItems((current) => [...current, ...added])
    setMergeUndo(null)
    if (!currentSupplier && supplier) form.setFieldValue('supplier', supplier)
    setSchedPickerOpen(false)
    setPickerSelKeys([])
    message.success(`已加入 ${added.length} 条所选物料，请保存采购单`)
    return true
  }
  async function generateBySupplier(choices: PurchaseMaterialChoice[]): Promise<boolean> {
    if (choices.some((c) => !c.material.supplier?.trim())) {
      message.warning('所选物料存在未填写供应商的记录，请先在货号库补齐。')
      return false
    }
    let customers: string[]
    try {
      customers = choices.map(materialChoiceCustomer)
    } catch (error) {
      message.warning((error as Error).message)
      return false
    }
    const orderDate = dayjs().format('YYYY-MM-DD')
    // 同供应商仍按客户及采购主体分单；客户隔离不改变现有编号规则。
    const buckets = new Map<string, { sched: SchedRow; mat: any }[]>()
    const codeCount = new Set(choices.map((c) => c.productCode)).size
    let matCount = 0
    for (const [choiceIndex, choice] of choices.entries()) {
      const savedSchedule = materialSelection?.schedules?.[Number(choice.groupKey)]
      {
        const sr: SchedRow = {
          ...savedSchedule,
          customer: customers[choiceIndex],
          code: choice.productCode,
          qty: choice.quantity,
        }
        const m = choice.material
        const sup = (m.supplier || '').trim() || '(无供应商)'
        if (m.active === false) continue
        matCount++
        const bucketKey = purchaseMaterialBucket(
          sr.source,
          sup,
          materialSelection?.mode === 'separate' ? choice.groupKey : undefined,
          sr.customer,
        )
        if (!buckets.has(bucketKey)) buckets.set(bucketKey, [])
        buckets.get(bucketKey)!.push({ sched: sr, mat: m })
      }
    }
    if (!buckets.size) {
      message.warning('选中的排期对应的货号下没有物料，请先在货号库录入物料')
      return false
    }
    const wcode = await confirmBatchOrder(
      [...new Set(choices.map((c) => c.material.supplier!.trim()))],
      buckets.size,
      matCount,
    )
    if (wcode === null) return false
    let autoQuotes: QuoteRow[] = []
    try {
      const { data } = await api.get<QuoteRow[]>('/quotes/blob', { skipErrorToast: true } as any)
      autoQuotes = Array.isArray(data) ? data : []
    } catch {
      // 报价读取失败不阻断采购单生成，生成后仍可手工套用。
    }
    let ok = 0,
      fail = 0,
      suppliers = 0,
      quoteHits = 0
    const existingNos = purchaseOrderNumbers(rows)
    for (const [bucketKey, lines] of buckets) {
      const supplier = bucketKey.split('\u0000', 2)[1]
      // 推断实体：用第一条物料的报关公司
      const customsCompany = lines[0]?.mat?.customs_company || ''
      const entity = poDetermineEntity(supplier, customsCompany, lines[0]?.sched?.source)
      const po_no = poGenContractNo(existingNos, entity, wcode)
      existingNos.push(po_no)
      // 与旧系统一致：生成时按 货号 + 物料名 + 规格 合并（合并同货号重复行、累加数量、合并订单号），
      // 不跨货号自动合并；跨货号合并由「 合并同名」手动按钮完成。
      const merged = new Map<string, any>()
      for (const { sched, mat } of lines) {
        const k = `${sched.code ?? ''}|${(mat.name_zh ?? '').trim()}|${(mat.spec ?? '').trim()}`
        const usage = mat.usage_qty == null ? 1 : Math.max(0, Number(mat.usage_qty) || 0)
        const orderedQty = sched.qty ?? 0
        const matQty = orderedQty * usage
        const cur = merged.get(k)
        if (cur) {
          cur.ordered_qty += orderedQty
          cur.material_qty += matQty
          cur.qty = cur.material_qty + (cur.spoilage_qty ?? 0)
          cur.purchase_qty = cur.qty
          if (sched.eta && (!cur.eta || sched.eta < cur.eta)) cur.eta = sched.eta
          cur._pos.add(sched.orderNo ?? '')
        } else {
          merged.set(k, {
            product_code: sched.code,
            material_id: mat.id,
            material_name: mat.name_zh ?? '',
            qty: matQty,
            price: 0,
            currency: entity === 'HSY' ? '¥' : 'US$', // 除华胜益(RMB)外默认美金
            category: mat.category ?? '',
            spec: mat.spec ?? '',
            usage_qty: usage,
            ordered_qty: orderedQty,
            material_qty: matQty,
            spoilage_qty: 0,
            purchase_qty: matQty,
            purchase_unit: '个',
            ship_unit: mat.unit_kg || 'PCE',
            net_per_pc: Number(mat.net_per_pc) || 0,
            eta: sched.eta ?? '',
            _name: mat.name_zh ?? '',
            _spec: mat.spec ?? '',
            _productName: sched.productName ?? '',
            _pos: new Set<string>([sched.orderNo ?? '']),
          })
        }
      }
      const items = [...merged.values()].map((it) =>
        applyAutoSpoilage({
          product_code: it.product_code,
          material_id: it.material_id,
          material_name: it.material_name,
          qty: it.qty,
          price: it.price,
          currency: it.currency,
          category: it.category,
          spec: it.spec,
          usage_qty: it.usage_qty,
          ordered_qty: it.ordered_qty,
          material_qty: it.material_qty,
          spoilage_qty: it.spoilage_qty,
          purchase_qty: it.purchase_qty,
          purchase_unit: it.purchase_unit,
          ship_unit: it.ship_unit,
          net_per_pc: it.net_per_pc,
          eta: it.eta,
          tomy_po: [...(it._pos as Set<string>)].filter(Boolean).join('; '),
          notes: '',
        }),
      )
      const priced = applyQuotePrices(items, autoQuotes, supplier, false, productCodes)
      quoteHits += priced.hit
      try {
        await api.post(
          '/purchase',
          {
            po_no,
            supplier,
            status: 'draft',
            order_date: orderDate,
            notes: `${materialSelection?.schedules?.length ? '从排期生成' : '从物料库生成'} · 货号: ${[...new Set(lines.map((l) => l.sched.code))].join(', ')}`,
            items: priced.items,
          },
          { skipErrorToast: true } as any,
        )
        ok++
        suppliers++
      } catch {
        fail++
      }
    }
    setSchedPickerOpen(false)
    setPickerSelKeys([])
    // 从当前采购单打开批量下单时，另建采购单但保留当前未保存的编辑内容。
    if (materialSelection?.mode !== 'append') {
      setEditing(null)
      setCreating(false)
      setDrawerFull(false)
    }
    const resultText = `已生成 ${ok} 张 PO（${suppliers} 个供应商 · 总 ${matCount} 行物料 · ${codeCount} 个货号）${quoteHits ? ` · 自动导入报价 ${quoteHits} 行` : ''}${fail ? ` · 失败 ${fail}` : ''}`
    if (fail) message.warning(resultText)
    else message.success(resultText)
    load()
    return true
  }
  return { materialChoiceCustomer, confirmMaterials, generateBySupplier }
}
