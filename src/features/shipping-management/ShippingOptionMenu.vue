<script setup lang="ts">
import { computed, nextTick, onDeactivated, ref, useId, watch } from 'vue'
import { Check, ChevronDown, Plus, Trash2 } from '@lucide/vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { useShippingOptionStorage, type SavedOptions, type ShippingOptionKind } from './useShippingOptionStorage'
import { isShippingFactory } from './contracts'

type Action = 'add' | 'delete'

const props = defineProps<{
  factoryId: string
  kind: ShippingOptionKind
  label: string
  modelValue?: string
  selectedValues?: readonly string[]
  options: readonly string[]
  maxLength?: number
  showDeleteAll?: boolean
  rowNumber?: number
  optionKey?: (name: string) => string
  notice?: string
}>()
const emit = defineEmits<{ 'update:modelValue': [value: string]; open: [] }>()
const { storageKey, readSaved, writeSaved } = useShippingOptionStorage(() => props.factoryId, () => props.kind)
const isMapping = computed(() => props.kind === 'factoryCarrier' || props.kind === 'factoryCustomer')
const isCarrier = computed(() => props.kind === 'carrier' || props.kind === 'factoryCarrier')
const isSheetField = computed(() => [
  'shipper', 'warehouseManager', 'consolidation', 'containerNo', 'loadingNote', 'destinationCountry', 'originPort', 'originPortDetail', 'sharedTruck', 'warehouseAddress',
].includes(props.kind))
const canCollect = computed(() => isShippingFactory(props.factoryId))
const rowLabel = computed(() => props.rowNumber ? `第${props.rowNumber}行` : '')
const listLabel = computed(() => props.kind === 'recipient' ? '收件人和第二收件人共用的' : props.label)
const inputId = useId()
const trigger = ref<HTMLButtonElement>()
const open = ref(false)
const action = ref<Action>()
const pendingAction = ref<Action | 'deleteAll'>()
const selected = ref(new Set<string>())
const name = ref('')
const error = ref('')
const saved = ref<SavedOptions>({ added: [], hidden: [] })
const readFailed = ref(false)

function key(value: string) {
  return props.optionKey?.(value) ?? value.normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase()
}

const choices = computed(() => {
  const names = new Map<string, string>()
  const hidden = new Set(saved.value.hidden)
  for (const value of [...saved.value.added, ...props.options]) {
    const id = key(value)
    if (id && !hidden.has(id) && !names.has(id)) names.set(id, value)
  }
  return names
})
const existing = computed(() => choices.value.get(key(name.value)))
const checkedKeys = computed(() => new Set((props.selectedValues ?? [props.modelValue ?? '']).map(key)))
// Only remove visible choices the user selected, even if the list refreshes before confirmation.
const selectedIds = computed(() => new Set([...selected.value].filter(id => choices.value.has(id))))
const allSelected = computed(() => choices.value.size > 0 && selectedIds.value.size === choices.value.size)

function toggleAll() {
  selected.value = allSelected.value ? new Set() : new Set(choices.value.keys())
}

function persist(next: SavedOptions) {
  writeSaved(next)
  saved.value = next
}

function onOpen(value: boolean) {
  open.value = value
  if (!value) return
  emit('open')
  if (canCollect.value) {
    try {
      saved.value = readSaved()
      readFailed.value = false
    } catch {
      saved.value = { added: [], hidden: [] }
      readFailed.value = true
    }
  }
}

function afterMenuClose(event: Event) {
  // Let the menu release keyboard focus before opening the dialog.
  if (!pendingAction.value) return
  event.preventDefault()
  const current = props.modelValue?.trim() ?? ''
  name.value = choices.value.has(key(current)) ? '' : current
  error.value = ''
  const requested = pendingAction.value
  selected.value = requested === 'deleteAll' ? new Set(choices.value.keys()) : new Set()
  action.value = requested === 'deleteAll' ? 'delete' : requested
  pendingAction.value = undefined
}

function restoreFocus() {
  void nextTick(() => trigger.value?.focus({ preventScroll: true }))
}

function save() {
  const value = name.value.trim()
  if (!canCollect.value || action.value !== 'add' || !value) return
  if (props.maxLength && value.length > props.maxLength) {
    error.value = `${props.label}最多 ${props.maxLength} 个字符。`
    return
  }
  if ((props.kind === 'destinationCountry' || props.kind === 'originPortDetail') && !key(value)) {
    error.value = props.kind === 'originPortDetail' ? '请填写有效的详细地址。' : '请填写有效的目的国名称。'
    return
  }
  if ((isMapping.value || isCarrier.value) && (!key(value) || value.length > 200)) {
    error.value = `请填写有效的${props.label}名称，最多 200 个字符。`
    return
  }
  if (isCarrier.value && /[;；]/.test(value)) {
    error.value = '请每次收录一家运输公司。'
    return
  }
  try {
    // Another sheet or tab may have added a name while the dialog was open.
    saved.value = readSaved()
    if (!existing.value) {
      persist({
        added: [value, ...saved.value.added],
        hidden: saved.value.hidden.filter(id => id !== key(value)),
      })
    }
  } catch {
    error.value = '未能收录，请检查浏览器的本地存储后重试。'
    return
  }
  emit('update:modelValue', existing.value ?? value)
  action.value = undefined
}

