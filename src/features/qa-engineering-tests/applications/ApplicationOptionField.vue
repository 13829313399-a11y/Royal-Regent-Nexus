<script setup lang="ts">
import type { ApplicationScope } from './factory'
import { computed, nextTick, onDeactivated, ref, useId } from 'vue'
import { Check, ChevronDown, Plus, Trash2 } from '@lucide/vue'
import {
  ComboboxAnchor, ComboboxContent, ComboboxInput, ComboboxItem, ComboboxPortal, ComboboxRoot, ComboboxViewport,
} from 'reka-ui'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { applicationOptions, splitTransportSample, type OptionField } from './applicationOptions'
import { validTransportCount } from './application'

const props = defineProps<{
  scope: ApplicationScope
  field: OptionField
  label: string
  placeholder: string
  inputLabel?: string
  color?: string
  requireInput?: boolean
  appendDescription?: boolean
  editableItem?: boolean
  customerFilter?: boolean
}>()
const model = defineModel<string>({ required: true })
const emit = defineEmits<{ removed: [ids: string[]]; pickItem: [value: string]; pickDescription: [value: string] }>()
const options = applicationOptions(props.scope, props.field)
const inputId = useId()
const trigger = ref<HTMLButtonElement>()
const open = ref(false)
const choices = ref(options.initial)
const readFailed = ref(false)
const name = ref('')
const proposed = computed(() => options.collectionValue(name.value))
const existing = computed(() => choices.value.get(options.idFor(proposed.value)))
const selected = ref<string[]>([])
const error = ref('')
type Action = 'add' | 'remove'
const action = ref<Action>()
const isDescription = computed(() => props.field === 'description')
const isItemPicker = computed(() => props.field === 'transportItem')
const isSample = computed(() => props.field === 'transportSample')
const awaitingInput = computed(() => props.requireInput && !model.value.trim())
const arrowDisabled = computed(() => awaitingInput.value && !props.appendDescription)
const isCombobox = computed(() => props.field === 'result' || isItemPicker.value
  || isSample.value || options.isDefectCount)
const removingResults = computed(() => props.field === 'result' && action.value === 'remove')
const canRemove = computed(() => !readFailed.value && choices.value.size > 0)
let pending: Action | undefined
let editedSample = false
const sampleOffer = ref('')

function toggle(show: boolean, offer = '') {
  if (show && awaitingInput.value) return
  setMenuOpen(show, offer)
}

// The description arrow can open an empty cell without changing input click/Enter behavior.
function setMenuOpen(show: boolean, offer = '') {
  sampleOffer.value = offer
  editedSample = false
  if (open.value === show) return
  open.value = show
  if (!show) return
  try {
    choices.value = options.read()
    readFailed.value = false
  } catch {
    choices.value = options.initial
    readFailed.value = true
  }
}

function offerSample(value: string) {
  const code = options.collectionValue(value)
  if (!code) return
  toggle(true, code)
  if (choices.value.has(options.idFor(code))) toggle(false)
}

function typeValue(value: string) {
  if (isItemPicker.value) {
    if (props.editableItem) {
      model.value = value
      toggle(false)
    }
    return
  }
  enterValue(value)
  editedSample = isSample.value
}

function finishSample(event: FocusEvent) {
  if (!editedSample) return
  const value = model.value
  const input = event.target as HTMLInputElement
  // The same click moves focus to the sheet, which would dismiss a popup opened during blur.
  requestAnimationFrame(() => {
    if (!editedSample || !input.isConnected) return
    editedSample = false
    if (document.activeElement?.matches('input, textarea, select, button')) return
    offerSample(value)
  })
}

function confirmInput(event: KeyboardEvent) {
  if (!props.requireInput || open.value || event.isComposing || event.keyCode === 229) return
  if (event.key !== 'Enter' && event.code !== 'NumpadEnter' && event.key !== 'Accept') return
  event.preventDefault()
  event.stopPropagation()
  toggle(true)
}

