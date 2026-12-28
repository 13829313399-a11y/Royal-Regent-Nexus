import type { ApiInternalQuote } from '@/api/internalQuote'
import type { InternalQuote, InternalQuoteReadiness } from '@/types/internalQuoteDesk'
import { pendingIndonesiaFreight } from './priceInputs'

type Problem = InternalQuoteReadiness['blockers'][number]

// Preserve every warning when displaying prices and saving. Only the output
// action can replace a freight warning with a one-off confirmation.
export function outputChecks(quote: InternalQuote | ApiInternalQuote) {
  const local = 'moduleVersion' in quote
  const version = local ? quote.moduleVersion : quote.module_version
  const direct = version === 'v4'
  const frozen = (local ? quote.finalReleaseStatus : quote.final_release_status) === 'issued'
  const archived = quote.status === 'archived' || (local
    ? quote.documentArchive || quote.versionArchived
    : quote.document_archive || quote.version_archived)
  const problems: Problem[] = []
  if (archived) {
    problems.push({ section_code: '', state: 'archived', section_name: '报价', reason: '报价已归档，请先恢复后输出。' })
  } else if (!frozen) {
    problems.push(...(quote.readiness?.blockers ?? []))
    if (local ? quote.formulaRecalculationRequired : quote.formula_recalculation_required) {
      problems.push({ section_code: 'formula', state: 'formula', section_name: '报价公式', reason: '仍使用旧公式，请按当前公式重算后再输出。' })
    }
    // Compatibility with earlier responses that omit the freight blocker.
    const region = local ? quote.regionCode : quote.region_code
    const sales = local ? quote.sections?.find(s => s.code === 'sales')?.payload
      : quote.sections?.find(s => s.department === 'sales')?.payload
    if ((direct || !version) && !problems.some(p => p.section_code === 'sales') && pendingIndonesiaFreight(region, sales)) {
      problems.push({ section_code: 'sales', state: 'freight', section_name: '业务部', reason: '印尼运费待确认，免运费请填 0 并保存' })
    }
  }
  const confirmZero = direct && problems.some(p => p.state === 'freight')
  const blocking = confirmZero ? problems.filter(p => p.state !== 'freight') : problems
  return { problems, confirmZero, blocking }
}
