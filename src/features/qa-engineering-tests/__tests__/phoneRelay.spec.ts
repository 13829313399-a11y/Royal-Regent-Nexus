// @vitest-environment node
import { randomUUID } from 'node:crypto'
import { createServer, request } from 'node:http'
import { once } from 'node:events'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import type { AddressInfo } from 'node:net'
import { expect, it, onTestFinished, vi } from 'vitest'
import { phoneRelay } from '../../../../scripts/qa-phone/relay'
import { phoneSettings, type PhoneSettings } from '../../../../scripts/qa-phone/connection'
import nacl from 'tweetnacl'

const photo = { src: 'data:image/jpeg;base64,/9j/2Q==', width: 100, height: 200 }

async function availablePort() {
  const server = createServer()
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const port = (server.address() as AddressInfo).port
  server.close()
  await once(server, 'close')
  return port
}

function sign(challenge: string, key: Uint8Array, phoneId: string) {
  return { phoneId, signature: Buffer.from(nacl.sign.detached(Buffer.from(challenge), key)).toString('base64') }
}

it('enrols by PIN once, verifies a fresh proof for each group and revokes access when forgotten', async () => {
  const { start, desktop } = await setup({ port: await availablePort() })
  const keys = nacl.sign.keyPair()
  const publicKey = Buffer.from(keys.publicKey).toString('base64')
  const one = await start()
  expect((await desktop('start', { id: randomUUID() })).status).toBe(409)
  expect((await one.mobile('/pair', { code: '000000', challenge: one.challenge, publicKey })).status).toBe(403)
  expect((await desktop('poll')).status).toBe(200)
  expect((await one.mobile('/pair', { code: one.code, challenge: one.challenge, publicKey: 'malformed' })).status).toBe(403)
  const auth = await (await one.mobile('/pair', { code: one.code, challenge: one.challenge, publicKey })).json()
  const { enrolled } = await (await desktop('poll')).json()
  expect(enrolled).toEqual({ id: auth.phoneId, publicKey })
  await desktop('stop')

  const two = await start({ group: 1, trusted: enrolled }, [auth.phoneId])
  expect(two.url).toBe(one.url)
  expect(two.phoneId).toBe(auth.phoneId)
  expect(two.challenge).not.toBe(one.challenge)
  expect((await two.mobile('/resume', sign(one.challenge, keys.secretKey, auth.phoneId))).status).toBe(403)
  expect((await two.mobile('/resume', sign(two.challenge, nacl.sign.keyPair().secretKey, auth.phoneId))).status).toBe(403)
  const proof = sign(two.challenge, keys.secretKey, auth.phoneId)
  const session = await (await two.mobile('/resume', proof)).json()
  expect(session.group).toBe(1)
  expect(session.ticket).not.toBe(auth.ticket)
  expect((await two.mobile('/resume', proof)).status).toBe(403)
  expect((await two.mobile('/send', [photo], auth.ticket)).status).toBe(403)
  expect((await two.mobile('/send', [photo], session.ticket)).status).toBe(200)
  expect(await (await desktop('poll')).json()).toEqual({ paired: true, phoneId: auth.phoneId, photos: [photo] })
  await desktop('stop')

  const three = await start()
  expect(three.phoneId).toBeUndefined()
  expect((await three.mobile('/resume', sign(three.challenge, keys.secretKey, auth.phoneId))).status).toBe(403)
  expect((await three.mobile('/send', [photo], session.ticket)).status).toBe(403)
})

async function phonePage(url: string) {
  const { JSDOM } = createRequire(import.meta.url)('jsdom')
  const dom = new JSDOM(await readFile('scripts/qa-phone/index.html', 'utf8'), { url, runScripts: 'outside-only' })
  onTestFinished(() => dom.window.close())
  const doc: Document = dom.window.document
  dom.window.TextEncoder = class {
    encode(input: string) { return dom.window.Uint8Array.from(new TextEncoder().encode(input)) }
  }
  const calls: string[] = []
  dom.window.fetch = async (path: string, options: RequestInit) => {
    calls.push(path)
    return fetch(url + path, { ...options, signal: undefined, headers: { ...options.headers, origin: url } })
  }
  dom.window.eval(await readFile(createRequire(import.meta.url).resolve('tweetnacl/nacl-fast.min.js'), 'utf8'))
  const script = await readFile('scripts/qa-phone/camera.js', 'utf8')
  const pair = doc.querySelector<HTMLFormElement>('#pair')!
  const reload = () => {
    doc.getElementById('capture')!.hidden = true
    dom.window.eval(script)
  }
  const capture = () => vi.waitFor(() => expect(doc.getElementById('capture')!.hidden).toBe(false), { timeout: 4000 })
  const enrol = async (code: string) => {
    reload()
    await vi.waitFor(() => expect(pair.hidden).toBe(false))
    doc.querySelector<HTMLInputElement>('#code')!.value = code
    pair.requestSubmit()
    await capture()
  }
  const album = doc.querySelector<HTMLInputElement>('#album')!
  let files: File[] = []
  Object.defineProperty(album, 'files', { get: () => files })
  dom.window.URL.createObjectURL = () => 'blob:sample'
  dom.window.URL.revokeObjectURL = vi.fn()
  Object.defineProperties(dom.window.HTMLImageElement.prototype, {
    naturalWidth: { value: photo.width },
    naturalHeight: { value: photo.height },
    decode: { value: async () => {} },
  })
  dom.window.HTMLCanvasElement.prototype.getContext = () => ({ fillRect() {}, drawImage() {} })
  dom.window.HTMLCanvasElement.prototype.toDataURL = () => photo.src
  const pick = (count = 1) => {
    files = Array.from({ length: count }, (_, i) => new dom.window.File([], 'sample-' + i + '.jpg'))
    album.dispatchEvent(new dom.window.Event('change'))
  }
  return { dom, doc, pair, reload, enrol, capture, calls, pick }
}

