<script setup lang="ts">
import { Check, Truck } from '@lucide/vue'

const pickup = defineModel<boolean>()
</script>

<template>
  <button
    type="button"
    :aria-pressed="pickup === true"
    :title="pickup === true ? '切回普通版式' : '切换为客上车出货版式'"
    class="inline-flex h-9 items-center justify-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-700 disabled:opacity-60 aria-pressed:border-emerald-700 aria-pressed:bg-emerald-700 aria-pressed:text-white"
    @click="pickup = pickup !== true"
  >
    <Check v-if="pickup === true" class="size-4" aria-hidden="true" />
    <Truck v-else class="size-4" aria-hidden="true" />
    客上车出货
  </button>
</template>
