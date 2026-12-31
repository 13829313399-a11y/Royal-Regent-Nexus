// @vitest-environment jsdom
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { computed, reactive, ref } from 'vue'
import { afterEach, expect, it, onTestFinished, vi } from 'vitest'
import { applicationSnapshot, blankApplication, isApplication, type ApplicationForm } from '../applications/application'
import { applicationRecords } from '../applications/applicationRecords'
import { addTransportRow } from '../applications/transportEdits'
import { transportLayout } from '../applications/transportLayout'
import { transportPhotoStore } from '../applications/transportPhotoStore'
import { encodeTransportPhoto, photoLimit, readTransportPhoto, type TransportPhoto } from '../applications/transportPhotos'
import TransportPhotos from '../applications/TransportPhotos.vue'
import TransportPhotoReview from '../applications/TransportPhotoReview.vue'
import TransportPhotoUpload from '../applications/TransportPhotoUpload.vue'
import TransportPhoneCapture from '../applications/TransportPhoneCapture.vue'
import * as imageTools from '../applications/transportPhotos'
import { usePhoneInbox } from '../applications/usePhoneInbox'

const photo = { width: 640, height: 320, src: 'data:image/jpeg;base64,/9j/2Q==' }
const uploaded = { ...photo, fitVersion: 2 as const }
const draft = (): ApplicationForm => ({ ...blankApplication('2026-12-30'), description: '做运输报告', transportPickMode: true })
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function mockCanvas() {
  const drawImage = vi.fn()
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ drawImage, fillRect: vi.fn() } as unknown as CanvasRenderingContext2D)
  vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockReturnValue(photo.src)
  return drawImage
}

it('scales images without stretching, retries oversized JPEGs and releases temporary files', async () => {
  const draw = mockCanvas()
  vi.mocked(HTMLCanvasElement.prototype.toDataURL).mockReturnValueOnce('x'.repeat(1024 * 1024 + 1))
  const source = document.createElement('video')
  expect(encodeTransportPhoto(source, 1920, 1080)).toEqual({ ...photo, width: 1280, height: 720 })
  expect(draw).toHaveBeenCalledWith(source, 0, 0, 1280, 720)
  expect(HTMLCanvasElement.prototype.toDataURL).toHaveBeenCalledTimes(2)
  const revoke = vi.fn()
  vi.stubGlobal('URL', { createObjectURL: () => 'blob:test', revokeObjectURL: revoke })
  vi.stubGlobal('Image', class {
    naturalWidth = 320
    naturalHeight = 600
    async decode() {}
  })
  const file = new File(['test'], 'test.png', { type: 'image/png' })
  expect(await readTransportPhoto(file)).toEqual({ ...photo, width: 320, height: 600 })
  expect(revoke).toHaveBeenCalledWith('blob:test')
  await expect(readTransportPhoto(new File([], 'test.txt', { type: 'text/plain' }))).rejects.toThrow()
})

async function cameraDialog(getUserMedia: ReturnType<typeof vi.fn>) {
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } })
  const dialog = mount(TransportPhotoUpload, { props: { remaining: 2, form: draft() }, attachTo: document.body })
  onTestFinished(() => dialog.unmount())
  await flushPromises()
  const page = new DOMWrapper(document.body)
  const press = async (label: string) => {
    await page.findAll('[role="dialog"] button').find(b => b.text().startsWith(label))!.trigger('click')
    await flushPromises()
  }
  expect(getUserMedia).not.toHaveBeenCalled()
  await press('拍摄产品图')
  return { page, dialog, press }
}

it('requests video only, stops it after capture and waits for confirmation', async () => {
  const stop = vi.fn()
  const media = vi.fn().mockResolvedValue({ getTracks: () => [{ stop }] })
  const draw = mockCanvas()
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue()
  const { page, dialog, press } = await cameraDialog(media)
  expect(media).toHaveBeenCalledWith({ video: expect.any(Object), audio: false })
  const video = page.get('video')
  Object.defineProperties(video.element, { videoWidth: { value: 640 }, videoHeight: { value: 320 } })
  await video.trigger('playing')
  await press('拍照')
  expect(draw).toHaveBeenCalledWith(video.element, 0, 0, 640, 320)
  expect(stop).toHaveBeenCalledTimes(1)
  expect(dialog.emitted('add')).toBeUndefined()
  await press('添加到报告')
  expect(dialog.emitted('add')).toEqual([[[uploaded]]])
})

it('keeps file selection available when camera permission is denied', async () => {
  const { page, dialog } = await cameraDialog(vi.fn().mockRejectedValue(new Error('denied')))
  expect(page.get('[role="alert"]').text()).toContain('相机权限')
  expect(page.get('[role="dialog"]').text()).toContain('选择产品图')
  expect(dialog.emitted('add')).toBeUndefined()
})

