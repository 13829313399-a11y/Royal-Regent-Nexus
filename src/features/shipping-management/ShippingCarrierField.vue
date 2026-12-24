<script setup lang="ts">
import { onDeactivated, onScopeDispose, ref, useId, watch } from 'vue'
import { getActivePinia } from 'pinia'
import { listShippingMailCarriers } from '@/api/shippingMail'
import { useAuthStore } from '@/stores/auth'
import { factoryNameKey } from './factoryAttribution'
import ShippingOptionMenu from './ShippingOptionMenu.vue'

const props = defineProps<{ factoryId: string; inputId?: string }>()
const value = defineModel<string>({ default: '' })
const fallbackId = useId()
const pinia = getActivePinia()
const auth = pinia ? useAuthStore(pinia) : undefined
const carriers = ref<string[]>([])
const notice = ref('')
let request = 0

function reset() {
  request++
  carriers.value = []
  notice.value = ''
}

watch([() => props.factoryId, () => auth?.currentUser?.id], reset, { flush: 'sync' })
onDeactivated(reset)
onScopeDispose(reset)

// Refresh on open so new inbox arrivals are available without reopening the draft.
async function refresh() {
  const revision = ++request
  carriers.value = []
  notice.value = '正在读取本厂邮件中的运输公司…'
  try {
    const names = await listShippingMailCarriers(props.factoryId)
    if (revision !== request) return
    carriers.value = names
    notice.value = ''
  } catch {
    if (revision === request) notice.value = '暂时无法读取邮件中的运输公司，可手填或重新打开下拉框。'
  }
}
</script>

<template>
  <div class="relative min-w-0 self-start text-[11px] text-slate-500">
    <label class="block" :for="inputId ?? fallbackId">运输公司
      <input :id="inputId ?? fallbackId" v-model="value" type="text" aria-label="运输公司" :title="value || undefined"
        autocomplete="off" placeholder="可手填运输公司"
        class="mt-1 block h-9 w-full min-w-0 rounded-lg border border-emerald-100 bg-white pl-2 pr-10 text-[12px] text-emerald-950 focus-visible:outline-2 focus-visible:outline-emerald-500">
    </label>
    <div class="absolute right-0 bottom-0 h-9 w-8">
      <ShippingOptionMenu v-model="value" :factory-id="factoryId" kind="carrier" label="运输公司"
        :options="carriers" :option-key="factoryNameKey" :notice="notice" @open="refresh" />
    </div>
  </div>
</template>
