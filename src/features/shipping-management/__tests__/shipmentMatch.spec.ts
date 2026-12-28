import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'
import { matchingShipmentLines, type BulkTruckLine, type LoadingLine, type ShipmentMatch } from '@/api/shippingMail'
import ShippingShipmentMatch from '../ShippingShipmentMatch.vue'
import { applyShipmentFill, planShipmentFill, shipmentMatchKey } from '../shipmentMatch'

vi.mock('@/api/shippingMail', () => ({ matchingShipmentLines: vi.fn() }))
const lookup = vi.mocked(matchingShipmentLines)
const history: ShipmentMatch = {
  id: 'history', module: 'truck_export', lineNumber: 2, createdAt: '2026-12-01T10:00', revision: 'a'.repeat(64),
  soNo: 'HISTORY-SO', customerPickup: true, values: {
    quantity: 240, coefficient: 12, cartons: 20, grossWeight: 80, netWeight: 60, cbm: 0.6, manualCbm: false, country: '德国',
    cartonDimensions: { cartonLength: 40, cartonWidth: 30, cartonHeight: 25 },
  },
}
function cabinet(): LoadingLine {
  return {
    id: 'one', tradingCompany: '客户', contract: 'A-01', filingCode: '001', description: '货物', declareCode: 'keep',
    quantity: null, cartons: null, cbm: null, coefficient: null, grossWeight: null, netWeight: null,
    grossPerCarton: null, netPerCarton: null, category: '其他', department: '', brand: 'brand', so: 'so',
    cartonMark: 'PO', cabinetRemark: '备注', innerPack: 5, pallet: 1,
  }
}
function truck(): BulkTruckLine {
  return {
    id: 'two', tradingHouse: '客户', contract: 'B-02', filingCode: '002', name: '货物', declareCode: 'keep',
    quantity: null, cartons: null, cbm: null, coefficient: null, grossWeight: null, netWeight: null,
    grossPerCarton: null, netPerCarton: null, brand: 'brand', so: 'so', boards: '2', po: 'PO', country: '',
    remark: '备注', shippingNote: 'test', cbmPerCarton: null, manual: true,
  }
}

describe('同单补填范围', () => {
  it.each(['', '邮件识别的 SO', '手填的 SO'])('never fills or changes booking data when the current SO is "%s"', so => {
    const otherBooking = {
      so: '旧单 SO', mailSo: '旧邮件 SO', soNo: '旧表头 SO', mailSoNumbers: ['旧邮件 SO'], bookingNo: '旧订舱号',
      transport: '旧运输公司', transportCompany: '旧运输公司', vessel: '旧船名', voyage: '旧航次',
      plannedShipDate: '2026-01-02', sheetDate: '2026-01-02', siDeadline: '2026-01-01', customsCutoff: '2026-01-02',
      cutoff: '2026-01-02', etd: '2026-01-03', eta: '2026-02-01', consolidation: '旧拼柜', sharedTruck: '旧拼车',
      includeConsolidation: true, containerNo: '旧柜号', tareWeight: '123', sealNo: '旧封条', boxRange: '旧箱号',
      plate: '旧车牌', warehouseManager: '旧负责人', shippingClerk: '旧船务', fromName: '旧制表人',
      number: '旧编号', vehicle: '旧车号', containerType: '40HQ', originPort: '旧港口', tradeTerm: 'EXW',
      shippingNote: '旧船期', customerPickup: true,
    }
    for (const line of [cabinet(), { ...truck(), mailSo: so, shippingNote: '本票船期' }]) {
      line.so = so
      const before = { ...line }
      const { patch } = planShipmentFill(line, { ...history.values, ...otherBooking })
      // Also exercise the write boundary independently of the preview filter.
      const unexpected = { ...patch, ...otherBooking }
      applyShipmentFill(line, unexpected)
      expect(line).toEqual({ ...before, ...patch })
      expect(line.so).toBe(so)
      expect(line.quantity).toBe(240)
    }
  })

  it('uses each template’s four row fields and never copies unrelated properties', () => {
    for (const line of [cabinet(), truck()]) {
      const before = { ...line }
      const source = { ...history.values, brand: 'bad', so: 'bad', grossPerCarton: 123, po: 'bad' }
      const { patch, preview } = planShipmentFill(line, source)
      expect(line).toEqual(before)
      expect(preview).toHaveLength(8)
      expect(preview.map(item => item.next)).toEqual(['240', '12', '20', '80', '60', '0.6', '德国', '40 × 30 × 25'])
      applyShipmentFill(line, patch)
      expect(line).toEqual({ ...before, quantity: 240, coefficient: 12, cartons: 20, grossWeight: 80,
        netWeight: 60, country: '德国', cartonDimensions: history.values.cartonDimensions })
    }
  })

  it('uses current count, rates and size on a quantity conflict instead of importing old totals', () => {
    const line = { ...cabinet(), quantity: 120, grossPerCarton: 4.26, country: '加拿大' }
    const { patch, mismatch, preview } = planShipmentFill(line, history.values)
    expect(mismatch).toBe(true)
    expect(patch).toEqual({ coefficient: 12, cartons: 10, grossWeight: 43, cartonDimensions: history.values.cartonDimensions })
    expect(preview.map(item => item.next)).toEqual(['120', '12', '10', '43', '—', '0.3', '加拿大', '40 × 30 × 25'])
    const different = planShipmentFill({ ...truck(), cartons: 3, netPerCarton: 2, cartonVolume: 35.34 }, history.values)
    expect(different.patch).toMatchObject({ quantity: 36, coefficient: 12, netWeight: 6 })
    expect(different.patch).not.toHaveProperty('grossWeight')
    expect(different.patch.cbm).toBe(3)
    expect(different.patch).not.toHaveProperty('cbmOverride')
    expect(different.preview[5]!.next).toBe('3')
  })

  it('checks legacy totals even if history has only quantity or cartons with packing', () => {
    const empty = planShipmentFill(truck(), { ...history.values, quantity: null })
    expect(empty.patch).toMatchObject({ quantity: 240, cartons: 20, coefficient: 12 })
    expect(empty.preview[0]!.action).toBe('按规格计算')
    const partial = planShipmentFill({ ...truck(), quantity: 120 }, { ...history.values, quantity: null })
    expect(partial.mismatch).toBe(true)
    expect(partial.patch.cartons).toBe(10)
    expect(partial.patch).not.toHaveProperty('grossWeight')
    const missingCount = planShipmentFill({ ...truck(), cartons: 3 }, { ...history.values, cartons: null })
    expect(missingCount.mismatch).toBe(true)
    expect(missingCount.patch.quantity).toBe(36)
    expect(missingCount.patch).not.toHaveProperty('netWeight')
    expect(planShipmentFill({ ...truck(), cartons: 20, cbm: 0.6 }, history.values).patch.cartonDimensions)
      .toEqual(history.values.cartonDimensions)
  })

  it('protects zero, inherited or merged destinations, partial dimensions, user totals and other data', () => {
    const line = { ...cabinet(), quantity: 0, cartons: 0, grossWeight: 0, netWeight: 1, coefficient: 0,
      cbmOverride: 0, cartonDimensions: { cartonLength: 2 } }
    expect(planShipmentFill(line, history.values, '美国').patch).toEqual({})
    expect(planShipmentFill({ ...line, sharedCells: { country: 'group' } }, history.values).patch).toEqual({})
    expect(planShipmentFill({ ...truck(), cbm: 7 }, history.values).patch).not.toHaveProperty('cartonDimensions')
    const manual = { ...history.values, manualCbm: true, cbm: 0 }
    expect(planShipmentFill(truck(), manual).patch.cbmOverride).toBe(0)
    expect(planShipmentFill({ ...truck(), quantity: 12 }, manual).patch).not.toHaveProperty('cbmOverride')
    expect(planShipmentFill(truck(), { ...history.values, cartonDimensions: null }).patch.cbm).toBe(0.6)
  })
})