it('releases a delayed camera stream after leaving the application', async () => {
  let resolve!: (value: unknown) => void
  const media = vi.fn(() => new Promise(done => { resolve = done }))
  const { dialog } = await cameraDialog(media)
  dialog.unmount()
  const stop = vi.fn()
  resolve({ getTracks: () => [{ stop }] })
  await flushPromises()
  expect(stop).toHaveBeenCalledOnce()
})

it('discards a late camera grant after returning to the two photo groups', async () => {
  let resolve!: (value: unknown) => void
  const media = vi.fn(() => new Promise(done => { resolve = done }))
  const { page, press } = await cameraDialog(media)
  await press('返回')
  const stop = vi.fn()
  resolve({ getTracks: () => [{ stop }] })
  await flushPromises()
  expect(stop).toHaveBeenCalledOnce()
  expect(page.find('video').exists()).toBe(false)
  expect(page.get('section[aria-label="第一组产品图"]').text()).toContain('选择产品图')
})

it.each([1, 2])('returns a phone capture to group %i for review before saving', async group => {
  const camera = vi.fn()
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: camera } })
  const send = vi.fn(async (_url: string, options: RequestInit) => {
    const data = JSON.parse(String(options.body))
    if (data.action === 'start') return Response.json({
      url: 'http://192.168.1.2:50100', code: '123456', addresses: ['192.168.1.2'], expires: Date.now() + 300000,
    })
    return Response.json(data.action === 'poll' ? { paired: true, photos: [photo] } : {})
  })
  vi.stubGlobal('fetch', send)
  vi.spyOn(imageTools, 'readTransportPhoto').mockResolvedValue(photo)
  const upload = mount(TransportPhotoUpload, { props: {
    remaining: 3, form: draft(), scope: { factoryId: 'huaxing', userId: 'operator' },
  }, attachTo: document.body })
  onTestFinished(() => upload.unmount())
  await flushPromises()
  const page = new DOMWrapper(document.body)
  const button = page.findAll('button').filter(b => b.text() === '拍摄产品图')[group - 1]!
  await button.trigger('click')
  await flushPromises()
  await flushPromises()
  expect(camera).not.toHaveBeenCalled()
  const messages = send.mock.calls.map(call => JSON.parse(String(call[1].body)))
  expect(messages.map(m => m.action)).toEqual(['start', 'poll', 'stop'])
  expect(messages[0]).toMatchObject({ group, limit: 3, factoryId: 'huaxing', userId: 'operator' })
  expect(new Set(messages.map(m => m.id)).size).toBe(1)
  expect(page.get('[role="dialog"] img').attributes('alt')).toBe((group === 1 ? '第一组' : '第二组') + '产品图 1')
  expect(upload.emitted('add')).toBeUndefined()
  await page.findAll('button').find(b => b.text() === '添加到报告')!.trigger('click')
  expect(upload.emitted('add')).toEqual([[[group === 2 ? { ...uploaded, group: 2 } : uploaded]]])
})

it('routes a single mixed upload to both review panels and keeps the notes separate after decoding', async () => {
  const other = { ...photo, width: 200 }
  vi.stubGlobal('fetch', vi.fn(async (_url: string, options: RequestInit) => {
    const { action } = JSON.parse(String(options.body))
    if (action === 'start') return Response.json({
      url: 'http://192.168.1.2:50100', code: '123456', addresses: [], expires: Date.now() + 300000,
    })
    return Response.json(action === 'poll' ? { paired: true, batchId: 'both',
      photos: [{ ...other, group: 2, caption: '划痕' }, { ...photo, group: 1, caption: '外壳' }], notes: { 1: '全貌', 2: '细节' } } : {})
  }))
  vi.spyOn(imageTools, 'readTransportPhoto').mockResolvedValueOnce(other).mockResolvedValueOnce(photo)
  const upload = mount(TransportPhotoUpload, { props: {
    remaining: 2, form: draft(), scope: { factoryId: 'huaxing', userId: 'operator' },
  }, attachTo: document.body })
  onTestFinished(() => upload.unmount())
  await flushPromises()
  const page = new DOMWrapper(document.body)
  const click = (label: string) => page.findAll('button').find(b => b.text() === label)!.trigger('click')
  await click('拍摄产品图')
  await vi.waitFor(() => expect(page.find('[aria-label="第一组备注"]').exists()).toBe(true))
  for (const [group, content] of [['第一组', '全貌'], ['第二组', '细节']]) {
    const zone = page.get('[aria-label="' + group + '产品图"]')
    expect(zone.findAll('img')).toHaveLength(1)
    expect(zone.get<HTMLTextAreaElement>('[aria-label="' + group + '备注"]').element.value).toBe(content)
    expect(zone.get<HTMLTextAreaElement>('[aria-label="' + group + '产品图 1 备注"]').element.value)
      .toBe(group === '第一组' ? '外壳' : '划痕')
  }
  await click('添加到报告')
  expect(upload.emitted('add')).toEqual([[[
    { ...uploaded, caption: '外壳' }, { ...other, fitVersion: 2, group: 2, caption: '划痕' },
  ], { 1: '全貌', 2: '细节' }]])
})

