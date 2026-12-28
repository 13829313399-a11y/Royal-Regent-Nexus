// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ShipmentSheetTable from '../components/ShipmentSheetTable.vue'
import type { ShipmentContext } from '../features/shipments/types'
import { shipmentSheetFields } from './shipmentSheet'
import { shipmentFrozenColumns, shipmentFrozenRowSpan } from './shipmentSheetFreeze'

it('custom frozen columns replace default fixed columns without mutating the definitions', () => {
  const columns = [{ fixed: 'left', width: 50 }, { width: 100 }, { fixed: 'left', width: 160 }, { fixed: 'right', width: 40 }]
  expect(shipmentFrozenColumns(columns, null)).toEqual(columns)
  expect(shipmentFrozenColumns(columns, 1).map(column => column.fixed)).toEqual(['left', 'left', undefined, 'right'])
  expect(shipmentFrozenColumns(columns, -1).map(column => column.fixed)).toEqual([undefined, undefined, undefined, undefined])
  expect(columns[2].fixed).toBe('left')
})

it('shared cartons crossing the frozen boundary split into valid adjacent spans on both sides', () => {
  const spanAt = (row: number) => [1, 4, 0, 0, 0, 1][row]
  expect(Array.from({ length: 6 }, (_, row) => shipmentFrozenRowSpan(row, 3, spanAt))).toEqual([1, 2, 0, 2, 0, 1])
  expect(Array.from({ length: 6 }, (_, row) => shipmentFrozenRowSpan(row, 0, spanAt))).toEqual([1, 4, 0, 0, 0, 1])
})


let release: () => void
beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} unobserve() {} })
  vi.stubGlobal('requestAnimationFrame', (f: FrameRequestCallback) => setTimeout(() => f(0), 0))
  vi.stubGlobal('cancelAnimationFrame', clearTimeout)
})
afterEach(() => {
  release?.()
  vi.unstubAllGlobals()
})

function sheet(readOnly = false) {
  const rows = Array.from({ length: 65 }, (_, i) => ({
    _rowKey: i + 1, sources: [{ _rowKey: i + 1 }], cartons: 2, qty: i + 7,
  }))
  const workspace = {
    readOnly, consolidatedItems: rows, matMap: new Map(),
    consolidatedCartons: [1, 3, 0, 0, 1].map(span => ({ span })),
    cartonSelection: [1], setCartonSelection: vi.fn(), editSheetCells: vi.fn(),
    undoSheetEdit: vi.fn(), undoCount: 0, redoSheetEdit: vi.fn(), redoCount: 1,
  }
  const view = mount(ShipmentSheetTable, {
    props: { workspace: workspace as unknown as ShipmentContext },
    global: { stubs: { ShipmentGridCell: {template: '<span>value</span>'} } },
  })
  release = () => view.unmount()
  const cell = (row: number, col: number) =>
    view.get('[data-sheet-row="' + row + '"][data-sheet-col="' + col + '"]')
  const freeze = async (mode: string) => {
    await view.get('[name=shipment-freeze]').setValue(mode)
    await flushPromises()
  }
  return { workspace, view, cell, freeze }
}

it('renders frozen rows exactly once across a virtual scroll and keeps the shared-carton boundary', async () => {
  const { view, workspace, cell, freeze } = sheet()
  const before = structuredClone(workspace.consolidatedItems)
  const cartons = shipmentSheetFields.indexOf('cartons')
  expect(cell(2, cartons).text()).toContain('同箱')
  await cell(2, 2).trigger('focus')
  await freeze('both')
  expect(view.findAll('.frozen-row')).toHaveLength(2)
  expect(cell(2, cartons).text()).toContain('value')
  expect(cell(3, cartons).text()).toContain('同箱')
  expect(cell(2, 1).attributes('style')).toContain('position: sticky')
  expect(cell(2, 4).attributes('style')).not.toContain('position: sticky')
  const viewport = view.get('.shipment-viewport')
  viewport.element.scrollTop = 1300
  await viewport.trigger('scroll')
  await flushPromises()
  const visible = view.findAll('.sheet-row').map(node => Number(node.attributes('aria-rowindex')) - 2)
  expect(visible.slice(0, 2)).toEqual([0, 1])
  expect(visible[2]).toBeGreaterThan(10)
  expect(new Set(visible).size).toEqual(visible.length)
  await view.get('[name=shipment-select-all]').setValue(true)
  expect(workspace.setCartonSelection).toHaveBeenCalledWith(before.map(row => row._rowKey))
  await freeze('clear')
  expect(viewport.element.scrollTop).toBe(0)
  await viewport.trigger('scroll')
  expect(view.findAll('.frozen-row')).toHaveLength(0)
  expect(cell(0, 0).attributes('style')).not.toContain('position: sticky')
  await freeze('default')
  expect(cell(0, 4).attributes('style')).toContain('position: sticky')
  expect(workspace.editSheetCells).not.toHaveBeenCalled()
  expect(workspace.consolidatedItems).toEqual(before)
  await view.get('[aria-keyshortcuts*="Shift+Z"]').trigger('click')
  expect(workspace.redoSheetEdit).toHaveBeenCalledOnce()
})

it('lets readers freeze rows and columns independently without exposing writes', async () => {
  const { view, cell, freeze, workspace } = sheet(true)
  await cell(1, 2).trigger('focus')
  await freeze('rows')
  await freeze('columns')
  expect(view.findAll('.frozen-row')).toHaveLength(1)
  expect(cell(1, 1).attributes('style')).toContain('position: sticky')
  expect(view.find('[aria-keyshortcuts*="Shift+Z"]').exists()).toBe(false)
  expect(view.find('[name=shipment-select-all]').exists()).toBe(false)
  expect(workspace.editSheetCells).not.toHaveBeenCalled()
})
