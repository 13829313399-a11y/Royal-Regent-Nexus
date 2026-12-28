<script setup lang="ts">
import { computed, nextTick, onDeactivated, ref } from 'vue'
import { ChevronDown } from '@lucide/vue'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import type { ShipmentProductNames } from '@/api/shippingMail'
import { cabinetNameEdit, cabinetNameState, type CabinetNameEdit, type NameDisplay, type NameRemoval, type ProductLine, type ProductNameRow } from './cabinetProductNames'
import ShippingProductNameRemoval from './ShippingProductNameRemoval.vue'
import ShippingProductNameSync from './ShippingProductNameSync.vue'

const props = defineProps<{
  description: string
  names?: ShipmentProductNames
  carrier?: string
  rowNumber: number
  lines: ProductLine[]
  group?: ProductNameRow[]
  placeholder?: string
}>()
const emit = defineEmits<{ edit: [value: CabinetNameEdit]; sync: [rows: ProductNameRow[]]; removeText: [changes: NameRemoval[]] }>()
const labels = { zh: '中文', en: '英文', both: '中英文' }
const badges = { zh: '中', en: '英', both: '中英', custom: '自选' }
const row = computed(() => `第${props.rowNumber}行`)
const current = computed(() => cabinetNameState(props.description, props.names, props.carrier))
const open = ref(false)
const draft = ref({ zh: '', en: '', custom: '' })
const missing = ref<'zh' | 'en'>()
const chinese = ref<HTMLTextAreaElement>()
const english = ref<HTMLTextAreaElement>()
const customInput = ref<HTMLTextAreaElement>()
const removeButton = ref<HTMLButtonElement>()
const removal = ref<string>()
const selected = ref<{ source: HTMLTextAreaElement; text: string }>()
const canAppend = computed(() => !!selected.value && selected.value.source !== customInput.value)

function readSelection(event: Event) {
  const field = event.target as HTMLTextAreaElement
  const text = field.value.slice(field.selectionStart, field.selectionEnd)
  // Clicking in the custom box still appends a pending Chinese or English selection.
  if (!text && field === customInput.value && canAppend.value) return
  selected.value = text ? { source: field, text } : undefined
}

function appendSelection(event: MouseEvent) {
  if (!selected.value || !canAppend.value) return
  // The click arrives after focus has moved from the source to the custom field.
  const { source, text } = selected.value
  selected.value = undefined
  draft.value.custom += text
  source.setSelectionRange(source.selectionEnd, source.selectionEnd)
  const target = event.currentTarget
  if (target instanceof HTMLTextAreaElement) {
    void nextTick(() => target.setSelectionRange(target.value.length, target.value.length))
  }
}

function cancelRemoval() {
  removal.value = undefined
  void nextTick(() => removeButton.value?.focus())
}

function toggle(value: boolean) {
  removal.value = undefined
  if (value) {
    const state = current.value
    // Split an inline paste only when the menu opens, so typing keeps its cursor.
    const pasted = state.display !== 'both' && state.display !== 'custom' && (!state.zh || !state.en)
      ? cabinetNameState(props.description, undefined, props.carrier) : undefined
    const { zh, en } = pasted?.display === 'both' ? pasted : state
    draft.value = { zh, en, custom: state.custom ?? '' }
    selected.value = undefined
    missing.value = undefined
  }
  open.value = value
}
onDeactivated(() => toggle(false))

function choose(display: NameDisplay) {
  const zh = draft.value.zh.trim()
  const en = draft.value.en.trim()
  const custom = draft.value.custom.trim()
  if (display === 'custom' && !custom) return
  missing.value = display === 'custom' ? undefined
    : display !== 'en' && !zh ? 'zh' : display !== 'zh' && !en ? 'en' : undefined
  if (missing.value) {
    const input = missing.value === 'zh' ? chinese : english
    void nextTick(() => input.value?.focus())
    return
  }
  emit('edit', cabinetNameEdit({ zh, en, display, ...(custom ? { custom } : {}) }))
  open.value = false
}

const primary = computed({
  get: () => current.value.display === 'both' ? current.value.zh : props.description,
  set(value: string) {
    const state = current.value
    if (state.display === 'custom') {
      emit('edit', cabinetNameEdit({ ...state, custom: value }))
      return
    }
    if (state.display !== 'both' && (!state.zh || !state.en)) {
      const inferred = cabinetNameState(value, undefined, props.carrier).display
      if (inferred !== 'both') {
        emit('edit', cabinetNameEdit({ ...state, zh: '', en: '', display: inferred, [inferred]: value }))
        return
      }
    }
    const key = state.display === 'en' ? 'en' : 'zh'
    emit('edit', cabinetNameEdit({ ...state, [key]: value }))
  },
})
const secondary = computed({
  get: () => current.value.en,
  set: (en: string) => emit('edit', cabinetNameEdit({ ...current.value, en })),
})
</script>

