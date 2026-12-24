<script setup lang="ts">
import { computed } from 'vue'
import ShippingCabinetField from './ShippingCabinetField.vue'
import ShippingOptionMenu from './ShippingOptionMenu.vue'

defineProps<{ factoryId: string; truck?: boolean }>()
const value = defineModel<string>()
const included = defineModel<boolean>('included')

const showOnSheet = computed(() => included.value !== false)
const hasValue = computed(() => Boolean(value.value?.trim()))
</script>

<template>
  <div class="min-w-0 text-[11px] text-slate-500" :class="{ 'flex flex-wrap items-center gap-x-2 gap-y-1 self-center': truck }">
    <div v-if="truck" class="relative min-w-0 flex-[1_1_205px]">
      <label class="grid grid-cols-[5.5em_minmax(0,1fr)] items-center text-xs text-[#244139]">
        拼柜<input v-model="value" autocomplete="off" placeholder="可手填或选择" class="h-8 min-w-0 rounded border border-emerald-100 pl-1.5 pr-10">
      </label>
      <ShippingOptionMenu v-model="value" :factory-id="factoryId" kind="sharedTruck" label="拼柜" :options="[]" show-delete-all />
    </div>
    <ShippingCabinetField v-else v-model="value" :factory-id="factoryId" kind="consolidation" />
    <div class="flex flex-wrap items-center gap-1.5" :class="truck ? 'ml-auto' : 'mt-1'">
      <button
        v-for="show in [true, false]"
        :key="String(show)"
        type="button"
        :aria-pressed="show === showOnSheet"
        :disabled="show === included || (show && !hasValue)"
        :title="show ? (hasValue ? '在导出表格中显示拼柜信息' : '请先填写或选择拼柜内容') : '导出时隐藏拼柜信息，保留已填内容'"
        class="h-7 rounded-lg border px-2 text-[11px] font-semibold transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-700 disabled:cursor-default"
        :class="show === showOnSheet
          ? 'border-emerald-700 bg-emerald-700 text-white'
          : 'border-emerald-200 bg-white text-emerald-800 hover:bg-emerald-50 disabled:opacity-60'"
        @click="included = show"
      >
        {{ show ? '确认拼柜' : '取消拼柜' }}
      </button>
    </div>
    <p v-if="!showOnSheet" role="status" class="basis-full text-[10px] text-amber-700" :class="truck ? 'pl-[66px]' : 'mt-0.5'">已取消拼柜，导出文件不含拼柜信息</p>
  </div>
</template>