it('receives consecutive groups before review and acknowledges actual remaining photo and note space', async () => {
  let group = 0
  const send = vi.fn(async (_url: string, options: RequestInit) => {
    const data = JSON.parse(String(options.body))
    if (data.action === 'start') return Response.json({
      url: 'http://192.168.1.2:50100', code: '123456', addresses: ['192.168.1.2'], expires: Date.now() + 300000,
    })
    if (data.action === 'poll') {
      group++
      return Response.json({ paired: true, batchId: 'batch' + group, photos: [photo], details: { group, note: '图' + group } })
    }
    return Response.json({})
  })
  vi.stubGlobal('fetch', send)
  vi.spyOn(imageTools, 'readTransportPhoto').mockResolvedValue(photo)
  const upload = mount(TransportPhotoUpload, { props: {
    remaining: 3, form: draft(), scope: { factoryId: 'huaxing', userId: 'operator' },
  }, attachTo: document.body })
  onTestFinished(() => upload.unmount())
  await flushPromises()
  const page = new DOMWrapper(document.body)
  const click = (label: string) => page.findAll('button').find(b => b.text() === label)!.trigger('click')
  await click('拍摄产品图')
  const actions = () => send.mock.calls.map(call => JSON.parse(String(call[1].body)))
  await vi.waitFor(() => expect(actions().filter(m => m.action === 'ack')).toHaveLength(2), { timeout: 5000 })
  expect(actions()[0]).toMatchObject({ continuous: true, limit: 3 })
  expect(actions()[2]).toMatchObject({ action: 'ack', batchId: 'batch1', limit: 2, noteLimits: { 1: 32758, 2: 32761 } })
  expect(actions()[4]).toMatchObject({ action: 'ack', batchId: 'batch2', limit: 1, noteLimits: { 1: 32758, 2: 32758 } })
  expect(page.text()).toContain('第二组已收到')
  expect(upload.emitted('add')).toBeUndefined()
  await click('完成拍照，核对照片')
  expect(actions().at(-1).action).toBe('stop')
  await click('添加到报告')
  expect(upload.emitted('add')).toEqual([[[uploaded, { ...uploaded, group: 2 }], { 1: '图1', 2: '图2' }]])
})

it('shares remembered phone capture between groups, isolates accounts and factories, and forgets on confirmation', async () => {
  const store = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (name: string) => store.get(name) ?? null,
    setItem: (name: string, value: string) => store.set(name, value),
    removeItem: (name: string) => store.delete(name),
  })
  const enrolled = { id: crypto.randomUUID(), publicKey: btoa('a'.repeat(32)) }
  const initial = { userId: 'capture-owner', factoryId: 'huaxing' as const }
  const starts: { trusted?: (typeof enrolled)[] }[] = []
  const send = vi.fn(async (_url: string, options: RequestInit) => {
    const data = JSON.parse(String(options.body))
    if (data.action === 'start') {
      starts.push(data)
      return Response.json({ url: 'https://qa.example.org', code: '654321', addresses: [], expires: Date.now() + 300000 })
    }
    return Response.json(data.action === 'poll' && starts.length === 1 ? { paired: true, enrolled } : { paired: false })
  })
  vi.stubGlobal('fetch', send)
  const open = async (scope: typeof initial | { userId: string; factoryId: 'huadeng' }, group = 1) => {
    const current = mount(TransportPhoneCapture, { props: { scope, group, limit: 4, number: 'QAT-example' } })
    await flushPromises()
    await flushPromises()
    return current
  }
  const first = await open(initial)
  expect(first.text()).toContain('已记住 1 部手机')
  first.unmount()
  const other = await open({ ...initial, userId: 'another' })
  expect(starts.at(-1)?.trusted).toBeUndefined()
  other.unmount()
  const factory = await open({ ...initial, factoryId: 'huadeng' })
  expect(starts.at(-1)?.trusted).toBeUndefined()
  factory.unmount()
  const next = await open(initial, 2)
  expect(starts.at(-1)?.trusted).toEqual([enrolled])
  expect(next.text()).toContain('已配置跨网 HTTPS')
  expect(next.text()).toContain('无需再输入配对码')
  await next.findAll('button').find(b => b.text() === '取消记住')!.trigger('click')
  await next.findAll('button').find(b => b.text() === '确认取消记住')!.trigger('click')
  await flushPromises()
  await flushPromises()
  expect(starts).toHaveLength(4)
  expect(JSON.parse(String(send.mock.calls.at(-1)![1].body))).toMatchObject({ action: 'forget', phoneId: enrolled.id })
  expect(next.text()).not.toContain('取消记住')
  next.unmount()
  const after = await open(initial)
  expect(starts.at(-1)?.trusted).toBeUndefined()
  localStorage.setItem('unrelated', 'value')
  window.dispatchEvent(new StorageEvent('storage', { key: 'unrelated' }))
  expect(after.find('[role="alert"]').exists()).toBe(false)
  after.unmount()
  const preference = 'rr:qa:phone:' + JSON.stringify([initial.userId, initial.factoryId])
  localStorage.setItem(preference, JSON.stringify(enrolled))
  const active = await open(initial)
  expect(active.text()).toContain('已记住 1 部手机')
  localStorage.removeItem(preference)
  window.dispatchEvent(new StorageEvent('storage', { key: preference }))
  await flushPromises()
  expect(active.get('[role="alert"]').text()).toContain('连接已断开')
  expect(JSON.parse(String(send.mock.calls.at(-1)![1].body)).action).toBe('stop')
  active.unmount()
})

