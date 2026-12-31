<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { Camera, CheckCircle2, Smartphone } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type { ApplicationScope } from './factory'
import { knownPhones, type KnownPhone } from './phoneDevices'
import { phonePaused, phonePreference, rememberedPhones } from './phonePreference'
import type { PhoneDocument } from './phoneDocuments'
import { readTransportPhoto, validGroupedUpload, validPhoneDetails, validTransportPhotos, type NoteLimits, type PhotoNotes, type TransportPhoto } from './transportPhotos'

const props = defineProps<{ scope: ApplicationScope; group: number; limit: number; number: string; noteLimits?: NoteLimits
  documents?: PhoneDocument[]; initial?: string; standby?: boolean; background?: boolean }>()
const emit = defineEmits<{ back: []; camera: []; receive: [photos: TransportPhoto[], notes: PhotoNotes, documentId?: string]
  paired: [value: boolean]; waiting: [value: boolean]; pause: []; review: []; ended: [message: string] }>()
const received = ref(false)
const link = ref<{ url: string; code: string; expires: number; addresses: string[] }>()
const address = computed(() => link.value && new URL(link.value.url).hostname)
const secure = computed(() => link.value?.url.startsWith('https://'))
// Only public keys and random lookup IDs are stored for this operator and factory.
const preference = phonePreference(props.scope)
const trusted = ref<KnownPhone[]>([])
const connectedId = ref('')
const phoneLabel = (id: string) => '手机 ' + id.slice(0, 8).toUpperCase()
const storageProblem = ref('')
const confirming = ref('')
const loadPhones = () => rememberedPhones(props.scope)
let rememberedId: string | undefined
let targetPending = false
function preferredAddress() {
  try { return localStorage.getItem(preference + ':address') || undefined } catch { return undefined }
}

function savePhones(phones: KnownPhone[]) {
  try {
    if (phones.length) localStorage.setItem(preference, JSON.stringify(phones))
    else localStorage.removeItem(preference)
    trusted.value = phones
    storageProblem.value = ''
    return true
  } catch {
    storageProblem.value = '无法更新配对记录，请检查电脑浏览器的存储权限。'
    return false
  }
}
const paired = ref(false)
const error = ref('')
const seconds = ref(0)
const countdown = computed(() => Math.floor(seconds.value / 60) + ':' + String(seconds.value % 60).padStart(2, '0'))
let active = ''
let timer: ReturnType<typeof setTimeout> | undefined
let clock: ReturnType<typeof setInterval> | undefined

let lastCatalog: PhoneDocument[] | undefined
const initialDocument = computed(() => props.documents?.find(doc => doc.id === props.initial && doc.limit)
  ?? props.documents?.find(doc => doc.limit))
class LeaseExpired extends Error {}
async function send(id: string, action: 'start' | 'poll' | 'stop' | 'forget' | 'ack' | 'reject' | 'target',
  options: { address?: string; phoneId?: string; batchId?: string; document?: PhoneDocument; standby?: boolean } = {}) {
  const doc = action !== 'start' ? options.document : options.standby
    ? props.documents?.find(item => item.id === props.initial && item.limit) : initialDocument.value
  const noteLimits = doc?.noteLimits ?? props.noteLimits
  const capacity = { limit: doc?.limit ?? props.limit, noteLimits, noteLimit: noteLimits && Math.min(noteLimits[1], noteLimits[2]) }
  const documents = props.documents
  const extra = action === 'start'
    ? { ...props.scope, ...capacity, group: props.group, continuous: true,
        documents, initial: doc?.id, standby: options.standby,
        address: options.address, preferredAddress: documents && preferredAddress(), trusted: trusted.value.length ? trusted.value : undefined }
    : action === 'target' ? { documents, initial: props.initial, group: props.group }
    : action === 'poll' ? { documents: documents === lastCatalog ? undefined : documents, rememberedId }
    : action === 'reject' ? { batchId: options.batchId }
    : action === 'ack' ? { batchId: options.batchId, documentId: options.document?.id, ...capacity }
    : { phoneId: options.phoneId }
  const request = () => fetch('/__local/qa-phone', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id, action, ...extra }),
    keepalive: action === 'stop', signal: AbortSignal.timeout(12_000),
  })
  let res = await request()
  // During a group switch the previous listener may still be shutting down.
  // Retry only a rejected start, never a delivery, a denial or an ambiguous timeout.
  if (action === 'start' && [400, 409, 503].includes(res.status)) {
    await new Promise(resolve => setTimeout(resolve, 500))
    if (id !== active) throw new Error('已取消连接')
    res = await request()
  }
  if (res.status === 403) throw new Error('当前登录或厂区权限已失效，请重新登录后再试。')
  if (res.status === 409) throw new Error('手机传图端口正在使用中，请先关闭其他拍照窗口再重试。')
  if (res.status === 500) throw new Error('手机传图地址或端口配置有误，请检查本机 QA 手机传图配置。')
  if (res.status === 410) {
    if (action === 'poll' && props.documents && trusted.value.length && !phonePaused(props.scope)) throw new LeaseExpired()
    throw new Error('连接已过期或配对失败次数过多，请重新配对。')
  }
  if (res.status === 422) throw new Error('没有找到可用的局域网地址，请将电脑接入与手机相同的网络。')
  if (!res.ok || !res.headers.get('content-type')?.includes('application/json')) throw new Error('无法连接本机传图服务，请重试或使用本机相机。')
  if (id === active && (action === 'start' || action === 'poll')) lastCatalog = documents
  return res.json()
}

