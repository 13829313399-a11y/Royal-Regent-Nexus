export const SHIPPING_TRADING_HOUSE_OPTIONS = [
  '360', '彩星', '迪士尼', '施信（SEASONS）', '银辉', 'EDU', 'MMI', 'TMAX',
  'Barter', 'BuzzBee', 'Dickie', '仙霸', 'MAXX', 'Shushupapa', 'ZURU',
]

export function isSimbaHouse(value?: string) {
  return /^(?:仙霸|SIMBA)(?:$|[\s(/.,&\u3400-\u9fff-])/i.test((value ?? '').normalize('NFKC').trim())
}
