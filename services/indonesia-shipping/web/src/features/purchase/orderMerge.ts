import dayjs from 'dayjs'
import { toast } from '../../components/ui/toast'
import { type PoSummary } from './PurchaseDomain'
import { PurchaseState } from './PurchaseState'
type State = ReturnType<typeof PurchaseState>
export function createOrderMerge({
  message,
  setItems,
  setApplyDeliveryDateAll,
  load,
  setPoSelKeys,
  setMergeOrdersOpen,
  mergeTarget,
  setMergeTarget,
  mergingOrders,
  setMergingOrders,
  selectedOrders,
  api,
}: {
  message: typeof toast
  setItems: State['setItems']
  setApplyDeliveryDateAll: State['setApplyDeliveryDateAll']
  load: () => Promise<any>
  setPoSelKeys: State['setPoSelKeys']
  setMergeOrdersOpen: State['setMergeOrdersOpen']
  mergeTarget: State['mergeTarget']
  setMergeTarget: State['setMergeTarget']
  mergingOrders: State['mergingOrders']
  setMergingOrders: State['setMergingOrders']
  selectedOrders: PoSummary[]
  api: typeof import('../../api/client').api
}) {
  function changeWholeDeliveryDate(value: dayjs.Dayjs | null) {
    const date = value?.format('YYYY-MM-DD') || null
    setApplyDeliveryDateAll(true)
    setItems((current) =>
      current.map((it) => ({ ...it, has_delivery_date_override: true, delivery_date_override: date })),
    )
  }
  function openOrderMerge() {
    if (selectedOrders.length < 2) {
      message.warning('请至少勾选两张采购单')
      return
    }
    if (selectedOrders.some((po) => po.status !== 'draft')) {
      message.warning('仅支持合并草稿采购单')
      return
    }
    const first = selectedOrders[0]
    if (!first.supplier?.trim() || selectedOrders.some((po) => po.supplier?.trim() !== first.supplier?.trim())) {
      message.warning('请选择同一供应商的采购单')
      return
    }
    if (selectedOrders.some((po) => !po.order_date)) {
      message.warning('请先补齐采购单的下单日期')
      return
    }
    setMergeTarget(first.id)
    setMergeOrdersOpen(true)
  }
  async function mergeOrders() {
    if (!mergeTarget || mergingOrders) return
    setMergingOrders(true)
    try {
      const { data } = await api.post<{ id: number; po_no: string; item_count: number }>('/purchase/merge', {
        target_id: mergeTarget,
        ids: selectedOrders.map((po) => po.id),
      })
      setMergeOrdersOpen(false)
      setPoSelKeys([])
      message.success(`已合并到 ${data.po_no}，保留 ${data.item_count} 条明细`)
      await load()
    } catch {
      /* 后端校验失败时保留勾选，不修改单据 */
    } finally {
      setMergingOrders(false)
    }
  }
  return { changeWholeDeliveryDate, openOrderMerge, mergeOrders }
}
