import type { LegacyStockPreview } from '@/api/fabricLegacyStock'
import { createXlsxWorkbook } from '@/lib/customerPriceConverters/xlsxLite'

export function problemWorkbook(result: LegacyStockPreview) {
  const problems = result.rows.filter(row => row.issues?.length)
  if (!result.issue_suggestions || problems.length !== result.problem_count) {
    throw new Error('预检明细不完整，请重新预检后再导出。')
  }
  const extra = [...new Set(problems.flatMap(row => row.unresolved_formulas ?? []))]
    .filter(key => key !== result.quantity_key)
  if (problems.some(row => row.unresolved_formulas?.some(key =>
    !(key === result.quantity_key ? row.quantity_formula : row.other_formulas?.[key])))) {
    throw new Error('缺少原公式文本，请重新预检后再导出。')
  }
  return createXlsxWorkbook([{
    name: '旧库存表问题清单',
    cols: [12, 18, 18, 28, 24, 20, 16, 12, 16, 25, 40, 85, 36, ...extra.map(() => 36)],
    rows: [
      ['原表行', '新物料编号', '物料编号', '物料名称', '供应商', '仓位', result.quantity_column, '原单位',
        '重复首行', '无缓存公式列', '问题代码', '问题与处理建议', '原结存公式（文本）',
        ...extra.map(key => (result.field_mapping[key]?.header || key) + '原公式（文本）')],
      ...problems.map(row => [
        row.row_number, row.new_item_code, row.item_code, row.item_name, row.supplier, row.location,
        row.raw_quantity, row.raw_unit, row.duplicate_of,
        row.unresolved_formulas?.map(key => result.field_mapping[key]?.header || key).join('、'),
        row.issues?.join('、'), row.issues?.map(code => result.issue_suggestions?.[code] || code).join(' '), row.quantity_formula,
        ...extra.map(key => row.other_formulas?.[key]),
      ]),
    ],
  }])
}
