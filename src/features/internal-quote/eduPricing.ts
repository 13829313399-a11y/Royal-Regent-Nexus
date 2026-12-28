export const eduRoutes = [
  { moq: 3000, key: 'yt5t', name: '5 吨车', label: /^(?:YT|盐田)?5(?:吨车|T)$/i },
  { moq: 5000, key: 'yt20', name: '20 柜', label: /^(?:YT|盐田)20(?:尺|柜|尺柜)$/i },
  { moq: 10000, key: 'yt40', name: '40 柜', label: /^(?:YT|盐田)40(?:尺|柜|尺柜)$/i },
] as const

export const isEduCustomer = (value: string) => /^edu(?:[\s-]*science)?$/i.test(value.trim())

export function isHuaxingEdu(factoryId?: string, customer?: string) {
  return factoryId === 'huaxing' && isEduCustomer(customer ?? '')
}
