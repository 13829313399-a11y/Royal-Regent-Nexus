import type { FactoryAttribution } from '@/api/shippingMail'

export const factoryNameKey = (name: string) => name.normalize('NFKC').replace(/[\s.,，。]/g, '').toLowerCase()

export function clearFactoryAttribution(line: FactoryAttribution) {
  delete line.actualFactoryId
  delete line.factoryVersion
  delete line.factorySnapshot
  delete line.factoryReview
}

export function factoryAttribution(value: object): FactoryAttribution {
  const { actualFactoryId, factoryVersion, factorySnapshot } = value as FactoryAttribution
  if (!actualFactoryId) return (value as FactoryAttribution).factoryReview ? { factoryReview: true } : {}
  return { actualFactoryId, factoryVersion, ...(factorySnapshot ? { factorySnapshot } : {}) }
}
