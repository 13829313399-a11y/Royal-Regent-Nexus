<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

const props = withDefaults(defineProps<{ modelValue: string; storageKey: string; label?: string }>(), {
  label: '前缀',
})
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const options = ref<string[]>(['D'])
const open = ref(false)
const trigger = ref<HTMLButtonElement | null>(null)
const panel = ref<HTMLDivElement | null>(null)
const draft = ref('')
const storage = computed(() => `shipping-prefix:${props.storageKey}`)

watch(open, (visible, _, onCleanup) => {
  if (!visible) return
  function closeOutside(event: Event) {
    const target = event.target
    if (target instanceof Node && (trigger.value?.contains(target) || panel.value?.contains(target))) return
    open.value = false
  }
  document.addEventListener('pointerdown', closeOutside, true)
  document.addEventListener('focusin', closeOutside, true)
  onCleanup(() => {
    document.removeEventListener('pointerdown', closeOutside, true)
    document.removeEventListener('focusin', closeOutside, true)
  })
})

function onEscape(event: KeyboardEvent) {
  if (!open.value || event.isComposing) return
  event.stopPropagation()
  open.value = false
  trigger.value?.focus()
}

function load() {
  try {
    const saved = JSON.parse(window.localStorage?.getItem(storage.value) || '[]') as string[]
    if (Array.isArray(saved) && saved.length) {
      options.value = [...new Set(saved.map(item => String(item).toUpperCase().trim()).filter(Boolean))]
    } else {
      options.value = ['D']
    }
  } catch {
    options.value = ['D']
  }
  if (!options.value.includes(props.modelValue.toUpperCase())) options.value = [props.modelValue.toUpperCase(), ...options.value]
}

function save() {
  try { window.localStorage?.setItem(storage.value, JSON.stringify(options.value)) } catch { /* storage unavailable */ }
}

function choose(value: string) {
  const prefix = value.toUpperCase().replace(/[^A-Z]/g, '')
  if (!prefix) return
  emit('update:modelValue', prefix)
}

function add() {
  const prefix = draft.value.toUpperCase().replace(/[^A-Z]/g, '')
  if (!prefix) return
  if (!options.value.includes(prefix)) options.value = [...options.value, prefix]
  save()
  choose(prefix)
  draft.value = ''
}

function remove(value: string) {
  options.value = options.value.filter(item => item !== value)
  if (!options.value.length) options.value = ['D']
  save()
  if (props.modelValue === value) choose(options.value[0]!)
}

function clearAll() {
  options.value = ['D']
  save()
  choose('D')
}

watch(() => props.modelValue, value => {
  const prefix = value.toUpperCase().replace(/[^A-Z]/g, '') || 'D'
  if (!options.value.includes(prefix)) {
    options.value = [...options.value, prefix]
    save()
  }
})
onMounted(load)
</script>

<template>
  <div class="relative inline-flex min-w-0 items-center gap-1" @keydown.esc="onEscape">
    <select :value="modelValue" :aria-label="label" class="h-9 rounded-lg border border-emerald-100 bg-white px-1 text-[12px] font-bold text-emerald-900 outline-none" @change="choose(($event.target as HTMLSelectElement).value)">
      <option v-for="option in options" :key="option" :value="option">{{ option }}</option>
    </select>
    <button ref="trigger" type="button" :aria-expanded="open" class="h-7 rounded border border-emerald-200 px-1.5 text-[10px] font-semibold text-emerald-700" @click="open = !open">管理</button>
    <div v-if="open" ref="panel" class="absolute left-0 top-full z-40 mt-1 w-56 rounded-lg border border-slate-200 bg-white p-2 shadow-lg">
      <div class="flex gap-1">
        <input v-model="draft" maxlength="6" placeholder="输入字母，如 W / DEH" class="h-7 min-w-0 flex-1 rounded border border-slate-200 px-1.5 text-[11px]" @keydown.enter.prevent="add">
        <button type="button" class="h-7 rounded bg-emerald-700 px-2 text-[10px] font-semibold text-white" @click="add">添加</button>
      </div>
      <div class="mt-2 max-h-40 space-y-1 overflow-y-auto">
        <div v-for="option in options" :key="option" class="flex items-center justify-between rounded px-1 py-1 text-[11px] hover:bg-slate-50">
          <button type="button" class="font-semibold" @click="choose(option); open = false">{{ option }}</button>
          <button type="button" class="text-rose-500" @click="remove(option)">删除</button>
        </div>
      </div>
      <button type="button" class="mt-2 w-full rounded border border-rose-200 px-2 py-1 text-[10px] font-semibold text-rose-600" @click="clearAll">全部删除</button>
    </div>
  </div>
</template>
