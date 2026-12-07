import { shipmentFixture } from '../../tests/fixtures/shipmentFlows'
import { expect, it, vi } from 'vitest'

function copyRange(inputs: Array<{ value: string; closest: (selector: string) => unknown }>, values: string[]) {
  const setData = vi.fn()
  const context = shipmentFixture({
    anchor: { row: 0, col: 0 },
    end: { row: values.length - 1, col: 0 },
    fields: ['customs_company'],
    // The input is in the mounted first row; the remaining rows are virtual.
    cellAt: (p: { row: number }) =>
      p.row === 0 ? { querySelectorAll: () => inputs, querySelector: () => inputs[0] } : null,
    valueAt: (row: number) => values[row],
    displayAt: () => '',
    cellText: () => '',
    quote: (value: string) => (/[\t\n"]/g.test(value) ? `"${value.replaceAll('"', '""')}"` : value),
    event: { target: { closest: () => null }, preventDefault: vi.fn(), clipboardData: { setData } },
  })
  context.onCopyCapture(context.event)
  return setData.mock.calls[0][1]
}
it.each(['', 'only a search query'])(
  'copy uses selected model values rather than a searchable Select input (%s)',
  (searchValue) => {
    const searchInput = { value: searchValue, closest: () => ({ className: 'ant-select' }) }
    expect(copyRange([searchInput], ['Company A', 'Company B'])).toBe('Company A\nCompany B')
  },
)
it('copy uses the selected date model rather than uncommitted date-picker search text', () => {
  const pickerInput = { value: 'invalid draft', closest: () => ({ className: 'ant-picker' }) }
  expect(copyRange([pickerInput], ['2026-10-30', '2026-10-31'])).toBe('2026-10-30\n2026-10-31')
})
it.each(['', '00123', 'line one\nline two'])('copy still includes the latest local text draft (%j)', (draft) => {
  expect(copyRange([{ value: draft, closest: () => null }], ['OLD', 'OFFSCREEN'])).toBe(
    (draft.includes('\n') ? `"${draft}"` : draft) + '\nOFFSCREEN',
  )
})

function scrollDraft({ cellTop = 0, cellBottom = 20, virtual = true, picker = false, belongs = true } = {}) {
  const blur = vi.fn(),
    committed = vi.fn()
  const cell = { getBoundingClientRect: () => ({ top: cellTop, bottom: cellBottom }) }
  const active = {
    matches: () => true,
    closest: (selector: string) => (selector.includes('data-sheet-col') ? cell : picker ? {} : null),
    // Blurring commits before the virtual list's target/bubble listener removes
    // its row; the test invokes the real capture handler first, as DOM does.
    blur: () => {
      blur()
      committed('UNSAVED-DRAFT')
    },
  }
  const holder = {
    matches: (selector: string) => selector === '.shipment-viewport' && virtual,
    getBoundingClientRect: () => ({ top: 100, bottom: 500 }),
  }
  const context = shipmentFixture({
    topScroll: { current: null },
    root: { current: { contains: () => belongs } },
    document: { activeElement: active },
    event: { target: holder },
  })
  context.onScrollCapture(context.event)
  return { blur, committed }
}
it.each([
  { cellTop: 0, cellBottom: 100 },
  { cellTop: 500, cellBottom: 520 },
])('non-wheel scrolling flushes an active cell leaving the viewport: %j', (geometry) => {
  const result = scrollDraft(geometry)
  expect(result.blur).toHaveBeenCalledOnce()
  expect(result.committed).toHaveBeenCalledExactlyOnceWith('UNSAVED-DRAFT')
})
it.each([{ cellTop: 120, cellBottom: 150 }, { virtual: false }, { picker: true }, { belongs: false }])(
  'scroll keeps visible/newly focused editors and other controls intact: %j',
  (config) => {
    const result = scrollDraft(config)
    expect(result.blur).not.toHaveBeenCalled()
    expect(result.committed).not.toHaveBeenCalled()
  },
)

it.each(['close', 'discard'])(
  'pending quantity validation blocks %s without opening a destructive confirmation',
  (action) => {
    const context = shipmentFixture({
      savePending: { current: null },
      sheetWritePending: { current: true },
      editorDirty: true,
      creating: false,
      editing: { id: 11 },
      message: { info: vi.fn() },
      closeEditor: vi.fn(),
      Modal: { confirm: vi.fn() },
    })

    action === 'close' ? context.requestCloseEditor() : context.requestDiscardChanges()
    expect(context.closeEditor).not.toHaveBeenCalled()
    expect(context.Modal.confirm).not.toHaveBeenCalled()
    expect(context.message.info).toHaveBeenCalledWith(expect.stringContaining('正在校验'))
    context.sheetWritePending.current = false
    action === 'close' ? context.requestCloseEditor() : context.requestDiscardChanges()
    expect(context.Modal.confirm).toHaveBeenCalledOnce()
  },
)
