import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useVisibleModules } from '@/composables/useVisibleModules'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { hasRoutePermissions } from '@/config/pageAccessPolicy'

const supported = ['huakang-a', 'huakang-b', 'huakang-c', 'huakang-d', 'huaxing', 'huadeng'] as const
beforeEach(() => { setActivePinia(createPinia()) })
describe('mainland invoice accounting catalog across Heyuan factories', () => {
  it.each(supported)('shows %s under accounting and locks the entry without granting permissions', factory => {
    const app = useAppStore(), auth = useAuthStore()
    app.setActiveFactory(factory)
    vi.spyOn(auth, 'can').mockReturnValue(false)
    const invoice = useVisibleModules('accounting').value.find(m => m.id === 'mainland-invoice')!
    expect(invoice).toBeDefined()
    expect(invoice.owner).toBe('会计部')
    expect(invoice.status).toBe('权限待开通')
    expect(invoice.route).toBeUndefined()
    expect(invoice.href).toBeUndefined()
    expect(invoice.detailPage).toBe(false)
    expect(useVisibleModules('sales-business').value.some(m => m.id === 'mainland-invoice')).toBe(false)
    expect(auth.can).toHaveBeenCalledWith('mainland_invoice:generate', factory, 'accounting')
  })
  it.each(supported)('opens only the authorized factory route for %s', factory => {
    const app = useAppStore(), auth = useAuthStore()
    app.setActiveFactory(factory)
    vi.spyOn(auth, 'can').mockImplementation((code, scope, department) => code === 'mainland_invoice:generate' && scope === factory && department === 'accounting')
    const modules = useVisibleModules('accounting')
    expect(modules.value.find(m => m.id === 'mainland-invoice')?.route).toBe('/modules/accounting/mainland-invoice?factory=' + factory)
    app.setActiveFactory(factory === 'huaxing' ? 'huadeng' : 'huaxing')
    expect(modules.value.find(m => m.id === 'mainland-invoice')?.route).toBeUndefined()
  })
  it('does not show an invoice entry in the group view', () => {
    useAppStore().setActiveFactory('group')
    vi.spyOn(useAuthStore(), 'can').mockReturnValue(true)
    expect(useVisibleModules('accounting').value.some(m => m.id === 'mainland-invoice')).toBe(false)
  })
  it.each([['huakang-a', 'A/C'], ['huakang-c', 'A/C'], ['huakang-b', 'B/D'], ['huakang-d', 'B/D']] as const)(
    'shows the combined record group while keeping the %s permission scope', (factory, group) => {
      useAppStore().setActiveFactory(factory)
      vi.spyOn(useAuthStore(), 'can').mockReturnValue(true)
      const card = useVisibleModules('accounting').value.find(m => m.id === 'mainland-invoice')
      expect(card).toMatchObject({ owner: '会计部', status: '已授权', detailPage: true })
      expect(card?.stats).toContain(group + ' 合并记录')
      expect(card?.route).toContain('?factory=' + factory)
    })
  it('requires accounting permission for the selected factory on direct links', () => {
    const can = vi.fn((_codes, factory, department) => factory === 'huakang-a' && department === 'accounting')
    const meta = { permissionFactoryContext: true, permissionDepartment: 'accounting' }
    expect(hasRoutePermissions(meta, ['mainland_invoice:generate'], can, 'huakang-a')).toBe(true)
    expect(hasRoutePermissions(meta, ['mainland_invoice:generate'], can, 'huaxing')).toBe(false)
    expect(hasRoutePermissions(meta, ['mainland_invoice:generate'], can, 'huadeng')).toBe(false)
  })
})
