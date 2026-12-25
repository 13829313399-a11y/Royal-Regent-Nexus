<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Building2, Pencil, Plus, Trash2 } from '@lucide/vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import type { ShippingFactoryMapping, ShippingFactoryProfile } from './contracts'
import { newId } from './ids'
import { useShippingAccess } from './useShippingAccess'

const props = defineProps<{ profile: ShippingFactoryProfile }>()
const { canWrite } = useShippingAccess(() => props.profile.factoryId)
const emit = defineEmits<{ notify: [message: string] }>()

type Row = ShippingFactoryMapping & { id: string }
type SavedMappings = { rows?: Row[]; [key: string]: unknown }
const storagePrefix = 'shipping-factory-mapping:'
const rows = ref<Row[]>([])
const addButton = ref<HTMLButtonElement>()
const showForm = ref(false)
const editingId = ref<string>()
const pendingDelete = ref<string>()
const storageError = ref(false)
const formError = ref('')
const form = reactive<ShippingFactoryMapping>({ english: '', chinese: '', local: true })
let formTrigger: HTMLElement | null = null

function readSavedMappings() {
  try {
    const value: SavedMappings | Row[] | null = JSON.parse(
      window.localStorage.getItem(storagePrefix + props.profile.factoryId) ?? 'null',
    )
    return value && typeof value === 'object' ? value : null
  } catch {
    return null
  }
}

function loadRows() {
  const saved = readSavedMappings()
  const storedRows = Array.isArray(saved) ? saved : saved?.rows
  rows.value = Array.isArray(storedRows)
    ? storedRows
        .filter(row => row && typeof row.english === 'string' && typeof row.chinese === 'string')
        .map((row, index) => ({ ...row, id: row.id || `legacy:${index}` }))
    : props.profile.factoryMappings.map((row, index) => ({ ...row, id: `default:${index}` }))
  pendingDelete.value = undefined
  storageError.value = false
}

function saveRows(nextRows: Row[]) {
  if (!canWrite.value) return false
  try {
    const saved = readSavedMappings()
    const previous = saved && !Array.isArray(saved) ? saved : {}
    window.localStorage.setItem(
      storagePrefix + props.profile.factoryId,
      JSON.stringify({ ...previous, rows: nextRows }),
    )
  } catch {
    storageError.value = true
    return false
  }
  rows.value = nextRows
  storageError.value = false
  return true
}

function onMappingsStored(event: StorageEvent) {
  if (event.key === storagePrefix + props.profile.factoryId || event.key === null) loadRows()
}

function openForm(row: Row | null, event: MouseEvent) {
  if (!canWrite.value) return
  pendingDelete.value = undefined
  editingId.value = row?.id
  formError.value = ''
  formTrigger = event.currentTarget as HTMLElement
  Object.assign(form, { english: row?.english ?? '', chinese: row?.chinese ?? '', local: row?.local ?? true })
  showForm.value = true
}

function restoreFormFocus(event: Event) {
  event.preventDefault()
  const target = formTrigger?.isConnected ? formTrigger : addButton.value
  target?.focus()
  formTrigger = null
}

function submit() {
  const english = form.english.trim()
  const chinese = form.chinese.trim()
  if (!english || !chinese) {
    formError.value = '请填写英文名称和中文简称。'
    return
  }

  const id = editingId.value
  if (id && !rows.value.some(row => row.id === id)) {
    formError.value = '此映射已移除，请重新打开表单。'
    return
  }

  const row = { id: id ?? newId(), english, chinese, local: form.local }
  const next = id ? rows.value.map(current => current.id === id ? row : current) : [row, ...rows.value]
  if (!saveRows(next)) {
    formError.value = '浏览器未能保存本次修改，请重试。'
    return
  }
  showForm.value = false
  emit('notify', `已保存工厂映射 ${english}`)
}

function remove(row: Row) {
  if (!canWrite.value) return
  if (pendingDelete.value !== row.id) {
    pendingDelete.value = row.id
    return
  }
  if (!saveRows(rows.value.filter(current => current.id !== row.id))) return
  pendingDelete.value = undefined
  addButton.value?.focus()
  emit('notify', `已删除工厂映射 ${row.english}`)
}

watch([() => props.profile.factoryId, canWrite], () => {
  showForm.value = false
  loadRows()
}, { immediate: true })
onMounted(() => window.addEventListener('storage', onMappingsStored))
onBeforeUnmount(() => window.removeEventListener('storage', onMappingsStored))
</script>

