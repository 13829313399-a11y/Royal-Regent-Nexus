import { describe, expect, it } from 'vitest'
import type { ApiInternalQuote } from '@/api/internalQuote'
import type { InternalQuote } from '@/types/internalQuoteDesk'
import { outputChecks } from '@/features/internal-quote/outputChecks'

const freight = { section_code: 'sales', section_name: '业务部', state: 'freight', reason: '印尼运费待确认' }
const engineering = { section_code: 'engineering', section_name: '工程部', state: 'empty', reason: '尚未保存' }

describe('quote output decisions', () => {
  it('keeps all readiness problems and only allows one-off confirmation for freight', () => {
    const readiness = { blockers: [freight, engineering] }
    const api = { module_version: 'v4', region_code: 'indonesia', readiness } as ApiInternalQuote
    const local = { moduleVersion: 'v4', regionCode: 'indonesia', readiness } as InternalQuote
    const result = outputChecks(api)
    expect(outputChecks(local)).toEqual(result)
    expect(result).toEqual({ problems: [freight, engineering], blocking: [engineering], confirmZero: true })
    expect(readiness.blockers).toEqual([freight, engineering])
    expect(outputChecks({ ...api, final_release_status: 'issued' })).toEqual({ problems: [], blocking: [], confirmZero: false })
    expect(outputChecks({ ...local, versionArchived: true }).blocking[0]?.state).toBe('archived')
  })

  it('distinguishes an omitted amount from explicitly saved zero for older API responses', () => {
    const api = { module_version: 'v4', region_code: 'indonesia', sections: [] } as unknown as ApiInternalQuote
    expect(outputChecks(api).confirmZero).toBe(true)
    expect(outputChecks({ ...api, region_code: 'mainland' }).confirmZero).toBe(false)
    expect(outputChecks({ ...api, module_version: 'v3' }).confirmZero).toBe(false)
    const sales = { department: 'sales', payload: { indonesia_freight_hkd: 0, indonesia_freight_confirmed: true } }
    const saved = { ...api, sections: [sales] } as unknown as ApiInternalQuote
    expect(outputChecks(saved).problems).toHaveLength(0)
    expect(outputChecks({ ...saved, formula_recalculation_required: true }).blocking[0]?.state).toBe('formula')
  })
})
