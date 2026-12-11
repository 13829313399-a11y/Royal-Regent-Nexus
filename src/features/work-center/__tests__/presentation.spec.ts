import { describe, expect, it, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { workCenterApi } from '@/api/workCenter'
import WorkEntryRow from '../WorkEntryRow.vue'
import WorkEntryDetail from '../WorkEntryDetail.vue'
import WorkCenterHealth from '../WorkCenterHealth.vue'
import { workHealth, workEmptyState, verificationCount } from '../health'
import { entryRoute } from '../routes'
import type { WorkEntry, WorkSnapshot } from '../types'
import { aging, customSnooze, recentActivityTime, snoozePresets } from '../time'
import { entryTitle, stageLabel, workflow } from '../metadata'

vi.mock('@/api/workCenter', () => ({ workCenterApi: { events: vi.fn().mockResolvedValue({ items: [], next_cursor: null }) } }))
const entry: WorkEntry = {
  id: 'account_requests:registration-opaque-id:registration:1', kind: 'task', module: 'account_requests', title: '审核注册申请',
  reference_label: '张三（zhangsan）', summary: '申请岗位：工程技术员；请核对申请组织与任职资料。',
  details: [{ label: '联系电话', value: '13800000000' }, { label: '申请时间', value: '2026-09-29T01:30:00Z', format: 'datetime' }],
  lifecycle: 'open', viewer_relation: 'candidate', source_factory: { id: 'huaxing', label: '华兴' }, execution_factory: null,
  department_label: '工程部', stage_label: '审核注册申请', responsible_label: '团队队列', why_me: '你具备当前责任范围的办理权限',
  priority: 'normal', priority_reasons: [], due_at: null, due_source: null, opened_at: '2026-09-29T01:30:00Z', can_act_now: true,
  unavailable_reason: null, verification_state: 'verified', resolution_reason: null, content_version: 1, attention_version: 1,
  personal: { read_state: 'read', snoozed_until: null, archived_at: null, pinned: false, state_version: 0 },
  actions: [{ key: 'open', label: '审核注册申请', mode: 'navigate', enabled: true, disabled_reason: null,
    target: { route_key: 'account_requests', params: { id: 'registration-opaque-id' }, query: { stage: 'registration', factory: 'huaxing' } } }],
}
function snapshot(): WorkSnapshot {
  return {
    context: { viewer_key: 'qa', scope_key: 'authorized', server_time: '2026-09-29T02:00:00Z', business_timezone: 'Asia/Shanghai', authz_recheck_at: null },
    summary: { actionable_total: 1, assigned_total: 0, team_queue_total: 1, focus_total: 1, snoozed_total: 0, overdue_total: 0, info_unread_total: 0, waiting_total: 0, verification_required_total: 2 },
    query: { filtered_total: 1, cursor: null }, items: [entry], next_cursor: null, selected_entry_state: null,
    health: { status: 'partial', as_of: '2026-09-29T02:00:00Z', unavailable_sources: [], coverage: [], issues: [{ module: 'internal_quote', reason: 'source_missing', count: 2 }] },
  }
}

it('opens advanced approval in the current workspace and legacy fallback', () => {
  const value = structuredClone(entry)
  value.actions[0]!.target!.route_key = 'identity_approval'
  value.actions[0]!.target!.params.id = 'change-one'
  expect(entryRoute(value, true, true)).toEqual({ name: 'system-users', query: { view: 'todo', task: 'identity-change:change-one' } })
  expect(entryRoute(value, false, false)).toEqual({ path: '/system/iam/requests', query: { change: 'change-one' } })
})
beforeEach(() => setActivePinia(createPinia()))

describe('time and workflow presentation', () => {
  it('uses Shanghai dates and the snapshot clock through midnight and the afternoon cutoff', () => {
    expect(aging(entry,'2026-10-02T01:30:00Z')).toMatchObject({text:'已等待 3 天',tone:'aging'})
    expect(aging({...entry,due_at:'2026-09-29T00:30:00Z'},'2026-09-29T01:30:00Z').text).toBe('已逾期 1 小时')
    expect(snoozePresets('2026-09-29T05:29:00Z')[1]?.until).toBe('2026-09-29T06:00:00.000Z')
    expect(snoozePresets('2026-09-29T05:30:00Z')[1]?.until).toBe('2026-09-29T09:30:00.000Z')
    expect(snoozePresets('2026-09-29T10:00:00Z')[1]?.disabled).toBe(true)
    expect(snoozePresets('2026-09-29T16:10:00Z')[2]?.until).toBe('2026-10-01T01:00:00.000Z')
    expect(customSnooze('2026-09-30T11:30','2026-09-29T16:10:00Z')).toBe('2026-09-30T03:30:00.000Z')
    expect(customSnooze('2026-02-31T11:30','2026-01-01T00:00:00Z')).toBeNull()
  })
  it('only draws known, current business stages and uses an exception label for production problems', () => {
    expect(workflow({...entry, module:'molding',stage_code:'problem:p1'})).toMatchObject({current:3,warning:'待处理问题'})
    expect(workflow({...entry,module:'position_reviews',stage_code:'position_review'})?.current).toBe(1)
    for (const v of [{kind:'info' as const},{stage_code:'unknown'},{lifecycle:'resolved' as const}]) expect(workflow({...entry,...v})).toBeNull()
  })
  it('formats real actions and references without duplicating the source title', () => {
    const position = { ...entry, module: 'position_reviews', title: 'kk', reference_label: 'kk', stage_code: 'position_review' }
    expect(entryTitle(position)).toBe('核对岗位与权限 · kk')
    expect(stageLabel(position)).toBe('待核对')
    expect(entryTitle({ ...position, title: '核对岗位与权限 · kk' })).toBe('核对岗位与权限 · kk')
    expect(entryTitle({ ...entry, module: 'molding', title: '审核啤办单', reference_label: 'MS-2026018' })).toBe('审核啤办单 · MS-2026018')
  })
  it('keeps Shanghai update time separate from the waiting interval', () => {
    const data = { ...entry, updated_at: '2026-09-29T16:05:10Z' }
    expect(recentActivityTime(data, '2026-09-29T16:05:22Z')).toMatchObject({ text: '刚刚', exact: '2026-09-30 00:05:10（上海时间）' })
    expect(recentActivityTime(data, '2026-09-29T16:21:00Z').text).toBe('15 分钟前')
    expect(recentActivityTime(data, '2026-09-30T01:00:00Z').text).toBe('今日 00:05')
    expect(recentActivityTime(data, '2026-09-30T18:00:00Z').text).toBe('昨日 00:05')
    expect(recentActivityTime(data, '2026-10-02T18:00:00Z').text).toBe('09-30')
    expect(aging(data, '2026-10-02T18:00:00Z').text).toBe('已等待 3 天')
  })
})

describe('readable account request previews', () => {
  it('keeps legacy registration usable with the new entry disabled and position reviews reachable after rollback', () => {
    expect(entryRoute(entry, false)).toEqual({ name: 'system-registration', query: { tab: 'pending', request_id: 'registration-opaque-id' } })
    expect(entryRoute(entry, true)).toEqual({ name: 'position-workbench-compatible', query: { tab: 'pending', item: 'registration:registration-opaque-id' } })
    const position = structuredClone(entry)
    position.actions[0]!.target!.route_key = 'position_workbench'
    expect(entryRoute(position, false)).toEqual({ name: 'position-workbench-compatible', query: { tab: 'pending', item: 'position:registration-opaque-id' } })
  })
  it('shows applicant, summary and submission time without exposing internal IDs in the row', async () => {
    const wrapper = mount(WorkEntryRow, { props: { entry } })
    expect(wrapper.text()).toContain('张三（zhangsan）')
    expect(wrapper.text()).toContain('工程技术员')
    expect(wrapper.text()).toContain('2026-09-29 09:30 提交')
    expect(wrapper.text()).not.toContain('registration-opaque-id')
    expect(wrapper.get('.nc-row-heading strong').text()).toBe('审核注册申请 · 张三（zhangsan）')
    expect(wrapper.text()).not.toContain('请核对申请组织')
    const trigger = wrapper.get('[data-work-entry]')
    await trigger.trigger('click')
    const selections = wrapper.emitted('select')
    expect(selections).toHaveLength(1)
    expect(selections?.[0]).toHaveLength(2)
    expect(selections?.[0]?.[0]).toBe(entry.id)
    expect(selections?.[0]?.[1]).toBe(trigger.element)
  })
  it('shows responsibility, current progress and historical actors from sources', async () => {
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: { template: '<div />' } }] })
    const data = { ...entry, latest_activity: { summary: '张工 核对了岗位', actor_name: '张工', occurred_at: '2026-09-29T02:30:00Z', kind: 'action' as const } }
    vi.mocked(workCenterApi.events).mockResolvedValueOnce({ next_cursor: 'before', items: [
      { id: 'history-1', occurred_at: '2026-09-29T02:01:00Z', summary: '提出补充说明', actor_name: '李工', kind: 'comment' },
    ] }).mockResolvedValueOnce({ next_cursor: null, items: [{ id: 'history-2', occurred_at: null, summary: '提交申请' }] })
    const wrapper = mount(WorkEntryDetail, { props: { entry: data }, global: { plugins: [router] } })
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('13800000000')
    expect(text).toContain('2026-09-29 09:30')
    expect(text).toContain('申请详情')
    expect(wrapper.get('.nc-why').text()).toContain(entry.why_me)
    expect(wrapper.get('.nc-latest').text()).toContain('张工 · 核对了岗位')
    expect(wrapper.get('.nc-latest').text().match(/张工/g)).toHaveLength(1)
    expect(wrapper.get('.nc-timeline time').text()).toBe('2026-09-29 10:01（上海时间）')
    expect(wrapper.get('.nc-timeline').text()).toContain('李工 · 提出补充说明')
    expect(text).not.toContain('registration-opaque-id')
    await wrapper.findAll('button').find(button => button.text() === '加载更早经过')!.trigger('click')
    await flushPromises()
    expect(workCenterApi.events).toHaveBeenLastCalledWith(entry.id, 'before')
    expect(wrapper.findAll('.nc-timeline li')).toHaveLength(2)
    wrapper.unmount()
  })
  it.each(['*', 'group-management', 'group'])('opens global account requests from organization %s', factory => {
    const value = structuredClone(entry)
    value.actions[0]!.target!.query = { factory, stage: 'password_reset' }
    expect(entryRoute(value)).toEqual({ name: 'system-registration', query: { tab: 'password-reset', request_id: 'registration-opaque-id' } })
    value.actions[0]!.target!.route_key = 'shipment'
    expect(entryRoute(value)).toBeNull()
  })
  it('still rejects unsafe account identifiers', () => {
    const value = structuredClone(entry)
    value.actions[0]!.target!.params.id = '../outside'
    expect(entryRoute(value)).toBeNull()
  })
})

