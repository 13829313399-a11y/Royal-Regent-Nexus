<script setup lang="ts">
import { computed, ref } from 'vue'
import { DialogContent, DialogDescription, DialogOverlay, DialogPortal, DialogRoot, DialogTitle } from 'reka-ui'
import { X } from '@lucide/vue'
import { cartonProcurementApi } from '@/api/cartonProcurement'
import type { InventoryMovementViewRow } from '@/features/carton-procurement/useCartonInventoryWorkspace'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ issue: InventoryMovementViewRow; factoryId: string }>()
const emit = defineEmits<{ close: []; saved: [factory: string, documentNo: string] }>()
const amount = ref('')
const reason = ref('')
const busy = ref(false)
const error = ref('')
const remaining = computed(() => Number(props.issue.returnable))
const problem = computed(() => {
  if (!amount.value.trim()) return '请填写实际退回数量'
  if (!/^\d+(?:\.\d{1,4})?$/.test(amount.value) || !(Number(amount.value) > 0)) return '数量须大于 0，最多四位小数'
  if (Number(amount.value) > remaining.value) return '本次退回数量超过原单可退数量'
  return ''
})
const after = computed(() => Number((remaining.value - Number(amount.value)).toFixed(4)))
async function submit() {
  if (busy.value || problem.value || !reason.value.trim() || !props.issue.returnable) return
  busy.value = true
  error.value = ''
  const factory = props.factoryId
  try {
    const saved = await cartonProcurementApi.returnWorkshopIssue(
      factory, props.issue.id, props.issue.returnable, amount.value, reason.value.trim(),
    )
    emit('saved', factory, saved.document_no)
  } catch (failure) {
    error.value = getApiErrorMessage(failure)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <DialogRoot :open="true" @update:open="open => { if (!open && !busy) emit('close') }">
    <DialogPortal>
      <DialogOverlay class="fixed inset-0 z-[80] bg-slate-950/40" />
      <DialogContent class="fixed left-1/2 top-1/2 z-[81] max-h-[92dvh] w-[calc(100%_-_1.5rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-2xl bg-white text-slate-800 shadow-xl"
        @interact-outside.prevent @escape-key-down="event => { if (busy) event.preventDefault() }">
        <form class="text-sm" @submit.prevent="submit">
          <header class="flex items-start justify-between gap-3 border-b px-5 py-4">
            <div class="min-w-0">
              <DialogTitle class="text-base font-bold">领用退回</DialogTitle>
              <DialogDescription class="mt-1 break-words text-xs text-slate-500">原领用单 {{ issue.documentNo }} · {{ issue.workshopName || '生产领用' }}</DialogDescription>
            </div>
            <button type="button" aria-label="关闭领用退回" class="rounded-lg p-2 hover:bg-slate-100" :disabled="busy" @click="emit('close')"><X class="size-4" /></button>
          </header>
          <div class="space-y-4 p-5">
            <div class="break-words">
              <div class="font-bold">{{ issue.itemNo }} · {{ issue.packagingType }} {{ issue.paperQuality }}</div>
              <div class="mt-1 text-xs text-slate-600">{{ issue.customer }} · {{ issue.poNumber }} · {{ issue.specification }}</div>
            </div>
            <dl class="grid grid-cols-3 gap-2 rounded-xl bg-slate-50 p-3 text-xs text-slate-600">
              <div><dt>原领用</dt><dd class="mt-1 break-words text-base font-semibold text-slate-900">{{ -issue.quantity }} {{ issue.unit }}</dd></div>
              <div><dt>已退回</dt><dd class="mt-1 break-words text-base font-semibold text-slate-900">{{ Number(issue.returned) }} {{ issue.unit }}</dd></div>
              <div class="text-teal-800"><dt>可退回</dt><dd class="mt-1 break-words text-base font-bold">{{ remaining }} {{ issue.unit }}</dd></div>
            </dl>
            <label class="block font-semibold">本次退回数量
              <input v-model.trim="amount" autofocus inputmode="decimal" aria-label="本次退回数量" class="mt-1.5 h-10 w-full rounded-lg border px-3 font-normal focus:border-teal-600" :disabled="busy" placeholder="按实际收回数量填写" />
            </label>
            <p v-if="amount && problem" role="alert" class="text-xs text-red-700">{{ problem }}</p>
            <label class="block font-semibold">退回原因
              <textarea v-model="reason" aria-label="退回原因" required maxlength="500" rows="2" :disabled="busy" placeholder="例如，生产完成后退回剩余纸箱" class="mt-1.5 block w-full rounded-lg border px-3 py-2 font-normal focus:border-teal-600"></textarea>
            </label>
            <div class="rounded-lg bg-teal-50 px-3 py-2.5 text-xs leading-5 text-teal-900" role="status">
              按原领用成本退回原仓位 <strong>{{ issue.location || '待分仓' }}</strong>。
              <p v-if="!problem">库存增加 {{ Number(amount) }} {{ issue.unit }}，本单净领用 {{ after }} {{ issue.unit }}。</p>
            </div>
            <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>
          </div>
          <footer class="flex justify-end gap-2 border-t px-5 py-4">
            <button type="button" class="h-10 rounded-lg border px-4" :disabled="busy" @click="emit('close')">取消</button>
            <button type="submit" class="h-10 rounded-lg bg-teal-700 px-4 font-bold text-white hover:bg-teal-800 disabled:opacity-50"
              :disabled="busy || !!problem || !reason.trim()">{{ busy ? '正在入库…' : '确认退回入库' }}</button>
          </footer>
        </form>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