it('upgrades the previous single phone in place, switches between both and forgets one without interrupting the other', async () => {
  const old = { id: crypto.randomUUID(), publicKey: btoa('a'.repeat(32)) }
  const fresh = { id: crypto.randomUUID(), publicKey: btoa('b'.repeat(32)) }
  let stored = JSON.stringify(old)
  vi.stubGlobal('localStorage', {
    getItem: () => stored,
    setItem: (_: string, value: string) => { stored = value },
  })
  const starts: { trusted: (typeof old)[] }[] = []
  let stops = 0
  const send = vi.fn(async (_url: string, options: RequestInit) => {
    const data = JSON.parse(String(options.body))
    if (data.action === 'start') {
      starts.push(data)
      return Response.json({ url: 'http://192.168.1.2:8186', code: '654321', addresses: [], expires: Date.now() + 300000 })
    }
    if (data.action === 'stop') { stops++; return Response.json({}) }
    if (data.action === 'forget') return Response.json({ disconnected: false })
    return Response.json(starts.length === 1 ? { paired: true, enrolled: fresh, phoneId: fresh.id } : { paired: true, phoneId: old.id })
  })
  vi.stubGlobal('fetch', send)
  const capture = mount(TransportPhoneCapture, {
    props: { scope: { userId: 'a', factoryId: 'huaxing' }, group: 2, limit: 4, number: 'example' },
  })
  onTestFinished(() => capture.unmount())
  await flushPromises()
  await flushPromises()
  expect(starts[0]!.trusted).toEqual([old])
  expect(JSON.parse(stored)).toEqual([old, fresh])
  expect(capture.text()).toContain('已记住 2 部手机')
  const click = async (label: string) => {
    await capture.findAll('button').find(b => b.text() === label)!.trigger('click')
    await flushPromises()
    await flushPromises()
  }
  await click('切换手机')
  expect(starts[1]!.trusted).toEqual([old, fresh])
  expect(capture.findAll('li')[0]!.text()).toContain('当前连接')
  await capture.findAll('li')[1]!.get('button').trigger('click')
  await click('确认取消记住')
  expect(JSON.parse(stored)).toEqual([old])
  expect(stops).toBe(1)
  expect(capture.findAll('li')).toHaveLength(1)
  expect(capture.get('li').text()).toContain('当前连接')
  await click('切换手机')
  expect(starts[2]!.trusted).toEqual([old])
})

it('recovers a lost desktop lease once in remembered-only mode and reuses the selected interface', async () => {
  const phone = { id: crypto.randomUUID(), publicKey: btoa('a'.repeat(32)) }
  const address = '192.168.1.2'
  const key = 'rr:qa:phone:' + JSON.stringify(['a', 'huaxing'])
  const stored = new Map([[key, JSON.stringify([phone])]])
  vi.stubGlobal('localStorage', {
    getItem: (name: string) => stored.get(name) ?? null,
    setItem: (name: string, value: string) => stored.set(name, value),
  })
  const request = vi.fn(async (_url: string, options: RequestInit) => {
    const data = JSON.parse(String(options.body))
    if (data.action === 'poll') return Response.json({}, { status: 410 })
    return Response.json({ url: 'http://' + address + ':8186', code: '', addresses: ['10.0.0.4', address], expires: 0 })
  })
  vi.stubGlobal('fetch', request)
  const capture = mount(TransportPhoneCapture, {
    props: { scope: { userId: 'a', factoryId: 'huaxing' }, group: 1, limit: 0, number: '', documents: [], standby: true },
  })
  onTestFinished(() => capture.unmount())
  await vi.waitFor(() => expect(capture.emitted('ended')).toHaveLength(1))
  const actions = request.mock.calls.map(call => JSON.parse(String(call[1].body)))
  expect(actions.map(a => a.action)).toEqual(['start', 'poll', 'stop', 'start', 'poll', 'stop'])
  expect(actions[3]).toMatchObject({ standby: true, preferredAddress: address, trusted: [phone] })
  expect(actions[3].id).not.toBe(actions[0].id)
})

