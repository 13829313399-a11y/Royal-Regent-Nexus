import { formatBusinessDate } from '@/lib/dateTime'

export type ScheduleScopeMode = 'FULL' | 'INCREMENTAL' | 'UNDECLARED'
export interface ScheduleCoverageExclusion { batch_id?: string; source_sheet: string; source_row: number; contract_no: string; item_no: string; source_customer_due_date?: string; reason: string }
export interface ScheduleCoverageEvidence {
  version: 1; scope_mode: ScheduleScopeMode; as_of_date: string | null; coverage_start: string | null; coverage_end: string | null;
  date_basis: 'CUSTOMER_DUE_DATE'; full_scope_confirmed: boolean; identity_profile?: Record<string, unknown>;
  excluded_rows?: ScheduleCoverageExclusion[]; missing_rows?: unknown[]; excluded_count?: number; missing_count?: number;
}
export interface CartonScheduleImportScope {
  scope_mode: 'FULL' | 'INCREMENTAL'
  as_of_date: string
  coverage_start: string
  coverage_end: string
  full_scope_confirmed: boolean
}
export const emptyScheduleImportScope = (): CartonScheduleImportScope => ({ scope_mode: 'INCREMENTAL', as_of_date: formatBusinessDate(new Date().toISOString()), coverage_start: '', coverage_end: '', full_scope_confirmed: false })
export function scheduleScopeErrors(scope: CartonScheduleImportScope, today = formatBusinessDate(new Date().toISOString())): string[] {
  const errors: string[] = []
  const date = (value: string) => /^(?!0000)\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value + 'T00:00:00Z')) && new Date(value + 'T00:00:00Z').toISOString().slice(0, 10) === value
  if (!date(scope.as_of_date)) errors.push('请填写完整的业务排期日期。')
  else if (scope.as_of_date > today) errors.push('业务排期日期不能晚于上海今天。')
  if (scope.coverage_start || scope.coverage_end || scope.scope_mode === 'FULL') {
    if (!date(scope.coverage_start) || !date(scope.coverage_end)) errors.push('客户交期覆盖范围须填写完整的起止日期。')
    else if (scope.coverage_start > scope.coverage_end) errors.push('覆盖结束日期不能早于开始日期。')
  }
  if (scope.scope_mode === 'FULL' && !scope.full_scope_confirmed) errors.push('全量导入须明确确认该客户交期段的完整性。')
  return errors
}
