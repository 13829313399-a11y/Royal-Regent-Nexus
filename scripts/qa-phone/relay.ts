import { randomInt, randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http'
import { createRequire } from 'node:module'
import { networkInterfaces } from 'node:os'
import { join } from 'node:path'
import { loadEnv, type ViteDevServer } from 'vite'
import { pairing, phoneSettings, type PhoneSettings } from './connection'
import { knownPhones, type KnownPhone } from '../../src/features/qa-engineering-tests/applications/phoneDevices'
import { validPhoneDocuments, type PhoneDocument } from '../../src/features/qa-engineering-tests/applications/phoneDocuments'
import { applicationScopeFor, isApplicationFactory, type ApplicationScope } from '../../src/features/qa-engineering-tests/applications/factory'
import { photoCaptionLimit, photoGroups, photoLimit, validGroupedUpload, validNoteLimits, validPhoneDetails, validTransportPhotos,
  type NoteLimits, type PhoneDetails, type PhotoNotes, type TransportPhoto } from '../../src/features/qa-engineering-tests/applications/transportPhotos'

const lifetime = 5 * 60_000
const pairedIdle = 30 * 60_000
type Network = { address: string; netmask: string }
type Receiver = { scope: ApplicationScope; session: string; network: Network; group: number; limit: number; noteLimit?: number; noteLimits?: NoteLimits; continuous?: boolean; trusted: KnownPhone[]; settings: PhoneSettings
  documents?: PhoneDocument[]; initial?: string; authorized?: () => Promise<boolean>; standby?: boolean }
type Assets = { html: string; script: string }

function privateAddress(ip: string) {
  return /^(?:10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.)/.test(ip)
}

export function lanNetworks() {
  return Object.entries(networkInterfaces())
    .filter(([name]) => !/loopback|virtual|vmware|vEthernet|docker|vpn|tun\d*$|tailscale|zerotier|wireguard/i.test(name))
    .flatMap(([, list]) => list ?? [])
    .filter(n => n.family === 'IPv4' && !n.internal && privateAddress(n.address))
    .sort((a, b) => Number(b.address.startsWith('192.168.')) - Number(a.address.startsWith('192.168.')))
}

function sameSubnet(ip: string, { address, netmask }: Network) {
  const left = ip.split('.'), right = address.split('.')
  return (privateAddress(ip) || ip === address) && netmask.split('.').every((mask, i) =>
    (Number(left[i]) & Number(mask)) === (Number(right[i]) & Number(mask)))
}

function reply(res: ServerResponse, status: number, data: object = {}) {
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' })
  res.end(JSON.stringify(data))
}

async function body(req: IncomingMessage, limit: number) {
  const chunks: Buffer[] = []
  let bytes = 0
  for await (const chunk of req) {
    bytes += chunk.length
    if (bytes > limit) throw new Error('请求过大')
    chunks.push(chunk)
  }
  return JSON.parse(Buffer.concat(chunks).toString('utf8'))
}

// A dedicated HTTP listener serves only the phone form and holds one batch at a time.
// It has no route for reading photos, the workbook, the desktop session or project files.
export function receiver(input: Receiver, assets: Assets, remove: () => void) {
  const { network, settings } = input
  let { group, limit, noteLimit, noteLimits } = input
  const { httpsOrigin } = settings
  const remembered = new Map(input.trusted.map(phone => [phone.id, phone]))
  let device = pairing(input.trusted)
  // An automatic listener never creates or accepts a pairing PIN.
  let code = input.standby ? '' : String(randomInt(100000, 1000000))
  let ticket = ''
  let expires = input.standby ? 0 : Date.now() + lifetime
  let timer: ReturnType<typeof setTimeout> | undefined
  let documents = input.documents
  let lastDocument = input.initial
  function activity() {
    if (!documents) return
    expires = Date.now() + pairedIdle
    clearTimeout(timer)
    timer = setTimeout(expire, pairedIdle)
  }
  function capacity() {
    if (!documents) return { limit, noteLimit, noteLimits }
    activity()
    return { documents: documents.map(({ id, label, limit, noteLimits }) => ({
      id, label, limit, noteLimits: { 1: noteLimits[1], 2: noteLimits[2] },
    })), initial: lastDocument }
  }
  let peer = ''
  let origin = ''
  let attempts = 0
  let uploading = false
  let batch: { photos: TransportPhoto[]; details?: PhoneDetails; notes?: PhotoNotes; batchId?: string; documentId?: string } | undefined
  let receipt: ServerResponse | undefined
  let receiptTimeout: ReturnType<typeof setTimeout> | undefined
  let closed = false
  // An idle device loses its ticket and challenge. The listener can still
  // serve the bookmark while the authorised desktop keeps its lease alive.
  function expire() {
    if (closed || !documents || !remembered.size || uploading || batch) return close()
    clearTimeout(timer)
    expires = 0
    code = peer = ticket = ''
    attempts = 0
    device = pairing([...remembered.values()])
  }
  function expired() {
    if (closed || !expires || Date.now() < expires) return closed
    // Let the caller send 410 before the timeout or desktop poll closes the socket.
    if (!documents || !remembered.size || uploading || batch) return true
    expire()
    return false
  }
  const server = createServer({ requestTimeout: 30_000, headersTimeout: 8_000 }, (req, res) => {
    res.setHeader('Cache-Control', 'no-store')
    res.setHeader('X-Content-Type-Options', 'nosniff')
    res.setHeader('Referrer-Policy', 'same-origin')
    res.setHeader('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
    const address = req.socket.remoteAddress ?? ''
    if (!origin || req.headers.host !== new URL(origin).host) return reply(res, 403)
    if (httpsOrigin) {
      if (address !== '127.0.0.1' || req.headers['x-forwarded-proto'] !== 'https') return reply(res, 403)
    } else if (!sameSubnet(address, network) || req.headers.forwarded || req.headers['x-forwarded-for'] || req.headers['x-forwarded-proto']) return reply(res, 403)
    if (expired()) return reply(res, 410)
    if (req.method === 'GET' && (req.url === '/' || req.url === '/camera.js')) {
      const page = req.url === '/'
      res.writeHead(200, { 'Content-Type': (page ? 'text/html' : 'text/javascript') + '; charset=utf-8' })
      res.end(page ? assets.html : assets.script)
      return
    }
    if (req.method !== 'POST' || req.headers.origin !== origin || req.headers['content-type'] !== 'application/json')
      return reply(res, 403)
    if (req.url === '/challenge' || req.url === '/pair' || req.url === '/resume') {
      const prompt = req.url === '/challenge'
      const resume = req.url === '/resume'
      void body(req, prompt ? 64 * 1024 : 512).then(async data => {
        if (expired() || (!documents && !limit) || attempts >= 5) return reply(res, 410)
        if (batch || uploading) return reply(res, 423)
        if (prompt) {
          if (data?.continue === true) {
            if (!peer || peer !== address || req.headers.authorization !== 'Bearer ' + ticket) return reply(res, 403)
            if (documents && !await input.authorized?.().catch(() => false)) return reply(res, 410)
            if (expired() || !peer || req.headers.authorization !== 'Bearer ' + ticket) return reply(res, 410)
            if (batch || uploading) return reply(res, 423)
            return reply(res, 200, capacity())
          }
          const result = device.prompt(data?.phoneIds)
          if (peer && !result.phoneId) return reply(res, 423)
          if (!code && !result.phoneId) return reply(res, 428)
          return reply(res, 200, result)
        }
        if (!resume && !code) return reply(res, 428)
        if (peer && (!resume || !device.connectedId || device.connectedId !== data?.phoneId)) return reply(res, 423)
        const challenged = device
        if (documents && !await input.authorized?.().catch(() => false)) return reply(res, 410)
        if (expired() || device !== challenged || attempts >= 5) return reply(res, 410)
        if (batch || uploading || (peer && (!resume || !device.connectedId || device.connectedId !== data?.phoneId))) return reply(res, 423)
        if (resume) {
          if (!device.resume(data?.phoneId, data?.signature)) return reply(res, 403)
        } else {
          if (data?.code !== code || !device.pair(data)) {
            if (++attempts < 5) return reply(res, 403)
            if (documents && remembered.size) expire()
            return reply(res, 410)
          }
        }
        peer = address
        ticket = randomUUID()
        reply(res, 200, { ticket, group, ...capacity(), phoneId: device.connectedId })
      }).catch(() => reply(res, 400))
      return
    }
    if (req.url !== '/send' || !peer || peer !== address || req.headers.authorization !== 'Bearer ' + ticket) return reply(res, 403)
    if (batch || uploading || (!documents && !limit)) return reply(res, 409)
    uploading = true
    const noteSpace = documents ? 2 * 32767 : noteLimits ? noteLimits[1] + noteLimits[2] : noteLimit ?? 0
    const photoSpace = 1024 * 1024 + 128 + photoCaptionLimit * 6
    void body(req, (documents ? photoLimit : limit) * photoSpace + 256 + noteSpace * 6).then(data => {
      if (expired()) return reply(res, 410)
      // Older phone pages send a bare array and keep the desktop's group.
      const photos = Array.isArray(data) ? data : data?.photos
      if (documents) {
        const destination = documents.find(doc => doc.id === data?.documentId)
        if (!destination || !destination.limit || data.photos?.length > destination.limit) return reply(res, 409)
        if (data.continuous !== true || !data.notes) return reply(res, 400)
        limit = destination.limit
        noteLimits = destination.noteLimits
        noteLimit = Math.min(noteLimits[1], noteLimits[2])
      } else if (data?.documentId !== undefined) return reply(res, 400)
      if (!validTransportPhotos(photos) || !photos.length || photos.length > limit) return reply(res, 400)
      const continuous = input.continuous && !Array.isArray(data) && data.continuous === true
      let details: PhoneDetails | undefined
      let notes: PhotoNotes | undefined
      if (data.notes !== undefined) {
        if (!noteLimits || !validGroupedUpload(photos, data.notes, noteLimits)) return reply(res, 400)
        notes = data.notes
      } else if (!Array.isArray(data)) {
        if (!validPhoneDetails(data, noteLimit ?? 0)) return reply(res, 400)
        details = { group: data.group, note: data.note.trim() }
      }
      batch = { photos: photos.map(({ src, width, height, group, caption }) => ({
        src, width, height, ...(notes && { group }), ...(caption?.trim() && { caption: caption.trim() }),
      })), details, notes, documentId: documents ? data.documentId : undefined }
      // Older pages expect an immediate reply and close after one batch. With
      // both ends upgraded, wait for the desktop to actually accept the photos.
      if (continuous) {
        batch.batchId = randomUUID()
        receipt = res
        receiptTimeout = setTimeout(close, 20_000)
        return
      }
      reply(res, 200)
    }).catch(() => reply(res, 400)).finally(() => { uploading = false })
  })
  server.maxConnections = 8
  if (expires) timer = setTimeout(expire, lifetime)
  const lease = setTimeout(close, documents ? 120_000 : 60_000)
  function close() {
    if (closed) return
    closed = true
    clearTimeout(timer)
    clearTimeout(lease)
    clearTimeout(receiptTimeout)
    receipt = undefined
    server.close()
    server.closeAllConnections()
    batch = undefined
    remove()
  }
  return {
    ...input, close, enrollmentChecked: false,
    // Only affect the next phone login. A live phone and an in-flight batch
    // keep their explicit document and per-photo groups.
    target(nextGroup: number, initial: string, updated: PhoneDocument[]) {
      if (!documents || ![1, 2].includes(nextGroup) || !validPhoneDocuments(updated)
        || !updated.some(doc => doc.id === initial && doc.limit)) return false
      group = nextGroup
      lastDocument = initial
      documents = updated
      return true
    },
    reject(batchId: unknown) {
      if (!documents || !batch || !receipt || batchId !== batch.batchId) return false
      clearTimeout(receiptTimeout)
      reply(receipt, 409)
      receipt = batch = undefined
      return true
    },
    acknowledge(batchId: unknown, remaining: number, notes: number, limits?: NoteLimits, documentId?: string) {
      if (closed || Date.now() >= expires || !receipt || !batch || batch.batchId !== batchId
        || batch.documentId !== documentId
        || remaining !== limit - batch.photos.length || !Number.isInteger(notes)
        || notes < 0 || notes > (noteLimit ?? 0)) return false
      if (noteLimits) {
        const previous = noteLimits
        if (!validNoteLimits(limits) || photoGroups.some(group => limits[group] > previous[group])
          || notes !== Math.min(limits[1], limits[2])) return false
        noteLimits = limits
      }
      clearTimeout(receiptTimeout)
      limit = remaining
      noteLimit = notes
      if (documents) {
        lastDocument = batch.documentId
        const destination = documents.find(doc => doc.id === lastDocument)
        if (destination) Object.assign(destination, { limit, noteLimits })
        activity()
      }
      batch = undefined
      ticket = randomUUID()
      reply(receipt, 200, { ticket, limit, noteLimit, noteLimits })
      receipt = undefined
      return true
    },
    forget(phoneId: string) {
      // A photo may already have arrived between two desktop polls.
      // Decide here which phone is connected, without clearing another batch.
      device.forget(phoneId)
      remembered.delete(phoneId)
      if (!peer && !code && !remembered.size) {
        close()
        return true
      }
      if (device.connectedId !== phoneId) return false
      close()
      return true
    },
    async listen() {
      await new Promise<void>((resolve, reject) => {
        server.once('error', reject)
        server.listen(settings.port, network.address, () => {
          server.off('error', reject)
          server.on('error', close)
          resolve()
        })
      })
      const addr = server.address()
      if (closed || !addr || typeof addr === 'string') {
        server.close()
        throw new Error('连接已取消')
      }
      origin = httpsOrigin ?? 'http://' + network.address + ':' + addr.port
      return { url: origin, code, expires }
    },
    poll(updated?: PhoneDocument[], rememberedId?: string) {
      if (expired() || (!peer && attempts >= 5)) return
      // Only keep an enrolment after the desktop has persisted it.
      if (device.enrolled && device.enrolled.id === rememberedId) remembered.set(rememberedId, device.enrolled)
      if (documents && updated) documents = updated
      lease.refresh()
      return { paired: !!peer, ...batch, enrolled: device.enrolled, phoneId: device.connectedId, expires: documents ? expires : undefined }
    },
  }
}

export function phoneRelay(networks: () => Network[], assets: () => Promise<Assets>,
  authorized: (session: string, scope: ApplicationScope) => Promise<boolean>,
  settings: PhoneSettings | undefined) {
  const sessions = new Map<string, ReturnType<typeof receiver>>()
  let stopped = false
  async function handle(req: IncomingMessage, res: ServerResponse) {
    if (req.method !== 'POST' || req.headers['content-type'] !== 'application/json') return reply(res, 400)
    const data = await body(req, 2 * 1024 * 1024)
    const { action, id } = data ?? {}
    if (typeof id !== 'string' || !/^[\da-f-]{36}$/i.test(id)) return reply(res, 400)
    const session = req.headers.cookie?.split(/;\s*/).find(item => item.startsWith('rr_session='))
    const current = sessions.get(id)
    if (!session || stopped || (current && current.session !== session)) return reply(res, 403)
    if (action === 'stop') {
      current?.close()
      return reply(res, 200)
    }
    if (action === 'start') {
      const { factoryId, userId, group, limit, noteLimit, noteLimits, documents, initial } = data
      const trusted = knownPhones(data.trusted)
      const standby = data.standby === true
      if (standby && (!trusted.length || documents === undefined)) return reply(res, 400)
      if (documents !== undefined && (!validPhoneDocuments(documents) || data.continuous !== true
        || (!(standby && initial === undefined) && !documents.some(doc => doc.id === initial && doc.limit === limit)))) return reply(res, 400)
      if (!isApplicationFactory(factoryId) || typeof userId !== 'string' || ![1, 2].includes(group)
        || (noteLimit !== undefined && (!Number.isInteger(noteLimit) || noteLimit < 0 || noteLimit > 32767))
        || (noteLimits !== undefined && (!validNoteLimits(noteLimits) || noteLimit !== Math.min(noteLimits[1], noteLimits[2])))
        || !Number.isInteger(limit) || limit < (standby ? 0 : 1) || limit > photoLimit) return reply(res, 400)
      const scope = { factoryId, userId }
      if (!await authorized(session, scope)) return reply(res, 403)
      if (!settings) return reply(res, 500)
      const choices = settings.httpsOrigin ? [] : networks()
      const network = settings.httpsOrigin ? { address: '127.0.0.1', netmask: '255.0.0.0' }
        : data.address ? choices.find(n => n.address === data.address)
        : choices.find(n => n.address === data.preferredAddress) ?? choices[0]
      if (!network) return reply(res, 422)
      const page = await assets()
      if (stopped || res.destroyed || sessions.size) return reply(res, 409)
      const item = receiver({ scope, session, network, group, limit, noteLimit, noteLimits, settings, continuous: data.continuous === true,
        documents, initial, authorized: () => authorized(session, scope),
        trusted, standby }, page, () => sessions.delete(id))
      sessions.set(id, item)
      try {
        const result = await item.listen()
        if (res.destroyed) return item.close()
        return reply(res, 200, { ...result, addresses: choices.map(n => n.address) })
      } catch (error) {
        item.close()
        return reply(res, (error as NodeJS.ErrnoException).code === 'EADDRINUSE' ? 409 : 503)
      }
    }
    if (!current) return reply(res, 410)
    if (action === 'target') return reply(res, current.target(data.group, data.initial, data.documents) ? 200 : 400)
    if (action === 'forget') {
      if (typeof data.phoneId !== 'string' || !/^[\da-f-]{36}$/.test(data.phoneId)) return reply(res, 400)
      return reply(res, 200, { disconnected: current.forget(data.phoneId) })
    }
    if (action === 'reject') return reply(res, current.reject(data.batchId) ? 200 : 410)
    if (action === 'ack') {
      return reply(res, current.acknowledge(data.batchId, data.limit, data.noteLimit, data.noteLimits, data.documentId) ? 200 : 410)
    }
    if (action !== 'poll') return reply(res, 410)
    if (data.documents !== undefined && !validPhoneDocuments(data.documents)) return reply(res, 400)
    const status = current.poll(data.documents, current.enrollmentChecked ? data.rememberedId : undefined)
    if (!status) {
      current.close()
      return reply(res, 410)
    }
    // Check the current grant before persisting a new phone, and again on
    // delivery even when the operator was authorized at enrollment.
    if (status.photos || (status.enrolled && !current.enrollmentChecked)) {
      if (!await authorized(session, current.scope).catch(() => false)) {
        current.close()
        return reply(res, 403)
      }
      if (status.enrolled) current.enrollmentChecked = true
    }
    if (sessions.get(id) !== current) return reply(res, 410)
    reply(res, 200, status)
  }
  return {
    handle: (req: IncomingMessage, res: ServerResponse) => handle(req, res).catch(() => reply(res, 400)),
    close() {
      stopped = true
      for (const item of sessions.values()) item.close()
    },
  }
}

export function installPhoneRelay(server: ViteDevServer, localRequest: (req: IncomingMessage) => boolean) {
  const api = server.config.server.proxy?.['/api']
  const base = typeof api === 'string' ? api : api?.target
  const path = join(server.config.root, 'scripts/qa-phone')
  const settings = phoneSettings(loadEnv(server.config.mode, server.config.envDir, 'QA_PHONE_'))
  const library = createRequire(import.meta.url).resolve('tweetnacl/nacl-fast.min.js')
  const relay = phoneRelay(lanNetworks, async () => ({
    html: await readFile(join(path, 'index.html'), 'utf8'),
    script: await readFile(library, 'utf8') + '\n;\n' + await readFile(join(path, 'camera.js'), 'utf8'),
  }), async (session, scope) => {
    if (typeof base !== 'string') return false
    const url = new URL('/api/auth/me', base)
    if (!['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)) return false
    const response = await fetch(url, { headers: { cookie: session }, redirect: 'error', signal: AbortSignal.timeout(5000) })
    if (!response.ok) return false
    return applicationScopeFor(await response.json(), scope.factoryId)?.userId === scope.userId
  }, settings)
  server.httpServer?.once('close', relay.close)
  server.middlewares.use((req, res, next) => {
    if (req.url !== '/__local/qa-phone') return next()
    if (!localRequest(req)) return reply(res, 403)
    void relay.handle(req, res)
  })
}
