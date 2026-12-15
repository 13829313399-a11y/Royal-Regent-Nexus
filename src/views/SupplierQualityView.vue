<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage, http } from '@/lib/http'
import { canChangeFactory, registerFactoryChangeGuard } from '@/lib/factoryChangeGuard'
import { factoryContexts, type FactoryContextId, productionFactoryContextIds } from '@/data/enterpriseMock'
import { useFactorySwitch } from '@/components/aurora/switchFactory'

const app = useAppStore()
const auth = useAuthStore()
const route = useRoute()
const selectFactory = useFactorySwitch()
function changeFactory(event: Event) {
  const select = event.currentTarget as HTMLSelectElement
  const requested = select.value as FactoryContextId
  // A native select changes before the route guard decides. Display only confirmed context.
  select.value = app.activeFactoryId
  selectFactory(requested)
}
// Decide on navigation only: a keyboard or a rotation must not replace the open form.
const mobile = computed(() => route.params.client === 'mobile' || (route.query.view !== 'board'
  && !!window.matchMedia?.('(max-width: 767px), (pointer: coarse) and (max-height: 600px)').matches))
const choices = ref<FactoryContextId[]>([])
const selected = ref<FactoryContextId | null>(null)
const choiceStatus = ref('')
const workspaceFactory = computed(() => mobile.value ? selected.value : app.activeFactoryId)
const mobileChoices = computed(() => factoryContexts.filter(f => choices.value.includes(f.id)))
const boardChoices = computed(() => factoryContexts.filter(f => productionFactoryContextIds.some(id => id === f.id)
  && auth.can('qc_inspection:read', f.id, 'qc')))
const viewer = computed(() => [
  auth.currentUser?.id, auth.authorizationVersion, auth.authzMode,
  auth.currentUser?.identity?.employment_epoch, auth.currentUser?.identity?.effective_context_key,
].join(':'))
function chooseMobileFactory(event: Event) {
  const input = event.currentTarget as HTMLSelectElement
  const factory = input.value as FactoryContextId
  input.value = selected.value ?? ''
  if (!choices.value.includes(factory)) return
  if (route.query.factory !== undefined) {
    selectFactory(factory)
  } else if (canChangeFactory()) {
    selected.value = factory
  }
}
// A fixed launch must not silently inherit the previous department's selection.
watch([mobile, () => route.query.factory, viewer], async (_, __, cleanup) => {
  let active = true
  cleanup(() => { active = false })
  selected.value = null
  choices.value = []
  if (!mobile.value || !auth.currentUser) return
  choiceStatus.value = '正在核对评分权限…'
  try {
    const { data } = await http.get<{ factories: FactoryContextId[] }>('/supplier-quality/mobile-factories')
    if (!active) return
    choices.value = data.factories
    const explicit = route.query.factory
    const initial = explicit === undefined && data.factories.length === 1
      ? data.factories[0] : data.factories.find(id => id === explicit)
    selected.value = initial ?? null
    choiceStatus.value = !data.factories.length ? '当前账号没有厂区的手机评分权限。'
      : explicit !== undefined && !initial ? '此链接的厂区未获评分授权，请选择有权限的厂区。'
      : '请选择本次评分的厂区。'
  } catch (error) {
    if (active) choiceStatus.value = getApiErrorMessage(error)
  }
}, { immediate: true, flush: 'sync' })
watch(mobile, (enabled, _, cleanup) => {
  if (!enabled) return
  const viewport = document.querySelector<HTMLMetaElement>('meta[name="viewport"]')
  const originalViewport = viewport?.content
  if (viewport) viewport.content = 'width=device-width,initial-scale=1,viewport-fit=cover,interactive-widget=resizes-content'
  const manifest = document.createElement('link')
  manifest.rel = 'manifest'
  manifest.href = '/iqc-entry/manifest.webmanifest'
  const icon = document.createElement('link')
  icon.rel = 'apple-touch-icon'
  icon.href = '/iqc-entry/apple-touch-icon.png'
  const shortcut = document.createElement('link')
  shortcut.rel = 'icon'
  shortcut.type = 'image/png'
  shortcut.href = '/iqc-entry/icon-192.png'
  const title = document.createElement('meta')
  title.name = 'apple-mobile-web-app-title'
  title.content = 'IQC 验货'
  document.head.append(manifest, icon, shortcut, title)
  cleanup(() => {
    manifest.remove(); icon.remove(); shortcut.remove(); title.remove()
    if (viewport && originalViewport !== undefined) viewport.content = originalViewport
  })
}, { immediate: true })
const url = ref('')
const status = ref('')
const frame = ref<HTMLIFrameElement>()
const operatorName = computed(() => auth.currentUser?.display_name || auth.currentUser?.username || '')
// Each same-origin document (including the separately loaded archive) has its
// own header. Keep the identity in that header, out of URLs and local drafts.
function bindWorkspaceHeader(event: Event) {
  const el = event.currentTarget as HTMLIFrameElement
  const doc = el.contentDocument
  const factory = workspaceFactory.value
  if (!doc || el !== frame.value || !factory || !auth.currentUser) return
  const site = factoryContexts.find(f => f.id === factory)?.name
  if (!site || !doc.location.pathname.startsWith(`/api/supplier-quality/${factory}/`)) return
  const label = `${site} · ${operatorName.value}`
  for (const node of doc.querySelectorAll<HTMLElement>('[data-iqc-scope]')) {
    node.textContent = label
    node.title = label
  }
  const select = doc.querySelector<HTMLSelectElement>('[data-iqc-switch]')
  if (mobile.value && select && mobileChoices.value.length > 1) {
    select.replaceChildren(...mobileChoices.value.map(f => new Option(f.name, f.id, false, f.id === factory)))
    select.onchange = chooseMobileFactory
    select.hidden = false
    const name = doc.querySelector<HTMLElement>('#home [data-iqc-scope]')
    if (name) name.textContent = operatorName.value
  }
  const back = doc.querySelector<HTMLAnchorElement>('[data-iqc-return]')
  if (back && !mobile.value) {
    back.href = `/modules/qc?factory=${encodeURIComponent(factory)}`
    back.hidden = false
  }
}
function workspacePath(factory: string) {
  const home = mobile.value ? 'mobile/' : 'web/'
  const { supplier, record } = route.query
  if (route.query.factory !== factory) return home
  if (record !== undefined && (typeof record !== 'string' || !/^[a-zA-Z0-9_-]{1,100}$/.test(record))) return home
  if (!mobile.value && record) return `web/?view=arrival&id=${record}`
  if (typeof supplier !== 'string' || !/^[1-9]\d{0,17}$/.test(supplier)) return home
  return mobile.value ? `mobile/records.html#${supplier}${record ? `/${record}` : ''}`
    : `web/?view=supplier&id=${supplier}`
}
const unregister = registerFactoryChangeGuard(() => {
  const child = frame.value?.contentWindow as (Window & { iqcCanLeave?: () => boolean }) | null
  return child?.iqcCanLeave?.() ?? true
})
onBeforeUnmount(unregister)
watch([workspaceFactory, viewer, mobile, () => route.query.supplier, () => route.query.record], async (_, __, cleanup) => {
  let active = true
  cleanup(() => { active = false })
  url.value = ''
  const factory = workspaceFactory.value
  if (route.name !== 'supplier-quality' || !auth.currentUser || !factory) return
  if (!productionFactoryContextIds.some(id => id === factory)) {
    status.value = '请使用厂区选择器选择一个生产厂区。'
    return
  }
  if (!mobile.value && !auth.can('qc_inspection:read', factory, 'qc')) {
    status.value = '当前账号无权使用该厂区的供应商质量工作区。'
    return
  }
  status.value = '正在读取本厂档案…'
  try {
    const { data } = await http.get<{ base: string }>(`/supplier-quality/${factory}/entry`)
    if (active) url.value = data.base + workspacePath(factory)
  } catch (error) {
    if (active) status.value = getApiErrorMessage(error)
  }
}, { immediate: true, flush: 'sync' })
</script>

