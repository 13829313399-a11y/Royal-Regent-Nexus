import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { http } from '@/lib/http'
import { floorLocation, isLocalAddress, machineUrl } from '../machineLink'
import { plants } from '../model'
import Workspace from '../Workspace.vue'
import MachineLabels from '../MachineLabels.vue'

vi.mock('@/lib/http', () => ({ http: { get: vi.fn(), post: vi.fn() }, getApiErrorMessage: String }))
enableAutoUnmount(afterEach)
afterEach(() => vi.clearAllMocks())

const path = '/modules/production/injection-scheduling'
const makeRouter = () =>
  createRouter({
    history: createMemoryHistory('/app/'),
    routes: [
      { path, name: 'injection-scheduling', component: Workspace, props: { factory: 'huaxing' } },
      { path: '/modules/production', component: { template: '<div />' } },
    ],
  })
const published = {
  version: 6,
  stamp: '2026-12-17T08:00:00',
  updated: '2026-12-17T09:00:00',
  held: ['新34', '旧22'],
  rows: ['旧1', '旧10', '旧1'].map((machine, i) => ({
    machine,
    id: String(i),
    tool: 'MX-' + i,
    change: '换模',
    left: 100,
    done: 0,
    qty: 100,
  })),
}

async function openFloor(suffix = '&machine=旧1') {
  const router = makeRouter()
  vi.mocked(http.get).mockResolvedValue({ data: published })
  await router.push(path + '?factory=huaxing&view=floor' + suffix)
  const wrapper = mount(RouterView, { global: { plugins: [router] } })
  for (const dialog of wrapper.findAll<HTMLDialogElement>('dialog')) {
    dialog.element.showModal = () => {
      dialog.element.open = true
    }
    dialog.element.close = () => {
      dialog.element.open = false
    }
  }
  await flushPromises()
  return { wrapper, router }
}

it('四厂同号各有固定入口，保留路由前缀和机号原文，不带排期、账号或当前页参数', async () => {
  const router = makeRouter()
  await router.push(path + '?factory=huaxing&order=test&token=private#draft')
  const machine = '旧1 + A&#%/2'
  const urls = new Set<string>()
  for (const factory of Object.keys(plants)) {
    const url = new URL(machineUrl(router, factory, machine))
    expect(url.origin).toBe(location.origin)
    expect(url.pathname).toBe('/app' + path)
    expect(Object.fromEntries(url.searchParams)).toEqual({ factory, view: 'floor', machine })
    expect(url.hash).toBe('')
    urls.add(url.href)
  }
  expect(urls.size).toBe(4)
})

it('已选机台可以单独补打，也可切换到全厂，标签不引用订单或外部图片', async () => {
  const router = makeRouter()
  const machines = [{ id: '旧1' }, { id: '旧10' }, { id: '新34', stopped: true }]
  const wrapper = mount(MachineLabels, {
    global: { plugins: [router] },
    props: { factory: 'huaxing', initial: '旧10', machines },
  })
  const links = () => wrapper.findAll('article a').map((a) => a.attributes('href'))
  expect(links()).toEqual([machineUrl(router, 'huaxing', '旧10')])
  expect(wrapper.get('article').text()).toContain('华兴')
  await wrapper.get('select').setValue('')
  expect(new Set(links())).toEqual(
    new Set(machines.map((m) => machineUrl(router, 'huaxing', m.id))),
  )
  expect(wrapper.findAll('article svg path')).toHaveLength(3)
  expect(wrapper.find('img').exists()).toBe(false)
  expect(http.get).not.toHaveBeenCalled()
  expect(http.post).not.toHaveBeenCalled()
  expect(['localhost', '127.0.0.1', '[::1]', '0.0.0.0'].every(isLocalAddress)).toBe(true)
  expect(isLocalAddress('factory.example.test')).toBe(false)
})

