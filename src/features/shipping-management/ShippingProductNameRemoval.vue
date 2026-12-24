<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { previewNameRemoval, productLabel, type NameRemoval, type ProductLine } from './cabinetProductNames'

const props = defineProps<{ lines: ProductLine[]; selection: string }>()
const emit = defineEmits<{ cancel: []; confirm: [changes: NameRemoval[]] }>()
const fragment = ref(props.selection)
const input = ref<HTMLTextAreaElement>()
const changes = computed(() => previewNameRemoval(props.lines, fragment.value))
const cleared = computed(() => changes.value.filter(change => !change.after).length)

onMounted(() => input.value?.focus({ preventScroll: true }))
// A row lookup or a replacement draft must not silently change the confirmation list.
watch(() => props.lines.map(line => [line, line.filingCode, line.productNames, productLabel(line)]),
  () => emit('cancel'))
</script>

<template>
  <section class="space-y-2" aria-label="批量删除相同文字">
    <h3 class="font-semibold text-emerald-950">批量删除相同文字</h3>
    <p class="leading-5 text-slate-600">只修改本单当前显示的货物名称，不限备案号和合同号。保留中英文原名。</p>
    <textarea ref="input" v-model="fragment" rows="2" aria-label="要删除的文字" placeholder="输入要从各行货名中删除的文字"
      class="block w-full resize-y rounded border border-emerald-200 px-2 py-1 leading-5 text-slate-950 focus-visible:outline-emerald-600" />
    <div v-if="changes.length" class="overflow-hidden rounded-md border border-slate-200">
      <div class="grid grid-cols-[2.5rem_5.5rem_1fr] gap-2 bg-slate-50 px-2 py-1.5 font-medium text-slate-600">
        <span>行号</span><span>备案货号</span><span>删除后的货物名称</span>
      </div>
      <div class="max-h-[min(12rem,30dvh)] divide-y divide-slate-100 overflow-y-auto">
        <div v-for="{ line, index, before, after } in changes" :key="index"
          class="grid grid-cols-[2.5rem_5.5rem_1fr] gap-2 break-all px-2 py-2 leading-4 text-slate-800">
          <span>{{ index + 1 }}</span><span>{{ line.filingCode || '—' }}</span>
          <span :title="before" :class="!after && 'font-semibold text-rose-700'">{{ after || '将清空货名' }}</span>
        </div>
      </div>
    </div>
    <p v-else class="py-2 text-slate-600" role="status">{{ fragment.trim() ? '当前货名中没有完全相同的文字，请核对大小写和标点。' : '请先选择或输入要删除的文字。' }}</p>
    <p v-if="cleared" role="alert" class="text-rose-700">其中 {{ cleared }} 行将清空货物名称，明细行会保留。</p>
    <div class="flex items-center justify-end gap-2">
      <span class="mr-auto font-medium text-slate-700" role="status">匹配 {{ changes.length }} 行</span>
      <button type="button" class="h-8 rounded border border-slate-200 px-3 text-slate-700 hover:bg-slate-50" @click="emit('cancel')">取消</button>
      <button type="button" :disabled="!changes.length"
        class="h-8 rounded bg-rose-700 px-3 font-semibold text-white hover:bg-rose-800 disabled:opacity-50"
        @click="emit('confirm', changes)">确认删除</button>
    </div>
  </section>
</template>
