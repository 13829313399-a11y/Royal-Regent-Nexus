import type { ScheduleComparison } from '@/api/cartonSpecialRequests'

type Difference = ScheduleComparison['groups'][number]['fields'][number]

function quantity(value: string) {
  const [whole = '', fraction] = value.split('.')
  const tail = fraction?.replace(/0+$/, '')
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (tail ? '.' + tail : '')
}
export function display(field: Difference, value: string) {
  return field.field === 'quantity' ? quantity(value) : value
}
export function difference(item: Difference) {
  if (item.delta === null) return '请核对日期'
  const negative = Number(item.delta) < 0
  if (item.field === 'quantity') return (negative ? '少订 ' : '多订 ') + quantity(String(item.delta).replace(/^-/, ''))
  return (negative ? '提前 ' : '推迟 ') + Math.abs(Number(item.delta)) + ' 天'
}
