<script setup lang="ts">
import { computed, onDeactivated, ref, watch } from 'vue'
import { Pencil } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { validCompanyHeading } from './application'

const props = defineProps<{
  heading?: string
  defaultHeading: string
  save: (heading?: string) => void
}>()
const displayed = computed(() => props.heading ?? props.defaultHeading)
const open = ref(false)
const company = ref('')
const english = ref('')
const error = ref('')
const name = computed(() => [company.value.trim(), english.value.trim()].filter(Boolean).join('\n'))

function fill(value: string) {
  const [first = '', second = ''] = value.split('\n')
  company.value = first
  english.value = second
  error.value = ''
}

watch(open, visible => { if (visible) fill(displayed.value) })
onDeactivated(() => { open.value = false })

function confirm() {
  if (!company.value.trim() || !validCompanyHeading(name.value)) {
    error.value = '请填写有效的公司名称。'
    return
  }
  try {
    props.save(name.value === props.defaultHeading ? undefined : name.value)
    open.value = false
  } catch {
    error.value = '无法保存公司名称，请检查浏览器本地存储后重试。'
  }
}
</script>

<template>
  <Dialog v-model:open="open">
    <DialogTrigger as-child>
      <button type="button" class="company-heading" aria-label="修改公司名称" :title="displayed + '\n点击修改公司名称'">
        <span>{{ displayed }}</span>
        <Pencil aria-hidden="true" :size="17" />
      </button>
    </DialogTrigger>
    <DialogContent class="max-w-md gap-4 bg-white p-5">
      <DialogTitle class="pr-7 text-base font-semibold">修改公司名称</DialogTitle>
      <DialogDescription class="text-sm leading-5 text-slate-600">
        保存后应用到当前申请单。本机当前账号在此厂区新建申请时会沿用该名称。
      </DialogDescription>
      <form class="grid min-w-0 gap-4" @submit.prevent="confirm" @input="error = ''">
        <label class="grid gap-1.5 text-sm font-medium">
          公司名称
          <input v-model="company" class="heading-input" autocomplete="off" required>
        </label>
        <label class="grid gap-1.5 text-sm font-medium">
          英文名称（选填）
          <input v-model="english" class="heading-input" autocomplete="off">
        </label>
        <p v-if="error" role="alert" class="text-sm text-rose-700">{{ error }}</p>
        <div class="flex flex-wrap items-center justify-end gap-2">
          <Button type="button" variant="ghost" size="sm" class="mr-auto" @click="fill(defaultHeading)">恢复默认</Button>
          <Button type="button" variant="outline" size="sm" @click="open = false">取消</Button>
          <Button type="submit" size="sm" :disabled="!company.trim()">保存并沿用</Button>
        </div>
      </form>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
.company-heading {
  position: relative;
  width: 100%;
  height: 100%;
  padding: 0 32px;
  font: inherit;
  color: inherit;
  text-align: center;
  cursor: pointer;
}
.company-heading span { display: block; white-space: pre; overflow: hidden; text-overflow: ellipsis; }
.company-heading svg { position: absolute; right: 12px; top: 50%; transform: translateY(-50%); color: #007466; }
.company-heading:hover, .company-heading:focus-visible { outline: 2px solid #007466; outline-offset: -2px; background: #f0faf8; }
.heading-input {
  min-width: 0;
  width: 100%;
  border: 1px solid #cbd5e1;
  border-radius: 7px;
  padding: 8px 10px;
  font-weight: normal;
  outline-color: #007466;
}
@media print { .company-heading svg { display: none; } }
</style>
