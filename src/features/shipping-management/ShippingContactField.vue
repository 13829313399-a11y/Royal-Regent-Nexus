<script setup lang="ts">
import { computed, useId } from 'vue'
import { HUAXING_SHIPPER, isShippingFactory } from './contracts'
import ShippingOptionMenu from './ShippingOptionMenu.vue'

const props = defineProps<{
  factoryId: string
  kind: 'shipper' | 'consignee' | 'clerk'
  caption?: string
  readonly?: boolean
}>()
const value = defineModel<string>({ default: '' })
const inputId = useId()
const fields = {
  shipper: { label: '发货商', options: [HUAXING_SHIPPER] },
  consignee: { label: '收货商', options: ['华登玩具制品有限公司'] },
  clerk: { label: '船务', options: ['农建壮', '小美'] },
}
const field = computed(() => fields[props.kind])
const canChoose = computed(() => !props.readonly && isShippingFactory(props.factoryId)
  && (props.kind !== 'consignee' || props.factoryId === 'huaxing'))
const options = computed(() => props.kind === 'shipper' && props.factoryId !== 'huaxing' ? [] : field.value.options)
</script>

<template>
  <div class="min-w-0 text-[11px] text-slate-500">
    <label :for="inputId">{{ caption || field.label }}</label>
    <div class="relative mt-1">
      <input :id="inputId" v-model="value" type="text" autocomplete="off" :readonly="readonly"
        :aria-label="field.label" :title="value || undefined" :placeholder="canChoose ? '可手填或选择' : undefined"
        class="block h-9 w-full min-w-0 rounded-lg border border-emerald-100 bg-white px-2 text-[12px] text-emerald-950 read-only:bg-slate-50 focus-visible:outline-2 focus-visible:outline-emerald-500"
        :class="{ 'pr-10': canChoose }">
      <ShippingOptionMenu v-if="canChoose" v-model="value" :factory-id="factoryId"
        :kind="kind" :label="field.label" :options="options" :show-delete-all="kind === 'shipper'" />
    </div>
  </div>
</template>
