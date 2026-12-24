import type { ScheduleMapping, ScheduleSheetPreview } from '@/api/shippingMail'

interface SavedSheet extends ScheduleMapping {
  ambiguous?: string[]
}

export interface SavedScheduleMapping extends SavedSheet {
  name: string
  additional?: SavedSheet[]
}

export function savedSheets(rule: SavedScheduleMapping): SavedSheet[] {
  return [rule, ...(rule.additional ?? [])]
}

export function scheduleFields(factoryId: string) {
  const hkA = factoryId === 'huakang-a'
  return [
    ['contract', '合同号'], ['code', '备案号'], ['customer', '客户'], ['po', hkA ? '箱唛数' : '箱唛 / PO'],
    ['name', '产品中文名称'], ['quantity', '数量'], ['coefficient', hkA ? '每箱件数' : '装箱（每箱件数）'],
    ['cartons', hkA ? '装箱（总箱数）' : '总箱数'], ['requested_ship_date', '客要求走货期'], ['cbm', 'CBM'],
    ['remark', '备注'], ['so', '销售订单号 / SO'], ['order_date', '客出单日期'], ['inspection_date', '验货日期'],
    ['date', '出货日期'], ['country', '目的国'], ['declare_code', '出货申报货号'], ['brand', '品牌'],
    ['inner_pack', '内装箱'], ['gross', '总毛重（kg）'], ['net', '总净重（kg）'], ['trading_house', '洋行'],
    ['port', '出港口'], ['standard', '国家标准'], ['factory', '实际工厂'], ['shipping_note', '出货备注'],
    ...(hkA ? [['inspection_result', '验货结果（迪奇）'] as const] : []),
  ] as const
}

// Older preview services return SKU without a contract for this layout.
// Only repair an unambiguous complete set. Dedicated Huakang A templates stay server-owned.
export function initialScheduleChoices(page: ScheduleSheetPreview, factoryId: string) {
  const choices = { ...page.suggestions }
  if (page.issue || choices.contract || factoryId === 'huakang-a') return choices
  const headings = new Map<string, number>()
  for (const { label, index } of page.columns) {
    const key = label.normalize('NFKC').replace(/\s+/g, '').toUpperCase()
    headings.set(key, headings.has(key) ? 0 : index)
  }
  if (!choices.code || choices.code !== headings.get('SKU')) return choices
  const columns = {
    contract: 'PO号', code: 'ITEM#', name: '中文名', customer: '第三方客户名称',
    po: '客户PO号', quantity: 'PO数量(PCS)', coefficient: '外箱装箱数量(PCS)',
  }
  const match: Record<string, number> = {}
  for (const [field, heading] of Object.entries(columns)) {
    const index = headings.get(heading)
    if (!index) return choices
    match[field] = index
  }
  return { ...choices, ...match }
}

export function buildScheduleMapping(preview: ScheduleSheetPreview, choices: Record<string, number>): ScheduleMapping {
  const columns: ScheduleMapping['columns'] = {}
  for (const [field, position] of Object.entries(choices)) {
    const column = preview.columns.find(c => c.index === position)
    if (column) columns[field] = { index: column.index, label: column.label }
  }
  return { sheet: preview.sheet, header_row: preview.header_row, columns }
}

export function reuseScheduleMapping(mapping: SavedSheet, preview: ScheduleSheetPreview) {
  const choices: Record<string, number> = {}
  const missing: string[] = []
  for (const [field, column] of Object.entries(mapping.columns)) {
    const matches = preview.columns.filter(c => c.label === column.label)
    // A repeated heading cannot be reliably followed when a supplier rearranges columns.
    if (matches.length === 1 && !mapping.ambiguous?.includes(field)) choices[field] = matches[0]!.index
    else missing.push(field)
  }
  return { choices, missing }
}

// Only headings and column positions belong here. File contents and passwords stay out of storage.
export function scheduleMappingStore(userId: string, factoryId: string) {
  const key = 'shipping-schedule-mappings:v1:' + JSON.stringify([userId, factoryId])
  function list(): SavedScheduleMapping[] {
    const saved: SavedScheduleMapping[] = JSON.parse(localStorage.getItem(key) || '[]')
    if (!Array.isArray(saved) || saved.some(item => !item?.name || typeof item.name !== 'string' ||
      (item.additional !== undefined && !Array.isArray(item.additional)) ||
      savedSheets(item).some(rule => !rule?.sheet || !Number.isInteger(rule.header_row) || !rule.columns ||
        (rule.ambiguous && !Array.isArray(rule.ambiguous)) ||
        Object.values(rule.columns).some(c => !c?.label || !Number.isInteger(c.index))))) {
      throw new Error('已保存的映射格式无效')
    }
    return saved
  }
  function replace(name: string, mapping?: ScheduleMapping, preview?: ScheduleSheetPreview,
    extra: { mapping: ScheduleMapping; preview: ScheduleSheetPreview }[] = []) {
    const saved = list().filter(item => item.name !== name)
    if (mapping) {
      const ambiguous = preview ? reuseScheduleMapping(mapping, preview).missing : []
      const additional = extra.map(({ mapping, preview }) => ({
        ...mapping, ambiguous: reuseScheduleMapping(mapping, preview).missing,
      }))
      saved.unshift({ ...mapping, name, ambiguous, additional })
    }
    localStorage.setItem(key, JSON.stringify(saved))
    return saved
  }
  return { list, replace }
}
