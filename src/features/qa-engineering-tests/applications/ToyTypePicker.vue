<script setup lang="ts">
import type { ApplicationScope } from './factory'
import { computed, onDeactivated, ref, watch, type CSSProperties } from 'vue'
import { Check, ChevronDown, Plus, Trash2 } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { toyKey, toyName, toyTypes, type CustomToyType, type ToyType } from './application'
import { customToyTypes } from './customToyTypes'
import FunctionalToyOptions from './FunctionalToyOptions.vue'
import type { FunctionalExtras } from './functionalToyExtras'

const props = defineProps<{ scope: ApplicationScope; selected?: ToyType; position: CSSProperties }>()
const emit = defineEmits<{
  select: [type: ToyType, settings?: FunctionalExtras]
  closeMenu: [event: Event]
  removed: [count: number]
}>()
const open = defineModel<boolean>('open', { required: true })
const trigger = ref<HTMLButtonElement>()
const options = ref<InstanceType<typeof FunctionalToyOptions>>()
const preset = ref<ToyType | '新增'>('功能玩具')
const settingsOpen = ref(false)
const extraTypes = ref<CustomToyType[]>([])
const choices = computed(() => [...toyTypes, ...extraTypes.value])
const selectedName = computed(() => toyName(props.selected))
const readFailed = ref(false)
const deleting = ref(false)
const removed = ref<string[]>([])
const error = ref('')

watch(open, show => {
  if (!show) return
  try {
    extraTypes.value = customToyTypes(props.scope).list()
    readFailed.value = false
  } catch {
    readFailed.value = true
    extraTypes.value = []
  }
})

function configure(type: typeof preset.value) {
  preset.value = type
  settingsOpen.value = true
}

function startDelete() {
  removed.value = []
  error.value = ''
  deleting.value = true
}

function confirmDelete() {
  if (!removed.value.length) return
  try {
    customToyTypes(props.scope).remove(removed.value)
    deleting.value = false
    emit('removed', removed.value.length)
  } catch {
    error.value = '删除失败，请检查浏览器的本地存储后重试。'
  }
}

function closeMenu(event: Event) {
  if (!settingsOpen.value && !deleting.value) return emit('closeMenu', event)
  event.preventDefault()
  if (settingsOpen.value) options.value?.focusList()
}

onDeactivated(() => {
  open.value = settingsOpen.value = deleting.value = false
})
</script>

<template>
  <DropdownMenu v-model:open="open">
    <DropdownMenuTrigger as-child>
      <button ref="trigger" type="button" class="toy-picker" :style="position" aria-label="选择玩具类型"
        :class="{ compact: typeof selected === 'string' && selectedName !== selected }"
        :title="selectedName || '选择玩具类型或添加新类型'">
        <span class="truncate">{{ selectedName || '选择玩具类型' }}</span>
        <ChevronDown class="shrink-0" :size="14" aria-hidden="true" />
      </button>
    </DropdownMenuTrigger>
    <DropdownMenuContent align="start" :side-offset="3" aria-label="玩具类型" @close-auto-focus="closeMenu"
      class="z-[100] w-72 max-w-[calc(100vw-1rem)] rounded-lg border border-slate-200 bg-white shadow-md">
      <div v-for="choice in choices" :key="toyKey(choice)" class="flex items-center gap-1">
        <DropdownMenuItem class="min-w-0 flex-1 justify-between text-[13px]"
          :aria-current="toyKey(selected) === toyKey(choice)" @select="emit('select', choice)">
          <span class="min-w-0 break-all">{{ toyName(choice) }}</span>
          <Check v-if="toyKey(selected) === toyKey(choice)" class="text-teal-700" aria-hidden="true" />
        </DropdownMenuItem>
        <DropdownMenuItem aria-haspopup="dialog"
          :aria-label="toyName(choice) + (typeof choice === 'string' ? '加测项目' : '测试项目')"
          class="shrink-0 gap-1 bg-teal-50 px-2 text-xs font-semibold text-teal-800 focus:bg-teal-100"
          @select="configure(choice)">
          {{ typeof choice === 'string' ? '加测项目' : '测试项目' }} <ChevronDown aria-hidden="true" />
        </DropdownMenuItem>
      </div>
      <p v-if="readFailed" class="px-2 py-1 text-xs text-rose-700" role="alert">无法读取本机玩具类型，请重新打开。</p>
      <div class="sticky -bottom-1.5 mt-1 flex gap-1 border-t border-slate-100 bg-white pt-1">
        <DropdownMenuItem aria-haspopup="dialog" class="flex-1 justify-center gap-1 text-xs font-semibold text-teal-800 focus:bg-teal-50"
          :disabled="readFailed" @select="configure('新增')"><Plus aria-hidden="true" />添加玩具类型</DropdownMenuItem>
        <DropdownMenuItem aria-haspopup="dialog" class="flex-1 justify-center gap-1 text-xs text-rose-700 focus:bg-rose-50 focus:text-rose-800"
          :disabled="!extraTypes.length" @select="startDelete"><Trash2 aria-hidden="true" />删除玩具类型</DropdownMenuItem>
      </div>
    </DropdownMenuContent>
  </DropdownMenu>
  <FunctionalToyOptions ref="options" v-model:open="settingsOpen" :scope="scope" :anchor="trigger" :preset="preset"
    @apply="(type, tests) => emit('select', type, tests)" />
  <Dialog v-model:open="deleting">
    <DialogContent class="max-w-sm gap-3 bg-white p-5" @close-auto-focus.prevent="trigger?.focus({ preventScroll: true })">
      <DialogTitle class="pr-7 text-base font-semibold">删除玩具类型</DialogTitle>
      <DialogDescription class="text-sm leading-5 text-slate-600">
        删除所选类型和对应的测试项目设置。当前申请单、历史记录及已保存的文件都会保留。
      </DialogDescription>
      <div role="group" aria-label="选择要删除的玩具类型" class="max-h-[45dvh] min-h-0 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200">
        <label v-for="item in extraTypes" :key="item.id" class="flex cursor-pointer items-center gap-2 px-3 py-2 text-sm hover:bg-slate-50 has-checked:bg-rose-50">
          <input v-model="removed" type="checkbox" :value="item.id" class="size-4 shrink-0 accent-rose-700">
          <span class="break-all">{{ item.name }}</span>
        </label>
      </div>
      <p v-if="error" role="alert" class="text-xs text-rose-700">{{ error }}</p>
      <div class="flex items-center justify-end gap-2">
        <span class="mr-auto text-xs text-slate-600">已选 {{ removed.length }} 项</span>
        <Button type="button" variant="outline" size="sm" @click="deleting = false">取消</Button>
        <Button type="button" size="sm" class="bg-rose-700 text-white hover:bg-rose-800"
          :disabled="!removed.length" @click="confirmDelete">确认删除</Button>
      </div>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
.toy-picker {
  position: relative;
  z-index: 2;
  margin: 1px 2px 2px;
  min-width: 0;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-inline: 4px;
  border-radius: 4px;
  background: #eef7f5;
  color: var(--qae-teal-deep);
  font: inherit;
  cursor: pointer;
}
.toy-picker.compact {
  padding-inline: 2px;
  font-size: 13px;
  letter-spacing: -1px;
}
.toy-picker.compact svg { width: 12px; }
.toy-picker:hover, .toy-picker:focus-visible, .toy-picker[aria-expanded="true"] {
  outline: 1px solid #007466;
  outline-offset: -1px;
}
</style>
