export function quoteRegionLabel(code?: string) {
  return code === 'mainland' ? '大陆价' : code === 'indonesia' ? '印尼价' : '未分地区'
}

export function pendingIndonesiaFreight(region?: string, sales?: Record<string, unknown>) {
  return region === 'indonesia' && sales?.indonesia_freight_confirmed !== true && !Number(sales?.indonesia_freight_hkd)
}

export type TargetPrice = { currency: 'HKD' | 'RMB' | 'USD'; amount: number }
const token = '(HKD|HK\\$|HKS|USD|US\\$|RMB|CNY|¥|￥)'
const number = '((?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d+)?)'
const prefix = new RegExp('^' + token + '\\s*' + number + '$')
const suffix = new RegExp('^' + number + '\\s*' + token + '$')

export function parseTargetPrice(value?: string): TargetPrice | null {
  const text = value?.trim().replaceAll('，', ',').toUpperCase() ?? ''
  const before = text.match(prefix)
  const after = text.match(suffix)
  const code = before?.[1] ?? after?.[2]
  const amount = Number((before?.[2] ?? after?.[1])?.replaceAll(',', ''))
  if (!code || !Number.isFinite(amount)) return null
  const currency = ['USD', 'US$'].includes(code) ? 'USD' : ['RMB', 'CNY', '¥', '￥'].includes(code) ? 'RMB' : 'HKD'
  return { currency, amount }
}

export function confirmHighMarkup(rates: number[]) {
  const high = [...new Set(rates.filter(value => value >= 3))]
  return !high.length || window.confirm('倍率达到或超过 3 倍（' + high.join('、') + '），请核对小数点。确认保存？')
}
