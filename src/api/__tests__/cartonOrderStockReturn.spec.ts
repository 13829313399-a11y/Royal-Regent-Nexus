import { beforeEach, describe, expect, it, vi } from 'vitest'
import { cartonOrderStockReturnApi as api, type OrderStockReturnCommand } from '@/api/cartonOrderStockReturn'
import { http } from '@/lib/http'

vi.mock('@/lib/http', () => ({ http: { get: vi.fn(), post: vi.fn() } }))
beforeEach(() => vi.clearAllMocks())

describe('订单原行按仓位退货接口', () => {
  const order = 'CT/001'
  const path = '/carton-procurement/orders/CT%2F001/return-stock'
  it('reads the current factory and order without writing', async () => {
    const signal = new AbortController().signal
    const preview = { order_no: order, revision: 5, status: 'COMPLETED', source_fingerprint: 'basis', blockers: [], lines: [] }
    vi.mocked(http.get).mockResolvedValue({ data: preview })
    expect(await api.preview('huaxing', order, signal)).toEqual(preview)
    expect(http.get).toHaveBeenCalledWith(path, { params: { factory_id: 'huaxing' }, signal })
    expect(http.post).not.toHaveBeenCalled()
  })
  it('submits the original idempotency key, order line and warehouse location', async () => {
    const signal = new AbortController().signal
    const payload = {
      factory_id: 'huaxing', request_id: 'return-request-test-0001', expected_revision: 5, source_fingerprint: 'basis',
      return_date: '2026-06-05', reason: '核实实际退回', lines: [{ order_line_id: 'P1', location_id: 'B1', quantity: '3' }],
    }
    const body: OrderStockReturnCommand = { action: 'RETURN', ...payload }
    await api.submit(order, body, signal)
    expect(http.post).toHaveBeenCalledWith(path, payload, { signal })
  })
})
