import { describe, expect, it, vi } from 'vitest'
import { createCustomerOrderLedgerApi, customerOrderLedgerSourceUrl } from '@/api/customerOrderLedger'

describe('customer order ledger api', () => {
  it('requests a filtered Huakang B workbook without a page or an uploaded file', async () => {
    const book = new Blob(['workbook'])
    const post = vi.fn().mockResolvedValueOnce({ data: book }).mockResolvedValueOnce({ data: new Blob([]) })
    const api = createCustomerOrderLedgerApi({ get: vi.fn(), post })
    const filters = { customerCode: 'JP', view: 'unshipped' as const, q: 'A&B' }
    const signal = new AbortController().signal
    expect(await api.exportHeyuan('huakang-b', filters, signal)).toBe(book)
    expect(post).toHaveBeenCalledWith(
      '/customer-order-ledger/huakang-b/export-heyuan?factory_id=huakang-b&customer_code=JP&view=unshipped&q=A%26B',
      null, expect.objectContaining({ responseType: 'blob', signal }))
    await expect(api.exportHeyuan('huakang-b', filters, signal)).rejects.toThrow('没有收到有效的排期文件')
  })

  it('uses the factory-scoped ledger list and capability contracts', async () => {
    const get = vi.fn()
      .mockResolvedValueOnce({ data: { read: true, write: true, dispatch: false, shipment_confirm: false, inbox_read: false, inbox_receive: false } })
      .mockResolvedValueOnce({ data: { items: [], total: 0, page: 1, page_size: 50, customers: [] } })
    const api = createCustomerOrderLedgerApi({ get, post: vi.fn() })

    await api.capabilities('huaxing')
    await api.list('huaxing', { customerCode: 'buzzbee', view: 'unshipped', q: '0009382481' })

    expect(get).toHaveBeenNthCalledWith(1, '/customer-order-ledger/capabilities?factory_id=huaxing')
    expect(get).toHaveBeenNthCalledWith(2, expect.stringContaining('/customer-order-ledger/lines?'))
    expect(get.mock.calls[1]![0]).toContain('factory_id=huaxing')
    expect(get.mock.calls[1]![0]).toContain('customer_code=buzzbee')
    expect(get.mock.calls[1]![0]).toContain('view=unshipped')
    expect(get.mock.calls[1]![0]).toContain('q=0009382481')
    expect(get.mock.calls[1]![0]).not.toContain('jp_enquiries')
    get.mockResolvedValueOnce({ data: { items: [] } })
    await api.list('huakang-b', { jpEnquiries: 'only' })
    expect(get.mock.calls[2]![0]).toContain('jp_enquiries=only')
  })

  it('sends revisions and an idempotency key with mutable ledger actions', async () => {
    const post = vi.fn().mockResolvedValue({ data: { id: 'line-1' } })
    const api = createCustomerOrderLedgerApi({ get: vi.fn(), post })

    await api.amend('line-1', 'huaxing', { expected_revision: 4, quantity: '0100', requested_ship_date: '2026-10-01', note: '客户确认', reason: '客户改期' })
    await api.confirmShipment('line-1', 'huaxing', { expected_revision: 5, idempotency_key: 'shipment-1', quantity: '0020', ship_date: '2026-10-02', document_no: 'DN-001', note: '' })
    await api.reverseShipment('shipment-1', 'huaxing', { expected_revision: 6, reason: '单据录入错误' })

    expect(post).toHaveBeenNthCalledWith(1, '/customer-order-ledger/lines/line-1/amend?factory_id=huaxing', expect.objectContaining({ quantity: '0100', expected_revision: 4 }))
    expect(post).toHaveBeenNthCalledWith(2, '/customer-order-ledger/lines/line-1/shipments?factory_id=huaxing', expect.objectContaining({ idempotency_key: 'shipment-1', quantity: '0020' }))
    expect(post).toHaveBeenNthCalledWith(3, '/customer-order-ledger/shipments/shipment-1/reverse?factory_id=huaxing', { expected_revision: 6, reason: '单据录入错误' })
  })

  it('previews PO-only batches with factory scope and no schedule part', async () => {
    const preview = { target_template: 'LEDGER_ONLY', preview_fingerprint: 'order-only' }
    const post = vi.fn().mockResolvedValue({ data: preview })
    const api = createCustomerOrderLedgerApi({ get: vi.fn(), post })
    const files = [new File(['po'], 'order.pdf'), new File(['other'], 'order.xlsx')]
    expect(await api.previewOrderOnly('dickie', files, '2026-12-09', 'huaxing')).toEqual(preview)
    const [url, payload, config] = post.mock.calls[0]!
    expect(url).toBe('/customer-order-ledger/preview/dickie')
    expect(payload.get('factory_id')).toBe('huaxing')
    expect(payload.get('received_date')).toBe('2026-12-09')
    expect(payload.getAll('po_files')).toEqual(files)
    expect(payload.has('schedule_file')).toBe(false)
    expect(config).toEqual({ headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300_000 })
  })

  it('posts confirmed imports as multipart without client-side order JSON', async () => {
    const post = vi.fn().mockResolvedValue({ data: { items: [], created_count: 0, existing_count: 0, reconciled_count: 1 } })
    const api = createCustomerOrderLedgerApi({ get: vi.fn(), post })
    const payload = new FormData()
    payload.append('factory_id', 'huaxing')
    payload.append('confirmed', 'true')

    const result = await api.importConfirmed('buzzbee', payload)

    expect(post).toHaveBeenCalledWith('/customer-order-ledger/imports/buzzbee', payload, expect.objectContaining({ headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300_000 }))
    expect(result.reconciled_count).toBe(1)
    expect(customerOrderLedgerSourceUrl('source 1', 'huaxing')).toContain('/customer-order-ledger/sources/source%201?factory_id=huaxing')
  })

  it('restores the same factory-scoped order with revision and explicit acknowledgement', async () => {
    const post = vi.fn().mockResolvedValue({ data: { id: 'line-1', status: 'active' } })
    const api = createCustomerOrderLedgerApi({ get: vi.fn(), post })
    const payload = { expected_revision: 2, reason: '用户误点取消', confirmed: true as const, notify_recipients: true }
    expect(await api.restore('line/1', 'huakang-a', payload)).toEqual({ id: 'line-1', status: 'active' })
    expect(post).toHaveBeenCalledWith('/customer-order-ledger/lines/line%2F1/restore?factory_id=huakang-a', payload)
  })
})
