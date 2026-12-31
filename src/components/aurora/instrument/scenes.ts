import type { ModuleDepartmentId } from '@/data/enterpriseMock'
export const scenes = {
  engineering: { name: 'Engineering', art: 3 },
  'pmc-warehouse': { name: 'Planning & Warehouse', art: 4 },
  shipping: { name: 'Shipping', art: 0 },
  production: { name: 'Manufacturing', art: 0 },
  qa: { name: 'Quality Assurance', art: 5 },
  qc: { name: 'Quality Control', art: 0 },
  'sales-business': { name: 'Sales & Business', art: 6 },
  accounting: { name: 'Accounting', art: 7 },
} satisfies Record<ModuleDepartmentId, { name: string; art: number }>
export type Scene = ModuleDepartmentId | 'group'
export function poster(id: ModuleDepartmentId) {
  if (id === 'shipping') return '/brand/portal/shipping.svg'
  const n = scenes[id].art
  return '/brand/portal/' + (n ? 'hero' + n : id === 'qc' ? 'lens-poster' : 'mould-poster') + '.webp'
}
