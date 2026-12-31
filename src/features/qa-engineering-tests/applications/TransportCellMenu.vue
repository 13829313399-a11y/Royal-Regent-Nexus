<script setup lang="ts">
import { nextTick, onDeactivated, ref, shallowRef, watch } from 'vue'
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Rows2, SplitSquareHorizontal, Trash2, Type } from '@lucide/vue'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu'
import type { ApplicationForm } from './application'
import { editTransport, type TransportAction } from './transportEdits'
import { transportGrid, type transportLayout } from './transportLayout'
import { canDeleteTransportRow } from './transportStructure'

const props = defineProps<{ draft: ApplicationForm; layout: ReturnType<typeof transportLayout> }>()
const emit = defineEmits<{ fontMenu: [anchor: HTMLElement] }>()
const target = shallowRef<{ anchor: HTMLElement; key: string; row: number; col: number; part: number }>()
const open = ref(false)
const error = ref('')
const directions = [
  ['right', '向右合并', ArrowRight], ['down', '向下合并', ArrowDown],
  ['left', '向左合并', ArrowLeft], ['up', '向上合并', ArrowUp],
] as const

function show(event: Event, row: number, col: number, part = 0) {
  const anchor = (event.currentTarget as HTMLElement).closest<HTMLElement>('[data-cell]')
  const line = props.layout.tests[row]
  if (!anchor || !line || anchor.closest('fieldset:disabled')) return
  event.preventDefault()
  target.value = { anchor, key: line.key, row, col, part }
  error.value = ''
  open.value = true
}

function deleteRow(event: MouseEvent, row: number, key: string) {
  void apply('delete', { anchor: event.currentTarget as HTMLElement, row, key, col: transportGrid.columns.length - 1, part: 0 })
}

function restoreFocus() {
  const anchor = target.value?.anchor
  if (anchor) (anchor.querySelector('input') ?? anchor).focus({ preventScroll: true })
}

function disabled(action: TransportAction, cell = target.value) {
  if (!cell) return true
  const { row, col, key, part } = cell
  const extra = props.layout.tests[row]?.splits[col]?.length ?? 0
  if (extra) {
    if (action === 'right') return part >= extra
    if (action === 'left') return part === 0
    if (action === 'up' || action === 'down') return true
  }
  const span = props.layout.merges.find(m => row >= m.row && row < m.row + m.rowspan
    && col >= m.col && col < m.col + m.colspan)
  const { captionIndex, upperFooterIndex, boundaries } = props.layout
  const inBody = row >= captionIndex && row < upperFooterIndex
  switch (action) {
    case 'delete': return !canDeleteTransportRow(key)
    case 'split': return false
    case 'right': return col + (span?.colspan ?? 1) >= transportGrid.columns.length
    case 'left': return col === 0
    case 'down': {
      if (inBody) return false
      const next = row + (span?.rowspan ?? 1)
      return boundaries.includes(next) || next >= props.layout.tests.length
    }
    case 'up': return !inBody && (row === 0 || boundaries.includes(row))
    default: return false
  }
}

async function apply(action: TransportAction, cell = target.value) {
  if (!cell || cell.anchor.closest('fieldset:disabled') || disabled(action, cell)) return
  if (props.layout.tests[cell.row]?.key !== cell.key) {
    open.value = false
    return
  }
  const span = props.layout.merges.find(m => cell.row >= m.row && cell.row < m.row + m.rowspan
    && cell.col >= m.col && cell.col < m.col + m.colspan)
  const area = props.layout.shortcuts.find(item => cell.row >= item.start && cell.row < item.limit)?.area
  const divided = !!props.layout.tests[cell.row]?.splits[cell.col]?.length
  error.value = editTransport(props.draft, cell.key, cell.col, action, cell.part)
  if (error.value) return
  open.value = false
  const panel = cell.anchor.parentElement
  await nextTick()
  if (action === 'delete' && cell.key === 'check') {
    panel?.querySelector<HTMLButtonElement>('.restore-check')?.focus({ preventScroll: true })
    return
  }
  const added = action === 'above' || action === 'below'
  const offset = action === 'below' ? span?.rowspan ?? 1
    : action === 'up' && cell.row !== props.layout.captionIndex ? -1 : 0
  const shortcut = props.layout.shortcuts.find(item => item.area === area)
  const row = Math.min(cell.row + offset, (shortcut?.limit ?? props.layout.tests.length) - 1)
  const col = added ? 0 : cell.col - (action === 'left' && !divided ? 1 : 0)
  const part = action === 'split' && !span ? cell.part + 1
    : divided && (action === 'left' || action === 'right') ? cell.part - Number(action === 'left') : 0
  if (action === 'delete' && shortcut && row < shortcut.start) {
    panel?.querySelector<HTMLButtonElement>(`button[data-add-area="${shortcut.area}"]`)?.focus({ preventScroll: true })
    return
  }
  const address = transportGrid.columns[col] + String(props.layout.rowNumber(row)) + (part ? '-' + (part + 1) : '')
  const input = panel?.querySelector<HTMLInputElement>(`[data-cell="${address}"] input`)
  if (input) input.focus({ preventScroll: action === 'delete' })
  else if (action === 'delete') panel?.querySelector<HTMLButtonElement>('.add-cell button')?.focus({ preventScroll: true })
}

watch(() => props.draft, () => { open.value = false })
onDeactivated(() => { open.value = false })
defineExpose({ show, deleteRow })
</script>

<template>
  <DropdownMenu v-model:open="open" :modal="false">
    <DropdownMenuContent v-if="target" :reference="target.anchor" :side-offset="3" align="end" :collision-padding="8"
      class="z-[110] w-52 max-w-[calc(100vw-1rem)] bg-white text-slate-800" aria-label="单元格操作"
      @close-auto-focus.prevent @escape-key-down="restoreFocus">
      <DropdownMenuLabel class="flex justify-between text-teal-800">
        <span>{{ target.anchor.dataset.cell }} · {{ transportGrid.titles[target.col] }}</span>
      </DropdownMenuLabel>
      <DropdownMenuItem @select="emit('fontMenu', target.anchor)"><Type aria-hidden="true" />字体颜色</DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuItem v-for="[action, label, icon] in directions" :key="action"
        :disabled="disabled(action)" @select.prevent="apply(action)">
        <component :is="icon" aria-hidden="true" />{{ label }}
      </DropdownMenuItem>
      <DropdownMenuItem :disabled="disabled('split')" @select.prevent="apply('split')">
        <SplitSquareHorizontal aria-hidden="true" />拆分单元格
      </DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuItem @select.prevent="apply('above')"><Rows2 aria-hidden="true" />在上方添加行</DropdownMenuItem>
      <DropdownMenuItem @select.prevent="apply('below')"><Rows2 aria-hidden="true" />在下方添加行</DropdownMenuItem>
      <DropdownMenuItem v-if="canDeleteTransportRow(target.key)" variant="destructive" @select.prevent="apply('delete')">
        <Trash2 aria-hidden="true" />{{ target.key.startsWith('extra:') ? '删除新增行' : '删除此行' }}
      </DropdownMenuItem>
      <p v-if="error" role="alert" class="mx-1 my-1 rounded-md bg-rose-50 p-2 text-xs leading-5 text-rose-800">{{ error }}</p>
    </DropdownMenuContent>
  </DropdownMenu>
</template>