it('sends one mobile batch to the chosen group with its note and resets for the next report', async () => {
  const { start, desktop } = await setup({ port: await availablePort() })
  const { url, code } = await start({ noteLimit: 12 })
  const { dom, doc, enrol, capture, pick } = await phonePage(url)
  await enrol(code)
  const { enrolled } = await (await desktop('poll')).json()
  const group = (n: number) => doc.querySelector<HTMLInputElement>('input[name="group"][value="' + n + '"]')!
  const note = doc.querySelector<HTMLTextAreaElement>('#note')!
  const send = doc.querySelector<HTMLButtonElement>('#send')!
  expect(group(2).checked).toBe(true)
  group(1).click()
  pick()
  await vi.waitFor(() => expect(send.disabled).toBe(false))
  note.value = '过'.repeat(13)
  note.dispatchEvent(new dom.window.Event('input'))
  expect(send.disabled).toBe(true)
  note.value = '外壳划痕\n右侧 📷'
  note.dispatchEvent(new dom.window.Event('input'))
  expect(group(1).checked).toBe(true)
  expect(send.disabled).toBe(false)
  send.click()
  expect(group(2).disabled).toBe(true)
  await vi.waitFor(() => expect(doc.getElementById('done')!.hidden).toBe(false))
  expect(await (await desktop('poll')).json()).toMatchObject({
    photos: [photo], details: { group: 1, note: '外壳划痕\n右侧 📷' },
  })
  await desktop('stop')
  await start({ trusted: [enrolled], group: 2, noteLimit: 0 })
  doc.getElementById('again')!.click()
  await capture()
  expect(group(2).checked).toBe(true)
  expect(note.value).toBe('')
  expect(note.disabled).toBe(true)
  expect(send.disabled).toBe(true)
  pick()
  await vi.waitFor(() => expect(send.disabled).toBe(false))
  send.click()
  await vi.waitFor(() => expect(doc.getElementById('done')!.hidden).toBe(false))
  expect(await (await desktop('poll')).json()).toMatchObject({ photos: [photo], details: { group: 2, note: '' } })
})

it('keeps each photo and note in its selected group across switches and sends both together', async () => {
  const { start, desktop } = await setup()
  const { url, code } = await start({ continuous: true, limit: 4, noteLimit: 8, noteLimits: { 1: 8, 2: 10 } })
  const { doc, dom, calls, enrol, pick, capture } = await phonePage(url)
  await enrol(code)
  const note = doc.querySelector<HTMLTextAreaElement>('#note')!
  const send = doc.querySelector<HTMLButtonElement>('#send')!
  const change = (group: number) => doc.querySelector<HTMLInputElement>('input[name="group"][value="' + group + '"]')!.click()
  pick()
  await vi.waitFor(() => expect(send.disabled).toBe(false))
  note.value = '细节'
  change(1)
  expect(note.value).toBe('')
  expect(doc.querySelectorAll('#photos img')).toHaveLength(0)
  dom.window.HTMLCanvasElement.prototype.toDataURL = () => 'data:image/jpeg;base64,/9j/AQID'
  pick()
  await vi.waitFor(() => expect(send.disabled).toBe(false))
  note.value = '全貌'
  change(2)
  expect(note.value).toBe('细节')
  expect(doc.querySelectorAll('#photos img')).toHaveLength(1)
  expect(doc.querySelector('#photos img')?.getAttribute('src')).toBe(photo.src)
  expect(send.textContent).toContain('两组一起发送')
  send.click()
  const status = await vi.waitFor(async () => {
    const response = await (await desktop('poll')).json()
    expect(response.batchId).toBeTruthy()
    return response
  })
  expect(status.notes).toEqual({ 1: '全貌', 2: '细节' })
  expect(status.photos).toEqual([{ ...photo, group: 2 }, { ...photo, group: 1, src: 'data:image/jpeg;base64,/9j/AQID' }])
  expect(calls.filter(p => p === '/send')).toHaveLength(1)
  expect((await desktop('ack', { batchId: status.batchId, limit: 2, noteLimit: 5, noteLimits: { 1: 5, 2: 7 } })).ok).toBe(true)
  await vi.waitFor(() => expect(doc.getElementById('done')!.hidden).toBe(false))
  doc.getElementById('again')!.click()
  await capture()
  for (const group of [1, 2]) {
    change(group)
    expect(note.value).toBe('')
    expect(doc.querySelectorAll('#photos img')).toHaveLength(0)
  }
})

it('fills the remaining slots with readable album photos in order, preserving both groups on retry', async () => {
  const { start } = await setup()
  const { url, code } = await start({ continuous: true, limit: 3, noteLimits: { 1: 10, 2: 10 }, noteLimit: 10 })
  const { doc, dom, calls, enrol, pick } = await phonePage(url)
  await enrol(code)
  const note = doc.querySelector<HTMLTextAreaElement>('#note')!
  const send = doc.querySelector<HTMLButtonElement>('#send')!
  const choose = doc.querySelector<HTMLButtonElement>('#choose')!
  const change = (group: number) => doc.querySelector<HTMLInputElement>('input[name="group"][value="' + group + '"]')!.click()
  pick()
  await vi.waitFor(() => expect(send.disabled).toBe(false))
  note.value = '背面'
  change(1)
  note.value = '正面'
  const read = vi.fn((file: File) => {
    if (file.name === 'sample-1.jpg') throw new Error('bad image')
    return 'blob:sample'
  })
  dom.window.URL.createObjectURL = read
  pick(5)
  await vi.waitFor(() => expect(doc.querySelectorAll('#photos img')).toHaveLength(2))
  expect(read.mock.calls.map(([file]) => file.name)).toEqual(['sample-0.jpg', 'sample-1.jpg', 'sample-2.jpg'])
  expect(doc.getElementById('selection')!.textContent).toContain('1 张无法读取')
  expect(doc.getElementById('selection')!.textContent).toContain('超出 2 张')
  expect(choose.disabled).toBe(true)
  expect(send.disabled).toBe(false)
  expect(send.textContent).toContain('3 / 3')
  doc.querySelector<HTMLButtonElement>('#photos button')!.click()
  expect(choose.disabled).toBe(false)
  expect(doc.getElementById('selection')!.textContent).toBe('')
  pick()
  await vi.waitFor(() => expect(send.disabled).toBe(false))
  expect(send.textContent).toContain('3 / 3')
  expect(note.value).toBe('正面')
  change(2)
  expect(note.value).toBe('背面')
  expect(doc.querySelectorAll('#photos img')).toHaveLength(1)
  expect(calls).not.toContain('/send')
})