it('retries a busy phone capture listener once but never retries permission denial', async () => {
  const reply = vi.fn()
    .mockResolvedValueOnce(Response.json({}, { status: 409 }))
    .mockResolvedValueOnce(Response.json({}, { status: 403 }))
    .mockResolvedValue(Response.json({}))
  vi.stubGlobal('fetch', reply)
  const capture = mount(TransportPhoneCapture, {
    props: { scope: { userId: 'a', factoryId: 'huaxing' }, group: 2, limit: 4, number: 'example' },
  })
  onTestFinished(() => capture.unmount())
  await vi.waitFor(() => expect(capture.text()).toContain('权限已失效'), { timeout: 2500 })
  const messages = reply.mock.calls.map(args => JSON.parse(args[1].body))
  expect(messages.map(m => m.action)).toEqual(['start', 'start', 'stop'])
  expect(messages[0]).toEqual(messages[1])
})

it('cancels phone capture and ignores a delayed response after leaving the pairing window', async () => {
  let deliver!: (response: Response) => void
  const pending = new Promise<Response>(resolve => { deliver = resolve })
  const send = vi.fn(async (_url: string, options: RequestInit) => {
    const data = JSON.parse(String(options.body))
    if (data.action === 'poll') return pending
    return Response.json({ url: 'http://192.168.1.2:50100', code: '654321', addresses: ['192.168.1.2'], expires: Date.now() + 300000 })
  })
  vi.stubGlobal('fetch', send)
  const read = vi.spyOn(imageTools, 'readTransportPhoto').mockResolvedValue(photo)
  const upload = mount(TransportPhotoUpload, { props: {
    remaining: 1, form: draft(), scope: { factoryId: 'huaxing', userId: 'operator' },
  }, attachTo: document.body })
  onTestFinished(() => upload.unmount())
  await flushPromises()
  const page = new DOMWrapper(document.body)
  await page.findAll('button').find(b => b.text() === '拍摄产品图')!.trigger('click')
  await flushPromises()
  expect(page.get('[role="dialog"]').text()).toContain('654321')
  await page.findAll('button').find(b => b.text() === '返回')!.trigger('click')
  deliver(Response.json({ paired: true, photos: [photo] }))
  await flushPromises()
  expect(send.mock.calls.map(call => JSON.parse(String(call[1].body)).action)).toEqual(['start', 'poll', 'stop'])
  expect(read).not.toHaveBeenCalled()
  expect(page.find('[role="dialog"] img').exists()).toBe(false)
  expect(upload.emitted('add')).toBeUndefined()
})

it('keeps the same phone target on draft save and recovers a replaced draft only by explicit reassignment', async () => {
  const props = reactive({ form: draft(), remaining: 12, documents: {
    records: [] as import('../applications/applicationRecords').ApplicationRecord[], dirty: false, warning: '', save: async () => {},
  } })
  const key = ref('draft')
  const inbox = usePhoneInbox(props, key, () => '')
  inbox.separate()
  const initial = inbox.selectedId.value
  inbox.pending.value.第二组 = [photo]
  inbox.notes.value.第二组 = '背面'
  props.documents.records.push({ id: 'record', workbookId: 'saved', createdAt: 5, updatedAt: 5, form: props.form })
  inbox.draftSaved('saved')
  props.form = draft()
  await flushPromises()
  expect(inbox.queue.value[0]).toMatchObject({ key: 'saved', id: initial, size: 1 })
  expect(inbox.documents.value.get(initial)?.doc.limit).toBe(11)
  key.value = 'draft'
  const replaced = inbox.selectedId.value
  inbox.pending.value.第一组 = [photo]
  inbox.notes.value.第一组 = '全貌'
  props.form = draft()
  await flushPromises()
  expect(inbox.documents.value.has(replaced)).toBe(false)
  expect(inbox.queue.value[1]?.key).toBeUndefined()
  expect(inbox.pending.value.第一组).toHaveLength(0)
  expect(inbox.resolveMissing(replaced, initial)).toBe(false)
  expect(inbox.resolveMissing(replaced, inbox.selectedId.value)).toBe(true)
  expect(inbox.notes.value.第一组).toBe('全貌')
  expect(inbox.notes.value.第二组).toBe('')
  key.value = 'saved'
  expect(inbox.notes.value.第二组).toBe('背面')
})

it('starts a fresh listener after switching to a local camera, even if it cannot open', async () => {
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: vi.fn().mockRejectedValue(new Error()) } })
  const actions: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (_url, opts) => {
    const { action } = JSON.parse(opts.body)
    actions.push(action)
    return Response.json(action === 'start' ? { url: 'http://192.168.1.2:8186', addresses: [],
      code: '123456', expires: Date.now() + 300000 } : { paired: true })
  }))
  const upload = mount(TransportPhotoUpload, { props: {
    remaining: 12, form: draft(), scope: { factoryId: 'huaxing', userId: 'operator' },
    documents: { records: [], dirty: false, warning: '', save: async () => {} },
  }, attachTo: document.body })
  onTestFinished(() => upload.unmount())
  await flushPromises()
  const page = new DOMWrapper(document.body)
  const click = (label: string) => page.findAll('button').find(b => b.text() === label)!.trigger('click')
  await click('拍摄产品图')
  await vi.waitFor(() => expect(actions).toContain('poll'))
  await click('用本机相机')
  await flushPromises()
  expect(actions.at(-1)).toBe('stop')
  expect(upload.emitted('status')?.at(-1)?.[0]).toBe(false)
  await click('拍摄产品图')
  await vi.waitFor(() => expect(actions.filter(a => a === 'start')).toHaveLength(2))
})

