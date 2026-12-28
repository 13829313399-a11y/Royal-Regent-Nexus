<script setup lang="ts">
import { Check, ChevronDown } from '@lucide/vue'
import { useId } from 'vue'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'

defineProps<{ mode: 'line' | 'mapping' | 'form'; prefix?: string }>()
const category = defineModel<string>({ required: true })
const inputId = useId()
const options = ['塑胶', '车缝']
</script>

<template>
  <div :class="mode === 'form' ? 'min-w-0' : 'w-16'">
    <label v-if="mode === 'form'" :for="inputId" class="block text-[11px] text-slate-500">玩具类别</label>
    <div class="relative" :class="{ 'mt-1': mode === 'form' }">
      <input
        v-if="mode !== 'mapping'"
        :id="inputId"
        v-model="category"
        placeholder=""
        autocomplete="off"
        :aria-label="`${prefix ?? ''}玩具类别`"
        :title="category"
        class="block w-full rounded border bg-white focus-visible:outline-2 focus-visible:outline-emerald-500"
        :class="mode === 'form' ? 'h-8 border-emerald-200 pr-9 pl-2 text-[12px]' : 'h-7 border-emerald-100 pr-6 pl-1'"
      >
      <DropdownMenu>
        <DropdownMenuTrigger as-child>
          <button
            type="button"
            :aria-label="`${prefix ?? ''}选择玩具类别`"
            :title="category || '选择玩具类别'"
            class="flex items-center border-emerald-100 bg-white text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-400 focus-visible:ring-inset"
            :class="mode === 'mapping'
              ? 'h-7 w-full justify-between gap-1 rounded border px-1'
              : ['absolute inset-y-px right-px justify-center rounded-r border-l', mode === 'form' ? 'w-8' : 'w-5']"
          >
            <span v-if="mode === 'mapping'" class="truncate text-slate-700">{{ category || '-' }}</span>
            <ChevronDown class="size-3.5 shrink-0" aria-hidden="true" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" :side-offset="4" aria-label="玩具类别选项" class="z-[60] min-w-24 rounded-lg border border-emerald-100 bg-white p-1">
          <DropdownMenuItem v-for="option in options" :key="option" class="justify-between px-2 py-1.5 text-[12px]" @select="category = option">
            {{ option }}<Check v-if="category === option" class="size-3.5 text-emerald-700" aria-hidden="true" />
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  </div>
</template>
