<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowUpRight, CornerDownLeft, Search, X } from '@lucide/vue'
import {
  DialogRoot,
  DialogPortal,
  DialogOverlay,
  DialogContent,
  DialogTitle,
  DialogDescription,
  DialogClose,
} from 'reka-ui'
import { useHomeAppearance } from '@/composables/useHomeAppearance'
import { useModuleEntryMotion } from '@/features/route-motion/useModuleEntryMotion'
import { searchLaunch, useCatalog, type Launch } from './catalog'
import { useIdentityScope } from './scope'

const route = useRoute(),
  router = useRouter(),
  identity = useIdentityScope()
const { effectiveMotion, density } = useHomeAppearance()
const { all, selected } = useCatalog()
const record = useModuleEntryMotion()
const open = ref(false),
  input = ref<HTMLInputElement>(),
  query = ref(''),
  index = ref(0)
const composing = ref(false)
let trigger: HTMLElement | null = null,
  navigating = false
const results = computed(() => searchLaunch(all.value, query.value))
function show(el: HTMLElement) {
  if (open.value) return
  trigger = el
  navigating = composing.value = false
  query.value = ''
  index.value = 0
  open.value = true
}
defineExpose({ show })
function restore(e: Event) {
  e.preventDefault()
  if (!navigating) {
    const fallback = document.querySelector<HTMLButtonElement>('.av-search')
    const destination = trigger?.isConnected && trigger.getClientRects().length ? trigger : fallback
    destination?.focus()
  }
  trigger = null
}
function shortcut(e: KeyboardEvent) {
  if (e.defaultPrevented || e.repeat || e.isComposing || e.keyCode === 229 || e.altKey || e.shiftKey) return
  const plain = !e.metaKey && !e.ctrlKey
  if (!(plain ? e.key === '/' : e.key.toLowerCase() === 'k')) return
  if (plain && (route.name === 'notification-center' || document.querySelector('#app-content [data-work-search]'))) return
  const target = e.target instanceof Element ? e.target : null
  const fromWorkSearch = !plain && !!target?.closest('[data-work-search]')
  if (
    (!fromWorkSearch && target?.closest(
      'input,textarea,select,[contenteditable]:not([contenteditable=false])',
    )) ||
    document.querySelector(
      'dialog[open],[role=dialog],[role=alertdialog],[data-reka-popper-content-wrapper],.topbar-surface [aria-controls=global-navigation][aria-expanded=true]',
    )
  )
    return
  e.preventDefault()
  show(document.activeElement as HTMLElement)
}
function go(e: MouseEvent | KeyboardEvent, item?: Launch) {
  if (!item || !open.value || !all.value.some((l) => l.key === item.key && l.to === item.to)) return
  if (item.to.startsWith('https://')) window.open(item.to, '_blank', 'noopener,noreferrer')
  else {
    record(e, item, item.to)
    navigating = true
    void router.push(item.to).then((failure) => {
      if (failure) document.querySelector<HTMLButtonElement>('.av-search')?.focus()
    })
  }
  open.value = false
}
function finishComposition(e: CompositionEvent) {
  composing.value = false
  query.value = (e.target as HTMLInputElement).value
}
function keys(e: KeyboardEvent) {
  if (composing.value || e.isComposing || e.keyCode === 229) return
  if (e.key === 'Enter') {
    e.preventDefault()
    go(e, results.value[index.value])
    return
  }
  if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(e.key) || !results.value.length) return
  e.preventDefault()
  const n = results.value.length
  index.value =
    e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : (index.value + (e.key === 'ArrowDown' ? 1 : -1) + n) % n
  void nextTick(() =>
    document.getElementById('av-result-' + index.value)?.scrollIntoView({ block: 'nearest' }),
  )
}
watch(
  [identity, () => route.fullPath],
  () => {
    open.value = false
    query.value = ''
  },
  { flush: 'sync' },
)
watch(results, () => {
  index.value = 0
  document.getElementById('av-list')?.scrollTo?.(0, 0)
})
onMounted(() => document.addEventListener('keydown', shortcut))
onUnmounted(() => document.removeEventListener('keydown', shortcut))
</script>
<template>
  <DialogRoot v-model:open="open"
    ><DialogPortal>
      <div data-home-experience="aurora-v5" :data-home-motion="effectiveMotion" :data-home-density="density">
        <DialogOverlay class="av-veil" />
        <DialogContent
          class="av-palette"
          @open-auto-focus.prevent="input?.focus()"
          @close-auto-focus="restore"
          @escape-key-down="
            (e) => {
              if (composing || e.isComposing || e.keyCode === 229) e.preventDefault()
            }
          "
        >
          <DialogTitle class="sr-only">搜索可用入口</DialogTitle>
          <DialogDescription class="sr-only"
            >查找部门、业务入口和工具。用上下键选择，回车打开。</DialogDescription
          >
          <div class="av-query">
            <Search :size="21" /><input
              ref="input"
              role="combobox"
              aria-label="搜索可用入口"
              aria-autocomplete="list"
              aria-expanded="true"
              aria-controls="av-list"
              :aria-activedescendant="results.length ? 'av-result-' + index : undefined"
              placeholder="搜索部门、业务入口或工具"
              autocomplete="off"
              @compositionstart="composing = true"
              @compositionend="finishComposition"
              @input="!composing && (query = ($event.target as HTMLInputElement).value)"
              @keydown="keys"
            />
            <DialogClose aria-label="关闭搜索"><X :size="20" /></DialogClose>
          </div>
          <p class="av-hint" role="status">
            {{ selected ? '当前厂区的可用入口' : '选择具体厂区后可搜索该厂业务入口' }} ·
            {{ results.length }} 项
          </p>
          <div id="av-list" role="listbox" aria-label="搜索结果">
            <div
              v-for="(item, i) in results"
              :id="'av-result-' + i"
              :key="item.key"
              role="option"
              :aria-selected="index === i"
              :data-route-entry-id="item.id"
              @pointermove="index = i"
              @mousedown.prevent
              @click="go($event, item)"
            >
              <span data-route-entry-icon><component :is="item.icon" :size="19" /></span
              ><span
                >{{ item.title }}<small>{{ item.note }}</small></span
              ><ArrowUpRight :size="16" />
            </div>
            <p v-if="!results.length" class="av-message">没有匹配的入口，请尝试名称或简称。</p>
          </div>
          <footer>↑ ↓ 选择　<CornerDownLeft :size="14" /> 打开　 Esc 关闭</footer>
        </DialogContent>
      </div>
    </DialogPortal></DialogRoot
  >
</template>