it('keeps captions with the selected images after removing an earlier photo, switching groups and sending', async () => {
  const { start, desktop } = await setup()
  const limits = { 1: 0, 2: 12 }
  const target = { id: randomUUID(), label: '示例报告', limit: 5, noteLimits: limits }
  const { url, code } = await start({ limit: 5, group: 2, continuous: true, documents: [target], initial: target.id })
  const { doc, dom, pick, enrol, capture } = await phonePage(url)
  await enrol(code)
  const send = doc.querySelector<HTMLButtonElement>('#send')!
  const change = (group: number) => doc.querySelector<HTMLInputElement>('input[name="group"][value="' + group + '"]')!.click()
  const fields = () => [...doc.querySelectorAll<HTMLTextAreaElement>('#photos textarea')]
  const write = (index: number, text: string) => {
    const field = fields()[index]!
    expect(field.maxLength).toBe(200)
    field.value = text
    field.dispatchEvent(new dom.window.Event('input'))
  }
  pick(3)
  await vi.waitFor(() => expect(fields()).toHaveLength(3))
  write(0, '移除的照片')
  write(1, '背面\n右侧 📷')
  write(2, '留空')
  write(2, '')
  doc.querySelector<HTMLButtonElement>('#photos button')!.click()
  doc.querySelector<HTMLTextAreaElement>('#note')!.value = '整组说明'
  change(1)
  pick()
  await vi.waitFor(() => expect(fields()).toHaveLength(1))
  write(0, '正面')
  change(2)
  expect(fields().map(field => field.value)).toEqual(['背面\n右侧 📷', ''])
  expect(send.disabled).toBe(false)
  send.click()
  const batch = await vi.waitFor(async () => {
    const data = await (await desktop('poll')).json()
    expect(data.documentId).toBe(target.id)
    return data
  })
  expect(batch.photos).toEqual([
    { ...photo, group: 2, caption: '背面\n右侧 📷' }, { ...photo, group: 2 }, { ...photo, group: 1, caption: '正面' },
  ])
  expect(batch.notes).toEqual({ 1: '', 2: '整组说明' })
  expect((await desktop('ack', { batchId: batch.batchId, documentId: target.id, limit: 2,
    noteLimit: 0, noteLimits: { 1: 0, 2: 7 } })).ok).toBe(true)
  await vi.waitFor(() => expect(doc.getElementById('done')!.hidden).toBe(false))
  doc.getElementById('again')!.click()
  await capture()
  pick()
  await vi.waitFor(() => expect(fields()[0]?.value).toBe(''))
})

it('rejects malformed group assignments or notes for absent groups without queuing partial photos', async () => {
  const { start, desktop } = await setup()
  const { mobile, challenge, code } = await start({ limit: 2, noteLimit: 0, noteLimits: { 1: 0, 2: 8 } })
  const { ticket } = await (await mobile('/pair', { code, challenge })).json()
  const first = { ...photo, group: 1 }
  for (const invalid of [
    { photos: [photo], notes: {} }, { photos: [first], notes: { 2: '串组' } },
    { photos: [first], notes: { 1: '超过本组容量' } }, { photos: [first], notes: { 3: '无效' } },
    { photos: [first, { ...photo, group: 9 }], notes: {} },
    { photos: [first, { ...first, caption: '长'.repeat(201) }], notes: {} },
    { photos: [{ ...first, caption: '无效\u0000字符' }], notes: {} },
    { photos: [{ ...first, caption: 42 }], notes: {} },
  ]) expect((await mobile('/send', invalid, ticket)).status).toBe(400)
  expect(await (await desktop('poll')).json()).toEqual({ paired: true })
})

it('continues on the same one-time pairing only after the desktop accepts each group', async () => {
  const { start, desktop, authorized } = await setup()
  const { url, code } = await start({ continuous: true, limit: 2, group: 1, noteLimit: 8 })
  const { doc, calls, enrol, capture, pick } = await phonePage(url)
  doc.querySelector<HTMLInputElement>('#remember')!.checked = false
  await enrol(code)
  const note = doc.querySelector<HTMLTextAreaElement>('#note')!
  const send = doc.querySelector<HTMLButtonElement>('#send')!
  const again = doc.querySelector<HTMLButtonElement>('#again')!
  for (const group of [1, 2]) {
    doc.querySelector<HTMLInputElement>('input[name="group"][value="' + group + '"]')!.click()
    pick()
    await vi.waitFor(() => expect(send.disabled).toBe(false))
    expect(send.textContent).toContain('1 / ' + (3 - group))
    expect(note.value).toBe('')
    note.value = group === 1 ? '全貌' : '边'
    send.click()
    const result = await vi.waitFor(async () => {
      const status = await (await desktop('poll')).json()
      expect(status).toMatchObject({ batchId: expect.any(String), details: { group, note: note.value }, photos: [photo] })
      return status
    })
    expect(again.hidden).toBe(true)
    const ack = { batchId: result.batchId, limit: 2 - group, noteLimit: 2 - group }
    expect((await desktop('ack', ack, 'rr_session=other')).status).toBe(403)
    expect((await desktop('ack', { ...ack, limit: 5 })).status).toBe(410)
    expect((await desktop('ack', ack)).ok).toBe(true)
    expect((await desktop('ack', ack)).ok).toBe(false)
    expect(await (await desktop('poll')).json()).toEqual({ paired: true })
    await vi.waitFor(() => expect(doc.getElementById('done')!.hidden).toBe(false))
    if (group === 1) {
      expect(again.textContent).toBe('继续拍照')
      again.click()
      await capture()
    }
  }
  expect(authorized).toHaveBeenCalledTimes(3)
  expect(calls.filter(p => p === '/pair')).toHaveLength(1)
  expect(again.hidden).toBe(true)
  expect(doc.getElementById('message')!.textContent).toContain('本单照片已满')
})

