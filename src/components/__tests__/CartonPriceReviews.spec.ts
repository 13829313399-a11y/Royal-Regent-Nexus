import { mount, flushPromises } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import Component from '../CartonPriceReviews.vue'
import { cartonPriceCorrectionsApi as api } from '@/api/cartonPriceCorrections'
import { correctionRow, correctionWorkspace } from './cartonPriceCorrectionsFixture'

vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ can: () => true }) }))
vi.mock('@/api/cartonPriceCorrections', () => ({ cartonPriceCorrectionsApi: { workspace: vi.fn(), detail: vi.fn() }, pendingPriceCorrection: () => null }))
it('scopes the old supplier entry to the shared workspace and differentiates unknown from free', async () => {
  const row = correctionRow({ current_unit_price: null, proposed_unit_price: '0', status: 'PENDING_SUPPLIER', allowed_actions: ['SUPPLIER_CONFIRM'] })
  vi.mocked(api.workspace).mockResolvedValue(correctionWorkspace(row))
  vi.mocked(api.detail).mockResolvedValue(row)
  const w = mount(Component, { props: { factoryId: 'huaxing', supplier: true } })
  await flushPromises()
  await w.get('[aria-label="核对价格批次 LINE1"]').trigger('click')
  await flushPromises()
  expect(api.detail).toHaveBeenCalledWith(false, 'LINE1', 'huaxing', expect.any(AbortSignal))
  expect(w.text()).toContain('确认本批新价')
  expect(w.text()).not.toContain('库存当前价')
  expect(w.emitted('review-state')?.at(-1)?.[0]).toMatchObject({ factoryId: 'huaxing', pendingCount: 1, canRead: true })
  w.unmount()
})