function removeSelected() {
  const ids = selectedIds.value
  if (!canCollect.value || action.value !== 'delete' || !ids.size) return
  try {
    const latest = readSaved()
    // A deleted name must stay hidden even when another document supplies it again.
    const hidden = new Set(latest.hidden)
    for (const id of ids) {
      if (isMapping.value || isCarrier.value || props.kind === 'brand' || props.kind === 'destinationCountry' || props.kind === 'originPortDetail'
        || props.options.some(option => key(option) === id)) hidden.add(id)
    }
    persist({ added: latest.added.filter(value => !ids.has(key(value))), hidden: [...hidden] })
    action.value = undefined
  } catch {
    error.value = '未能删除，请检查浏览器的本地存储后重试。'
  }
}

function close() {
  pendingAction.value = undefined
  open.value = false
  action.value = undefined
  saved.value = { added: [], hidden: [] }
}
watch(storageKey, close)
onDeactivated(close)
</script>

<template>
  <DropdownMenu :open="open" @update:open="onOpen">
    <DropdownMenuTrigger as-child>
      <button ref="trigger" type="button" :aria-label="`${rowLabel}选择${label}`" :title="`选择${label}`"
        class="inline-flex items-center border-emerald-100 text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-400"
        :class="rowNumber && kind !== 'loadingNote' ? 'h-7 justify-center rounded-r border bg-white focus-visible:ring-inset'
          : 'absolute inset-y-px right-px w-8 justify-center rounded-r-lg border-l'">
        <ChevronDown class="size-4 shrink-0" aria-hidden="true" />
      </button>
    </DropdownMenuTrigger>
    <DropdownMenuContent align="end" :side-offset="4" :aria-label="`${rowLabel}${label}选项`"
      class="max-h-[min(32rem,var(--reka-dropdown-menu-content-available-height))] max-w-[calc(100vw-1.5rem)] rounded-lg border border-emerald-100 bg-white"
      :class="showDeleteAll ? 'w-72' : 'w-56'"
      @close-auto-focus="afterMenuClose">
      <div v-if="canCollect" class="sticky -top-1.5 z-10 flex gap-1 border-b border-slate-100 bg-white py-1">
        <DropdownMenuItem class="flex-1 justify-center gap-1 whitespace-nowrap bg-emerald-50 px-2 py-2 text-xs font-semibold text-emerald-800 focus:bg-emerald-100 focus:text-emerald-950" @select="pendingAction = 'add'">
          <Plus class="size-3.5" aria-hidden="true" />添加并收录
        </DropdownMenuItem>
        <DropdownMenuItem :disabled="!choices.size" class="justify-center gap-1 whitespace-nowrap px-2 py-2 text-xs text-rose-700 focus:bg-rose-50 focus:text-rose-800 disabled:opacity-50" @select="pendingAction = 'delete'">
          <Trash2 class="size-3.5" aria-hidden="true" />选择删除
        </DropdownMenuItem>
        <DropdownMenuItem v-if="showDeleteAll" :disabled="!choices.size" class="justify-center whitespace-nowrap px-2 py-2 text-xs text-rose-700 focus:bg-rose-50 focus:text-rose-800 disabled:opacity-50" @select="pendingAction = 'deleteAll'">
          全部删除
        </DropdownMenuItem>
      </div>
      <DropdownMenuLabel v-if="readFailed || notice || !choices.size" class="text-[11px] font-normal text-slate-500">
        {{ readFailed ? '暂时无法读取本机选项' : notice || `暂无可选${label}，可在上方添加` }}
      </DropdownMenuLabel>
      <DropdownMenuItem v-for="[id, option] in choices" :key="id" class="justify-between px-2 py-1.5 text-[12px]" @select="emit('update:modelValue', option)">
        <span class="min-w-0 break-words">{{ option }}</span>
        <Check v-if="checkedKeys.has(id)" class="size-3.5 shrink-0 text-emerald-700" aria-hidden="true" />
      </DropdownMenuItem>
    </DropdownMenuContent>
  </DropdownMenu>
  <Dialog :open="!!action" @update:open="value => { if (!value) action = undefined }">
    <DialogContent v-if="action === 'add'" class="max-w-sm gap-4 bg-white p-5 text-sm" @close-auto-focus.prevent="restoreFocus">
      <div class="space-y-1 pr-7">
        <DialogTitle class="font-semibold text-emerald-950">添加{{ label }}</DialogTitle>
        <DialogDescription v-if="kind === 'carrier'" class="text-xs leading-5 text-slate-500">收录后填入当前表头。本浏览器内，同一账号在本厂区的 DK 柜单、W 柜单和车单中都可选用。</DialogDescription>
        <DialogDescription v-else-if="isMapping" class="text-xs leading-5 text-slate-500">收录后填入当前映射。下次用本账号在本浏览器打开同一厂区时可直接选择。</DialogDescription>
        <DialogDescription v-else-if="isSheetField" class="text-xs leading-5 text-slate-500">收录后填入当前单据{{ rowLabel }}。下次在本浏览器使用同一账号和厂区时可直接选择。</DialogDescription>
        <DialogDescription v-else class="text-xs leading-5 text-slate-500">保存后填入{{ rowLabel || '当前表头' }}，下次可在本浏览器当前账号的本厂区{{ listLabel }}选项中直接选择。</DialogDescription>
      </div>
      <form class="space-y-4" @submit.stop.prevent="save">
        <div class="space-y-1.5">
          <label :for="inputId" class="block text-xs font-medium text-slate-700">{{ label }}{{ isSheetField ? '' : kind === 'clerk' || kind === 'preparer' ? '姓名' : '名称' }}</label>
          <textarea v-if="kind === 'originPortDetail'" :id="inputId" v-model="name" rows="3" autocomplete="off" class="w-full resize-y rounded-lg border border-emerald-200 bg-white p-2.5 text-sm outline-none focus:border-emerald-600 focus:ring-2 focus:ring-emerald-100" @input="error = ''" />
          <input v-else :id="inputId" v-model="name" :maxlength="maxLength" autocomplete="off" class="h-9 w-full rounded-lg border border-emerald-200 bg-white px-2.5 text-sm outline-none focus:border-emerald-600 focus:ring-2 focus:ring-emerald-100" @input="error = ''">
          <p v-if="error" role="alert" class="text-xs text-rose-700">{{ error }}</p>
          <p v-else-if="existing" role="status" class="break-words text-xs text-emerald-700">已有「{{ existing }}」，可直接选用。</p>
        </div>
        <div class="flex justify-end gap-2">
          <button type="button" class="h-8 rounded-lg border border-slate-200 px-3 text-xs font-medium hover:bg-slate-50" @click="action = undefined">取消</button>
          <button type="submit" :disabled="!name.trim()" class="h-8 rounded-lg bg-emerald-700 px-3 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50">{{ existing ? '选用已有项' : '添加并收录' }}</button>
        </div>
      </form>
    </DialogContent>
    <DialogContent v-else-if="action === 'delete'" class="max-w-sm gap-3 bg-white p-5 text-sm" @close-auto-focus.prevent="restoreFocus">
      <div class="space-y-1 pr-7">
        <DialogTitle class="font-semibold text-emerald-950">删除{{ label }}选项</DialogTitle>
        <DialogDescription v-if="kind === 'carrier'" class="text-xs leading-5 text-slate-500">可多选。只从本机当前账号的本厂区制单选项中移除，邮件、已填单据和工厂映射不变。重新收录同名公司即可恢复。</DialogDescription>
        <DialogDescription v-else-if="kind === 'destinationCountry' || kind === 'originPortDetail'" class="text-xs leading-5 text-slate-500">可多选。仅从本机当前账号的本厂区选项中移除，已填内容不变。再次识别时仍会隐藏，可用「添加并收录」恢复。</DialogDescription>
        <DialogDescription v-else-if="isMapping || isSheetField" class="text-xs leading-5 text-slate-500">可多选。仅从本机当前账号的本厂区选项中移除，已填内容和历史记录不变。</DialogDescription>
        <DialogDescription v-else class="text-xs leading-5 text-slate-500">可多选。只影响本机当前账号的本厂区{{ listLabel }}选项，已填单据不变。需要时可重新收录。</DialogDescription>
      </div>
      <div role="group" :aria-label="`选择要删除的${label}`" class="min-h-0 max-h-[min(45dvh,20rem)] divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200">
        <label v-for="[id, option] in choices" :key="id"
          class="flex cursor-pointer items-center gap-2.5 px-3 py-2.5 text-[13px] text-slate-800 hover:bg-slate-50 has-checked:bg-rose-50 focus-within:ring-2 focus-within:ring-inset focus-within:ring-emerald-500">
          <input v-model="selected" type="checkbox" :value="id" class="size-4 shrink-0 accent-rose-700">
          <span class="min-w-0 break-words">{{ option }}</span>
        </label>
      </div>
      <p v-if="error" role="alert" class="text-xs text-rose-700">{{ error }}</p>
      <div class="flex flex-wrap items-center gap-2">
        <div class="flex items-center gap-2">
          <button type="button" :disabled="!choices.size"
            class="h-8 min-w-16 rounded-lg border border-emerald-200 px-2 text-xs font-medium text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-500 disabled:opacity-50"
            @click="toggleAll">{{ allSelected ? '取消全选' : '全选' }}</button>
          <span role="status" class="text-xs tabular-nums text-slate-500">已选 {{ selectedIds.size }} 项</span>
        </div>
        <div class="ml-auto flex gap-2">
          <button type="button" class="h-8 rounded-lg border border-slate-200 px-3 text-xs font-medium hover:bg-slate-50" @click="action = undefined">取消</button>
          <button type="button" :disabled="!selectedIds.size" class="h-8 rounded-lg bg-rose-700 px-3 text-xs font-semibold text-white hover:bg-rose-800 disabled:opacity-50" @click="removeSelected">确认删除</button>
        </div>
      </div>
    </DialogContent>
  </Dialog>
</template>
