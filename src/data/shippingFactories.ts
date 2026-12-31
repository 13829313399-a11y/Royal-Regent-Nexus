// 同一份厂区清单用于船务部门、职位选择和工作台。集团不借用生产厂区。
export const SHIPPING_FACTORY_IDS = [
  'huaxing',
  'huadeng',
  'huakang-a',
  'huakang-b',
  'huakang-d',
] as const

export type ShippingFactoryId = typeof SHIPPING_FACTORY_IDS[number]

export function isShippingFactory(value: unknown): value is ShippingFactoryId {
  return SHIPPING_FACTORY_IDS.some(id => id === value)
}

export function canOpenShipping(factory: unknown, auth: { can: (code: string, factory: string) => boolean }) {
  return isShippingFactory(factory) && auth.can('shipping:read', factory)
}
