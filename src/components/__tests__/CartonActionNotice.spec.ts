import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CartonActionNotice from '../CartonActionNotice.vue'

function mountNotice(tone: 'success' | 'warning' | 'error' = 'success') {
  vi.useFakeTimers()
  return mount(CartonActionNotice, {
    props: { message: '收料已处理', tone },
    global: { stubs: { teleport: true } },
  })
}

afterEach(() => vi.useRealTimers())

describe('carton action notices', () => {
  it('dismisses a success after three seconds of visible time', () => {
    const notice = mountNotice()
    vi.advanceTimersByTime(2999)
    expect(notice.emitted('dismiss')).toBeUndefined()
    vi.advanceTimersByTime(1)
    expect(notice.emitted('dismiss')).toHaveLength(1)
    notice.unmount()
  })

  it('pauses while hovered and resumes the remaining time on mouse leave', async () => {
    const notice = mountNotice()
    vi.advanceTimersByTime(2500)
    await notice.get('[role="status"]').trigger('mouseenter')
    vi.advanceTimersByTime(5000)
    expect(notice.emitted('dismiss')).toBeUndefined()
    await notice.get('[role="status"]').trigger('mouseleave')
    vi.advanceTimersByTime(499)
    expect(notice.emitted('dismiss')).toBeUndefined()
    vi.advanceTimersByTime(1)
    expect(notice.emitted('dismiss')).toHaveLength(1)
    notice.unmount()
  })

  it.each(['error', 'warning'] as const)('keeps a %s after replacing a success', async (tone) => {
    const notice = mountNotice()
    vi.advanceTimersByTime(2999)
    await notice.setProps({ message: '已保存，但刷新失败，请核对原单', tone })
    vi.advanceTimersByTime(10_000)
    expect(notice.emitted('dismiss')).toBeUndefined()
    expect(notice.get('[role="alert"]').text()).toContain('刷新失败')
    await notice.get('button[aria-label="关闭操作提醒"]').trigger('click')
    expect(notice.emitted('dismiss')).toHaveLength(1)
    notice.unmount()
  })
})