it('扫码只读本厂发布清单，按完整机号定位，同页手动切换并保留独立的撤下提示', async () => {
  const { wrapper, router } = await openFloor()
  expect(wrapper.findAll('.ic-floor-line')).toHaveLength(2)
  expect(wrapper.text()).toContain('MX-0')
  expect(wrapper.text()).toContain('MX-2')
  expect(wrapper.text()).not.toContain('MX-1')
  expect(wrapper.find('.ic-alert').exists()).toBe(false)
  await wrapper.get('.ic-floor-heading button').trigger('click')
  await wrapper.get('[aria-label="查找机台"]').setValue('10')
  const matches = wrapper.findAll('.ic-pick-grid button')
  expect(matches.map((b) => b.text())).toEqual(['旧10'])
  await matches[0]!.trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.query).toEqual({
    factory: 'huaxing',
    view: 'floor',
    machine: '旧10',
  })
  expect(wrapper.findAll('.ic-floor-line')).toHaveLength(1)
  expect(wrapper.text()).toContain('MX-1')
  await router.push(floorLocation('huaxing', '新34'))
  expect(wrapper.get('.ic-alert').text()).toContain('新34')
  expect(wrapper.get('.ic-alert').text()).not.toContain('旧22')
  expect(wrapper.find('.ic-floor-line').exists()).toBe(false)
  await wrapper.get('.ic-pick-tools button').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.query.machine).toBeUndefined()
  expect(wrapper.findAll('.ic-floor-line')).toHaveLength(3)
  expect(vi.mocked(http.get).mock.calls.map(([url]) => url)).toEqual([
    '/injection-center/huaxing/floor',
  ])
  expect(http.post).not.toHaveBeenCalled()
})

