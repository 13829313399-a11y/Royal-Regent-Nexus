export function quoteRegionLabel(code?: string) {
  return code === 'mainland' ? '大陆价' : code === 'indonesia' ? '印尼价' : '未分地区'
}

export function pendingIndonesiaFreight(region?: string, sales?: Record<string, unknown>) {
  if (region !== 'indonesia') return false
  const raw = sales?.indonesia_freight_hkd
  if (typeof raw !== 'number' && (typeof raw !== 'string' || !raw.trim())) return true
  const amount = Number(raw)
  return !Number.isFinite(amount) || !(amount > 0 || (amount === 0 && sales?.indonesia_freight_confirmed === true))
}

export type TargetPrice = { currency: 'HKD' | 'RMB' | 'USD'; amount: number; amountText?: string }
const token = '(HKD|HK\\$|HKS|USD|US\\$|RMB|CNY|¥|￥)'
const number = '((?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d+)?)'
const prefix = new RegExp('^' + token + '\\s*' + number + '$')
const suffix = new RegExp('^' + number + '\\s*' + token + '$')

export function parseTargetPrice(value?: string): TargetPrice | null {
  const text = value?.trim().replaceAll('，', ',').toUpperCase() ?? ''
  const before = text.match(prefix)
  const after = text.match(suffix)
  const code = before?.[1] ?? after?.[2]
  const amountText = (before?.[2] ?? after?.[1])?.replaceAll(',', '')
  if (!code || !amountText || !Number.isFinite(Number(amountText))) return null
  const currency = ['USD', 'US$'].includes(code) ? 'USD' : ['RMB', 'CNY', '¥', '￥'].includes(code) ? 'RMB' : 'HKD'
  return { currency, amount: Number(amountText), amountText }
}

// Round positive decimal inputs only after conversion, like Decimal ROUND_HALF_UP on the server.
function units4(value: number | string, multiply = 1, ...divisors: number[]) {
  let numerator = 10000n
  let denominator = 1n
  for (const [index, input] of [value, multiply, ...divisors].entries()) {
    const [digits, exponent] = String(input).split('e')
    const [whole, fraction = ''] = digits!.split('.')
    const scale = fraction.length - Number(exponent ?? 0)
    const n = BigInt(whole! + fraction) * 10n ** BigInt(Math.max(0, -scale))
    const d = 10n ** BigInt(Math.max(0, scale))
    numerator *= index < 2 ? n : d
    denominator *= index < 2 ? d : n
  }
  return (2n * numerator + denominator) / (2n * denominator)
}

export function compareTargetPrice(target: TargetPrice, hkd: number, hkdUsd: number, rmbHkd: number) {
  const { currency, amount } = target
  const hasUsd = Number.isFinite(hkdUsd) && hkdUsd > 0
  if (!Number.isFinite(hkd) || hkd < 0 || !Number.isFinite(amount) || amount < 0
    || (currency === 'USD' && !hasUsd)
    || (currency === 'RMB' && (!Number.isFinite(rmbHkd) || rmbHkd <= 0))) return null

  function result(code: TargetPrice['currency'], preview: bigint, goal: bigint) {
    return { currency: code, previewAmount: Number(preview) / 10000, targetAmount: Number(goal) / 10000,
      difference: Number(goal - preview) / 10000 }
  }
  const raw = target.amountText ?? amount
  const local = result(currency, units4(hkd, currency === 'RMB' ? rmbHkd : 1), units4(raw))
  if (!hasUsd) return local
  const usd = result('USD', units4(hkd, 1, hkdUsd), currency === 'USD' ? units4(raw)
    : units4(raw, 1, currency === 'RMB' ? rmbHkd : 1, hkdUsd))
  // If rounding in the original currency changes the verdict, show the overview's USD pair.
  return currency === 'USD' || Math.sign(usd.difference) !== Math.sign(local.difference) ? usd : local
}

export function confirmHighMarkup(rates: number[]) {
  const high = [...new Set(rates.filter(value => value >= 3))]
  return !high.length || window.confirm('倍率达到或超过 3 倍（' + high.join('、') + '），请核对小数点。确认保存？')
}
