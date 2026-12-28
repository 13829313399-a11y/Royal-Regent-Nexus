import dayjs from 'dayjs'
import { type Dictionaries, type Material } from '../../api/client'
import { toast } from '../../components/ui/toast'
import { purchaseItemCodes } from '../../utils/purchaseCustoms'
import { autoLinkPurchaseMaterials } from '../../utils/purchaseNetWeight'
import {
  applyQuotePrices,
  roundPurchaseQuantity,
  foreignPrice,
  hsyLine,
  isHsyOrder,
  type PoItem,
  type QuoteRow,
} from './PurchaseDomain'
import { PurchaseState } from './PurchaseState'
type State = ReturnType<typeof PurchaseState>
export function createPurchaseSave({
  message,
  editing,
  setEditing,
  creating,
  setCreating,
  items,
  setItems,
  form,
  applyDeliveryDateAll,
  setApplyDeliveryDateAll,
  productCodes,
  load,
  api,
}: {
  message: typeof toast
  editing: State['editing']
  setEditing: State['setEditing']
  creating: State['creating']
  setCreating: State['setCreating']
  items: State['items']
  setItems: State['setItems']
  form: State['form']
  applyDeliveryDateAll: State['applyDeliveryDateAll']
  setApplyDeliveryDateAll: State['setApplyDeliveryDateAll']
  productCodes: State['productCodes']
  load: () => Promise<any>
  api: typeof import('../../api/client').api
}) {
  async function loadPurchaseMaterials(poItems: PoItem[]) {
    const ids = [...new Set(poItems.map((it) => it.material_id).filter((id) => id != null))]
    if (!ids.length) return new Map<number, Material>()
    const { data } = await api.get<Material[]>('/materials/by-ids', { params: { ids: ids.join(',') } })
    return new Map(data.filter((m) => m.id != null).map((m) => [Number(m.id), m]))
  }
  async function loadPurchaseMaterialCandidates(poItems: PoItem[]) {
    const linked = await loadPurchaseMaterials(poItems)
    const codes = [
      ...new Set(
        poItems
          .filter((it) => !linked.has(Number(it.material_id)))
          .flatMap((it) => [it.product_code?.trim() || '', ...purchaseItemCodes(it.product_code, productCodes)])
          .filter(Boolean),
      ),
    ]
    const fallback = (
      await Promise.all(
        codes.map((code) => api.get<Material[]>('/materials', { params: { code } }).then((r) => r.data)),
      )
    ).flat()
    const profiles = codes.length ? (await api.get<Dictionaries>('/dictionaries')).data.suppliers || [] : []
    return { materials: [...linked.values(), ...fallback], profiles }
  }
  async function save() {
    const v = await form.validateFields()
    if (v.po_no && isHsyOrder(v.po_no)) v.po_no = v.po_no.trim()
    if (!v.po_no) {
      message.warning('PO 号必填')
      return
    }
    const normalizeDate = (value: unknown) => {
      if (!value) return null
      const parsed = dayjs(value as any)
      return parsed.isValid() ? parsed.format('YYYY-MM-DD') : null
    }
    // Normalize only new/unreceived draft quantities. Historical receipts and
    // shipped orders must not be silently rewritten while editing metadata.
    const saveLines = isHsyOrder(v.po_no) ? items.map((line) => hsyLine(line, v.po_no)) : items
    if (isHsyOrder(v.po_no) && saveLines.some(foreignPrice)) {
      message.warning('请先套用人民币报价或核对外币单价后再保存')
      return
    }
    let saveItems = saveLines.map((item) => {
      if (
        (!creating && (editing?.status || 'draft') !== 'draft') ||
        Number(item.received_qty) ||
        Number(item.spare_qty)
      )
        return item
      const quantity = roundPurchaseQuantity(
        Math.max(
          0,
          Number(item.purchase_qty ?? item.qty ?? (item.material_qty || 0) + (item.spoilage_qty || 0)) || 0,
        ),
      )
      return item.purchase_qty === quantity && item.qty === quantity
        ? item
        : { ...item, purchase_qty: quantity, qty: quantity }
    })
    if (saveItems.some((item, index) => item !== items[index])) setItems(saveItems)
    let quoteHits = 0
    try {
      const candidates = await loadPurchaseMaterialCandidates(saveItems)
      const associated = autoLinkPurchaseMaterials(
        saveItems,
        candidates.materials,
        v.supplier || '',
        candidates.profiles,
      )
      saveItems = associated.items
      if (associated.linked) {
        setItems(saveItems)
        message.info(`已自动补齐 ${associated.linked} 行物料关联，数量、单价和基础资料未改动`)
      }
      if (associated.issues.length) message.warning('部分行无法唯一关联，已保留原值；请点击“回填净重”核对')
    } catch (error: any) {
      if (error?.response?.status === 403) {
        message.warning('没有货号库访问权限，本次保留现有物料关联；数量、单价及资料未改动')
      } else {
        message.error('物料关联检查失败，尚未保存，请稍后重试')
        return
      }
    }
    // 已下单采购单的既有单价不因本次同步/保存被最新报价悄悄覆盖。
    if (creating && v.supplier) {
      try {
        const { data: quotes } = await api.get<QuoteRow[]>('/quotes/blob', { skipErrorToast: true } as any)
        const priced = applyQuotePrices(
          saveItems,
          Array.isArray(quotes) ? quotes : [],
          v.supplier,
          false,
          productCodes,
        )
        saveItems = priced.items
        quoteHits = priced.hit
        if (quoteHits) setItems(saveItems)
      } catch {
        // 报价不可用时仍允许保存采购单，避免影响下单。
      }
    }
    const payload = {
      ...v,
      merge_revision: editing?.merge_revision ?? 0,
      apply_delivery_date_all: applyDeliveryDateAll,
      order_date: normalizeDate(v.order_date),
      delivery_date: normalizeDate(v.delivery_date),
      items: saveItems,
    }
    try {
      if (creating) {
        const { data } = await api.post<{ id?: number }>('/purchase', payload)
        message.success(`已新建${quoteHits ? `，自动导入报价 ${quoteHits} 行` : ''}`)
        // 切到编辑态，留在当前页（后续保存走更新）
        setCreating(false)
        setEditing({
          ...(editing as any),
          id: data?.id ?? editing?.id,
          po_no: v.po_no,
          supplier: v.supplier,
          status: v.status,
        })
      } else if (editing) {
        await api.put(`/purchase/${editing.id}`, payload)
        message.success(`已更新${quoteHits ? `，自动导入报价 ${quoteHits} 行` : ''}`)
      }
      setApplyDeliveryDateAll(false)
      load() // 后台刷新列表，不关闭抽屉
      return { header: v, lines: saveItems }
    } catch {
      /* 拦截器已提示 */
    }
  }
  return { loadPurchaseMaterials, loadPurchaseMaterialCandidates, save }
}
