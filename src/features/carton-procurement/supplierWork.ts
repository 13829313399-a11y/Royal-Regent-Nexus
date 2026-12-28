import type { PortalOrder, PortalPaper, PortalShipment } from '@/api/cartonSupplierPortal'
import type { SpecialRequest } from '@/api/cartonSpecialRequests'

export function specialSupplierOrigin(order: SpecialRequest) {
  return order.origin === 'SUPPLIER_EXTRA' || order.kind === 'SUPPLIER_GIFT' || order.supplier_confirmation?.status === 'SUPPLIER_ORIGIN'
}
export function specialSupplierActive(order: SpecialRequest) {
  return !order.deleted && ['SENT', 'QUOTED', 'READY', 'PARTIALLY_RECEIVED'].includes(order.status)
    && order.lines.some(line => Number(line.quantity) > 0)
}
export function specialSupplierAccepted(order: SpecialRequest) {
  return specialSupplierOrigin(order) || Boolean(order.current_version_id && order.supplier_confirmation?.version_id === order.current_version_id
    && order.supplier_confirmation.status === 'ACCEPTED')
}
export function specialSupplierNeedsAcceptance(order: SpecialRequest) {
  return specialSupplierActive(order) && !specialSupplierAccepted(order)
}
export function specialSupplierPromise(order: SpecialRequest) {
  return specialSupplierAccepted(order) ? order.supplier_confirmation?.promised_date || order.promised_date || '' : ''
}
// The server balance already excludes reserved shipments, pending receipts and replacement quotas.
// A positive balance is not permission to ship the current issue.
export function shipmentFigures(order: PortalOrder, canEdit: boolean) {
  const pending = order.lines.some(line => Number(line.required_quantity) > 0 && !line.accepted)
  const hold = !['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order.status) ? '订单已结束，不能发货'
    : order.awaiting_issue ? '变更待生成，请等新版生成后重新接单'
    : !order.issue_id ? '尚无可执行的采购版本'
    : pending ? '当前版本尚未整单接单'
    : !canEdit ? '当前账号无本厂发货权限' : ''
  return (line: PortalPaper) => {
    const remaining = Math.max(0, Number(line.required_quantity) - Number(line.received_quantity))
    const reason = line.shipping_blocked_reason || hold
    const capacity = Number(line.remaining_to_ship)
    const availableToShip = reason || !line.accepted || Number(line.required_quantity) <= 0 ? 0
      : Number.isFinite(capacity) ? Math.max(0, capacity) : undefined
    const demandLabel = order.awaiting_issue && order.issue_id ? '上版剩余需求' : '剩余需求'
    return { remaining, availableToShip, reason, demandLabel }
  }
}

export function regularAwaitingShipment(order: PortalOrder) {
  return Boolean(order.issue_id) && !order.awaiting_issue && ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order.status)
    && order.lines.filter(line => Number(line.required_quantity) > 0).every(line => line.accepted)
    && order.lines.some(line => Number(line.required_quantity) > 0 && Number(line.remaining_to_ship) > 0 && !line.shipping_blocked_reason)
}
export function specialAwaitingShipment(order: SpecialRequest) {
  return specialSupplierActive(order) && Boolean(order.current_version_id) && specialSupplierAccepted(order)
    && order.lines.some(line => Number(line.remaining_to_ship ?? line.remaining_quantity ?? line.quantity) > 0)
}
export function specialSupplierStage(order: SpecialRequest) {
  if (order.status === 'COMPLETED' || order.status === 'CANCELLED') return order.status
  if (!specialSupplierActive(order) || !order.current_version_id) return 'PENDING_ISSUE'
  if (order.shipments.some(shipment => shipment.lines.some(line => Number(line.remaining_quantity) > 0))) return 'RECEIPT_PENDING'
  if (specialSupplierOrigin(order) && specialAwaitingShipment(order)) return 'WAITING_SHIPMENT'
  if (specialSupplierNeedsAcceptance(order)) return 'PENDING_ACCEPTANCE'
  if (order.status === 'PARTIALLY_RECEIVED' && specialAwaitingShipment(order)) return 'WAITING_SHIPMENT'
  return 'ACCEPTED'
}

export function awaitsWarehouseReceipt(shipment: PortalShipment) {
  return Boolean(shipment.requires_correction || shipment.receipt_status === 'REVERSED'
    || shipment.status === 'RECEIPT_REVERSED' || shipment.status === 'SENT')
}

export function supplierWorkCounts(orders: PortalOrder[], shipments: PortalShipment[]) {
  const active = orders.filter(order => !order.awaiting_issue && ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order.status))
  return {
    acceptance: active.filter(order => (!order.opening_cutoff || order.lines.some(line => line.accepted))
      && order.lines.some(line => Number(line.required_quantity) > 0 && !line.accepted)).length,
    shipment: active.filter(regularAwaitingShipment).length,
    receipt: shipments.filter(awaitsWarehouseReceipt).length,
  }
}

export function specialSupplierStatusLabel(row: SpecialRequest) {
  const stage = specialSupplierStage(row)
  if (stage === 'COMPLETED') return '已完成'
  if (stage === 'CANCELLED') return '已取消'
  if (row.supplier_confirmation?.version_id === row.current_version_id && row.supplier_confirmation?.status === 'DISPUTED') return '有异议 · 待接单'
  if (stage === 'PENDING_ACCEPTANCE') return '待接单'
  if (stage === 'PENDING_ISSUE') return '变更待生成'
  const delivery = stage === 'RECEIPT_PENDING' ? '待仓库验收' : stage === 'WAITING_SHIPMENT' ? '待送货' : '已确认接单'
  if (row.status === 'PARTIALLY_RECEIVED') return `部分收料 · ${delivery}`
  return delivery
}