function stop() {
  clearTimeout(timer)
  clearInterval(clock)
  const closing = active ? send(active, 'stop').catch(() => {}) : undefined
  active = ''
  return closing
}

function fail(id: string, cause: unknown) {
  if (active !== id) return
  stop()
  error.value = cause instanceof Error && cause.constructor === Error ? cause.message : '连接中断，请重新配对。'
  emit('ended', error.value)
}

async function poll(id: string, retryLease = true) {
  try {
    const result = await send(id, 'poll')
    if (active !== id) return
    // A response that was already in flight at revocation must not deliver
    // a removed phone's photos or restore its trust.
    if (result.phoneId && !result.enrolled && !trusted.value.some(phone => phone.id === result.phoneId)) {
      switchPhone()
      return
    }
    paired.value = result.paired
    if (link.value && result.expires !== undefined) {
      link.value.expires = result.expires
      if (!result.expires) link.value.code = ''
    }
    emit('paired', result.paired)
    emit('waiting', !!props.documents && !result.paired && !!trusted.value.length)
    connectedId.value = result.phoneId ?? ''
    if (result.enrolled && !trusted.value.some(phone => phone.id === result.enrolled.id)) {
      const [phone] = knownPhones(result.enrolled)
      if (phone && savePhones([...trusted.value, phone])) rememberedId = phone.id
    }
    if (result.photos) {
      const photos = result.photos
      const lookup = () => props.documents?.find(item => item.id === result.documentId)
      const doc = lookup()
      const reject = async () => {
        await send(id, 'reject', { batchId: result.batchId })
        if (active === id) timer = setTimeout(() => void poll(id), 500)
      }
      if (props.documents && (!doc || !result.batchId || !result.notes || photos.length > doc.limit
        || !validGroupedUpload(photos, result.notes, doc.noteLimits))) return await reject()
      const limit = doc?.limit ?? props.limit
      if (!validTransportPhotos(photos) || !photos.length || photos.length > limit) throw new Error('照片数量或格式不符，请重新拍摄。')
      const limits = doc?.noteLimits ?? props.noteLimits ?? { 1: 0, 2: 0 }
      let notes: PhotoNotes
      let legacyGroup: 1 | 2 | undefined
      if (result.notes !== undefined) {
        if (!validGroupedUpload(photos, result.notes, limits)) throw new Error('照片组别或备注无效，请重新发送。')
        notes = result.notes
      } else {
        const details = result.details === undefined ? { group: props.group, note: '' } : result.details
        if (!validPhoneDetails(details, Math.min(limits[1], limits[2]))) throw new Error('照片组别或备注无效，请重新发送。')
        legacyGroup = details.group
        notes = { [details.group]: details.note }
      }
      // Decode and re-encode incoming files the same way as the local file picker.
      const decoded: TransportPhoto[] = []
      for (const photo of photos) {
        const bytes = Uint8Array.from(atob(photo.src.slice(photo.src.indexOf(',') + 1)), c => c.charCodeAt(0))
        const image = await readTransportPhoto(new File([bytes], 'product.jpg', { type: 'image/jpeg' }))
        decoded.push({ ...image, group: legacyGroup ?? photo.group, ...(photo.caption && { caption: photo.caption }) })
        if (active !== id) return
      }
      if (doc && lookup() !== doc) return await reject()
      const remaining = limit - decoded.length
      emit('receive', decoded, notes, doc?.id)
      if (!result.batchId) return leave()
      received.value = true
      // Use the parent's actual remaining capacity, including note prefixes.
      await nextTick()
      if (active !== id) return
      const updated = lookup()
      if (doc && updated?.limit !== remaining) return await reject()
      if (!doc && props.limit !== remaining) throw new Error('文档容量已变化，请返回核对照片。')
      await send(id, 'ack', { batchId: result.batchId, document: updated })
      if (active !== id) return
      if (!remaining && !doc) return leave()
    }
    timer = setTimeout(() => void poll(id), 1500)
  } catch (cause) {
    // After sleep the desktop may have missed its lease. Re-authorize once,
    // without opening PIN pairing or replaying any photo delivery.
    if (cause instanceof LeaseExpired && active === id && retryLease) return start(undefined, true, false)
    fail(id, cause)
  }
}

