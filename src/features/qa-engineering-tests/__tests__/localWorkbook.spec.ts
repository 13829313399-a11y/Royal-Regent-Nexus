// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { createEngineeringApplication, openEngineeringApplication, openLocalWorkbook } from '../ep/localWorkbook'
import { blankApplication } from '../applications/application'

const report = { kind: 'paper' as const, documentName: '样品', cells: {}, checks: {}, photos: {} }
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

it('uses the actual application filename and reopens by ID without sending a stale page snapshot', async () => {
  const path = 'D:/desk/EP测试报告/2026年/12月/部门申请表/申请单 (2).xlsx'
  const request = vi.fn().mockResolvedValueOnce(Response.json({ status: 'saved', path }))
    .mockResolvedValueOnce(Response.json({ status: 'opened', path }))
    .mockResolvedValueOnce(Response.json({ status: 'missing', path }))
  vi.stubGlobal('fetch', request)
  const application = blankApplication('2026-12-17')
  const id = 'application-id'
  expect((await createEngineeringApplication(application, id, true)).path).toBe(path)
  expect(JSON.parse(request.mock.calls[0]![1].body)).toEqual({ action: 'create-engineering-application', application, id, saveOnly: true })
  expect((await openEngineeringApplication(id)).message).toContain('已用 WPS 打开')
  expect(JSON.parse(request.mock.calls[1]![1].body)).toEqual({ id, reopen: true })
  await expect(openEngineeringApplication(id)).rejects.toThrow('已移动或删除')
})

it('reopens the registered original for in-place WPS saves', async () => {
  const path = 'EP测试报告/2026年/12月/水溶模胶纸老化跌落/226.xlsx'
  const request = vi.fn().mockResolvedValue(Response.json({ status: 'opened', path }))
  vi.stubGlobal('fetch', request)
  const result = await openLocalWorkbook('registered-id', report, true)
  expect(JSON.parse(request.mock.calls[0]![1].body)).toEqual({ id: 'registered-id', reopen: true, preview: false })
  expect(result.documentName).toBe('226')
})

it('requests a preview of the registered file and reports the original workbook name', async () => {
  const request = vi.fn().mockResolvedValue(Response.json({ status: 'readonly', path: 'RR-QA-Preview/只读预览-ab12cd34-226.xlsx' }))
  vi.stubGlobal('fetch', request)
  const digest = 'a'.repeat(64)
  const result = await openLocalWorkbook('registered-id', report, true, true, digest)
  expect(JSON.parse(request.mock.calls[0]![1].body)).toEqual({ id: 'registered-id', reopen: true, preview: true, expectedDigest: digest })
  expect(result.message).toContain('「226.xlsx」的只读预览')
})

it.each([
  Response.json({ status: 'desktop-unavailable' }),
  Response.json({ status: 'download' }),
  new Response(null, { status: 404 }),
])('keeps a local WPS failure in the form without starting a browser download', async response => {
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click')
  const request = vi.fn().mockResolvedValue(response)
  vi.stubGlobal('fetch', request)
  await expect(openLocalWorkbook('test-id', report)).rejects.toThrow(/Windows 桌面/)
  expect(request).toHaveBeenCalledTimes(1)
  expect(click).not.toHaveBeenCalled()
})
