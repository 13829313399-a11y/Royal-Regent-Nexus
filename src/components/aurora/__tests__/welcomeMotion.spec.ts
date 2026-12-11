import { mount } from '@vue/test-utils'
import { defineComponent, ref } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import { prepareWelcomeSeal, useInstrument } from '../instrument/motion'
import { useHomeWelcome } from '../useHomeWelcome'
import { noteHomeNavigation } from '../homeWelcome'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
  localStorage.clear()
})

it.each(['keyboard', 'factory', 'off'])('respects %s during automatic entry and keeps tasks stationary', reason => {
  vi.useFakeTimers()
  const cancel = vi.fn()
  const targets: string[] = []
  const animate = function (this: HTMLElement) {
    targets.push(this.className)
    return { cancel } as Animation
  }
  const prior = Element.prototype.animate
  Element.prototype.animate = animate
  const stopSeal = vi.fn()
  const unfold = vi.fn(() => stopSeal)
  const factory = ref('group')
  const motion = ref<'expressive' | 'off'>(reason === 'off' ? 'off' : 'expressive')
  vi.stubGlobal('matchMedia', () => ({ matches: false }))
  noteHomeNavigation(true, 'login', false)
  const wrapper = mount(defineComponent({
    setup: () => useHomeWelcome(ref('one'), factory, motion, unfold),
    template: '<div ref="board"><div class="dn-seal"></div><div class="welcome-light"></div><div class="av-focus"></div></div>',
  }))
  try {
    vi.advanceTimersByTime(40)
    if (reason === 'off') {
      expect(unfold).not.toHaveBeenCalled()
      expect(targets).toEqual([])
      return
    }
    expect(unfold).toHaveBeenCalledOnce()
    expect(targets).toEqual(['dn-seal', 'welcome-light'])
    if (reason === 'keyboard') window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab' }))
    else factory.value = 'huaxing'
    expect(cancel).toHaveBeenCalledTimes(2)
    expect(stopSeal).toHaveBeenCalledOnce()
  } finally {
    wrapper.unmount()
    Element.prototype.animate = prior
  }
})

it('hands the prepared worker to the badge without sending overlapping frames or retaining it after unmount', () => {
  vi.useFakeTimers()
  const send = vi.fn(), terminate = vi.fn(), instances = vi.fn()
  vi.stubGlobal('matchMedia', () => ({ matches: false }))
  vi.stubGlobal('OffscreenCanvas', class {})
  vi.stubGlobal('Worker', class {
    constructor() { instances() }
    postMessage = send
    terminate = terminate
  })
  prepareWelcomeSeal()
  prepareWelcomeSeal()
  const wrapper = mount(defineComponent({
    setup: () => useInstrument(ref('group' as const), ref('expressive'), ref(true)),
    template: '<div><canvas ref="canvas" /></div>',
  }))
  vi.spyOn(wrapper.get('canvas').element, 'getBoundingClientRect').mockReturnValue({ width: 200 } as DOMRect)
  wrapper.vm.arrive(true)
  vi.advanceTimersByTime(100)
  expect(instances).toHaveBeenCalledOnce()
  expect(send).toHaveBeenCalledOnce()
  expect(send.mock.calls[0]?.[0]).toEqual({ kind: 'group', size: 256, x: 0, y: 0, open: 0 })
  wrapper.unmount()
  expect(terminate).toHaveBeenCalledOnce()
})