<template>
  <section class="enterprise-panel overflow-hidden rounded-xl" aria-label="工厂映射管理" @keydown.esc="pendingDelete = undefined">
    <header class="flex items-center justify-between gap-3 border-b border-emerald-100 px-4 py-4">
      <div class="flex items-center gap-2.5">
        <Building2 class="size-4 text-emerald-700" aria-hidden="true" />
        <h2 class="text-base font-bold text-emerald-950">工厂映射管理</h2>
        <span class="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-emerald-900">{{ rows.length }}</span>
      </div>
      <button
        v-if="canWrite" ref="addButton" type="button"
        class="inline-flex h-8 items-center gap-1 rounded-md bg-emerald-700 px-3 text-xs font-semibold text-white hover:bg-emerald-800 focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-2"
        @click="openForm(null, $event)"
      ><Plus class="size-3.5" aria-hidden="true" />新增</button>
      <span v-else class="text-xs text-slate-600">仅查看</span>
    </header>

    <p v-if="storageError && !showForm" role="alert" class="bg-rose-50 px-4 py-2 text-xs text-rose-800">
      浏览器未能保存本次修改，请重试。
    </p>

    <div class="overflow-x-auto p-3">
      <table class="w-full min-w-[520px] border-collapse border border-emerald-100 text-left text-xs">
        <thead class="bg-emerald-50 font-semibold text-emerald-900">
          <tr>
            <th scope="col" class="px-3 py-3">英文名称</th>
            <th scope="col" class="w-32 border-l border-emerald-100 px-2 py-3 text-center">中文简称</th>
            <th scope="col" class="w-20 border-l border-emerald-100 px-3 py-3 text-center">本厂</th>
            <th v-if="canWrite" scope="col" class="w-32 border-l border-emerald-100 px-3 py-3 text-center">操作</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-emerald-100 border-t border-emerald-100">
          <tr v-for="row in rows" :key="row.id" class="bg-white hover:bg-emerald-50/50 focus-within:bg-emerald-50/50">
            <td class="break-words px-3 py-3 text-slate-900">{{ row.english }}</td>
            <td class="border-l border-emerald-100 px-2 py-3 text-center">
              <span class="inline-block max-w-full break-words rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] text-emerald-800">{{ row.chinese }}</span>
            </td>
            <td class="border-l border-emerald-100 px-3 py-3 text-center">
              <span class="inline-block rounded border px-1.5 py-0.5 text-[11px]"
                :class="row.local ? 'border-emerald-200 bg-emerald-50 text-emerald-700' : 'border-slate-200 bg-slate-100 text-slate-600'">{{ row.local ? '是' : '否' }}</span>
            </td>
            <td v-if="canWrite" class="border-l border-emerald-100 px-2 py-2 text-center">
              <div class="flex flex-col items-center gap-1">
                <button type="button" class="inline-flex items-center gap-0.5 font-medium text-emerald-700 hover:text-emerald-900"
                  @click="openForm(row, $event)"><Pencil class="size-3" aria-hidden="true" />编辑</button>
                <button type="button" class="inline-flex items-center gap-0.5 whitespace-nowrap font-medium text-rose-700 hover:text-rose-900"
                  @click="remove(row)"><Trash2 class="size-3" aria-hidden="true" />{{ pendingDelete === row.id ? '确认删除' : '删除' }}</button>
              </div>
            </td>
          </tr>
          <tr v-if="!rows.length"><td :colspan="canWrite ? 4 : 3" class="px-4 py-10 text-center text-slate-500">暂无工厂映射</td></tr>
        </tbody>
      </table>
    </div>

    <Dialog v-model:open="showForm">
      <DialogContent class="max-w-md gap-2" :show-close-button="false" @close-auto-focus="restoreFormFocus">
        <DialogTitle class="text-emerald-950">{{ editingId ? '编辑工厂映射' : '新增工厂映射' }}</DialogTitle>
        <DialogDescription class="sr-only">填写英文名称、中文简称并选择本厂状态。</DialogDescription>
        <form @submit.prevent="submit">
          <label class="mt-2 block text-xs font-semibold text-slate-700">
            英文名称
            <input v-model="form.english" class="mt-1 h-9 w-full rounded-lg border border-emerald-200 px-2 text-xs outline-none focus:border-emerald-500 focus:ring-2 focus:ring-emerald-500/15" required>
          </label>
          <label class="mt-2 block text-xs font-semibold text-slate-700">
            中文简称
            <input v-model="form.chinese" class="mt-1 h-9 w-full rounded-lg border border-emerald-200 px-2 text-xs outline-none focus:border-emerald-500 focus:ring-2 focus:ring-emerald-500/15" required>
          </label>
          <label class="mt-3 inline-flex items-center gap-2 text-xs text-slate-700"><input v-model="form.local" type="checkbox" class="accent-emerald-700">本厂</label>
          <p v-if="formError" class="mt-2 text-xs text-rose-700" role="alert">{{ formError }}</p>
          <div class="mt-4 flex justify-end gap-2">
            <button type="button" class="h-8 rounded-md border border-emerald-200 px-3 text-xs font-semibold text-emerald-800 hover:bg-emerald-50" @click="showForm = false">取消</button>
            <button type="submit" class="h-8 rounded-md bg-emerald-700 px-4 text-xs font-semibold text-white hover:bg-emerald-800">保存</button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  </section>
</template>