it('retires each upload ticket and rechecks the grant before releasing the next batch', async () => {
  const { start, desktop, authorized } = await setup()
  const { mobile, code, challenge } = await start({ continuous: true, limit: 2, noteLimit: 4 })
  const { ticket } = await (await mobile('/pair', { code, challenge })).json()
  const batch = { photos: [photo], note: '', group: 1, continuous: true }
  const first = mobile('/send', batch, ticket)
  const batchId = await vi.waitFor(async () => {
    const status = await (await desktop('poll')).json()
    expect(status.batchId).toBeTruthy()
    return status.batchId
  })
  expect((await mobile('/send', batch, ticket)).status).toBe(409)
  expect((await mobile('/challenge', { continue: true }, ticket)).status).toBe(423)
  expect((await desktop('ack', { batchId, limit: 1, noteLimit: 4 })).ok).toBe(true)
  const next = await (await first).json()
  expect(next.ticket).not.toBe(ticket)
  expect((await mobile('/challenge', { continue: true }, ticket)).status).toBe(403)
  expect((await mobile('/send', batch, ticket)).status).toBe(403)
  expect((await mobile('/send', { ...batch, photos: [photo, photo] }, next.ticket)).status).toBe(400)
  authorized.mockResolvedValue(false)
  const second = mobile('/send', batch, next.ticket).then(r => r.ok, () => false)
  await vi.waitFor(async () => expect((await desktop('poll')).status).toBe(403))
  expect(await second).toBe(false)
  expect((await desktop('poll')).status).toBe(410)
})

it('keeps photos, group and note on a connection failure and never auto-submits after reopening', async () => {
  const { start, desktop } = await setup({ port: await availablePort() })
  const { url, code } = await start({ continuous: true, group: 1, noteLimit: 12 })
  const { doc, calls, enrol, capture, pick } = await phonePage(url)
  await enrol(code)
  const { enrolled } = await (await desktop('poll')).json()
  const note = doc.querySelector<HTMLTextAreaElement>('#note')!
  const send = doc.querySelector<HTMLButtonElement>('#send')!
  const again = doc.querySelector<HTMLButtonElement>('#again')!
  pick()
  await vi.waitFor(() => expect(send.disabled).toBe(false))
  note.value = '边角磨损'
  await desktop('stop')
  send.click()
  await vi.waitFor(() => expect(again.hidden).toBe(false))
  expect(doc.getElementById('error')!.textContent).toContain('已保留')
  again.click()
  await vi.waitFor(() => expect(again.hidden).toBe(false))
  expect(doc.getElementById('error')!.textContent).toContain('暂时连不上电脑')
  await start({ continuous: true, trusted: [enrolled], noteLimit: 0 })
  again.click()
  await capture()
  expect(note.value).toBe('边角磨损')
  expect(note.disabled).toBe(false)
  expect(doc.querySelector('input[name="group"]:checked')?.getAttribute('value')).toBe('1')
  expect(doc.querySelectorAll('#photos img')).toHaveLength(1)
  expect(send.disabled).toBe(true)
  expect(calls.filter(p => p === '/send')).toHaveLength(1)
})

it('rejects invalid mobile notes and groups before accepting a single batch under the original grant', async () => {
  const { desktop, start, authorized } = await setup()
  expect((await desktop('start', { noteLimit: 32768 })).status).toBe(400)
  const { code, challenge, mobile } = await start({ noteLimit: 3 })
  const { ticket } = await (await mobile('/pair', { code, challenge })).json()
  const batch = { photos: [photo], group: 1, note: '左侧' }
  for (const invalid of [{ group: 3 }, { group: '1' }, { note: 0 }, { note: '超出上限' }, { note: '\u0000' }, { photos: [] }]) {
    expect((await mobile('/send', { ...batch, ...invalid }, ticket)).status).toBe(400)
  }
  expect(await (await desktop('poll')).json()).toEqual({ paired: true })
  expect((await mobile('/send', batch, ticket)).status).toBe(200)
  authorized.mockResolvedValue(false)
  expect((await desktop('poll')).status).toBe(403)
  expect((await desktop('poll')).status).toBe(410)
})

it('uses the phone page to reconnect without a second PIN after the first batch', async () => {
  const { start, desktop } = await setup({ port: await availablePort() })
  const { url, code } = await start()
  const { dom, doc, pair, reload, enrol, calls } = await phonePage(url)
  await enrol(code)
  const { enrolled } = await (await desktop('poll')).json()
  expect(enrolled.publicKey).toBeTruthy()
  await desktop('stop')
  await start({ trusted: enrolled, group: 1 })
  reload()
  await vi.waitFor(() => expect(doc.getElementById('heading')!.textContent).toContain('第一组'))
  expect(pair.hidden).toBe(true)
  expect(calls).toEqual(['/challenge', '/pair', '/challenge', '/resume'])
  await desktop('stop')
  dom.window.localStorage.clear()
  await start({ trusted: enrolled })
  reload()
  await vi.waitFor(() => expect(pair.hidden).toBe(false))
  expect((await (await desktop('poll')).json()).paired).toBe(false)
})