function pickChoice(value: string, typed = '') {
  // Apply the reusable code to this cell's quantity, including rows linked to a “pcs” value.
  if (isSample.value && !splitTransportSample(value).quantity) {
    const quantity = splitTransportSample(model.value).quantity || splitTransportSample(typed).quantity
    enterValue(quantity + value)
  } else enterValue(value)
}

// Wait for the menu to release focus before handing it to the dialog.
function afterMenuClose(event: Event) {
  if (!pending) return
  event.preventDefault()
  showDialog(pending)
  pending = undefined
}

function showDialog(kind: Action) {
  const current = sampleOffer.value || options.collectionValue(model.value)
  toggle(false)
  name.value = isItemPicker.value || (!isSample.value && choices.value.get(options.idFor(current)) === current) ? '' : current.trim()
  selected.value = []
  error.value = ''
  action.value = kind
}

function enterValue(value: string) {
  if (isItemPicker.value) emit('pickItem', value)
  else if (props.appendDescription && model.value.trim()) emit('pickDescription', value)
  else model.value = value
  toggle(false)
}

function confirm() {
  if (action.value === 'add') {
    error.value = options.validationError(proposed.value)
    if (error.value) return
  }
  try {
    if (action.value === 'add' && proposed.value.trim()) pickChoice(options.add(name.value), name.value)
    else if (action.value === 'remove' && selected.value.length) {
      options.remove(selected.value)
      emit('removed', selected.value)
    } else return
    action.value = undefined
  } catch {
    error.value = action.value === 'add' ? '未能收录，请检查浏览器的本地存储后重试。' : '未能删除，请检查浏览器的本地存储后重试。'
  }
}

function restoreFocus() {
  void nextTick(() => (trigger.value ?? document.getElementById(inputId))?.focus({ preventScroll: true }))
}

onDeactivated(() => {
  pending = undefined
  toggle(false)
  action.value = undefined
})
</script>

