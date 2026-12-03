import { afterEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import ShiftDesk from '@/features/injection-planning/ShiftDesk.vue'
import type { PlanningApi } from '@/api/injectionPlanning'

enableAutoUnmount(afterEach)
const task = {
  id: 'job',
  demand_code: 'QA-班单',
  machine: 'QA-M',
  mold: 'QA-MD',
  task_id: 'task-v4',
  actual: 'running',
  day_shots: null,
  night_shots: 0,
}
const jobs = { data: [task], pagination: { total: 1 }, meta: { factory_revision: 10, shift_teams: [] } }
async function start(result = Promise.resolve({ count: 1, operation_id: 'QA-回执' })) {
  const post = vi.fn(async (path: string, _body: unknown) => {
    if (path === '/daily/query') return jobs
    if (path === '/shift-reports/batch') return await result
    throw Error('未约定接口 ' + path)
  })
  const w = mount(ShiftDesk, { props: { api: { post } as unknown as PlanningApi, businessDate: '2026-11-25' } })
  await flushPromises()
  const amount = () => w.get('input[aria-label="QA-班单有效啤数"]')
  const proof = () =>
    w
      .findAll('label')
      .find((label) => label.text().startsWith('本批交接依据'))!
      .get('input')
  const shift = w
    .findAll('label')
    .find((label) => label.text().startsWith('班次'))!
    .get('select')
  const submit = () => w.findAll('button').find((b) => /确认提交\s*1\s*项/.test(b.text()))!
  return { w, amount, proof, shift, submit, post }
}

describe('班次报工工作区所记依据的归属', () => {
  it('移除白班某单的未报项，再给夜班同一单填数，原白班短缺原因不会带入夜班账', async () => {
    const { w, amount, proof, shift, submit, post } = await start()
    await amount().setValue('0')
    const missing = w
      .findAll('label')
      .find((label) => label.text().trim() === '无料')!
      .get('input')
    await missing.setValue(true)
    await amount().setValue('')
    expect(shift.attributes('disabled')).toBeUndefined()
    await shift.setValue('夜班')
    await amount().setValue('2')
    await proof().setValue('合成新夜班确认')
    await submit().trigger('click')
    await flushPromises()
    const sent = post.mock.calls.find(([path]) => path === '/shift-reports/batch')?.[1] as {
      entries: { business_date: string; shift: string; effective_shots: number; shortfall_reasons: string[] }[]
    }
    expect(sent.entries).toHaveLength(1)
    expect(sent.entries[0]).toMatchObject({
      business_date: '2026-11-25',
      shift: '夜班',
      effective_shots: 2,
      shortfall_reasons: [],
    })
  })

  it('提交等待中若允许继续改写交接依据，成功回执不会清掉用户新输入的文字', async () => {
    let done!: (receipt: { count: number; operation_id: string }) => void
    const pending = new Promise<{ count: number; operation_id: string }>((resolve) => {
      done = resolve
    })
    const { w, amount, proof, submit, post } = await start(pending)
    await amount().setValue('2')
    await proof().setValue('本次提交时的依据')
    await submit().trigger('click')
    await flushPromises()
    expect(post.mock.calls.some(([path]) => path === '/shift-reports/batch')).toBe(true)
    const held = proof().attributes('disabled') !== undefined || proof().attributes('readonly') !== undefined
    if (!held) await proof().setValue('操作员随后补录的独立依据')
    done({ count: 1, operation_id: 'QA-回执' })
    await flushPromises()
    expect(w.text()).toContain('QA-回执')
    if (!held) expect((proof().element as HTMLInputElement).value).toBe('操作员随后补录的独立依据')
  })
})