it('空白、重复及无安排机号均不会展开其他机器，刷新后跟随同一机台的新发布', async () => {
  const { wrapper, router } = await openFloor('&machine=旧1&machine=旧10')
  expect(wrapper.get('[role=alert]').text()).toContain('机台链接有误')
  expect(wrapper.find('.ic-floor-line').exists()).toBe(false)
  await router.push(floorLocation('huaxing', ''))
  expect(wrapper.find('.ic-floor-line').exists()).toBe(false)
  await router.push(floorLocation('huaxing', '旧2'))
  expect(wrapper.text()).toContain('暂无已发布安排')
  expect(wrapper.find('.ic-floor-line').exists()).toBe(false)
  vi.mocked(http.get).mockResolvedValueOnce({
    data: {
      ...published,
      version: 7,
      rows: [{ ...published.rows[0], machine: '旧2', tool: 'NEW' }],
    },
  })
  await wrapper.get('[title="刷新"]').trigger('click')
  await flushPromises()
  expect(wrapper.get('.ic-floor-line').text()).toContain('NEW')
  expect(wrapper.text()).toContain('已发布 V7')
  vi.mocked(http.get).mockRejectedValueOnce({ isAxiosError: true, response: { status: 403 } })
  await wrapper.get('[title="刷新"]').trigger('click')
  await flushPromises()
  expect(wrapper.find('.ic-floor-line').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('显示上次读取')
  expect(http.post).not.toHaveBeenCalled()
})

it('单机查看优先显示未完任务，完工单可展开，切换后恢复默认', async () => {
  const { wrapper, router } = await openFloor()
  vi.mocked(http.get).mockResolvedValueOnce({
    data: {
      ...published,
      rows: [
        { ...published.rows[0], id: 'past', tool: 'PAST', left: 0, done: 100 },
        ...published.rows,
      ],
    },
  })
  await wrapper.get('[title="刷新"]').trigger('click')
  await flushPromises()
  expect(wrapper.text()).not.toContain('PAST')
  expect(wrapper.get('.ic-floor-line').text()).toContain('当前')
  expect(wrapper.findAll('.ic-floor-line')[1]!.text()).toContain('下一单')
  await wrapper.get('.ic-completed').trigger('click')
  expect(wrapper.get('.ic-floor-line').text()).toContain('PAST')
  await router.push(floorLocation('huaxing', '旧10'))
  await router.push(floorLocation('huaxing', '旧1'))
  expect(wrapper.text()).not.toContain('PAST')
})

it('直达机台和手选都能回到本厂全部机台，切机不提交，只有主动回到生产排期才读草稿', async () => {
  const { wrapper, router } = await openFloor()
  expect(wrapper.find('.ic-stations').exists()).toBe(false)
  await wrapper.get('[aria-label="返回全部机台"]').trigger('click')
  await flushPromises()
  expect(wrapper.findAll('.ic-station-title').length).toBeGreaterThan(1)
  expect(router.currentRoute.value.query).toEqual({ factory: 'huaxing', view: 'floor' })
  await wrapper.get('[aria-label="旧10 机 · 查看交接"]').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.query.machine).toBe('旧10')
  await wrapper.get('[aria-label="返回全部机台"]').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.query.machine).toBeUndefined()
  expect(http.get).toHaveBeenCalledTimes(1)
  expect(http.post).not.toHaveBeenCalled()
})
it('反馈尚未发出时保护输入，交接目标变化时不能直接发到新安排', async () => {
  const { wrapper, router } = await openFloor()
  async function refresh(token: string) {
    vi.mocked(http.get).mockResolvedValueOnce({
      data: {
        ...published,
        steps: { 旧1: { tool: '', nextId: '0', nextTool: 'MX-0', action: 'up', token } },
      },
    })
    await wrapper.get('[title="刷新"]').trigger('click')
    await flushPromises()
  }
  await refresh('first')
  await wrapper
    .findAll('button')
    .find((b) => b.text() === '反馈现场异常')!
    .trigger('click')
  await wrapper.get('textarea').setValue('夹具未到位')
  expect(wrapper.find('.ic-handover .main').exists()).toBe(false)
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  try {
    await router.push(floorLocation('huaxing', '旧10'))
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(router.currentRoute.value.query.machine).toBe('旧1')
    vi.mocked(http.get).mockResolvedValueOnce({ data: { ...published, rows: [], steps: {} } })
    await wrapper.get('[title="刷新"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('textarea').element.value).toBe('夹具未到位')
    expect(wrapper.get('textarea').element.readOnly).toBe(true)
    expect(wrapper.get('.ic-handover').text()).not.toContain('发给排期员')
    await wrapper.get('.ic-handover form').trigger('submit')
    expect(http.post).not.toHaveBeenCalled()
    await refresh('second')
    expect(wrapper.get('textarea').element.readOnly).toBe(false)
    expect(wrapper.get('.ic-handover').text()).toContain('交接已变更')
    await wrapper.get('.ic-handover form').trigger('submit')
    expect(http.post).not.toHaveBeenCalled()
    expect(wrapper.get('textarea').element.value).toBe('夹具未到位')
  } finally {
    confirm.mockRestore()
  }
})
it('有产量也可不登记上模，交接页区分产量和实物记录并保留占用限制', async () => {
  const { wrapper } = await openFloor()
  async function refresh(done: number, blocked = '') {
    vi.mocked(http.get).mockResolvedValueOnce({
      data: {
        ...published,
        rows: [{ ...published.rows[0], done, left: 100 - done }],
        steps: {
          旧1: { tool: '', nextId: '0', nextTool: 'MX-0', afterId: '0', action: 'up', blocked },
        },
      },
    })
    await wrapper.get('[title="刷新"]').trigger('click')
    await flushPromises()
    return wrapper.get('.ic-handover')
  }
  const task = await refresh(20)
  expect(task.text()).toContain('已有产量')
  expect(task.text()).toContain('上模未登记，不影响报产')
  expect(task.text()).not.toMatch(/待上模|生产中|上模已确认/)
  expect(task.get('button.main').text()).toContain('确认上模')
  expect(task.get('button.main').attributes('disabled')).toBeUndefined()
  const conflict = await refresh(20, '实物模具仍在其他机台，请先确认下模')
  expect(conflict.text()).toContain('实物模具仍在其他机台')
  expect(conflict.get('button.main').attributes('disabled')).toBeDefined()
  const waiting = await refresh(0)
  expect(waiting.text()).toContain('待上模')
  expect(waiting.text()).not.toContain('已有产量')
  expect(http.post).not.toHaveBeenCalled()
})