<template>
  <div class="grid grid-cols-[minmax(0,1fr)_2.75rem_auto]" :class="group && group.length > 1 ? 'w-[15.75rem]' : 'w-52'">
    <div class="grid min-w-0">
      <input v-model="primary" :aria-label="`${row}货物名称`" :title="primary" autocomplete="off"
        :placeholder="placeholder ?? ''"
        class="h-7 min-w-0 rounded-l border border-r-0 border-emerald-100 px-1 focus-visible:outline-emerald-500"
        :class="{ 'rounded-bl-none': current.display === 'both' }">
      <input v-if="current.display === 'both'" v-model="secondary" placeholder="" :aria-label="`${row}货物英文名称`" :title="secondary"
        class="h-7 min-w-0 rounded-bl border border-t-0 border-r-0 border-emerald-100 px-1 focus-visible:outline-emerald-500">
    </div>
    <Popover :open="open" @update:open="toggle">
      <PopoverTrigger as-child>
        <button type="button" :aria-label="`${row}选择货物名称显示方式`"
          :title="current.display === 'custom' ? '显示自选文字' : `显示${labels[current.display]}名称`"
          class="inline-flex items-center justify-center gap-0.5 rounded-r border border-emerald-100 bg-white text-[11px] font-medium text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-500">
          {{ badges[current.display] }}<ChevronDown aria-hidden="true" class="size-3.5" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" :side-offset="4" :collision-padding="8" :aria-label="`${row}货物名称显示方式`"
        class="max-h-[var(--reka-popover-content-available-height)] w-96 max-w-[calc(100vw-1.5rem)] space-y-2 overflow-y-auto rounded-lg border-emerald-100 bg-white p-3 text-xs">
        <ShippingProductNameRemoval v-if="removal !== undefined" :lines="lines" :selection="removal"
          @cancel="cancelRemoval" @confirm="emit('removeText', $event); toggle(false)" />
        <div v-show="removal === undefined" class="space-y-2">
          <label class="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-2 text-slate-600">
            <span>中文名称</span>
            <textarea ref="chinese" v-model="draft.zh" rows="2" placeholder="可补填中文名称" :aria-invalid="missing === 'zh'"
              class="block w-full resize-y rounded border border-emerald-100 px-2 py-1 leading-4 text-emerald-950 focus-visible:outline-emerald-500"
              @focus="selected = undefined" @input="missing = undefined; selected = undefined" @select="readSelection" @keyup="readSelection" @mouseup="readSelection" />
          </label>
          <label class="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-2 text-slate-600">
            <span>英文名称</span>
            <textarea ref="english" v-model="draft.en" rows="2" placeholder="可补填英文名称" :aria-invalid="missing === 'en'"
              class="block w-full resize-y rounded border border-emerald-100 px-2 py-1 leading-4 text-emerald-950 focus-visible:outline-emerald-500"
              @focus="selected = undefined" @input="missing = undefined; selected = undefined" @select="readSelection" @keyup="readSelection" @mouseup="readSelection" />
          </label>
          <p v-if="missing" role="alert" class="text-rose-700">请先补填{{ labels[missing] }}名称。</p>
          <div class="flex flex-wrap gap-1">
            <button v-for="(label, mode) in labels" :key="mode" type="button" :aria-pressed="current.display === mode"
              class="h-8 grow whitespace-nowrap rounded border border-emerald-100 px-1.5 text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-500 aria-pressed:border-emerald-700 aria-pressed:bg-emerald-700 aria-pressed:text-white"
              @click="choose(mode)">显示{{ label }}名称</button>
          </div>
          <section class="space-y-1.5 border-t border-emerald-100 pt-2">
            <div class="flex flex-wrap items-center gap-1.5">
              <span class="mr-auto font-semibold text-emerald-950">自选文字</span>
              <button type="button" :disabled="!canAppend" class="h-7 rounded border border-emerald-200 px-2 font-medium text-emerald-800 hover:bg-emerald-50 disabled:opacity-50"
                @mousedown.prevent @click="appendSelection">添加选中文字</button>
              <button ref="removeButton" type="button" class="h-7 rounded border border-rose-200 px-2 font-medium text-rose-700 hover:bg-rose-50"
                @mousedown.prevent @click="removal = selected?.text ?? ''">删除相同文字</button>
            </div>
            <p class="text-[11px] leading-4 text-slate-600">拖选文字后，可点下框追加，或跨货号批量删除相同文字。</p>
            <textarea ref="customInput" v-model="draft.custom" rows="2" aria-label="自选文字" placeholder="可直接输入或修改"
              @click="appendSelection" @input="selected = undefined" @select="readSelection" @keyup="readSelection" @mouseup="readSelection"
              class="block w-full resize-y rounded border border-emerald-200 px-2 py-1 leading-4 text-emerald-950 focus-visible:outline-emerald-500"
              :class="{ 'bg-emerald-50 ring-1 ring-emerald-500': canAppend }" />
            <div class="flex items-center gap-2">
              <button type="button" class="mr-auto text-slate-600 hover:text-rose-700" @click="draft.custom = ''; selected = undefined">清空自选</button>
              <button type="button" class="h-8 rounded px-2 text-slate-600 hover:bg-slate-50" @click="toggle(false)">取消</button>
              <button type="button" class="h-8 rounded bg-emerald-700 px-3 font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
                :disabled="!draft.custom.trim()" @click="choose('custom')">应用自选</button>
            </div>
          </section>
        </div>
      </PopoverContent>
    </Popover>
    <ShippingProductNameSync v-if="group && group.length > 1" :group="group" :row-number="rowNumber"
      :description="description" @sync="emit('sync', $event)" />
  </div>
</template>
