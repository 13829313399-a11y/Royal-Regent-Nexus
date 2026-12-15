// @vitest-environment node
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { runInContext, type Context } from 'node:vm'
import { expect, it, onTestFinished, vi } from 'vitest'

const { JSDOM } = createRequire(import.meta.url)('jsdom') as {
  JSDOM: new (html: string, options: object) => {
    window: Window & typeof globalThis
    getInternalVMContext(): Context
  }
}
const source = (file: string) => readFileSync(`backend/app/services/iqc/mobile/${file}`, 'utf8')
const deleted = { id: 'cached', rev: 3, kind: 'draft_deleted' }
const summary = { items: [], directory: { items: [] }, total: 0, cursor: 'new.3' }

function gate() {
  let release!: () => void
  const waiting = new Promise<void>(resolve => { release = resolve })
  return { waiting, release }
}

// Run the shipped classic scripts in page order. Only the network and storage
// boundaries are substituted so tests can choose which transaction finishes first.
async function phone(mode = 'incremental', dirty = false) {
  const dom = new JSDOM(source('index.html'), {
    url: 'https://example.test/new/mobile/', runScripts: 'outside-only', pretendToBeVisual: true,
  })
  const win = dom.window
  onTestFinished(() => win.close())
  const get = (selector: string) => win.document.querySelector<HTMLElement>(selector)!
  const remote = gate()
  const initial = { format: 4, scope: mode === 'login' ? '/old' : '/new', cursor: 'old.1', pending: [], summary }
  const draft = {
    id: 'cached', supplier: '测试供应商', photos: [], date: '2026-12-01', _page: 'entry',
    _localRev: 1, _draftRev: 1, _dirty: dirty, note: dirty ? '离线修改' : '',
  }
  let saved: typeof draft | undefined = draft
  let checkpoint = initial
  const store = {
    list: async () => saved ? [structuredClone(saved)] : [],
    branches: async () => [],
    setting: async (_: string, key: string) => key === 'sync-v2' ? structuredClone(checkpoint) : undefined,
    set: async () => {},
    save: vi.fn(async (_: string, row: typeof draft) => {
      saved = structuredClone(row)
      return ++saved._localRev
    }),
    checkpoint: vi.fn(async (_: string, cursor: string, next: typeof initial) => {
      expect(cursor).toBe(checkpoint.cursor)
      checkpoint = structuredClone(next)
    }),
    discard: vi.fn(async () => { saved = undefined }),
  }
  const session = {
    workspace: 'test', requireScope: () => 'test', start: async () => {},
    api: vi.fn(async () => { throw Object.assign(Error('版本已改变'), { status: 409 }) }),
    read: vi.fn(async (path: string) => {
      await remote.waiting
      if (path === 'work?initial=1') return summary
      if (path === 'work?checkDrafts=cached') return { deleted: [deleted] }
      if (path.startsWith('changes?')) {
        if (mode === 'expired') throw Object.assign(Error('游标失效'), { status: 410 })
        return { cursor: summary.cursor, items: path.includes('old.1') ? [deleted] : [], summary }
      }
      throw Error(path)
    }),
  }
  Object.assign(win, {
    DraftStore: store, Session: session, scrollTo: vi.fn(), confirm: vi.fn(() => true),
    ResizeObserver: class { observe() {} },
    matchMedia: () => ({ matches: false, addEventListener() {} }),
  })
  for (const tag of win.document.scripts) {
    const file = tag.getAttribute('src')!.slice(2)
    if (!['session.js', 'draft-store.js'].includes(file)) {
      runInContext(source(file), dom.getInternalVMContext(), { filename: file })
    }
  }
  await vi.waitFor(() => expect(session.read).toHaveBeenCalled())
  get('#pendingWork').setAttribute('open', '')
  await vi.waitFor(() => expect(get('.draft-open')).toBeTruthy())
  return { win, get, store, session, remote, saved: () => saved, checkpoint: () => checkpoint }
}

it.each(['incremental', 'login', 'expired'])('keeps a deletion while an old DELETE is in progress (%s)', async mode => {
  const p = await phone(mode)
  const reply = gate()
  p.session.api.mockImplementationOnce(async () => {
    await reply.waiting
    throw Object.assign(Error('版本已改变'), { status: 409 })
  })
  p.get('.draft-delete').click()
  await vi.waitFor(() => expect(p.session.api).toHaveBeenCalledOnce())
  p.remote.release()
  await vi.waitFor(() => {
    if (mode === 'incremental') expect(p.checkpoint().pending).toHaveLength(1)
    else expect(p.session.read).toHaveBeenCalledWith('work?checkDrafts=cached')
  })
  expect(p.checkpoint().cursor === 'old.1' || p.checkpoint().pending.length > 0).toBe(true)
  reply.release()
  await vi.waitFor(() => expect(p.saved()).toBeUndefined())
  expect(p.store.discard).toHaveBeenCalledOnce()
  expect(p.checkpoint()).toMatchObject({ cursor: 'new.3', pending: [] })
  expect(p.get('#pendingWork').hidden).toBe(true)
})