it('applies rotation and crop to the pending photo only after confirmation', async () => {
  const drawImage = mockCanvas()
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
    drawImage, fillRect: vi.fn(), translate: vi.fn(), rotate: vi.fn(),
  } as unknown as CanvasRenderingContext2D)
  vi.stubGlobal('Image', class { async decode() {} })
  const review = mount(TransportPhotoReview, { props: { photo: { ...photo, caption: '左侧' } } })
  onTestFinished(() => review.unmount())
  await flushPromises()
  const canvas = review.get('canvas')
  const [rotate, , , apply] = review.findAll('button')
  await rotate!.trigger('click')
  expect([canvas.element.width, canvas.element.height]).toEqual([320, 640])
  vi.spyOn(canvas.element, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 160, 320))
  Object.defineProperty(canvas.element, 'setPointerCapture', { value: vi.fn() })
  canvas.element.dispatchEvent(new PointerEvent('pointerdown', { isPrimary: true, button: 0, clientX: 40, clientY: 80 }))
  canvas.element.dispatchEvent(new PointerEvent('pointerup', { isPrimary: true, clientX: 120, clientY: 240 }))
  expect(review.emitted('apply')).toBeUndefined()
  await apply!.trigger('click')
  expect(review.emitted('apply')).toEqual([[{ ...photo, width: 160, height: 320, caption: '左侧' }]])
})

it('keeps the reserved grid free of photo upload controls', () => {
  const form = draft()
  const editor = mount(TransportPhotos, { props: { layout: transportLayout(form), draft: form } })
  expect(editor.find('button, input, img').exists()).toBe(false)
  editor.unmount()
})

it('shows saved photos without a picker and only allows removal in the editor', async () => {
  const form = reactive(draft())
  form.transportPhotos = [photo, { ...photo, width: 400, height: 600 }]
  const layout = computed(() => transportLayout(form))
  const editor = mount(TransportPhotos, { props: { layout: layout.value, draft: form } })
  expect(editor.findAll('img')).toHaveLength(2)
  expect(editor.find('input[type=file]').exists()).toBe(false)
  expect(editor.findAll('button.remove-photo').map(button => button.attributes('aria-label')))
    .toEqual(['移除包装产品图 1', '移除包装产品图 2'])
  const preview = mount(TransportPhotos, { props: { layout: layout.value } })
  expect(preview.findAll('img')).toHaveLength(2)
  expect(preview.find('button, input').exists()).toBe(false)
  await editor.get('[aria-label="移除包装产品图 1"]').trigger('click')
  expect(form.transportPhotos?.[0]?.width).toBe(400)
  await editor.setProps({ layout: layout.value })
  await editor.get('[aria-label="移除包装产品图 1"]').trigger('click')
  expect(form.transportPhotos).toBeUndefined()
  editor.unmount()
  preview.unmount()
})

it('keeps the right original indices when moving or removing pictures from mixed upload batches', async () => {
  const form = reactive(draft())
  const placed = { ...photo, width: 222, placement: { x: 5, y: -3, scale: 0.75, scaleY: 0.875, rotation: 16.25 } }
  form.transportPhotos = [{ ...photo, group: 2 }, { ...photo, width: 111 }, { ...placed, group: 2 }]
  const editor = mount(TransportPhotos, { props: { layout: transportLayout(form), draft: form } })
  onTestFinished(() => editor.unmount())
  expect(editor.findAll('img').map(img => img.attributes('alt'))).toEqual(['包装产品图 2', '包装产品图 1', '包装产品图 3'])
  await editor.get('[aria-label="将包装产品图 2 移到第二组"]').trigger('click')
  const layout = transportLayout(form)
  expect(layout.strips.map(strip => strip.row)).toEqual([layout.bodyEnd + 1])
  await editor.setProps({ layout })
  await editor.get('[aria-label="将包装产品图 3 移到第一组"]').trigger('click')
  await editor.setProps({ layout: transportLayout(form) })
  await editor.get('[aria-label="移除包装产品图 2"]').trigger('click')
  expect(form.transportPhotos).toEqual([{ ...photo, group: 2 }, { ...placed, group: 1 }])
})

