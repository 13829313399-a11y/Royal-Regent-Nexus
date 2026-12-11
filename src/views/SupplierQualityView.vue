<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage, http } from '@/lib/http'
import { registerFactoryChangeGuard } from '@/lib/factoryChangeGuard'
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
const mobile = computed(() => route.params.client === 'mobile')
const url = ref('')
const status = ref('')
const frame = ref<HTMLIFrameElement>()
const unregister = registerFactoryChangeGuard(() => {
  const child = frame.value?.contentWindow as (Window & { iqcCanLeave?: () => boolean }) | null
  return child?.iqcCanLeave?.() ?? true
})
onBeforeUnmount(unregister)
watch([() => app.activeFactoryId, () => auth.currentUser?.id, () => auth.authorizationVersion, mobile], async (_, __, cleanup) => {
  let active = true
  cleanup(() => { active = false })
  url.value = ''
  const factory = app.activeFactoryId
  if (!productionFactoryContextIds.some(id => id === factory)) {
    status.value = '请使用厂区选择器选择一个生产厂区。'
    return
  }
  const permissions = mobile.value ? ['read', 'order_write', 'result_write'] : ['read']
  if (!permissions.every(p => auth.can(`qc_inspection:${p}`, factory, 'qc'))) {
    status.value = '当前账号无权使用该厂区的供应商质量工作区。'
    return
  }
  status.value = '正在读取本厂档案…'
  try {
    const { data } = await http.get<{ base: string }>(`/supplier-quality/${factory}/entry`)
    if (active) url.value = data.base + (mobile.value ? 'mobile/' : 'web/')
  } catch (error) {
    if (active) status.value = getApiErrorMessage(error)
  }
}, { immediate: true, flush: 'sync' })
</script>

<template>
  <section aria-label="供应商质量管理" class="space-y-2">
    <header class="flex flex-wrap items-center justify-between gap-2">
      <h1 class="text-lg font-semibold">供应商质量管理 <small lang="en" class="text-muted-foreground">Supplier Quality Management</small></h1>
      <label class="flex items-center gap-2 text-sm xl:hidden">当前厂区
        <select class="rounded border px-2 py-1" :value="app.activeFactoryId"
          @change="changeFactory">
          <option v-for="factory in factoryContexts" :key="factory.id" :value="factory.id">{{ factory.name }}</option>
        </select>
      </label>
      <RouterLink :to="{ path: mobile ? '/supplier-quality' : '/supplier-quality/mobile', query: { factory: app.activeFactoryId } }">
        {{ mobile ? '供应商看板' : '手机来料登记' }}
      </RouterLink>
    </header>
    <iframe v-if="url" ref="frame" :key="url" :src="url" :title="mobile ? '手机来料登记' : '供应商看板'" allow="web-share; clipboard-write" class="w-full border-0" style="height: max(68dvh, calc(100dvh - 10rem))" />
    <p v-else role="status">{{ status }}</p>
  </section>
</template>
