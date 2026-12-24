import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'

const receipts = WAREHOUSE_HOME + '/fabric-warehouse/receipts'

export function purchaseLocationId(value: unknown) {
  return typeof value === 'string' && /^[\w-]{1,64}$/.test(value) ? value : ''
}

export function purchaseLocation(purchaseId: string) {
  return { path: receipts, query: { factory: WAREHOUSE_FACTORY, view: 'pending', purchase_id: purchaseId } }
}

export function purchaseReceipts(purchaseId: string) {
  return { path: receipts, query: { factory: WAREHOUSE_FACTORY, view: 'history', purchase_id: purchaseId } }
}

export function handoverDocument(documentId: string, purchaseId?: string) {
  return { path: WAREHOUSE_HOME + '/material-handover', query: { factory: WAREHOUSE_FACTORY, tab: 'documents', document: documentId, purchase_id: purchaseId } }
}

export function receiptHistory(receiptId: string, packagingGroup?: string) {
  return { path: receipts, query: { factory: WAREHOUSE_FACTORY, view: 'history', receipt: receiptId,
    ...(packagingGroup ? { packaging_group: packagingGroup } : {}) } }
}

export function receiptStock(receiptId: string) {
  return { path: WAREHOUSE_HOME + '/fabric-warehouse/inventory', query: { factory: WAREHOUSE_FACTORY, view: 'stock', receipt_stock: receiptId } }
}