it('requires confirmation on the last photo and never mixes its note with another group', async () => {
  const form = reactive(draft())
  form.transportPhotos = [photo]
  form.transportPhotoNotes = { 1: '全貌' }
  const editor = mount(TransportPhotos, { props: { layout: transportLayout(form), draft: form }, attachTo: document.body })
  onTestFinished(() => editor.unmount())
  const press = async (label: string) => {
    const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
    await dialog.findAll('button').find(b => b.text() === label)!.trigger('click')
    await flushPromises()
    await editor.setProps({ layout: transportLayout(form) })
  }
  await editor.get('.remove-photo').trigger('click')
  await press('取消')
  expect(form.transportPhotos).toHaveLength(1)
  expect(form.transportPhotoNotes).toEqual({ 1: '全貌' })
  await editor.get('.move-photo').trigger('click')
  await press('确认变更')
  expect(form.transportPhotoNotes).toEqual({ 2: '全貌' })
  form.transportPhotos.push(photo)
  form.transportPhotoNotes[1] = '外箱'
  await editor.setProps({ layout: transportLayout(form) })
  await editor.get('[aria-label="将包装产品图 2 移到第二组"]').trigger('click')
  await press('确认变更')
  expect(applicationSnapshot(form).transportPhotoNotes).toEqual({ 2: '全貌' })
  expect(transportLayout(form).photoNotes.map(n => n.text)).toEqual(['第二组备注：全貌'])
  await editor.get('.remove-photo').trigger('click')
  await editor.setProps({ layout: transportLayout(form) })
  await editor.get('.remove-photo').trigger('click')
  await press('确认变更')
  expect(form.transportPhotoNotes).toBeUndefined()
  expect(transportLayout(form).photoNotes).toHaveLength(0)
})

it('reserves separate multiline captions below the last strip of each group', () => {
  const form = draft()
  form.transportPhotos = [...Array(5).fill(photo), ...Array(7).fill({ ...photo, group: 2 })]
  form.transportPhotoNotes = { 1: '上方\n全貌', 2: '下方\n细节' }
  const saved = applicationSnapshot(form)
  const layout = transportLayout(saved)
  expect(layout.photoNotes.map(n => n.row)).toEqual([21, layout.bodyEnd + 15])
  expect(layout.captionRow).toBeGreaterThan(22)
  expect(layout.end).toBeGreaterThan(layout.bodyEnd + 16)
  expect(applicationSnapshot({ ...form, description: '' }).transportPhotoNotes).toBeUndefined()
  expect(isApplication({ ...form, transportPhotoNotes: { 3: '多余' } })).toBe(false)
  expect(isApplication({ ...form, transportPhotoNotes: { 1: '超'.repeat(32767) } })).toBe(false)
})

it('separates photo strips, manually added lines and controls without overwriting data', () => {
  const form = draft()
  const key = addTransportRow(form, 'photoAbove')
  form.transport = { [key]: { M: '检查包装' }, check: { N: '556ACC' } }
  form.transportPhotos = Array(5).fill(photo)
  const saved = applicationSnapshot(form)
  form.transportPhotos.splice(0)
  const layout = transportLayout(saved)
  expect(layout.strips.map(strip => [strip.row, strip.photos.length])).toEqual([[7, 4], [14, 1]])
  expect(layout.rowNumber(0)).toBe(21)
  expect(layout.tests[0]?.values[0]).toBe('检查包装')
  expect(layout.shortcuts[0].buttonRow).toBe(21)
  expect(layout.captionRow).toBe(23)
  expect(layout.tests[1]?.values[1]).toBe('556ACC')
  expect(isApplication(saved)).toBe(true)
  expect(isApplication({ ...saved, transportPhotos: Array(photoLimit + 1).fill(photo) })).toBe(false)
  expect(isApplication({ ...saved, transportPhotos: [{ ...photo, src: 'https://example.invalid/test.jpg' }] })).toBe(false)
  expect(isApplication({ ...saved, transportPhotos: [{ ...photo, width: 0 }] })).toBe(false)
  expect(isApplication({ ...saved, transportPhotos: [{ ...photo, group: 3 }] })).toBe(false)
  expect(isApplication({ ...saved, transportPhotos: [{ ...photo, caption: '中'.repeat(200) }] })).toBe(true)
  expect(isApplication({ ...saved, transportPhotos: [{ ...photo, caption: '中'.repeat(201) }] })).toBe(false)
  expect(isApplication({ ...saved, transportPhotos: [{ ...photo, caption: '无效\u0000字符' }] })).toBe(false)
  expect(applicationSnapshot({ ...saved, description: '' }).transportPhotos).toBeUndefined()
  expect(transportLayout(draft()).strips).toHaveLength(0)
})

it('keeps the automatic fit version per photo independently of manual adjustments', () => {
  const placement = { x: 0, y: 5, scale: 0.75 }
  const photos = [photo, uploaded, { ...photo, placement }, { ...uploaded, placement }]
  const saved = applicationSnapshot({ ...draft(), transportPhotos: photos })
  expect(saved.transportPhotos).toStrictEqual(photos)
  expect(isApplication(saved)).toBe(true)
  for (const fitVersion of [null, 1, '2', 3]) {
    expect(isApplication({ ...saved, transportPhotos: [{ ...photo, fitVersion }] })).toBe(false)
  }
})

