<script setup lang="ts">
import { onBeforeUnmount, ref, useId } from 'vue'
import { fabricCustomerInventoryApi as api } from '@/api/fabricCustomerInventory'

const value = defineModel<string>({ required: true })
const listId = useId()
const suggestions = ref<string[]>([])
let request: AbortController | undefined
let timer: ReturnType<typeof setTimeout> | undefined

function suggest() {
  request?.abort()
  clearTimeout(timer)
  const controller = new AbortController()
  request = controller
  timer = setTimeout(async () => {
    try {
      const names = await api.suggestions(value.value.trim(), controller.signal)
      if (!controller.signal.aborted) suggestions.value = names
    } catch {
      if (!controller.signal.aborted) suggestions.value = []
    }
  }, 180)
}
onBeforeUnmount(() => { request?.abort(); clearTimeout(timer) })
</script>

<template>
  <label class="fabric-customer-field">客户名称（选填）
    <input v-model="value" :list="listId" maxlength="255" autocomplete="off" @focus="suggest" @input="suggest" />
    <small>留空为未注明客户；共用料请明确填写「共用」。</small>
    <datalist :id="listId"><option v-for="name in suggestions" :key="name" :value="name" /></datalist>
  </label>
</template>

<style scoped>
.fabric-customer-field{display:grid;align-content:start;gap:6px;min-width:0;color:var(--muted-foreground);font-size:13px}
.fabric-customer-field input{width:100%;max-width:100%;min-width:0;min-height:40px;border:1px solid var(--border);border-radius:7px;background:var(--card);color:var(--foreground);padding:8px 10px}
@media(max-width:700px){.fabric-customer-field input{min-height:44px;font-size:16px}}
</style>