<template>
  <iframe v-if="url" ref="frame" :key="url" :src="url" :title="mobile ? '手机来料登记' : '供应商看板'"
    allow="web-share; clipboard-write" class="iqc-workspace" @load="bindWorkspaceHeader" />
  <section v-else aria-label="供应商质量管理" class="iqc-entry">
    <h1>{{ mobile ? 'IQC · 来料验货' : '供应商质量看板' }}</h1>
    <p v-if="operatorName" class="iqc-operator">{{ operatorName }}</p>
    <p role="status">{{ mobile && !selected ? choiceStatus : status }}</p>
    <label v-if="mobile && !selected && mobileChoices.length" class="flex items-center gap-2">评分厂区
      <select class="rounded border px-2 py-1" value="" @change="chooseMobileFactory">
        <option disabled value="">请选择厂区</option>
        <option v-for="factory in mobileChoices" :key="factory.id" :value="factory.id">{{ factory.name }}</option>
      </select>
    </label>
    <label v-if="!mobile && boardChoices.length && !boardChoices.some(f => f.id === workspaceFactory)"
      class="flex items-center gap-2">当前厂区
      <select class="rounded border px-2 py-1" value="" @change="changeFactory">
        <option disabled value="">请选择厂区</option>
        <option v-for="factory in boardChoices" :key="factory.id" :value="factory.id">{{ factory.name }}</option>
      </select>
    </label>
  </section>
</template>

<style scoped>
.iqc-entry { max-width: 26rem; margin: 0 auto; padding: max(12dvh, 3rem) 1.5rem; color: #202124; }
.iqc-entry h1 { font-size: 1.625rem; font-weight: 700; }
.iqc-operator { color: #5e6066; margin: 6px 0 28px; overflow-wrap: anywhere; }
.iqc-entry label { display: grid; margin-top: 20px; font-weight: 600; }
.iqc-entry select { min-height: 48px; padding: 0 12px; background: white; border: 1px solid #c8c9ce; border-radius: 12px; font-size: 16px; }
.iqc-workspace { position: fixed; inset: 0; display: block; width: 100%; height: 100%; height: 100dvh; border: 0; background: white; }
</style>
