// Shared workflow availability is independent of the user's permissions.
const cartonSites = new Set(['huakang-a', 'huakang-b', 'huadeng', 'huaxing'])
export const isCartonSite = (factory: string) => cartonSites.has(factory)
