import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, ref } from 'vue'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { useCartonLiveRead } from '../useCartonLiveRead'

const probe = vi.hoisted(() => vi.fn())
vi.mock('@/lib/http', () => ({ http: { get: probe } }))
enableAutoUnmount(afterEach)

function fixture() {
  const factory = ref('huadeng')
  const revision = ref('r1')
  const busy = ref(false)
  const scope = ref('ALL')
  const applied = vi.fn(() => { revision.value = 'r2' })
  const denied = vi.fn(() => { revision.value = '' })
  const load = vi.fn(async (_signal: AbortSignal) => applied)
  const view = mount(defineComponent({
    setup() {
      const message = useCartonLiveRead({
        factory: () => factory.value, scope: () => scope.value, revision: () => revision.value,
        blocked: () => busy.value, denied, load,
      })
      return () => message.value
    },
  }))
  return { factory, revision, busy, scope, applied, denied, load, view }
}

async function tick(ms = 15000) {
  await vi.advanceTimersByTimeAsync(ms)
  await flushPromises()
}

describe('live schedule and dashboard readers', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    probe.mockReset().mockResolvedValue({ data: { revision: 'r2' } })
  })
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

  it('only probes when unchanged and applies a change once', async () => {
    probe.mockResolvedValueOnce({ data: { revision: 'r1' } })
    const state = fixture()
    await tick()
    expect(probe).toHaveBeenCalledTimes(1)
    expect(state.load).not.toHaveBeenCalled()
    await tick()
    await tick()
    expect(state.applied).toHaveBeenCalledTimes(1)
    state.view.unmount()
    await tick()
    expect(probe).toHaveBeenCalledTimes(3)
  })

  it('preserves an in-progress operation even if editing starts after a request', async () => {
    const state = fixture()
    state.load.mockImplementationOnce(async () => { state.busy.value = true; return state.applied })
    await tick()
    expect(state.applied).not.toHaveBeenCalled()
    expect(state.view.text()).toContain('数据有更新')
    state.busy.value = false
    await tick(1)
    expect(state.applied).toHaveBeenCalledTimes(1)
  })

  it('does not commit an older request after scope or factory changes', async () => {
    const state = fixture()
    state.load.mockImplementationOnce(async () => { state.scope.value = 'OWN'; return state.applied })
    await tick()
    expect(state.applied).not.toHaveBeenCalled()
    state.load.mockImplementationOnce(async () => { state.factory.value = 'huakang-b'; return state.applied })
    await tick()
    expect(state.applied).not.toHaveBeenCalled()
    expect(state.load.mock.calls[1]![0].aborted).toBe(true)
  })

  it('pauses while hidden or offline and checks promptly on return', async () => {
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    const state = fixture()
    await tick()
    expect(probe).not.toHaveBeenCalled()
    hidden.mockReturnValue(false)
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    document.dispatchEvent(new Event('visibilitychange'))
    await tick()
    expect(probe).not.toHaveBeenCalled()
    expect(state.view.text()).toContain('网络已断开')
    online.mockReturnValue(true)
    window.dispatchEvent(new Event('online'))
    await tick(1)
    expect(state.applied).toHaveBeenCalledOnce()
  })

  it('retries errors but clears data on revoked permission', async () => {
    probe.mockRejectedValueOnce(new Error('network')).mockRejectedValueOnce({ response: { status: 403 } })
    const state = fixture()
    await tick()
    expect(state.view.text()).toContain('重试')
    await tick(30000)
    expect(state.denied).toHaveBeenCalledOnce()
    await tick()
    expect(probe).toHaveBeenCalledTimes(2)
    expect(state.load).not.toHaveBeenCalled()
  })
})
