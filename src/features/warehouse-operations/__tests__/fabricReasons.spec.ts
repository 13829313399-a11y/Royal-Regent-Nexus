import { reactive } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import Reasons from '../FabricReasons.vue'
import Choices from '../FabricReasonChoices.vue'

const api = vi.hoisted(() => ({ list: vi.fn(), save: vi.fn(), choices: vi.fn() }))
vi.mock('@/api/fabricReasons', () => ({ reasonApi: api }))
const user = reactive({ currentUser: { id: 'keeper' }, authorizationVersion: 1 })
vi.mock('@/stores/auth', () => ({ useAuthStore: () => user }))

const catalog = () => ({
  revision: 2,
  month: '2026-12',
  can_manage: true,
  can_track: true,
  usage: [],
  categories: [{ id: 0, name: '数量差异', on: true }],
  pages: { single: ['超收', '单笔入库'], batch: ['超收', '批量入库'], count: ['盘点差异', '库存盘点'] },
  reasons: [{ id: 1, category_id: 0, name: '整卷送货', pages: ['single'], on: true, origin: '系统预设', sort: 1 }],
})
let wrapper: VueWrapper
async function open() {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: Reasons }] })
  await router.push('/')
  await router.isReady()
  wrapper = mount(Reasons, { attachTo: document.body, global: { plugins: [router] } })
  await flushPromises()
}
async function click(text: string) {
  const button = wrapper.findAll('button').find((b) => b.text() === text)
  expect(button, text).toBeTruthy()
  await button!.trigger('click')
  await flushPromises()
}
beforeEach(() => {
  vi.resetAllMocks()
  api.list.mockResolvedValue(catalog())
  if (!HTMLDialogElement.prototype.showModal)
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true
    }
  if (!HTMLDialogElement.prototype.close)
    HTMLDialogElement.prototype.close = function () {
      this.open = false
    }
})
afterEach(() => {
  wrapper?.unmount()
  document.body.innerHTML = ''
})
describe('布料仓业务原因', () => {
  it('limits choices to this page and keeps free notes after the primary reason', async () => {
    api.choices.mockResolvedValue({ single: ['整卷送货', '实测数量差异'], batch: ['批量短码'] })
    wrapper = mount(Choices, { props: { page: 'single', modelValue: '现场复尺' } })
    await flushPromises()
    expect(wrapper.text()).not.toContain('批量短码')
    await click('整卷送货')
    expect(wrapper.emitted('update:modelValue')![0]).toEqual(['整卷送货，现场复尺'])
    await wrapper.setProps({ modelValue: '整卷送货，现场复尺' })
    await click('实测数量差异')
    expect(wrapper.emitted('update:modelValue')![1]).toEqual(['整卷送货，现场复尺，实测数量差异'])
    await wrapper.setProps({ page: 'batch' })
    expect(wrapper.text()).not.toContain('整卷送货')
    expect(wrapper.text()).toContain('批量短码')
  })
  it('does not expose maintenance or tracking without the respective grant', async () => {
    api.list.mockResolvedValue({ ...catalog(), can_manage: false, can_track: false })
    await open()
    expect(wrapper.text()).toContain('整卷送货')
    expect(wrapper.text()).not.toMatch(/新增原因|管理分类|编辑|使用统计|当月使用/)
  })
  it('requires a page per selected group and resends the original command on timeout', async () => {
    await open()
    await click('编辑')
    await click('盘点差异')
    const boxes = wrapper.findAll('dialog input[type=checkbox]')
    await boxes[2]!.setValue(false)
    await wrapper.get('#reasonForm').trigger('submit')
    expect(api.save).not.toHaveBeenCalled()
    await boxes[2]!.setValue(true)
    api.save.mockRejectedValueOnce({ response: { status: 504 } }).mockResolvedValueOnce({ revision: 3, saved_id: 1 })
    await wrapper.get('#reasonForm').trigger('submit')
    await flushPromises()
    expect(api.save.mock.calls[0]![0]).toMatchObject({
      factory_id: 'huakang-c',
      revision: 2,
      id: 1,
      pages: ['single', 'count'],
    })
    await click('重试原提交')
    expect(api.save.mock.calls[1]![0]).toEqual(api.save.mock.calls[0]![0])
  })
  it('never rebases a draft over an intervening edit after creating a category inline', async () => {
    await open()
    await click('编辑')
    await click('新增分类')
    await wrapper.get('[aria-label="新分类名称"]').setValue('收料复核')
    api.save.mockResolvedValueOnce({ revision: 3, saved_id: 1 })
    const latest = catalog()
    latest.revision = 4
    latest.reasons[0]!.name = '其他人已修改'
    latest.categories.push({ id: 1, name: '收料复核', on: true })
    api.list.mockResolvedValueOnce(latest)
    await click('添加并选用')
    expect(wrapper.get('dialog').text()).toContain('其他人同时修改')
    await wrapper.get('#reasonForm').trigger('submit')
    expect(api.save).toHaveBeenCalledTimes(1)
  })
  it('drops an outstanding response on identity change', async () => {
    let resolve!: (value: ReturnType<typeof catalog>) => void
    api.list.mockReturnValueOnce(
      new Promise((r) => {
        resolve = r
      }),
    )
    await open()
    api.list.mockRejectedValueOnce({ response: { status: 403 } })
    user.authorizationVersion++
    await flushPromises()
    resolve(catalog())
    await flushPromises()
    expect(wrapper.text()).not.toContain('整卷送货')
    expect(wrapper.text()).not.toContain('新增原因')
  })
})
