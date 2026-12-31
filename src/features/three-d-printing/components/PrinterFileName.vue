<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{ name: string }>()
const title = computed(() => (props.name || '').replace(/(?:\.gcode)?\.3mf$|\.gcode$/i, '') || '文件名待上报')
const root = ref<HTMLElement>()
const lines = ref<string[]>([])
let observer: ResizeObserver | undefined

// Only remeasure when the column width or the file changes, never on progress updates.
function fit() {
  const el = root.value
  if (!el?.clientWidth) return
  const pen = document.createElement('canvas').getContext('2d')
  if (!pen) return
  const style = getComputedStyle(el)
  pen.font = style.fontWeight + ' ' + style.fontSize + ' ' + style.fontFamily
  const width = el.clientWidth - 2
  const fits = (s: string) => pen.measureText(s).width <= width
  const value = title.value
  if (fits(value)) { lines.value = [value]; return }
  const chars = Array.from(value)
  const longest = (part: (n: number) => string) => {
    let lo = 0, hi = chars.length
    while (lo < hi) {
      const n = Math.ceil((lo + hi) / 2)
      if (fits(part(n))) lo = n
      else hi = n - 1
    }
    return lo
  }
  let head = longest(n => chars.slice(0, n).join(''))
  // Prefer keeping a suffix such as “V3_0.16mm” together on the second line.
  for (let i = head; i > 0; i--) {
    if (/[ _-]/.test(chars[i - 1]!) && fits(chars.slice(i).join(''))) { head = i; break }
  }
  const rest = chars.slice(head).join('')
  // Versions, colors and left/right part identifiers often occur at the end.
  const tail = (n: number) => '…' + chars.slice(chars.length - n).join('')
  lines.value = [chars.slice(0, head).join(''), fits(rest) ? rest : tail(longest(tail))]
}
onMounted(() => {
  if (root.value && typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(fit)
    observer.observe(root.value)
  }
})
watch(title, fit, { flush: 'post' })
onBeforeUnmount(() => observer?.disconnect())
</script>
<template>
  <span ref="root" class="machine-file" :title="name || undefined" :aria-label="title">
    <template v-if="lines.length"><span v-for="(line, i) in lines" :key="i">{{ line }}</span></template>
    <template v-else>{{ title }}</template>
  </span>
</template>
