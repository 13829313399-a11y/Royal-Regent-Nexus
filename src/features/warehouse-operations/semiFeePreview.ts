/** A non-posting illustration; does not alter pricing or rounding of posted fees. */
export function estimatedMinimumDifference(floor: string, processing: string): string | undefined {
  function cents(raw: string) {
    if (!/^\d{1,10}(?:\.\d{1,2})?$/.test(raw.trim())) return undefined
    const [whole, fraction = ''] = raw.trim().split('.')
    return BigInt(whole!) * 100n + BigInt(fraction.padEnd(2, '0'))
  }
  const proposed = cents(floor),
    known = cents(processing)
  if (proposed === undefined || known === undefined) return undefined
  const diff = proposed > known ? proposed - known : 0n
  return String(diff / 100n) + '.' + String(diff % 100n).padStart(2, '0')
}
