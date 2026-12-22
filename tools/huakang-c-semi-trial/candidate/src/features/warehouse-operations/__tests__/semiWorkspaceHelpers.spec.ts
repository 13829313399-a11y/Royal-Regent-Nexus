import { describe, expect, it } from 'vitest'
import type { WarehouseDocument, WarehouseOperationKind } from '@/api/warehouseOperations'
import { nextPaperLine, paperLineKinds, resolveSemiLane, semiBusinessRoute, semiChoiceLabels, semiLaneFor } from '../semiWorkspaceHelpers'
import { operationsView, semiActivityKinds } from '../operations'
import { semiDocumentSearch, semiMatches, semiVoucher } from '../semiPresentation'

const record = (kind: WarehouseOperationKind, id: string, original = '') => ({ id, kind,
  data: { original_id: original, source_no: '0009', source_system: 'MANUAL', source_line: '3', item_name: '半成品', responsible_person: '周主管' } }) as WarehouseDocument
const processing = record('PROCESS_SEND', 'p'), pack = record('PACK_SEND', 'k'), issue = record('ISSUE', 'i')
const docs = new Map([processing, pack, issue].map(row => [row.id, row]))
describe('半成品原单归属', () => {
  it.each<[WarehouseOperationKind, string, string, string?]>([
    ['SEMI_RELEASE','receipts','pending'], ['RECEIPT','receipts','history'], ['REQUEST','inventory','pending-issues'],
    ['TASK','receipts','processing','tasks'], ['TASK_CLOSE','receipts','processing','tasks'],
    ['PROCESS_SEND','receipts','processing','sends'], ['PROCESS_RETURN','receipts','processing','returns'],
    ['PACK_SEND','inventory','packaging','sends'], ['PACK_RECEIVE','inventory','packaging','history'], ['PACK_CLOSE','inventory','packaging','history'],
    ['ISSUE','inventory','movements'], ['OPENING','inventory','movements'], ['STOCKTAKE','inventory','movements'], ['TRANSFER','inventory','movements'],
    ['LOCATION_BIND','inventory','movements'], ['QUALITY','inventory','movements'], ['CORRECTION','exceptions','differences'],
    ['STOCK_HOLD','exceptions','holds','history'], ['STOCK_RELEASE','exceptions','holds','history'],
    ['DEFECT_RETURN','exceptions','rework','history'], ['DEFECT_TO_NORMAL','exceptions','rework','history'], ['DEFECT_SCRAP','exceptions','rework','history'],
    ['REWORK_SEND','exceptions','rework','sends'], ['REWORK_RETURN','exceptions','rework','history'], ['REWORK_CLOSE','exceptions','rework','history'],
  ])('%s 定位具体单据', (kind, section, view, lane) => {
    const route = semiBusinessRoute(record(kind, 'target'), docs)!
    expect(route.path).toBe('/modules/pmc-warehouse/semi-finished-warehouse/' + section)
    expect(route.query).toMatchObject({ factory: 'huakang-c', view, record: 'target', ...(lane ? { [view + '_lane']: lane } : {}) })
  })
  it('按原发出单隔离三种退料，同时追溯补挂原单', () => {
    for (const [original, desk, lane] of [[processing, 'processing', 'returns'], [pack, 'packaging', 'history'], [issue, 'movements', undefined]] as const) {
      const row = record('RETURN', 'r', original.id)
      expect(semiBusinessRoute(row, docs)?.query.view).toBe(desk)
      expect(semiLaneFor('processing', row, docs)).toBe(desk === 'processing' ? lane : undefined)
      expect(semiLaneFor('packaging', row, docs)).toBe(desk === 'packaging' ? lane : undefined)
    }
    const receipt = record('RECEIPT', 'receipt')
    expect(semiBusinessRoute(record('RELEASE_LINK','link',receipt.id), new Map([[receipt.id, receipt]]))?.query).toMatchObject({ record: receipt.id, view: 'history' })
    expect(operationsView('semi','receipts','history')?.kinds).toEqual(['RECEIPT','PROCESS_RETURN'])
    expect(operationsView('semi','exceptions','differences')).toMatchObject({ kinds: ['CORRECTION'], actions: [] })
    expect(semiActivityKinds).not.toContain('QUALITY')
  })
  it('返修书签、批次和默认档均可独立定位', () => {
    const send = record('REWORK_SEND', 'a'), history = record('REWORK_RETURN','b',send.id)
    const records = new Map([send,history].map(row => [row.id,row]))
    expect(resolveSemiLane('rework',{},records).id).toBe('batches')
    expect(resolveSemiLane('rework',{ followup:'pending' },records).id).toBe('sends')
    expect(resolveSemiLane('rework',{ rework_lane:'sends' },records).id).toBe('sends')
    expect(resolveSemiLane('rework',{ batch:'selected', followup:'pending' },records).id).toBe('batches')
    expect(resolveSemiLane('rework',{ record:history.id, rework_lane:'sends' },records).id).toBe('history')
  })
  it('纸单行号只按同类、来源系统、单号的有效数值行递增', () => {
    for (const kind of paperLineKinds) {
      const row = record(kind,'current')
      const others = [ { ...row, reversed: true, data: { ...row.data, source_line: '18' } },
        { ...row, data: { ...row.data, source_system: 'IMPORT', source_line: '14' } },
        { ...row, data: { ...row.data, source_no:'9',source_line:'22' } }, { ...row, data: { ...row.data, source_line:'A-16' } },
        { ...row, kind: 'DEFECT_RETURN' as const, data: { ...row.data, source_line:'49' } } ]
      expect(nextPaperLine({ ...row.data, kind }, [row, ...others])).toBe('4')
      expect(nextPaperLine({ ...row.data, kind, source_no:'0010' }, [row,...others])).toBe('1')
    }
    for (const kind of semiActivityKinds.filter(kind => !paperLineKinds.includes(kind))) {
      expect(nextPaperLine({kind,source_no:'9',source_system:'MANUAL'},[])).toBe('')
    }
  })
  it('按确认人及不相邻关键词匹配，并隐去内部号', () => {
    expect(semiMatches(semiDocumentSearch(processing), '周主管  0009 半成品')).toBe(true)
    expect(semiMatches(semiDocumentSearch(processing), '另一位主管 0009')).toBe(false)
    for (const prefix of ['SF','FB']) expect(semiVoucher(prefix + '-abcd23870123456789ab')).toBe('')
    for (const prefix of ['SM','SL','SI']) expect(semiVoucher(prefix + '-abcd23870123456789abcd')).toBe('')
    for (const source of ['0009', '00017', 'SF-001', 'SF-WORK-0007', 'SF-abc-FC']) expect(semiVoucher(source)).toBe(source)
    const choices = semiChoiceLabels([processing, pack], () => '同品同批', () => '相同纸单')
    expect(new Set(choices.values()).size).toBe(2)
    expect([...choices.values()].join(' ')).not.toMatch(/SF-|FB-/)
  })
})