it('retains two separate phone browsers across groups, locks the current upload and revokes only the selected phone', async () => {
  const { start, desktop } = await setup({ port: await availablePort() })
  const first = await start()
  const a = await phonePage(first.url)
  const b = await phonePage(first.url)
  await a.enrol(first.code)
  const { enrolled: phoneA } = await (await desktop('poll')).json()
  await desktop('stop')
  const second = await start({ trusted: phoneA })
  expect(second.phoneId).toBeUndefined()
  await b.enrol(second.code)
  const { enrolled: phoneB } = await (await desktop('poll')).json()
  expect(phoneA.id).not.toBe(phoneB.id)
  expect(phoneA.publicKey).not.toBe(phoneB.publicKey)
  await desktop('stop')
  const trusted = [phoneA, phoneB]
  await start({ trusted, group: 1 })
  a.reload()
  await a.capture()
  expect(a.doc.getElementById('heading')!.textContent).toContain('第一组')
  expect(a.doc.getElementById('notice')!.textContent).toContain(phoneA.id.slice(0, 8).toUpperCase())
  b.reload()
  await vi.waitFor(() => expect(b.doc.getElementById('error')!.textContent).toContain('已有手机连接'))
  expect((await (await desktop('poll')).json()).phoneId).toBe(phoneA.id)
  await desktop('stop')
  await start({ trusted, group: 2 })
  b.doc.getElementById('again')!.click()
  await b.capture()
  expect(b.doc.getElementById('heading')!.textContent).toContain('第二组')
  expect((await (await desktop('poll')).json()).phoneId).toBe(phoneB.id)
  await desktop('stop')
  await start({ trusted: [phoneB] })
  a.reload()
  await vi.waitFor(() => expect(a.pair.hidden).toBe(false))
  b.reload()
  await b.capture()
  expect((await (await desktop('poll')).json()).phoneId).toBe(phoneB.id)
  for (const phone of [a, b]) expect(phone.calls.filter(path => path === '/pair')).toHaveLength(1)
})

it('rejects a second valid device proof during capture, even on one shared IP, without invalidating the upload ticket', async () => {
  const { start, desktop } = await setup()
  const a = nacl.sign.keyPair(), b = nacl.sign.keyPair()
  const trusted = [a, b].map(keys => ({ id: randomUUID(), publicKey: Buffer.from(keys.publicKey).toString('base64') }))
  const idA = trusted[0]!.id, idB = trusted[1]!.id
  const { mobile, challenge } = await start({ trusted })
  expect((await mobile('/resume', sign(challenge, a.secretKey, idB))).status).toBe(403)
  const { ticket } = await (await mobile('/resume', sign(challenge, a.secretKey, idA))).json()
  const current = await (await mobile('/challenge', { phoneIds: [idA] })).json()
  expect((await mobile('/resume', sign(current.challenge, b.secretKey, idB))).status).toBe(423)
  expect((await mobile('/send', [photo], ticket)).status).toBe(200)
  // The operator still sees "waiting" before the first poll, but A's upload is pending.
  expect((await desktop('forget', { phoneId: idA }, 'rr_session=wrong')).status).toBe(403)
  expect(await (await desktop('forget', { phoneId: idB })).json()).toEqual({ disconnected: false })
  expect(await (await desktop('poll')).json()).toEqual({ paired: true, phoneId: idA, photos: [photo] })
})

it('revokes one phone while waiting and only terminates the live session for its actual phone', async () => {
  const { start, desktop } = await setup()
  const a = nacl.sign.keyPair(), b = nacl.sign.keyPair()
  const trusted = [a, b].map(keys => ({ id: randomUUID(), publicKey: Buffer.from(keys.publicKey).toString('base64') }))
  const idA = trusted[0]!.id, idB = trusted[1]!.id
  const { mobile, challenge } = await start({ trusted })
  expect((await desktop('forget', { phoneId: 'invalid' })).status).toBe(400)
  expect(await (await desktop('forget', { phoneId: idA })).json()).toEqual({ disconnected: false })
  expect((await (await mobile('/challenge', { phoneIds: [idA] })).json()).phoneId).toBeUndefined()
  expect((await mobile('/resume', sign(challenge, a.secretKey, idA))).status).toBe(403)
  expect((await mobile('/resume', sign(challenge, b.secretKey, idB))).status).toBe(200)
  expect(await (await desktop('forget', { phoneId: idB })).json()).toEqual({ disconnected: true })
  expect((await desktop('poll')).status).toBe(410)
})

it('only permits a configured HTTPS origin through a local reverse proxy and fails closed on invalid settings', async () => {
  expect(phoneSettings({})).toEqual({ port: 8186 })
  for (const invalid of ['http://example.org', 'https://user@example.org', 'https://example.org/path', 'invalid']) {
    expect(phoneSettings({ QA_PHONE_HTTPS_ORIGIN: invalid })).toBeUndefined()
  }
  expect(phoneSettings({ QA_PHONE_PORT: '0' })).toBeUndefined()
  expect((await (await setup(null)).desktop('start')).status).toBe(500)
  const port = await availablePort()
  const origin = 'https://phone.example.org'
  const settings = phoneSettings({ QA_PHONE_PORT: String(port), QA_PHONE_HTTPS_ORIGIN: origin })
  const { desktop } = await setup(settings)
  const init = await (await desktop('start')).json()
  expect(init.url).toBe(origin)
  expect(init.addresses).toEqual([])
  function proxy(path: string, data: object, overrides: Record<string, string> = {}) {
    return new Promise<{ status?: number; body: Record<string, string> }>((resolve, reject) => {
      const req = request({ method: 'POST', host: '127.0.0.1', port, path, headers: {
        'content-type': 'application/json', host: new URL(origin).host, origin,
        'x-forwarded-proto': 'https', ...overrides,
      } }, res => {
        let body = ''
        res.on('data', chunk => { body += chunk })
        res.on('end', () => resolve({ status: res.statusCode, body: JSON.parse(body) }))
      })
      req.on('error', reject)
      req.end(JSON.stringify(data))
    })
  }
  expect((await proxy('/challenge', {}, { host: 'wrong.example.org' })).status).toBe(403)
  expect((await proxy('/challenge', {}, { origin: 'https://wrong.example.org' })).status).toBe(403)
  expect((await proxy('/challenge', {}, { 'x-forwarded-proto': 'http' })).status).toBe(403)
  expect((await proxy('/__local/qa-phone', {})).status).toBe(403)
  const { challenge } = (await proxy('/challenge', {})).body
  const { ticket } = (await proxy('/pair', { challenge, code: init.code })).body
  expect((await proxy('/send', [photo], { authorization: 'Bearer ' + ticket })).status).toBe(200)
  expect(await (await desktop('poll')).json()).toEqual({ paired: true, photos: [photo] })
})

