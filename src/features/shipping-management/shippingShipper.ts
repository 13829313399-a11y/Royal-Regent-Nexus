import { HUAXING_SHIPPER } from './contracts'

export const companyTitles: Record<string, string> = {
  huaxing: '华兴（河源）玩具制品有限公司', huadeng: '华登（河源）玩具制品有限公司',
  'huakang-a': '华康A', 'huakang-b': '华康B', 'huakang-d': '华康D',
}

// Only for freshly requested drafts and automatic mail previews. Never filter a saved sheet or a user's input.
export function draftShipper(factoryId: string, kind: 'so' | 'truck' | 'buzzbee', value: unknown, fromMail?: boolean) {
  const name = String(value ?? '').trim()
  if (factoryId === 'huaxing') return HUAXING_SHIPPER
  const oldDefault = kind === 'truck' ? companyTitles[factoryId] : HUAXING_SHIPPER
  return !fromMail && name === oldDefault ? '' : name
}
