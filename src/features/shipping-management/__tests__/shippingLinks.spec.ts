import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/api/shippingMail'
import { useAuthStore } from '@/stores/auth'
import ShippingLinks from '../ShippingLinks.vue'

const issue = {
  id: 'email-1', batchId: 'batch-1', filename: 'one.eml', subject: '订舱确认', sender: '', receivedAt: '2026-12-14',
  so: 'SO-44', contract: 'CT-24', company: 'Maersk A/S', status: 'confirmed', state: 'ambiguous', reason: '两条候选', revision: 'v1',
}
const duplicate = { ...issue, id: 'email-2', subject: '更新截单时间', revision: 'v2' }
const other = { ...issue, id: 'email-3', so: 'SO-55', subject: '更新柜型', revision: 'v3' }
const trace: api.ShippingTrace = {
  state: issue.state, reason: issue.reason, retryId: issue.id, mails: [issue], references: [], shipments: [],
  schedules: ['1', '2'].map(id => ({
    id, so: issue.so, customer: '客户' + id, plannedDate: '2026-12-2' + id, status: 'review', port: '盐田',
    linked: false, available: id === '2', revision: 'v-' + id,
    lines: [{ contract: issue.contract, code: 'A01', po: '001', quantity: 3 }],
  })),
}

function mountLinks(write = true) {
  useAuthStore().$patch({
    permissions: write ? ['shipping:read', 'shipping:write'] : ['shipping:read'],
    factoryScopes: ['huaxing', 'huadeng'],
  })
  return mount(ShippingLinks, { props: { factoryId: 'huaxing', showIssues: true }, attachTo: document.body })
}
function dialog() {
  return document.querySelector<HTMLElement>('[role="dialog"]')
}
async function click(text: string) {
  const button = Array.from(document.querySelectorAll('button')).find(el => el.textContent?.trim() === text)
  expect(button, text).toBeTruthy()
  button!.click()
  await flushPromises()
}