it('enables the phone camera and album immediately after pairing, leaving send disabled until photos are ready', async () => {
  const { JSDOM } = createRequire(import.meta.url)('jsdom')
  const dom = new JSDOM(await readFile('scripts/qa-phone/index.html', 'utf8'), { runScripts: 'outside-only' })
  onTestFinished(() => dom.window.close())
  const document: Document = dom.window.document
  dom.window.fetch = vi.fn(async (path: string) => Response.json(path === '/challenge'
    ? { challenge: 'test' } : { ticket: 'example', group: 2, limit: 4 }))
  dom.window.eval(await readFile('scripts/qa-phone/camera.js', 'utf8'))
  await vi.waitFor(() => expect(document.getElementById('pair')!.hidden).toBe(false))
  document.querySelector<HTMLInputElement>('#code')!.value = '123456'
  document.querySelector<HTMLFormElement>('#pair')!.requestSubmit()
  await vi.waitFor(() => expect(document.getElementById('capture')!.hidden).toBe(false))
  expect(document.getElementById('heading')!.textContent).toContain('第二组')
  expect(document.querySelector<HTMLButtonElement>('#shoot')!.disabled).toBe(false)
  expect(document.querySelector<HTMLButtonElement>('#choose')!.disabled).toBe(false)
  expect(document.querySelector<HTMLButtonElement>('#send')!.disabled).toBe(true)
})

async function setup(settings: PhoneSettings | null = { port: 0 }) {
  const owner = 'rr_session=test-owner'
  const authorized = vi.fn(async (cookie: string, scope: { factoryId: string; userId: string }) =>
    cookie === owner && scope.userId === 'test' && scope.factoryId === 'huaxing')
  const relay = phoneRelay(() => [{ address: '127.0.0.1', netmask: '255.0.0.0' }],
    async () => ({ html: 'Pair', script: 'Camera' }), authorized, settings ?? undefined)
  const server = createServer(relay.handle)
  onTestFinished(() => {
    relay.close()
    server.close()
    server.closeAllConnections()
  })
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const id = randomUUID()
  const desktop = (action: string, extra = {}, cookie = owner) =>
    fetch('http://127.0.0.1:' + (server.address() as AddressInfo).port, {
      method: 'POST', headers: { 'content-type': 'application/json', cookie },
      body: JSON.stringify({ action, id, userId: 'test', factoryId: 'huaxing', group: 2, limit: 1, ...extra }),
    })
  async function start(extra = {}, phoneIds: string[] = []) {
    const init = await desktop('start', extra)
    expect(init.status).toBe(200)
    const { url, code } = await init.json()
    function mobile(path: string, data: unknown, ticket = '', origin = url) {
      return fetch(url + path, {
        method: 'POST', headers: { origin, 'content-type': 'application/json', authorization: 'Bearer ' + ticket },
        body: JSON.stringify(data),
      })
    }
    const { challenge, phoneId } = await (await mobile('/challenge', { phoneIds })).json()
    return { url, code, mobile, challenge, phoneId }
  }
  return { start, desktop, authorized }
}

it('pairs one phone, accepts one bounded batch, and only delivers to the originating desktop session', async () => {
  const { start, desktop } = await setup()
  const { code, url, mobile, challenge } = await start()
  expect(code).toMatch(/^\d{6}$/)
  expect(await (await fetch(url)).text()).toBe('Pair')
  expect((await fetch(url + '/api/auth/me')).status).toBe(403)
  expect((await mobile('/pair', { code }, '', 'https://other.invalid')).status).toBe(403)
  expect((await mobile('/pair', { code: 'wrong' })).status).toBe(403)
  const auth = await (await mobile('/pair', { code, challenge })).json()
  expect(auth).toEqual({ ticket: expect.any(String), group: 2, limit: 1 })
  expect((await mobile('/pair', { code })).status).toBe(423)
  expect(await (await desktop('poll')).json()).toEqual({ paired: true })
  expect((await mobile('/send', [photo], 'wrong')).status).toBe(403)
  expect((await mobile('/send', [photo, photo], auth.ticket)).status).toBe(400)
  expect((await mobile('/send', [{}], auth.ticket)).status).toBe(400)
  expect((await mobile('/send', [photo], auth.ticket)).status).toBe(200)
  expect((await mobile('/send', [photo], auth.ticket)).status).toBe(409)
  expect((await desktop('poll', {}, 'rr_session=different')).status).toBe(403)
  expect((await desktop('stop', {}, 'rr_session=different')).status).toBe(403)
  expect((await desktop('stop', {}, '')).status).toBe(403)
  expect((await desktop('poll', { id: randomUUID() })).status).toBe(410)
  expect(await (await desktop('poll')).json()).toEqual({ paired: true, photos: [photo] })
  expect((await desktop('stop')).status).toBe(200)
  expect((await desktop('poll')).status).toBe(410)
})

it('rejects other scopes, arbitrary bind addresses and revoked permissions at delivery', async () => {
  const { start, desktop, authorized } = await setup()
  expect((await desktop('start', { factoryId: 'huadeng' })).status).toBe(403)
  expect((await desktop('start', { userId: 'other' })).status).toBe(403)
  expect((await desktop('start', { address: '0.0.0.0' })).status).toBe(422)
  expect((await desktop('start', { limit: 13 })).status).toBe(400)
  const { code, mobile, challenge } = await start()
  const { ticket } = await (await mobile('/pair', { code, challenge })).json()
  await mobile('/send', [photo], ticket)
  authorized.mockResolvedValue(false)
  expect((await desktop('poll')).status).toBe(403)
  expect((await desktop('poll')).status).toBe(410)
})