function picker() {
  const lines = reactive([cabinet(), truck()])
  const apply = vi.fn(applyShipmentFill)
  const wrapper = mount(ShippingShipmentMatch, {
    attachTo: document.body, props: { lines, factoryId: 'huaxing', onApply: apply },
  })
  onTestFinished(() => wrapper.unmount())
  const body = new DOMWrapper(document.body)
  async function click(name: string) {
    await body.findAll('button').find(button => button.text() === name)!.trigger('click')
    await flushPromises()
  }
  async function choose(i = 0) {
    await body.findAll('input[type="radio"]')[i]!.setValue()
    await flushPromises()
  }
  return { lines, wrapper, apply, body, click, choose }
}

describe('同单确认', () => {
  beforeEach(() => { lookup.mockReset().mockResolvedValue([history]) })

  it('previews one source, cancels without editing, switches target and rechecks before applying once', async () => {
    const { lines, apply, body, click, choose } = picker()
    expect(lookup).not.toHaveBeenCalled()
    await click('同单补填')
    expect(lookup.mock.calls[0]![1]).toEqual(shipmentMatchKey(cabinet()))
    await choose()
    expect(body.text()).toContain('历史 SO 仅供核对')
    expect(body.text()).toContain('导入后')
    await click('取消')
    expect(apply).not.toHaveBeenCalled()
    expect(lines).toEqual([cabinet(), truck()])
    await click('同单补填')
    const other = { ...history, id: 'other', values: { ...history.values, country: '英国' } }
    lookup.mockResolvedValue([history, other])
    await body.get('select').setValue('1')
    await flushPromises()
    expect(lookup.mock.calls.at(-1)![1]).toEqual({ customer: '客户', contract: 'B-02', filingCode: '002', description: '货物' })
    await choose(1)
    expect(apply).not.toHaveBeenCalled()
    await click('确认导入')
    expect(lookup.mock.calls.at(-1)![3]).toEqual(other)
    expect(apply).toHaveBeenCalledTimes(1)
    expect(lines[0]).toEqual(cabinet())
    expect(lines[1]).toMatchObject({ quantity: 240, country: '英国', so: 'so', po: 'PO', remark: '备注' })
  })

  it('does not import a deleted or changed source or an outdated response', async () => {
    const { lines, apply, body, click, choose } = picker()
    await click('同单补填')
    await choose()
    lookup.mockResolvedValueOnce([{ ...history, revision: 'b'.repeat(64) }])
    await click('确认导入')
    expect(body.text()).toContain('重新查询')
    await click('重新查询')
    await choose()
    let finish!: (result: ShipmentMatch[]) => void
    lookup.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await click('确认导入')
    lines[0]!.quantity = 55
    finish([history])
    await flushPromises()
    expect(apply).not.toHaveBeenCalled()
    expect(lines[0]).toEqual({ ...cabinet(), quantity: 55 })
  })

  it('skips incomplete rows, closes on factory changes and rejects late responses', async () => {
    const { lines, wrapper, apply, click, body } = picker()
    lines.forEach(line => { line.filingCode = '' })
    await click('同单补填')
    expect(body.text()).toContain('请先填齐')
    expect(lookup).not.toHaveBeenCalled()
    await click('取消')
    lines[0]!.filingCode = '001'
    await click('同单补填')
    await wrapper.setProps({ factoryId: 'huadeng' })
    await flushPromises()
    expect(body.text()).not.toContain(history.soNo)
    expect(apply).not.toHaveBeenCalled()
  })
})
