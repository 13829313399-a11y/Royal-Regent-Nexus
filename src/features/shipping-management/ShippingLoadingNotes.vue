<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { Plus, Trash2 } from '@lucide/vue'
import { newId } from './ids'
import ShippingOptionMenu from './ShippingOptionMenu.vue'

const props = defineProps<{ factoryId: string; truck?: boolean }>()
// Both sheets preserve one newline-separated header field in the draft and workbook.
const note = defineModel<string>({ required: true })
const editor = ref<HTMLElement>()
const rows = ref<{ id: string; text: string }[]>([])
const joined = () => rows.value.map(row => row.text).join('\n')

watch(() => note.value, value => {
  if (value !== joined() || (props.truck && rows.value.length === 0)) {
    rows.value = (value ?? '').split(/\r\n?|\n/).map(text => ({ id: newId(), text }))
  }
}, { immediate: true })

function update(index: number, text: string) {
  rows.value[index]!.text = text
  note.value = joined()
}

async function changeRow(index: number, action: 'insert' | 'delete') {
  if (action === 'insert') rows.value.splice(index, 0, { id: newId(), text: '' })
  else rows.value.splice(index, 1)
  note.value = joined()
  await nextTick()
  const inputs = editor.value?.querySelectorAll('input')
  const target = inputs?.[Math.min(index, inputs.length - 1)] ?? editor.value?.querySelector('button')
  target?.focus({ preventScroll: true })
}

function onEnter(index: number, event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  changeRow(index + 1, 'insert')
}
</script>

<template>
  <div ref="editor" :class="truck
    ? 'grid min-w-0 grid-cols-[minmax(0,1fr)_auto] gap-x-1.5 gap-y-2 text-[12px] text-[#244139]'
    : 'sticky left-0 w-[100cqi] space-y-1.5 px-2 py-1.5 font-medium text-emerald-900'">
    <div v-for="(row, index) in rows" :key="row.id" class="col-start-1 flex items-center gap-1.5">
      <div class="relative min-w-0 flex-1">
        <label class="flex items-center" :class="{ 'gap-2': !truck }">
          <span class="shrink-0" :class="[truck ? 'w-[5.5em]' : 'w-12', { 'text-center text-slate-500': index }]">{{ index ? index + 1 : '装货要求' }}</span>
          <input :value="row.text" type="text" autocomplete="off" :placeholder="truck ? '可手填或选择' : '手填或选择装货要求'" :aria-label="`第${index + 1}行装货要求`"
            class="h-8 min-w-0 flex-1 border border-emerald-100 pr-10 text-[12px] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-emerald-500"
            :class="truck ? 'rounded pl-1.5 font-semibold text-rose-700' : 'rounded-md pl-2 font-normal text-slate-800'"
            @input="update(index, ($event.target as HTMLInputElement).value)" @keydown.enter="onEnter(index, $event)">
        </label>
        <ShippingOptionMenu :factory-id="factoryId" kind="loadingNote" label="装货要求"
          :row-number="truck && index === 0 ? undefined : index + 1" :show-delete-all="truck"
          :options="[]" :model-value="row.text" @update:model-value="update(index, $event)" />
      </div>
      <button v-if="!truck" type="button" :aria-label="`在第${index + 1}行装货要求下方插入空行`"
        class="h-7 shrink-0 rounded border border-emerald-200 bg-white px-2 text-emerald-800 hover:bg-emerald-50 focus-visible:outline-emerald-600"
        @click="changeRow(index + 1, 'insert')">插入空行</button>
      <button v-if="!truck || rows.length > 1" type="button" :aria-label="`删除第${index + 1}行装货要求`" title="删除装货要求"
        class="inline-flex size-8 shrink-0 items-center justify-center rounded text-rose-600 hover:bg-rose-50 focus-visible:outline-rose-600"
        @click="changeRow(index, 'delete')"><Trash2 class="size-3.5" aria-hidden="true" /></button>
    </div>
    <button v-if="truck" type="button" aria-label="添加装货要求明细" title="添加装货要求明细"
      class="col-start-2 row-start-1 inline-flex h-8 items-center gap-1 whitespace-nowrap rounded-lg border border-emerald-200 bg-white px-2 font-semibold text-emerald-800 hover:bg-emerald-50 focus-visible:outline-emerald-600"
      @click="changeRow(rows.length, 'insert')"><Plus class="size-3.5" aria-hidden="true" />添加明细</button>
    <button v-else-if="!rows.length" type="button" class="inline-flex h-8 items-center gap-1 rounded border border-emerald-200 px-2 text-emerald-800 hover:bg-emerald-50"
      @click="changeRow(0, 'insert')"><Plus class="size-3.5" aria-hidden="true" />添加装货要求</button>
  </div>
</template>