it('invalidates the connection after five incorrect pairing attempts', async () => {
  const { start, desktop } = await setup()
  const { code, mobile } = await start()
  for (let i = 0; i < 5; i++) await mobile('/pair', { code: '000000' })
  expect((await mobile('/pair', { code })).status).toBe(410)
  expect((await desktop('poll')).status).toBe(410)
})

it('checks permission before releasing a new trusted key and rechecks for the actual photo', async () => {
  const { start, desktop, authorized } = await setup()
  const publicKey = Buffer.from(nacl.sign.keyPair().publicKey).toString('base64')
  const a = await start()
  await a.mobile('/pair', { challenge: a.challenge, code: a.code, publicKey })
  authorized.mockResolvedValueOnce(false)
  const rejected = await desktop('poll')
  expect(rejected.status).toBe(403)
  expect(await rejected.json()).toEqual({})
  expect((await desktop('poll')).status).toBe(410)

  const b = await start()
  const { ticket } = await (await b.mobile('/pair', { challenge: b.challenge, code: b.code, publicKey })).json()
  authorized.mockClear()
  expect((await (await desktop('poll')).json()).enrolled.publicKey).toBe(publicKey)
  await desktop('poll')
  expect(authorized).toHaveBeenCalledTimes(1)
  await b.mobile('/send', [photo], ticket)
  authorized.mockResolvedValue(false)
  expect((await desktop('poll')).status).toBe(403)
  expect(authorized).toHaveBeenCalledTimes(2)
})

it('keeps the phone paired across review, Back, document switches and a full original report', async () => {
  const { start, desktop } = await setup()
  const a = { id: randomUUID(), label: 'QA-甲', limit: 2, noteLimits: { 1: 20, 2: 20 } }
  const b = { ...a, id: randomUUID(), label: 'QA-乙', limit: 3 }
  const { url, code } = await start({ continuous: true, documents: [a, b], initial: a.id, limit: 2 })
  const { doc, dom, enrol, pick, calls, capture } = await phonePage(url)
  doc.querySelector<HTMLInputElement>('#remember')!.checked = false
  await enrol(code)
  const select = doc.querySelector<HTMLSelectElement>('#document')!
  const send = doc.querySelector<HTMLButtonElement>('#send')!
  const note = doc.querySelector<HTMLTextAreaElement>('#note')!
  const again = doc.querySelector<HTMLButtonElement>('#again')!
  const other = doc.querySelector<HTMLButtonElement>('#other')!
  expect(select.value).toBe(a.id)
  const upload = async (target: typeof a, text: string, picked = 1) => {
    pick(picked)
    await vi.waitFor(() => expect(send.disabled).toBe(false))
    expect(doc.querySelectorAll('#photos img')).toHaveLength(1)
    const selection = doc.getElementById('selection')!.textContent
    if (picked > 1) {
      expect(selection).toContain('超出 ' + (picked - 1) + ' 张')
      expect(doc.getElementById('report')!.textContent).toContain('已选 1 张，还可添加 0 张')
    } else expect(selection).toBe('')
    note.value = text
    send.click()
    const batch = await vi.waitFor(async () => {
      const status = await (await desktop('poll')).json()
      expect(status.documentId).toBe(target.id)
      return status
    })
    expect(batch.photos).toEqual([{ ...photo, group: 2 }])
    expect(batch.notes[2]).toEqual(text)
    target.limit--
    target.noteLimits[2] -= text.length + 1
    const ack = { batchId: batch.batchId, documentId: target.id, limit: target.limit,
      noteLimit: target.noteLimits[2], noteLimits: target.noteLimits }
    expect((await desktop('ack', { ...ack, documentId: randomUUID() })).ok).toBe(false)
    expect((await desktop('ack', ack)).ok).toBe(true)
    await vi.waitFor(() => expect(doc.getElementById('done')!.hidden).toBe(false))
    expect(other.hidden).toBe(false)
  }
  await upload(a, '外观')
  expect(again.textContent).toContain('原文档')
  dom.window.history.back()
  await capture()
  expect(select.value).toBe(a.id)
  expect(note.value).toBe('')
  expect(send.textContent).toContain('0 / 1')
  await upload(a, '背面', 3)
  expect(calls.filter(p => p === '/send')).toHaveLength(2)
  expect(again.hidden).toBe(true)
  other.click()
  await vi.waitFor(() => expect(doc.getElementById('destination')!.hidden).toBe(false))
  expect(select.value).toBe('')
  expect(select.options[1]!.disabled).toBe(true)
  select.value = b.id
  select.dispatchEvent(new dom.window.Event('change'))
  await capture()
  expect(send.textContent).toContain('0 / 3')
  await upload(b, '细节')
  again.click()
  await capture()
  expect(select.value).toBe(b.id)
  expect(calls.filter(p => p === '/pair')).toHaveLength(1)
})

it('restricts document choices to the paired device, the live grant and the latest catalog', async () => {
  const { start, desktop, authorized } = await setup()
  const a = { id: randomUUID(), label: '产品一', limit: 1, noteLimits: { 1: 8, 2: 9 }, filePath: 'private' }
  const b = { ...a, id: randomUUID(), label: '产品二' }
  const { mobile, code, challenge } = await start({ continuous: true, documents: [a], initial: a.id })
  expect((await mobile('/challenge', { continue: true })).status).toBe(403)
  const auth = await (await mobile('/pair', { code, challenge })).json()
  expect(auth.documents[0].filePath).toBeUndefined()
  const send = (documentId?: string) => mobile('/send', { documentId, photos: [{ ...photo, group: 1 }], notes: {}, continuous: true }, auth.ticket)
  expect((await send()).status).toBe(409)
  expect((await send(b.id)).status).toBe(409)
  expect((await desktop('poll', { documents: [b] }, 'rr_session=other')).status).toBe(403)
  const now = Date.now()
  const clock = vi.spyOn(Date, 'now').mockReturnValue(now + 6 * 60_000)
  try {
    expect((await desktop('poll', { documents: [b] })).ok).toBe(true)
    expect((await send(a.id)).status).toBe(409)
    const list = await (await mobile('/challenge', { continue: true }, auth.ticket)).json()
    expect(list.documents.map((doc: typeof a) => doc.id)).toEqual([b.id])
    authorized.mockResolvedValue(false)
    expect((await mobile('/challenge', { continue: true }, auth.ticket)).status).toBe(410)
    clock.mockReturnValue(now + 37 * 60_000)
    expect((await desktop('poll')).status).toBe(410)
  } finally { clock.mockRestore() }
})

