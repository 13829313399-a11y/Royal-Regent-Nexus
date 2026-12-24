<script setup lang="ts">
import { computed, onDeactivated, ref, watch } from 'vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { productLabel, type ProductNameRow } from './cabinetProductNames'

const props = defineProps<{ group: ProductNameRow[]; rowNumber: number; description: string }>()
const emit = defineEmits<{ sync: [rows: ProductNameRow[]] }>()
const open = ref(false)
const checked = ref<number[]>([])
const others = computed(() => props.group.filter(row => row.index + 1 !== props.rowNumber))
const all = computed(() => checked.value.length === others.value.length)

function toggle(value: boolean) {
  checked.value = []
  open.value = value
}

// Drop the selection if a new draft, an insert/delete, or a schedule lookup changes the group.
watch([() => props.group, () => props.description], () => { if (open.value) toggle(false) })
onDeactivated(() => toggle(false))

function confirm() {
  const selected = new Set(checked.value)
  emit('sync', others.value.filter(row => selected.has(row.index)))
  toggle(false)
}
</script>

<template>
  <Dialog :open="open" @update:open="toggle">
    <DialogTrigger as-child>
      <button type="button" :aria-label="`第${rowNumber}行同步货物名称`" :disabled="!description?.trim()"
        :title="description?.trim() ? '同步到相同备案货号的全部或部分行' : '请先填写本行货物名称'"
        class="ml-1 h-7 w-10 self-center whitespace-nowrap rounded border border-emerald-200 bg-white text-[11px] font-medium text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-500 disabled:opacity-50">
        同步
      </button>
    </DialogTrigger>
    <DialogContent class="max-h-[90dvh] max-w-xl gap-3 overflow-y-auto bg-white p-5 text-xs">
      <DialogTitle class="text-base text-emerald-950">同步货物名称</DialogTitle>
      <DialogDescription class="text-xs text-slate-600">可全选或逐行勾选。确认后只替换勾选行的货物名称。</DialogDescription>
      <div class="rounded-lg bg-emerald-50 px-3 py-2 text-emerald-900">
        <p class="break-all">备案货号 {{ group[0]?.line.filingCode }} · 第 {{ rowNumber }} 行</p>
        <p class="mt-1 max-h-20 overflow-y-auto whitespace-pre-wrap break-words text-sm font-semibold">{{ description }}</p>
      </div>
      <div class="overflow-hidden rounded-lg border border-slate-200">
        <label class="flex cursor-pointer items-center gap-2 bg-slate-50 px-3 py-2 font-medium text-slate-700">
          <input type="checkbox" aria-label="全选同备案货号的其他行" :checked="all"
            :indeterminate="checked.length > 0 && !all" class="accent-emerald-700"
            @change="checked = all ? [] : others.map(row => row.index)">
          全选同货号
          <span role="status" class="ml-auto font-normal text-slate-600">已选 {{ checked.length }} / {{ others.length }} 行</span>
        </label>
        <div class="max-h-[40dvh] overflow-y-auto">
          <div class="sticky top-0 grid grid-cols-[3.5rem_1fr_1fr_1.4fr] gap-2 border-y border-slate-100 bg-white px-3 py-2 text-slate-500">
            <span>行号</span><span>合同号</span><span>客 PO</span><span>当前名称</span>
          </div>
          <label v-for="{ index, line } in others" :key="index"
            class="grid cursor-pointer grid-cols-[3.5rem_1fr_1fr_1.4fr] items-center gap-2 border-b border-slate-100 px-3 py-2.5 text-slate-800 last:border-0 hover:bg-emerald-50/60 has-checked:bg-emerald-50">
            <span class="flex items-center gap-2">
              <input v-model="checked" type="checkbox" :value="index" :aria-label="`同步到第${index + 1}行`" class="accent-emerald-700">
              {{ index + 1 }}
            </span>
            <span class="break-all">{{ line.contract || '—' }}</span>
            <span class="break-all">{{ ('po' in line ? line.po : line.cartonMark) || '—' }}</span>
            <span class="break-all">{{ productLabel(line) || '—' }}</span>
          </label>
        </div>
      </div>
      <div class="flex justify-end gap-2">
        <button type="button" class="h-8 rounded-lg border border-slate-200 px-3 text-slate-700 hover:bg-slate-50" @click="toggle(false)">取消</button>
        <button type="button" :disabled="!checked.length" class="h-8 rounded-lg bg-emerald-700 px-3 font-semibold text-white hover:bg-emerald-800 disabled:opacity-50" @click="confirm">确认同步</button>
      </div>
    </DialogContent>
  </Dialog>
</template>
