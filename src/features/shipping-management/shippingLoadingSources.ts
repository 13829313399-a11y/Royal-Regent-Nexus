import { searchScheduleProducts, type ShippingMailLine, type ShippingScheduleRow } from '@/api/shippingMail'
import { listShippingTasks, type ShippingScheduleTask } from '@/api/shippingTasks'

export function commonPackingListHeader(lines: ShippingMailLine[]) {
  const shared = (pick: (line: ShippingMailLine) => string | undefined) => {
    const first = lines[0] && (pick(lines[0]) ?? '').trim()
    return first && lines.every(line => (pick(line) ?? '').trim() === first) ? first : ''
  }
  return {
    bookingNo: shared(line => line.booking_no),
    contractNo: shared(line => line.contract_no || line.customer_po),
    tradingHouse: shared(line => line.client),
  }
}

export async function listLoadingSchedules(factoryId: string) {
  const tasks = await listShippingTasks(factoryId)
  const today = new Date().toISOString().slice(0, 10)
  const ordered = tasks.filter(task => task.source === 'schedule' && (task.items?.length ?? 0) > 0
    && Boolean(task.planned_ship_date) && task.planned_ship_date >= today)
    .sort((a, b) => b.planned_ship_date.localeCompare(a.planned_ship_date))
  const bySo = new Map<string, ShippingScheduleTask>()
  for (const task of ordered) {
    if (!bySo.has(task.so_number)) bySo.set(task.so_number, task)
  }
  return [...bySo.values()]
}

export function loadingScheduleLabel(task: ShippingScheduleTask) {
  const codes = [...new Set((task.items ?? []).map(item => String(item.product_code || '').trim()).filter(Boolean))]
  const name = codes.length ? codes.join(' / ') : (task.so_number || task.id)
  return `${name} · ${task.planned_ship_date || '待定'} · ${task.port || '待定'}`
}

export function matchesLoadingSchedule(task: ShippingScheduleTask, query: string) {
  const keyword = query.trim().toLowerCase()
  if (!keyword) return true
  const values = [task.so_number, task.customer, task.port, task.planned_ship_date,
    ...(task.items ?? []).flatMap(item => [item.contract_no, item.product_code, item.customer_po])]
  return values.some(value => String(value || '').toLowerCase().includes(keyword))
}

export async function findLoadingProducts(factoryId: string, query: string) {
  const items = await searchScheduleProducts(factoryId, query)
  const keyword = query.trim().toLowerCase()
  const tokens = keyword.split(/[\s/,，]+/).filter(Boolean)
  const matchesPair = (first: string, second: string) => {
    if (!first || !second || !keyword.startsWith(first)) return false
    const remainder = keyword.slice(first.length)
    return /^[\s/,，]/.test(remainder) && remainder.replace(/^[\s/,，]+/, '') === second
  }
  return items.filter(item => {
    const code = String(item.product_code || '').trim().toLowerCase()
    const contract = String(item.contract_no || '').trim().toLowerCase()
    if (keyword === code || keyword === contract || matchesPair(code, contract) || matchesPair(contract, code)) return true
    return tokens.length >= 2 ? tokens.includes(code) && tokens.includes(contract) : code === tokens[0] || contract === tokens[0]
  })
}

export function factoryScheduleLineSource(row: ShippingScheduleRow) {
  const filingCode = row.product_code.trim()
  return {
    ...row,
    contract_no: row.contract_no.trim(),
    product_code: filingCode,
    filingCode,
    coefficient: row.packing,
    declareCode: row.declare_code?.trim() || filingCode,
    tradingHouse: row.trading_house || row.customer,
    country: row.country || row.destination_country,
    shippingNote: row.shipping_note,
  }
}