it('prevents a stale row opening during or after local cleanup', async () => {
  const p = await phone()
  const oldRow = p.get('.draft-open')
  const commit = gate()
  const discard = p.store.discard.getMockImplementation()!
  p.store.discard.mockImplementationOnce(async () => { await commit.waiting; await discard() })
  p.remote.release()
  await vi.waitFor(() => expect(p.store.discard).toHaveBeenCalledOnce())
  expect(p.get('.draft-open')).toHaveProperty('disabled', true)
  oldRow.click()
  expect(p.get('#entry').hidden).toBe(true)
  commit.release()
  await vi.waitFor(() => expect(p.get('#pendingWork').hidden).toBe(true))
  oldRow.click()
  expect(p.get('#entry').hidden).toBe(true)
  expect(p.saved()).toBeUndefined()
})

it('keeps edits when the draft is opened before the deletion arrives', async () => {
  const p = await phone()
  p.get('.draft-open').click()
  expect(p.get('#entry').hidden).toBe(false)
  p.remote.release()
  await vi.waitFor(() => expect(p.saved()).toMatchObject({ _blocked: { code: 'draft_deleted' } }))
  const date = p.get('#arrivalDate') as HTMLInputElement
  date.value = '2026-12-14'
  date.dispatchEvent(new p.win.Event('input'))
  p.get('#flowHome').click()
  await vi.waitFor(() => expect(p.get('#home').hidden).toBe(false))
  expect(p.saved()?.date).toBe('2026-12-14')
  expect(p.get('#draftCount').textContent).toBe('1 笔')
  expect(p.store.discard).not.toHaveBeenCalled()
})

it.each(['incremental', 'login'])('retries a failed conflict write before acknowledging deletion (%s)', async mode => {
  const p = await phone(mode, true)
  p.store.save.mockRejectedValueOnce(Error('本机空间不足'))
  p.remote.release()
  await vi.waitFor(() => expect(p.get('#feedback').textContent).toContain('最新修改尚未保存'))
  expect(p.checkpoint().cursor === 'old.1' || p.checkpoint().pending.length > 0).toBe(true)
  p.get('#feedback button').click()
  await vi.waitFor(() => expect(p.checkpoint()).toMatchObject({ cursor: 'new.3', pending: [] }))
  expect(p.saved()).toMatchObject({ note: '离线修改', _blocked: { code: 'draft_deleted', rev: 3 } })
  expect(p.get('#feedback').hidden).toBe(true)
  expect(p.store.discard).not.toHaveBeenCalled()
})

it.each(['incremental', 'login'])('shows local write failure until the edited date is durable (%s)', async mode => {
  const p = await phone(mode)
  const pending = gate()
  p.store.save.mockImplementationOnce(async () => { await pending.waiting; throw Error('本机空间不足') })
  p.get('.draft-open').click()
  const date = p.get('#arrivalDate') as HTMLInputElement
  date.value = '2026-12-14'
  date.dispatchEvent(new p.win.Event('input'))
  p.remote.release()
  await vi.waitFor(() => expect(p.get('#saveState').textContent).toContain('正在保存本机版本'))
  pending.release()
  await vi.waitFor(() => expect(p.get('#feedback').textContent).toContain('最新修改尚未保存'))
  expect(p.get('#saveState button').textContent).toBe('重试')
  expect(p.saved()?.date).toBe('2026-12-01')
  p.get('#feedback button').click()
  await vi.waitFor(() => expect(p.get('#feedback').hidden).toBe(true))
  expect(p.saved()?.date).toBe(date.value)
  expect(p.get('#saveState').textContent).toContain('版本冲突，本机已保留')
})

it('reports a network failure separately from local persistence', async () => {
  const p = await phone('login')
  p.session.read.mockRejectedValueOnce(new TypeError('network'))
  p.remote.release()
  await vi.waitFor(() => expect(p.get('#feedback').textContent).toContain('联网后重试'))
  expect(p.get('#feedback').textContent).not.toContain('尚未保存')
  p.get('#feedback button').click()
  await vi.waitFor(() => expect(p.get('#feedback').hidden).toBe(true))
})