describe('shipping link controls', () => {
  let wrapper: ReturnType<typeof mountLinks>
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.spyOn(api, 'shippingLinkIssues').mockResolvedValue([issue])
    vi.spyOn(api, 'dismissShippingLinkIssues').mockResolvedValue({ deleted: 1 })
    vi.spyOn(api, 'getShippingTrace').mockResolvedValue(trace)
    vi.spyOn(api, 'rematchShippingLinks').mockResolvedValue({ matched: 1 })
  })
  afterEach(() => {
    wrapper?.unmount()
    vi.restoreAllMocks()
  })

  async function loadThree() {
    vi.mocked(api.shippingLinkIssues).mockResolvedValue([issue, duplicate, other])
    wrapper = mountLinks()
    await wrapper.vm.reload()
    await wrapper.get('button[aria-expanded]').trigger('click')
  }

  it('selects individual mails even for the same SO and requires confirmation', async () => {
    await loadThree()
    const one = wrapper.get('input[aria-label="选择 SO-44 更新截单时间"]')
    await one.setValue(true)
    const all = wrapper.get<HTMLInputElement>('input[aria-label="全选当前待核对提醒"]')
    expect(all.element.indeterminate).toBe(true)
    await click('选择删除 (1)')
    expect(dialog()?.textContent).toContain('选中的 1 条待核对提醒')
    expect(dialog()?.textContent).toContain('原邮件、工厂排期、出货单')
    await click('取消')
    expect(api.dismissShippingLinkIssues).not.toHaveBeenCalled()
    await click('选择删除 (1)')
    vi.mocked(api.shippingLinkIssues).mockResolvedValue([issue, other])
    await click('确认删除')
    expect(api.dismissShippingLinkIssues).toHaveBeenCalledExactlyOnceWith('huaxing', [{ id: duplicate.id, revision: 'v2' }])
    expect(wrapper.text()).toContain('2 封待核对')
    expect(wrapper.text()).not.toContain(duplicate.subject)
    expect(wrapper.text()).toContain(issue.subject)
    expect(all.element.indeterminate).toBe(false)
    expect(api.rematchShippingLinks).not.toHaveBeenCalled()
    expect(wrapper.emitted('changed')).toBeUndefined()
  })

  it('limits one-click deletion to the displayed search and drops hidden selections', async () => {
    await loadThree()
    await wrapper.get('input[aria-label="全选当前待核对提醒"]').setValue(true)
    expect(wrapper.text()).toContain('选择删除 (3)')
    const search = wrapper.get('input[type="search"]')
    await search.setValue('so-44')
    expect(wrapper.text()).not.toContain('选择删除 (3)')
    expect(wrapper.findAll('input:checked')).toHaveLength(0)
    await click('一键删除 (2)')
    expect(dialog()?.textContent).toContain('搜索结果中的 2 条')
    vi.mocked(api.shippingLinkIssues).mockResolvedValue([other])
    vi.mocked(api.dismissShippingLinkIssues).mockResolvedValue({ deleted: 2 })
    await click('确认删除')
    expect(api.dismissShippingLinkIssues).toHaveBeenCalledExactlyOnceWith('huaxing', [
      { id: issue.id, revision: 'v1' }, { id: duplicate.id, revision: 'v2' },
    ])
    expect(wrapper.text()).toContain('已删除 2 条待核对提醒')
    expect(wrapper.text()).toContain('没有符合条件')
    await search.setValue('')
    expect(wrapper.text()).toContain(other.so)
  })

  it('never includes new arrivals in a pending bulk removal and blocks repeated submission', async () => {
    wrapper = mountLinks()
    await wrapper.vm.reload()
    await click('一键删除')
    expect(dialog()?.textContent).toContain('本厂全部 1 条')
    vi.mocked(api.shippingLinkIssues).mockResolvedValue([issue, other])
    await wrapper.vm.reload()
    let finish!: (response: { deleted: number }) => void
    vi.mocked(api.dismissShippingLinkIssues).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    await click('确认删除')
    await click('删除中…')
    expect(api.dismissShippingLinkIssues).toHaveBeenCalledExactlyOnceWith('huaxing', [{ id: issue.id, revision: 'v1' }])
    vi.mocked(api.shippingLinkIssues).mockResolvedValue([other])
    finish({ deleted: 1 })
    await flushPromises()
    expect(wrapper.text()).toContain('1 封待核对')
    expect(dialog()).toBeNull()
  })

  it('retains alerts on failure, resets stale confirmation on refresh or factory change', async () => {
    await loadThree()
    vi.mocked(api.dismissShippingLinkIssues).mockRejectedValueOnce(new Error('待核对记录已变化'))
    await click('一键删除')
    await click('确认删除')
    expect(wrapper.get('[role="alert"]').text()).toContain('重新读取')
    expect(wrapper.text()).toContain('3 封待核对')
    await click('一键删除')
    vi.mocked(api.shippingLinkIssues).mockResolvedValue([{ ...issue, revision: 'new' }])
    await wrapper.vm.reload()
    await flushPromises()
    expect(dialog()).toBeNull()
    await click('一键删除')
    await wrapper.setProps({ factoryId: 'huadeng' })
    await flushPromises()
    expect(dialog()).toBeNull()
    expect(api.dismissShippingLinkIssues).toHaveBeenCalledTimes(1)
  })

  it('requires an explicit second click and sends only the available candidate and its revision', async () => {
    wrapper = mountLinks()
    await wrapper.vm.reload()
    expect(wrapper.text()).toContain('1 封待核对')
    await wrapper.get('button[aria-expanded]').trigger('click')
    const search = wrapper.get('input[type="search"]')
    await search.setValue('nomatch')
    expect(wrapper.text()).toContain('没有符合条件')
    await search.setValue('ct-24')
    await click('查看关联')
    expect(api.getShippingTrace).toHaveBeenCalledWith('huaxing', { kind: 'mail', id: issue.id })
    expect(dialog()?.textContent).toContain('候选 2')
    await click('选择此排期')
    expect(api.rematchShippingLinks).not.toHaveBeenCalled()
    await click('取消')
    await click('选择此排期')
    vi.mocked(api.getShippingTrace).mockResolvedValueOnce({ ...trace, state: 'matched', retryId: '',
      schedules: [{ ...trace.schedules[1]!, linked: true, available: false }] })
    vi.mocked(api.shippingLinkIssues).mockResolvedValueOnce([])
    await click('确认关联')
    expect(api.rematchShippingLinks).toHaveBeenCalledExactlyOnceWith('huaxing', issue.id, '2', 'v-2')
    expect(wrapper.emitted('changed')).toHaveLength(1)
    expect(wrapper.text()).toContain('暂无异常')
    expect(dialog()?.textContent).toContain('已关联 1')
    await click('订舱确认 ↗')
    expect(wrapper.emitted('mail')).toEqual([[issue]])
  })

  it('keeps the exact shipment version and hides every match action for read-only users', async () => {
    wrapper = mountLinks(false)
    const target = { kind: 'shipment', module: 'so_dk', id: 'doc', revision: 'current' } as const
    await wrapper.vm.reload()
    await wrapper.get('button[aria-expanded]').trigger('click')
    expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('删除')
    wrapper.vm.open(target)
    await flushPromises()
    expect(api.getShippingTrace).toHaveBeenCalledWith('huaxing', target)
    expect(dialog()?.textContent).toContain('CT-24')
    expect(document.body.textContent).not.toMatch(/重新匹配|选择此排期|确认关联/)
    await click('查看排期 ↗')
    expect(wrapper.emitted('schedule')).toEqual([[['1']]])
    expect(api.rematchShippingLinks).not.toHaveBeenCalled()
  })

  it('discards delayed details and alerts from the previous factory', async () => {
    wrapper = mountLinks()
    let deliver!: (value: api.ShippingTrace) => void
    let deliverList!: (value: api.LinkIssue[]) => void
    vi.mocked(api.getShippingTrace).mockReturnValueOnce(new Promise(resolve => { deliver = resolve }))
    vi.mocked(api.shippingLinkIssues).mockReturnValueOnce(new Promise(resolve => { deliverList = resolve }))
    void wrapper.vm.reload()
    wrapper.vm.open({ kind: 'mail', id: issue.id })
    await wrapper.setProps({ factoryId: 'huadeng' })
    deliverList([issue])
    deliver(trace)
    await flushPromises()
    expect(wrapper.text()).not.toContain('待核对')
    expect(dialog()).toBeNull()
    expect(document.body.textContent).not.toContain(issue.subject)
  })
})
