import { scheduleCustomer } from '../../utils/scheduleImport'
import type { ScheduleSummary } from './SchedulesDomain'
export function scheduleCustomerView(
  canReadCustomers: boolean,
  customers: string[],
  rows: ScheduleSummary[],
  customerFilter?: string,
  uploadCustomer = '',
) {
  const customerNames = canReadCustomers
    ? customers
    : [...new Set(rows.flatMap((r) => (r.customer ? [r.customer] : [])))]
  const customerOptions = customerNames.map((value) => ({ label: value, value }))
  const selectedUploadName = customerNames.find(
    (name) => scheduleCustomer(name) === scheduleCustomer(uploadCustomer),
  )
  const activeFilter = customerNames.includes(customerFilter ?? '') ? customerFilter : undefined
  const visibleRows = activeFilter
    ? rows.filter((row) => scheduleCustomer(row.customer || 'TOMY') === scheduleCustomer(activeFilter))
    : rows
  return { customerNames, customerOptions, selectedUploadName, activeFilter, visibleRows }
}