describe('source health explanations', () => {
  it('explains orphan notices without suggesting current synchronization is broken', () => {
    const data = snapshot()
    expect(workHealth(data)?.warning).toBe(false)
    const wrapper = mount(WorkCenterHealth, { props: { snapshot: data } })
    expect(wrapper.text()).toBe('')
    expect(workHealth(data)?.title).toContain('2 条历史提醒待核对')
    expect(workHealth(data)?.details).toContain('内部报价：2 条历史提醒未找到原单据')
    expect(wrapper.find('button').exists()).toBe(false)
  })
  it('names unavailable sources, keeps the real warning and retries', async () => {
    const data = snapshot()
    data.health.unavailable_sources = ['carton_supplier']
    const wrapper = mount(WorkCenterHealth, { props: { snapshot: data } })
    expect(wrapper.attributes('role')).toBe('alert')
    expect(wrapper.text()).toContain('供应商送货暂时无法同步')
    expect(workHealth(data)?.description).toContain('当前计数可能不完整')
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
    await wrapper.setProps({ syncing: true })
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
  })
  it('does not soften stale data or invalid business state into a historical notice', () => {
    const stale = snapshot(); stale.health.status = 'stale'
    expect(workHealth(stale)).toMatchObject({ warning: true, title: '同步未完成，当前显示上次结果' })
    const invalid = snapshot(); invalid.health.issues!.push({ module: 'internal_quote', reason: 'source_inconsistent', count: 1 })
    invalid.summary.verification_required_total = 3
    expect(workHealth(invalid)).toMatchObject({ warning: true, title: '1 项业务状态需要核对' })
  })
  it('preserves a conservative warning with an older API, and removes notices after recovery', () => {
    const data = snapshot(); delete data.health.issues
    expect(workHealth(data)?.warning).toBe(true)
    data.health.status = 'fresh'
    expect(workHealth(data)).toBeNull()
  })
  it('links mixed business issues to verification without implying that retry repairs source data', () => {
    const data = snapshot()
    data.health.issues!.push({ module: 'internal_quote', reason: 'source_inconsistent', count: 1 })
    data.summary.verification_required_total = 3
    expect(verificationCount(data)).toBe(1)
    expect(workHealth(data)).toMatchObject({ warning: true, retryable: false, verificationCount: 1 })
    const wrapper = mount(WorkCenterHealth, { props: { snapshot: data }, global: { stubs: { RouterLink: { name: 'RouterLink', props: ['to'], template: '<a><slot /></a>' } } } })
    expect(wrapper.text()).toContain('1 项业务状态需要核对')
    expect(wrapper.text()).toContain('查看待核对')
    expect(wrapper.findComponent({ name: 'RouterLink' }).props('to')).toEqual({ name: 'notification-center', query: { view: 'verification' } })
    expect(wrapper.find('button').exists()).toBe(false)
    expect(workEmptyState(data, 'todo').title).toBe('暂无可直接处理的待办')
    expect(workEmptyState(data, 'info').title).toBe('暂无知会消息')
    data.health.status = 'stale'
    expect(workHealth(data)?.retryable).toBe(true)
    expect(workEmptyState(data, 'todo').title).toBe('暂时无法读取完整列表')
  })
})
