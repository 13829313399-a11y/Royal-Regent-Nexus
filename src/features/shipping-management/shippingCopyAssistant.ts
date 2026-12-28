import { downloadGeneratedDocAttachment, downloadLoadingSheet } from '@/api/shippingMail'
import assistantZip from './assets/shipping-copy-windows.zip?url'

const storageKey = 'rr.shipping.copy.v1'
const maxBytes = 64 * 1024 * 1024

export class CopyAssistantError extends Error {}

export function isLocalShippingPage() {
  return ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname)
}

function randomKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('')
}

function pairing(create = false) {
  try {
    let value = localStorage.getItem(storageKey)
    if (create && !value?.match(/^[0-9a-f]{64}$/)) {
      value = randomKey() + randomKey()
      localStorage.setItem(storageKey, value)
    }
    if (value?.match(/^[0-9a-f]{64}$/)) {
      // Separate proof of the helper and permission to publish. Neither is a login credential.
      const port = 20000 + parseInt(value.slice(0, 4), 16) % 20000
      return { port, proof: value.slice(0, 32), key: value.slice(32) }
    }
  } catch {
    throw new CopyAssistantError('请允许此网站保存本机配对信息，再下载复制助手。')
  }
  throw new CopyAssistantError('首次使用请下载并完整解压，运行 RR-Shipping-Copy.exe 后再点「复制」。')
}

export async function downloadCopyAssistant() {
  const { strToU8, zipSync, unzipSync } = await import('fflate')
  const response = await fetch(assistantZip, { credentials: 'same-origin' })
  if (!response.ok) throw new Error('复制助手下载失败，请重试。')
  const name = 'RR-Shipping-Copy.exe'
  const program = unzipSync(new Uint8Array(await response.arrayBuffer()))[name]
  if (!program || program[0] !== 77 || program[1] !== 90) throw new Error('复制助手文件不完整，请重新下载。')
  const { port, proof, key } = pairing(true)
  const settings = [window.location.origin, port, proof, key].join('\n')
  const bytes = zipSync({ [name]: program, 'copy.cfg': strToU8(settings) })
  const url = URL.createObjectURL(new Blob([new Uint8Array(bytes)], { type: 'application/zip' }))
  const link = document.createElement('a')
  link.href = url
  link.download = '船务复制助手-Windows.zip'
  try { link.click() } finally { setTimeout(() => URL.revokeObjectURL(url), 60_000) }
}

function uint32(value: number) {
  const field = new ArrayBuffer(4)
  new DataView(field).setUint32(0, value, true)
  return field
}

async function workbookBatch(
  kind: 'loading' | 'truck', factory: string, ids: string[], current: () => boolean,
) {
  const download = kind === 'loading' ? downloadLoadingSheet : downloadGeneratedDocAttachment
  const parts: BlobPart[] = [uint32(ids.length)]
  let size = 4
  for (const id of ids) {
    if (!current()) throw new Error('当前页面或账号已切换。')
    const { filename, blob } = await download(factory, id)
    const name = new TextEncoder().encode(filename)
    if (!/\.xlsx?$/i.test(filename) || name.length > 1024 || !blob?.size) {
      throw new Error('文件名或内容异常，请刷新列表后重试。')
    }
    size += 8 + name.length + blob.size
    if (size > maxBytes) throw new Error('文件合计超过 64 MB，请分批复制。')
    parts.push(uint32(name.length), name, uint32(blob.size), blob)
  }
  return new Blob(parts, { type: 'application/octet-stream' })
}

// A top-level local window also works for HTTP intranet pages where cross-origin
// fetch to loopback is unavailable. Only send bytes over an authenticated channel.
export function copyWithAssistant(
  kind: 'loading' | 'truck', factory: string, ids: string[], isCurrent: () => boolean,
): Promise<number> {
  const { port, proof, key } = pairing()
  const origin = 'http://127.0.0.1:' + port
  const opened = window.open(origin + '/shipping-copy', '_blank', 'popup,width=420,height=180')
  if (!opened) throw new CopyAssistantError('请允许本网站打开复制窗口，再点「复制」。')
  const popup = opened
  return new Promise<number>((resolve, reject) => {
    let done = false
    let publishing = false
    let channel: MessagePort | undefined
    function finish(error?: unknown) {
      if (done) return
      done = true
      clearInterval(check)
      clearTimeout(timeout)
      window.removeEventListener('message', ready)
      if (channel) {
        channel.postMessage({ close: true })
        channel.close()
      } else if (!popup.closed) popup.close()
      if (error) reject(error)
      else resolve(ids.length)
    }
    const current = () => !done && isCurrent() && !popup.closed
    function interrupted() {
      finish(publishing
        ? new Error('未收到助手确认，请核对剪贴板后再重试。')
        : new CopyAssistantError('复制窗口已关闭，请重试。'))
    }
    const check = setInterval(() => {
      if (!current()) interrupted()
    }, 300)
    let timeout = setTimeout(() => finish(new CopyAssistantError('未连接到本机复制助手，请启动助手后重试。')), 5000)
    function ready(event: MessageEvent) {
      if (event.origin !== origin || event.source !== popup || channel || !current()) return
      if (event.data?.type !== 'rr-copy-ready' || event.data.proof !== proof || event.ports.length !== 1) return
      const connection = event.ports[0]!
      channel = connection
      clearTimeout(timeout)
      timeout = setTimeout(() => finish(new Error('复制超时，请减少文件数量后重试。')), 180_000)
      connection.onmessage = ({ data }) => {
        if (publishing && data?.copied === ids.length) finish()
        else finish(new Error('本机未确认整批文件写入，请检查磁盘空间和剪贴板后重试。'))
      }
      void workbookBatch(kind, factory, ids, current).then(batch => {
        if (!current()) return interrupted()
        publishing = true
        clearTimeout(timeout)
        timeout = setTimeout(interrupted, 30_000)
        connection.postMessage({ key, batch })
      }).catch(finish)
    }
    window.addEventListener('message', ready)
  })
}
