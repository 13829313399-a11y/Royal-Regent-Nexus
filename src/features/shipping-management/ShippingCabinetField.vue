<script setup lang="ts">
import { useId } from 'vue'
import ShippingOptionMenu from './ShippingOptionMenu.vue'

const labels = { containerNo: '柜号', consolidation: '拼柜', warehouseManager: '仓库负责人' }
defineProps<{ factoryId: string; kind: keyof typeof labels }>()
const value = defineModel<string>()
const inputId = useId()
</script>

<template>
  <div class="min-w-0 text-[11px] text-slate-500">
    <label :for="inputId" :class="{ 'text-red-600': kind === 'consolidation' }">{{ labels[kind] }}</label>
    <div class="relative mt-1">
      <input :id="inputId" v-model="value" type="text" autocomplete="off" :title="value || undefined" placeholder="可手填或选择"
        class="block h-9 w-full min-w-0 rounded-lg border border-emerald-100 bg-white pl-2 pr-10 text-[12px] text-emerald-950 focus-visible:outline-2 focus-visible:outline-emerald-500">
      <ShippingOptionMenu v-model="value" :factory-id="factoryId" :kind="kind" :label="labels[kind]" :options="[]" />
    </div>
  </div>
</template>