it('validates and snapshots each placement without sharing edits or changing older photos', () => {
  const placement = { x: -18.75, y: 12.5, scale: 1.125 }
  const form = { ...draft(), transportPhotos: [photo, { ...photo, placement }] }
  const saved = applicationSnapshot(form)
  expect(saved.transportPhotos).toEqual(form.transportPhotos)
  placement.x = 0
  expect(saved.transportPhotos![1]!.placement?.x).toBe(-18.75)
  expect(saved.transportPhotos![0]).not.toHaveProperty('placement')
  const valid = (p: unknown) => isApplication({ ...form, transportPhotos: [{ ...photo, placement: p }] })
  expect(valid({ x: -400, y: 400, scale: 3 })).toBe(true)
  expect(valid({ x: 400, y: -400, scale: 0.25 })).toBe(true)
  for (const bad of [null, [], {}, { x: 2, y: 4 }, { ...placement, x: NaN }, { ...placement, y: '1' },
    { ...placement, x: -800.01 }, { ...placement, y: 401 }, { ...placement, scale: 0.249 },
    { ...placement, scale: 3.01 }, { ...placement, scale: Infinity }]) expect(valid(bad)).toBe(false)
})

it('validates independent photo height and clockwise degrees and keeps older placements equivalent', () => {
  const original = { x: 11, y: -1.5, scale: 1.25 }
  const explicit = { ...original, scaleY: 1.25, rotation: 0 }
  expect(imageTools.samePhotoPlacement(original, explicit)).toBe(true)
  const placement = { ...explicit, transient: 'drag' }
  const form = { ...draft(), transportPhotos: [{ ...photo, placement }] }
  const snapshot = applicationSnapshot(form)
  placement.scaleY = 2
  placement.rotation = 45
  expect(snapshot.transportPhotos![0]!.placement).toStrictEqual(explicit)
  const valid = (changes: object) => isApplication({ ...form, transportPhotos: [{ ...photo, placement: { ...original, ...changes } }] })
  expect(valid({ scaleY: 0.25, rotation: 359.99 })).toBe(true)
  expect(valid({ scaleY: 3, rotation: 0 })).toBe(true)
  for (const scaleY of [null, '1', NaN, Infinity, 0.249, 3.01]) expect(valid({ scaleY })).toBe(false)
  for (const rotation of [null, '90', NaN, Infinity, -0.01, 360]) expect(valid({ rotation })).toBe(false)
})

it('keeps pictures outside localStorage, restores the right revision, and preserves it on failed changes', async () => {
  const data = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    get length() { return data.size },
    key: (i: number) => [...data.keys()][i] ?? null,
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => data.set(key, value),
    removeItem: (key: string) => data.delete(key),
  })
  const photos = new Map<string, TransportPhoto[]>()
  vi.spyOn(transportPhotoStore, 'save').mockImplementation(async (key, list) => { photos.set(key, list); return key })
  vi.spyOn(transportPhotoStore, 'load').mockImplementation(async key => photos.get(key))
  vi.spyOn(transportPhotoStore, 'remove').mockImplementation(async key => { photos.delete(key) })
  const scope = { factoryId: 'huaxing', userId: 'qa' } as const
  const store = applicationRecords(scope)
  const form = { ...draft(), transportPhotos: [photo] }
  const first = await store.save(form)
  expect(photos.size).toBe(1)
  expect(data.get(store.prefix + first.id)).not.toContain(photo.src)
  const summary = applicationRecords(scope).list().records[0]!
  expect(summary.form.transportPhotos).toBeUndefined()
  const loaded = await store.withPhotos(summary)
  expect(loaded.form.transportPhotos).toEqual([photo])
  await expect(applicationRecords({ ...scope, userId: 'other' }).withPhotos(summary)).rejects.toThrow('包装产品图')
  const linked = await store.save(loaded.form, loaded, loaded.workbookId, 'test.xlsx')
  expect(data.get(store.prefix + first.id)).not.toContain(photo.src)
  vi.spyOn(localStorage, 'setItem').mockImplementationOnce(() => { throw new Error('quota') })
  await expect(store.save(form, linked)).rejects.toThrow('quota')
  expect(photos.size).toBe(1)
  expect((await store.withPhotos(store.list().records[0]!)).form.transportPhotos).toEqual([photo])
  const second = { ...photo, group: 2 as const, caption: '背面细节',
    placement: { x: -4, y: 6.25, scale: 0.8, scaleY: 0.7, rotation: 12.75 } }
  const updated = await store.save({ ...form, transportPhotos: [photo, second] }, linked)
  expect(photos.size).toBe(1)
  const reloaded = (await store.withPhotos(store.list().records[0]!)).form
  expect(reloaded.transportPhotos).toEqual([photo, second])
  expect(data.get(store.prefix + first.id)).not.toContain('背面细节')
  expect(transportLayout(reloaded).strips.map(strip => strip.row)).toEqual([7, 18])
  await store.remove(updated)
  expect(photos.size).toBe(0)
})