async function chooseTarget() {
  if (!props.documents || !props.initial) return
  if (!link.value) { targetPending = true; return }
  const id = active
  targetPending = false
  try { await send(id, 'target') }
  catch (cause) { fail(id, cause) }
}
defineExpose({ chooseTarget })

async function start(address?: string, standby = false, retryLease = true) {
  const closing = stop()
  rememberedId = undefined
  trusted.value = loadPhones()
  confirming.value = ''
  connectedId.value = ''
  error.value = ''
  link.value = undefined
  paired.value = false
  // A manually paired receiver can be the only reason the parent is mounted
  // after the dialog closes. Keep it mounted through the asynchronous rebind.
  if (standby && closing && trusted.value.length) emit('waiting', true)
  emit('paired', false)
  const id = active = crypto.randomUUID()
  try {
    if (closing) await closing
    if (id !== active) return
    if (standby ? !trusted.value.length || phonePaused(props.scope) : props.documents && !initialDocument.value) return leave()
    const info = await send(id, 'start', { address, standby })
    if (id !== active) {
      void send(id, 'stop').catch(() => {})
      return
    }
    link.value = info
    if (props.documents && !secure.value && info.addresses?.length > 1) {
      try { localStorage.setItem(preference + ':address', new URL(info.url).hostname) } catch { /* Use the first available LAN address. */ }
    }
    if (targetPending) await chooseTarget()
    if (id !== active) return
    emit('waiting', !!props.documents && !!trusted.value.length)
    const tick = () => {
      seconds.value = Math.max(0, Math.ceil(((link.value?.expires ?? info.expires) - Date.now()) / 1000))
      if (!seconds.value && !props.documents) fail(id, new Error('连接已过期，请重新配对。'))
    }
    clock = setInterval(tick, 1000)
    tick()
    if (id === active) void poll(id, retryLease)
  } catch (cause) {
    fail(id, cause)
  }
}
function switchPhone() {
  void start(secure.value ? undefined : address.value)
}
async function forget(phoneId: string) {
  if (!savePhones(trusted.value.filter(phone => phone.id !== phoneId))) return
  if (rememberedId === phoneId) rememberedId = undefined
  confirming.value = ''
  if (connectedId.value === phoneId) return switchPhone()
  const id = active
  try {
    const result = await send(id, 'forget', { phoneId })
    if (active === id && result.disconnected) {
      if (!trusted.value.length) leave()
      else switchPhone()
    }
  } catch (cause) {
    fail(id, cause)
  }
}
function syncPhone(event: StorageEvent) {
  if (event.key !== null && event.key !== preference) return
  const latest = loadPhones()
  if (JSON.stringify(trusted.value) === JSON.stringify(latest)) return
  trusted.value = latest
  confirming.value = ''
  if (active) fail(active, new Error('手机配对记录已在其他窗口更改。连接已断开，请重新连接。'))
}
function leave() {
  stop()
  emit('back')
}
onMounted(() => {
  window.addEventListener('pagehide', leave)
  window.addEventListener('storage', syncPhone)
  void start(undefined, props.standby)
})
onBeforeUnmount(() => {
  window.removeEventListener('pagehide', leave)
  window.removeEventListener('storage', syncPhone)
  stop()
})
</script>