it('keeps the bookmark available for repeated signed visits after idle, until the desktop stops', async () => {
  const { start, desktop, authorized } = await setup({ port: await availablePort() })
  const doc = { id: randomUUID(), label: 'QA-重连', limit: 1, noteLimits: { 1: 10, 2: 10 } }
  const options = { continuous: true, documents: [doc], initial: doc.id }
  const first = await start(options)
  const phone = await phonePage(first.url)
  await phone.enrol(first.code)
  const { enrolled } = await (await desktop('poll')).json()
  expect(enrolled.id).toBeTruthy()
  await desktop('poll', { rememberedId: enrolled.id })
  const now = Date.now()
  const clock = vi.spyOn(Date, 'now').mockReturnValue(now + 31 * 60_000)
  try {
    expect(await (await desktop('poll')).json()).toEqual({ paired: false, expires: 0 })
    expect((await fetch(first.url)).ok).toBe(true)
    expect((await first.mobile('/pair', { code: first.code, challenge: first.challenge })).status).toBe(428)
    phone.reload()
    await phone.capture()
    expect(phone.calls.at(-1)).toBe('/resume')
    await desktop('stop')
    expect((await desktop('poll')).status).toBe(410)
    await expect(fetch(first.url)).rejects.toThrow()
    expect((await desktop('start', { ...options, standby: true })).status).toBe(400)
    const standby = await start({ ...options, standby: true, group: 1, trusted: [enrolled] }, [enrolled.id])
    expect(standby.url).toBe(first.url)
    expect(standby.code).toBe('')
    expect((await standby.mobile('/pair', { code: '', challenge: standby.challenge })).status).toBe(428)
    const stranger = await phonePage(first.url)
    stranger.reload()
    await vi.waitFor(() => expect(stranger.doc.getElementById('error')!.textContent).toContain('新手机配对'))
    expect(stranger.pair.hidden).toBe(true)
    const other = { ...doc, id: randomUUID(), label: 'QA-另选文档' }
    const target = { documents: [doc, other], initial: other.id, group: 2 }
    expect((await desktop('target', target, 'rr_session=other')).status).toBe(403)
    expect((await desktop('target', { ...target, initial: randomUUID() })).status).toBe(400)
    expect((await desktop('target', target)).ok).toBe(true)
    for (let visit = 0; visit < 3; visit++) {
      expect((await fetch(first.url)).ok).toBe(true)
      phone.reload()
      await phone.capture()
      expect(phone.calls.slice(-2)).toEqual(['/challenge', '/resume'])
      expect(phone.doc.getElementById('notice')!.textContent).toContain('已自动连接')
      expect(phone.doc.querySelector<HTMLSelectElement>('#document')!.value).toBe(other.id)
      expect(phone.doc.getElementById('heading')!.textContent).toContain('第二组')
    }
    clock.mockReturnValue(now + 65 * 60_000)
    authorized.mockResolvedValue(false)
    phone.reload()
    await vi.waitFor(() => expect(phone.doc.getElementById('error')!.textContent).toContain('接收已停止'))
    expect((await desktop('forget', { phoneId: enrolled.id })).status).toBe(200)
    expect((await desktop('poll')).status).toBe(410)
  } finally { clock.mockRestore() }
})

it('returns an expired PIN to remembered-only mode without allowing the prior ticket or a stale proof', async () => {
  const { start, desktop } = await setup()
  const doc = { id: randomUUID(), label: '测试', limit: 1, noteLimits: { 1: 0, 2: 0 } }
  const keys = nacl.sign.keyPair()
  const id = randomUUID()
  const trusted = [{ id, publicKey: Buffer.from(keys.publicKey).toString('base64') }]
  const { mobile, challenge, code } = await start({ continuous: true, documents: [doc], initial: doc.id, trusted }, [id])
  const now = Date.now()
  const clock = vi.spyOn(Date, 'now').mockReturnValue(now + 6 * 60_000)
  try {
    expect((await mobile('/challenge', { phoneIds: [] })).status).toBe(428)
    expect((await mobile('/pair', { code, challenge })).status).toBe(428)
    expect((await mobile('/resume', sign(challenge, keys.secretKey, id))).status).toBe(403)
    const next = await (await mobile('/challenge', { phoneIds: [id] })).json()
    const { ticket } = await (await mobile('/resume', sign(next.challenge, keys.secretKey, id))).json()
    expect(ticket).toBeTruthy()
    clock.mockReturnValue(now + 37 * 60_000)
    expect((await mobile('/challenge', { continue: true }, ticket)).status).toBe(403)
    expect((await mobile('/send', {}, ticket)).status).toBe(403)
    expect(await (await desktop('poll')).json()).toMatchObject({ paired: false, expires: 0 })
  } finally { clock.mockRestore() }
})

it('expires the mobile URL and pending photos even when the desktop stops polling', async () => {
  const { start, desktop } = await setup()
  const { code, mobile } = await start()
  const now = vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 301_000)
  try {
    expect((await mobile('/pair', { code })).status).toBe(410)
    expect((await desktop('poll')).status).toBe(410)
  } finally {
    now.mockRestore()
  }
})
