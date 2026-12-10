<script setup lang="ts">
import { ref } from 'vue'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{
  filename: string
  disabled?: boolean
  rename: (filename: string) => Promise<{ filename: string }>
}>()
const emit = defineEmits<{ renamed: [filename: string] }>()

const open = ref(false)
const name = ref('')
const saving = ref(false)
const errorMessage = ref('')

function setOpen(value: boolean) {
  if (saving.value) return
  if (value) {
    name.value = props.filename
    errorMessage.value = ''
  }
  open.value = value
}

async function save() {
  if (saving.value || !name.value.trim()) return
  saving.value = true
  errorMessage.value = ''
  try {
    const { filename } = await props.rename(name.value.trim())
    emit('renamed', filename)
    open.value = false
  } catch (error) {
    errorMessage.value = getApiErrorMessage(error)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="setOpen">
    <DialogTrigger as-child>
      <button type="button" :disabled="disabled" class="mr-2 text-emerald-700 hover:underline disabled:opacity-40">改名</button>
    </DialogTrigger>
    <DialogContent class="sm:max-w-md" :show-close-button="!saving">
      <DialogHeader>
        <DialogTitle>修改文件名</DialogTitle>
        <DialogDescription>修改后，预览和重新下载会使用新名称。原文件格式会自动保留。</DialogDescription>
      </DialogHeader>
      <form class="space-y-4" @submit.prevent="save">
        <label class="grid gap-1.5 text-sm font-medium">
          文件名
          <input v-model="name" :disabled="saving" :aria-invalid="!!errorMessage" type="text" required
            class="h-9 min-w-0 rounded-md border border-emerald-200 px-2 text-sm font-normal focus-visible:outline-2 focus-visible:outline-emerald-500"
            @focus="($event.target as HTMLInputElement).select()" @input="errorMessage = ''">
        </label>
        <p v-if="errorMessage" role="alert" class="text-sm text-rose-700">{{ errorMessage }}</p>
        <DialogFooter>
          <button type="button" :disabled="saving" class="rounded-md border border-slate-200 px-3 py-1.5 text-sm disabled:opacity-50" @click="setOpen(false)">取消</button>
          <button type="submit" :disabled="saving || !name.trim()" class="rounded-md bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50">{{ saving ? '保存中…' : '保存' }}</button>
        </DialogFooter>
      </form>
    </DialogContent>
  </Dialog>
</template>