<template>
  <section v-if="!background" class="min-h-0 space-y-4 overflow-auto p-4 text-sm sm:p-6" aria-label="手机拍照配对">
    <div class="flex flex-wrap items-center gap-2 text-slate-600">
      <Smartphone class="size-4 text-blue-700" aria-hidden="true" />
      <template v-if="documents && !initial">请在手机上选择文档</template>
      <template v-else>
        产品报告编号 <strong class="wrap-anywhere text-slate-900">{{ number }}</strong>
        <span class="ml-auto">可接收 {{ limit }} 张</span>
      </template>
    </div>
    <p v-if="error" role="alert" class="rounded-lg bg-red-50 p-4 text-red-800">{{ error }}</p>
    <template v-else-if="link">
      <div class="rounded-xl border border-blue-100 bg-blue-50 p-4 sm:px-6">
        <div class="flex flex-wrap items-center justify-between gap-1 text-blue-800">
          <strong role="status" class="flex items-center gap-1.5">
            <CheckCircle2 v-if="paired" class="size-4" aria-hidden="true" />
            {{ paired ? '手机已连接，等待发送照片' : trusted.length ? '等待手机连接' : '等待手机配对' }}
          </strong>
          <span v-if="link.expires" class="text-xs tabular-nums">{{ paired && documents ? '空闲断开倒计时' : '剩余' }} {{ countdown }}</span>
          <span v-else class="text-xs">仅限已记住的手机</span>
        </div>
        <div v-if="!paired" class="mt-4 grid items-end gap-3 sm:grid-cols-[1fr_auto]">
          <div>
            <label v-if="link.addresses.length > 1" class="mb-2 flex items-center gap-2 text-xs">
              电脑网络
              <select class="rounded border border-blue-200 bg-white p-1" :value="address"
                @change="start(($event.target as HTMLSelectElement).value, !link.code)">
                <option v-for="ip in link.addresses" :key="ip">{{ ip }}</option>
              </select>
            </label>
            <p class="text-xs text-slate-600">手机浏览器网址</p>
            <strong class="block select-all font-mono text-lg leading-9 wrap-anywhere sm:text-xl">{{ link.url }}</strong>
          </div>
          <div v-if="link.code">
            <p class="text-xs text-slate-600">{{ trusted.length ? '新手机配对码' : '配对码' }}</p>
            <strong class="block select-all font-mono text-3xl leading-9 tracking-widest text-blue-800">{{ link.code }}</strong>
          </div>
          <Button v-else type="button" variant="outline" :disabled="!initialDocument" @click="switchPhone">新手机配对</Button>
        </div>
      </div>
      <div class="space-y-1 leading-6 text-slate-700">
        <p v-if="!paired && trusted.length">已记住的手机用原浏览器打开或刷新网址，无需再输入配对码。新手机首次配对后也会记住，其他手机不受影响。</p>
        <p v-else-if="!paired">用手机浏览器打开并收藏上方网址。首次输入配对码，勾选「记住这部手机」，下次即可自动连接。</p>
        <p v-else>一次接收一部手机的照片。切换手机会断开当前连接，保留已记住的手机。</p>
        <p v-if="documents">手机可选择本厂区的运输报告。空闲 30 分钟后断开，已记住的手机可重新打开网址自动连接。离开申请单或点击「停止接收」将关闭网址。</p>
        <p v-else>保持此窗口打开。手机可以一次发送两组照片和各组备注。拍完后在电脑点「完成拍照，核对照片」，核对后再保存。</p>
      </div>
      <p class="text-xs leading-5 text-slate-500">{{ secure ? '已配置跨网 HTTPS 入口。请使用公司指定的拍照网址。' : '当前仅限同一可信局域网，使用 HTTP 明文传输。电脑网址变化后需重新配对。' }}</p>
    </template>
    <p v-else role="status" class="rounded-lg bg-slate-50 p-4">正在准备手机连接…</p>
    <slot v-if="received" />
    <div v-if="trusted.length && link && !error" class="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
      <p class="mb-1">当前账号在本厂区已记住 {{ trusted.length }} 部手机</p>
      <ul class="max-h-36 divide-y divide-slate-200 overflow-auto">
        <li v-for="phone in trusted" :key="phone.id" class="flex flex-wrap items-center gap-2 py-1">
          <strong class="font-mono text-sm text-slate-900">{{ phoneLabel(phone.id) }}</strong>
          <span v-if="phone.id === connectedId" class="text-teal-700">当前连接</span>
          <template v-if="confirming === phone.id">
            <span class="mr-auto">{{ phone.id === connectedId ? '将断开此手机，下次需重新配对。' : '仅此手机下次需重新配对。' }}</span>
            <Button type="button" size="sm" variant="outline" @click="confirming = ''">保留</Button>
            <Button type="button" size="sm" variant="destructive" @click="forget(phone.id)">确认取消记住</Button>
          </template>
          <Button v-else type="button" size="sm" variant="ghost" class="ml-auto" :aria-label="'取消记住' + phoneLabel(phone.id)"
            @click="confirming = phone.id">取消记住</Button>
        </li>
      </ul>
    </div>
    <p v-if="storageProblem" role="alert" class="text-sm text-red-700">{{ storageProblem }}</p>
    <div class="flex flex-wrap items-center justify-end gap-2">
      <Button type="button" variant="outline" class="mr-auto" :disabled="!limit" @click="stop(); emit('camera')"><Camera aria-hidden="true" />用本机相机</Button>
      <Button v-if="error || paired" type="button" variant="outline" :disabled="documents ? !initialDocument : !limit" @click="switchPhone">{{ error ? '重新配对' : '切换手机' }}</Button>
      <Button v-if="documents && (paired || trusted.length) && !error" type="button" variant="outline" @click="emit('pause')">停止接收</Button>
      <Button type="button" :variant="received ? 'default' : 'outline'" @click="documents && (paired || trusted.length) && !error ? emit('review') : leave()">{{ received ? '完成拍照，核对照片' : '返回' }}</Button>
    </div>
  </section>
</template>