<template>
  <div :class="isCombobox ? 'result' : 'qae-field'">
    <ComboboxRoot v-if="isCombobox" class="h-full" :model-value="isItemPicker ? '' : model" :open="open" ignore-filter
      :reset-model-value-on-clear="false" :reset-search-term-on-blur="false" :reset-search-term-on-select="false"
      @update:open="show => { if (!show) toggle(false) }"
      @update:model-value="value => { if (typeof value === 'string') pickChoice(value) }">
      <ComboboxAnchor class="relative h-full">
        <ComboboxInput :id="inputId" :aria-label="inputLabel" maxlength="32767" :model-value="model" :style="{ color }"
          :readonly="isItemPicker && !editableItem" :class="{ 'cursor-pointer': isItemPicker && !editableItem }"
          :inputmode="options.isDefectCount ? 'numeric' : undefined" :aria-invalid="options.isDefectCount ? !validTransportCount(model) : undefined"
          :enterkeyhint="requireInput ? 'done' : undefined" @keydown.capture="confirmInput"
          @blur="finishSample" @keydown.esc="editedSample = false"
          @keydown.shift.f10="toggle(false)" @contextmenu="toggle(false)"
          @click="toggle(true)" @keydown.down.up="(event: KeyboardEvent) => { if (!event.isComposing) toggle(true) }"
          @update:model-value="typeValue" />
        <ChevronDown class="pointer-events-none absolute right-0.5 top-1/2 -translate-y-1/2 text-teal-800"
          :class="{ 'opacity-40': awaitingInput }" :size="14" aria-hidden="true" />
      </ComboboxAnchor>
      <ComboboxPortal>
        <ComboboxContent position="popper" align="end" :side-offset="3" :collision-padding="8" :aria-label="`${label}选项`"
          class="z-[100] max-h-[min(24rem,var(--reka-combobox-content-available-height))] max-w-[calc(100vw-1rem)] overflow-auto rounded-lg border border-slate-200 bg-white p-1 shadow-md"
          :class="isItemPicker ? 'w-72' : 'w-60'">
          <ComboboxViewport>
            <div class="sticky top-0 z-10 mb-1 flex gap-1 border-b border-slate-100 bg-white pb-1">
              <ComboboxItem :value="-1" class="flex flex-1 cursor-pointer items-center justify-center gap-1 rounded bg-teal-50 p-2 text-xs font-semibold text-teal-800 data-highlighted:bg-teal-100"
                @select.prevent="showDialog('add')">
                <Plus :size="14" aria-hidden="true" />添加并收录
              </ComboboxItem>
              <ComboboxItem v-if="!sampleOffer" :value="-2" :disabled="!canRemove" :aria-disabled="!canRemove"
                class="flex cursor-pointer items-center gap-1 rounded p-2 text-xs text-rose-700 data-disabled:cursor-not-allowed data-disabled:opacity-50 data-highlighted:bg-rose-50"
                @select.prevent="canRemove && showDialog('remove')">
                <Trash2 :size="14" aria-hidden="true" />选择删除
              </ComboboxItem>
            </div>
            <p v-if="sampleOffer" class="truncate px-2.5 py-1.5 text-xs text-slate-600" :title="sampleOffer">
              仅收录代码　<strong class="text-teal-800">{{ sampleOffer }}</strong>
            </p>
            <template v-if="!sampleOffer">
              <p v-if="isItemPicker && choices.size" class="px-2.5 py-1.5 text-xs text-slate-600">
                {{ editableItem ? '从当前行开始，依次填入下方空白项目格。' : '所选项目依次添加到「测试前检查」下方' }}
              </p>
              <p v-if="readFailed || !choices.size" class="px-2 py-2 text-xs text-slate-500">
                {{ readFailed ? '暂时无法读取本机选项' : `暂无${label}选项，可在上方添加` }}
              </p>
              <ComboboxItem v-for="[id, item] in choices" :key="id" :value="item"
                class="flex cursor-pointer items-center justify-between rounded px-2.5 py-2 text-xs text-slate-700 data-[state=checked]:font-semibold data-[state=checked]:text-teal-700 data-highlighted:bg-teal-50">
                <span class="min-w-0 break-words">{{ options.labelOf(item) }}</span>
                <Check v-if="!isItemPicker && options.idFor(options.collectionValue(model)) === id" :size="14" class="shrink-0 text-teal-700" aria-hidden="true" />
              </ComboboxItem>
            </template>
          </ComboboxViewport>
        </ComboboxContent>
      </ComboboxPortal>
    </ComboboxRoot>
    <label v-if="!isCombobox" :for="inputId">{{ inputLabel || label }}</label>
    <div v-if="!isCombobox" class="relative">
      <slot v-if="field !== 'department' && !customerFilter" name="input" :id="inputId" :open="open" :toggle="toggle">
        <input :id="inputId" v-model="model" :aria-label="label" :placeholder="placeholder" autocomplete="off" :style="{ color }"
          :title="field === 'customer' ? model : undefined" :maxlength="field === 'customer' ? 32767 : undefined"
          :enterkeyhint="requireInput ? 'done' : undefined" @keydown.capture="confirmInput"
          @click="requireInput && toggle(true)" @input="requireInput && toggle(false)"
          aria-haspopup="menu" :aria-expanded="open" @keydown.down.prevent="toggle(true)">
      </slot>
      <DropdownMenu :open="open" @update:open="setMenuOpen">
        <DropdownMenuTrigger as-child>
          <button v-if="field === 'department' || customerFilter" :id="inputId" ref="trigger" type="button"
            :class="customerFilter ? 'customer-filter' : 'department-picker'" :aria-label="`选择${label}`" :aria-description="model"
            :title="model || (customerFilter ? '全部客户' : '选择申请部门')">
            {{ model || (customerFilter ? '全部客户' : '请选择部门') }}
            <ChevronDown class="absolute right-0.5 top-1/2 -translate-y-1/2 text-teal-800" :size="16" aria-hidden="true" />
          </button>
          <button v-else ref="trigger" type="button" :aria-label="`选择${label}`" :title="`选择${label}`"
            :disabled="arrowDisabled" :class="{ 'pointer-events-none opacity-40': arrowDisabled }"
            class="absolute inset-y-px right-px grid w-9 place-items-center rounded-r-md text-teal-800 hover:bg-teal-50 focus-visible:ring-2 focus-visible:ring-teal-600">
            <ChevronDown :size="16" aria-hidden="true" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" :side-offset="4" :aria-label="`${label}选项`" @close-auto-focus="afterMenuClose"
          class="max-h-[min(24rem,var(--reka-dropdown-menu-content-available-height))] max-w-[calc(100vw-1rem)] rounded-lg border border-slate-200 bg-white"
          :class="isDescription || field === 'reportPrefix' ? 'w-[21rem]' : 'w-60'">
          <div class="sticky -top-1.5 z-10 mb-1 flex flex-wrap gap-1 border-b border-slate-100 bg-white py-1">
            <DropdownMenuItem class="flex-1 justify-center gap-1 bg-teal-50 px-2 text-xs font-semibold text-teal-800 focus:bg-teal-100" @select="pending = 'add'">
              <Plus aria-hidden="true" />添加并收录
            </DropdownMenuItem>
            <DropdownMenuItem :disabled="!choices.size" class="gap-1 px-2 text-xs text-rose-700 focus:bg-rose-50 focus:text-rose-800" @select="pending = 'remove'">
              <Trash2 aria-hidden="true" />{{ field === 'department' ? '选择并删除' : '选择删除' }}
            </DropdownMenuItem>
          </div>
          <p v-if="readFailed || !choices.size" class="px-2 py-2 text-xs text-slate-500">
            {{ readFailed ? '暂时无法读取本机选项' : `暂无${label}选项，可在上方添加` }}
          </p>
          <DropdownMenuItem v-if="customerFilter" class="justify-between py-1.5 text-[13px]" @select="enterValue('')">
            全部客户<Check v-if="!model" class="text-teal-700" aria-hidden="true" />
          </DropdownMenuItem>
          <p v-if="appendDescription && choices.size" class="px-2 py-1.5 text-xs text-slate-600">当前格为空时先填本格，后续描述依次填入下方空格。</p>
          <DropdownMenuItem v-for="[id, item] in choices" :key="id" class="justify-between py-1.5 text-[13px]" @select="enterValue(item)">
            <span class="min-w-0 break-words" :class="{ 'whitespace-pre-wrap': isDescription }">{{ item }}</span>
            <Check v-if="!appendDescription && options.idFor(model) === id" class="text-teal-700" aria-hidden="true" />
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
    <Dialog :open="!!action" @update:open="show => { if (!show) action = undefined }">
      <DialogContent v-if="action" class="max-w-sm gap-3 bg-white p-5 text-sm" @close-auto-focus.prevent="restoreFocus">
        <DialogTitle class="pr-7 font-semibold text-teal-950">
          <template v-if="action === 'add'">添加{{ label }}</template>
          <template v-else>删除{{ label }}选项</template>
        </DialogTitle>
        <DialogDescription class="text-xs leading-5 text-slate-600">
          <template v-if="action === 'add' && editableItem">优先填入当前行，已有项目时顺延到下方空格。收录后可在本机当前厂区和账号下再次选用。</template>
          <template v-else-if="action === 'add' && isItemPicker">收录后，项目将添加到「测试前检查」下方。当前账号下次可在本机当前厂区直接选择。</template>
          <template v-else-if="action === 'add' && isSample">只收录代码，数量保留在本次表格里。下次填写数量后可直接选择代码。</template>
          <template v-else-if="action === 'add' && appendDescription">收录后先填当前格，已有内容时顺延到下方空格。当前账号下次可在本机当前厂区直接选择。</template>
          <template v-else-if="action === 'add' && customerFilter">收录后按该客户筛选文档，当前账号下次可在本机当前厂区直接选择。</template>
          <template v-else-if="action === 'add'">收录后填入本次申请，当前账号下次可在本机当前厂区直接选择。</template>
          <template v-else>可多选。只从本机当前厂区和账号的选项中移除，已填申请单保持不变。</template>
        </DialogDescription>
        <form class="flex min-h-0 flex-col gap-3" @submit.stop.prevent="confirm">
          <label v-if="action === 'add'" class="grid gap-1.5 text-xs font-medium text-slate-700">
            {{ isSample ? '样板数代码' : label }}
            <textarea v-if="isDescription" v-model="name" :placeholder="placeholder" maxlength="32767" rows="4"
              class="max-h-[40dvh] w-full resize-y rounded-lg border border-teal-200 px-2.5 py-2 text-sm outline-none focus:ring-2 focus:ring-teal-600" @input="error = ''" />
            <input v-else v-model="name" autocomplete="off" :placeholder="isSample ? '填写代码，如 ACC' : placeholder" maxlength="32767"
              :inputmode="options.isDefectCount ? 'numeric' : undefined"
              class="h-9 w-full rounded-lg border border-teal-200 px-2.5 text-sm outline-none focus:ring-2 focus:ring-teal-600" @input="error = ''">
          </label>
          <div v-else role="group" :aria-label="`选择要删除的${label}`"
            class="max-h-[min(45dvh,20rem)] min-h-0 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200">
            <label v-for="[id, item] in choices" :key="id" class="flex cursor-pointer items-center gap-2.5 px-3 py-2 text-[13px] hover:bg-slate-50 has-checked:bg-rose-50">
              <input v-model="selected" :value="id" type="checkbox" class="size-4 shrink-0 accent-rose-700" @change="error = ''">
              <span class="min-w-0 break-words" :class="{ 'whitespace-pre-wrap': isDescription }">{{ options.labelOf(item) }}</span>
            </label>
          </div>
          <p v-if="error" role="alert" class="text-xs text-rose-700">{{ error }}</p>
          <p v-else-if="action === 'add' && existing" role="status" class="break-words text-xs text-teal-800">{{ isDescription ? '此描述已收录，可直接选用。' : `已有「${existing}」，可直接选用。` }}</p>
          <p v-else-if="action === 'add' && isSample && name.trim() && !proposed" role="status" class="text-xs text-slate-600">请填写代码，纯数字不收录。</p>
          <p v-else-if="action === 'add' && proposed !== name" role="status" class="break-words text-xs text-teal-800">仅收录代码「{{ proposed }}」</p>
          <div class="flex flex-wrap items-center justify-end gap-2 text-xs">
            <span v-if="action === 'remove'" role="status" class="mr-auto text-slate-600" :class="{ 'max-[380px]:basis-full': removingResults }">已选 {{ selected.length }} 项</span>
            <button type="button" class="h-8 rounded-lg border border-slate-200 px-3 hover:bg-slate-50" @click="action = undefined">取消</button>
            <button type="submit" class="h-8 rounded-lg px-3 font-semibold text-white disabled:opacity-50"
              :class="action === 'add' ? 'bg-teal-800 hover:bg-teal-900' : 'bg-rose-700 hover:bg-rose-800'"
              :disabled="action === 'add' ? !proposed.trim() : !selected.length">
              <template v-if="action === 'remove'">{{ removingResults ? '选择删除' : '确认删除' }}</template>
              <template v-else>{{ existing ? '选用已有项' : '添加并收录' }}</template>
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  </div>
</template>

<style scoped>
.qae-field > label:first-child { font-size: 12px; }
.qae-field input { min-height: 36px; padding-right: 38px; border-radius: 7px; font-size: 13px; }
</style>
