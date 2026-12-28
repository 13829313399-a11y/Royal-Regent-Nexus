<script setup lang="ts">
import { computed, useId } from 'vue'
import ShippingOptionMenu from './ShippingOptionMenu.vue'
import ShippingAddressToggle from './ShippingAddressToggle.vue'
import ShippingAddressInput from './ShippingAddressInput.vue'

defineProps<{ factoryId: string; compact?: boolean }>()
const detail = defineModel<string>('detail')
const detailed = defineModel<boolean>('detailed', { default: false })
const showDetail = computed(() => detailed.value && detail.value !== undefined)
const inputId = useId()
const port = defineModel<string>({ default: '' })
const defaultPorts = ['盐田', '蛇口']
const maxPortLength = 64
</script>

<template>
  <div class="relative min-w-0 self-start @container/port">
    <label :for="inputId" class="block text-[11px] text-slate-500">
      <span class="flex min-h-4 items-center gap-1" :class="{ 'text-[9px] font-medium text-slate-400': compact }">
        出港口
        <span class="hidden rounded bg-slate-100 px-1 py-0.5 text-[8px] text-slate-500 @min-[176px]/port:inline">邮件识别/手填</span>
      </span>
      <input
        v-if="!showDetail"
        :id="inputId"
        v-model.trim="port"
        autocomplete="off"
        type="text"
        aria-label="出港口"
        placeholder="可手填或选择"
        :maxlength="maxPortLength"
        :title="port || undefined"
        class="block w-full rounded-lg border border-emerald-100 bg-white pl-2 pr-9 text-emerald-950 placeholder:text-slate-400 focus-visible:outline-2 focus-visible:outline-emerald-500"
        :class="compact ? 'mt-0.5 h-8 text-[11px]' : 'mt-1 h-9 text-[12px]'"
      >
    </label>
    <ShippingAddressInput v-if="showDetail" v-model="detail" :input-id="inputId" label="出港口详细地址"
      :factory-id="factoryId" :short-port="port" :compact="compact" :class="compact ? 'mt-0.5' : 'mt-1'" />
    <ShippingAddressToggle v-if="detail !== undefined" v-model="detailed" :detail="detail" class="absolute right-0 top-0" />
    <div v-if="!showDetail" class="absolute bottom-0 right-0 w-8" :class="compact ? 'h-8' : 'h-9'">
      <ShippingOptionMenu v-model="port" :factory-id="factoryId" kind="originPort" label="出港口"
        :options="defaultPorts" :max-length="maxPortLength" show-delete-all />
    </div>
  </div>
</template>
