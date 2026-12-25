import { mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import { useAppStore } from '@/stores/app'
import ShippingManagementView from '../ShippingManagementView.vue'
import { shippingTestAuth } from './shippingTestAuth'

const loadPallets = vi.hoisted(() => vi.fn<() => Promise<void>>())
vi.mock('../ShippingPalletStatsPanel.vue', async () => {
  await loadPallets()
  return { __esModule: true, default: { props: ['factoryId'], template: '<p>卡板资料 {{ factoryId }}</p>' } }
})
vi.mock('vue-router', () => ({
  RouterLink: { template: '<a><slot /></a>' },
  useRoute: () => ({ query: { tab: 'so', factory: 'huaxing' } }),
  useRouter: () => ({ replace: vi.fn() }),
}))

it('opens SO without loading pallet stats and retries that tab without discarding the SO draft', async () => {
  const pinia = shippingTestAuth(['huaxing'], ['shipping:read', 'shipping:write'])
  useAppStore().setActiveFactory('huaxing')
  let finish!: () => void
  const pending = new Promise<void>(resolve => { finish = resolve })
  loadPallets.mockReturnValue(pending)
  const onError = vi.fn()
  const wrapper = mount(ShippingManagementView, {
    global: {
      plugins: [pinia], config: { errorHandler: onError },
      stubs: {
        AccountMenu: true, ShippingGuideActions: true, ShippingLinks: true,
        ShippingSoSchedulePanel: { template: '<input aria-label="柜号" />' },
        ShippingOrderWorkspace: { template: '<button @click="$emit(\'open-so-sheet\')">打开柜单</button>' },
      },
    },
  })
  const button = (text: string) => wrapper.findAll('button').find(item => item.text() === text)!
  try {
    expect(loadPallets).not.toHaveBeenCalled()
    await wrapper.get('input[aria-label="柜号"]').setValue('HX-DRAFT')
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    await button('卡板统计').trigger('click')
    await vi.waitFor(() => expect(loadPallets).toHaveBeenCalledOnce())
    await vi.advanceTimersByTimeAsync(250)
    expect(wrapper.get('[role="status"]').text()).toContain('正在加载')
    await vi.advanceTimersByTimeAsync(15000)
    expect(onError).toHaveBeenCalledOnce()
    expect(wrapper.get('[role="alert"]').text()).toContain('加载失败')
    await button('重新加载当前页').trigger('click')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    vi.useRealTimers()
    finish()
    await vi.waitFor(() => expect(wrapper.text()).toContain('卡板资料 huaxing'))
    expect(onError).toHaveBeenCalledOnce()
    await button('工厂排期单').trigger('click')
    await button('打开柜单').trigger('click')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="柜号"]').element.value).toBe('HX-DRAFT')
  } finally {
    finish()
    wrapper.unmount()
    vi.useRealTimers()
  }
})
