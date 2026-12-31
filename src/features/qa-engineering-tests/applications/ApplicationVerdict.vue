<script setup lang="ts">
import { nextTick, onDeactivated, ref, watch } from 'vue'
import { Check, PaintBucket, Pipette, X } from '@lucide/vue'
import { PopoverAnchor, PopoverContent, PopoverPortal, PopoverRoot } from 'reka-ui'
import { verdictInk, verdictOptions, type ApplicationForm, type Verdict } from './application'

const form = defineModel<ApplicationForm>({ required: true })
const names = { ACC: '合格', Rej: '不合格', 参考: '参考' }
const colors = [
  ['绿色', '#16a34a'], ['红色', '#dc2626'], ['黄色', '#facc15'], ['蓝色', '#2563eb'], ['紫色', '#9333ea'], ['深灰色', '#334155'],
  ['浅绿', '#bbf7d0'], ['浅红', '#fecaca'], ['浅黄', '#fef08a'], ['浅蓝', '#bfdbfe'], ['浅紫', '#e9d5ff'], ['浅灰', '#e2e8f0'],
] as const
const active = ref<Verdict>()
let focusTarget: HTMLInputElement | null = null
let firstPress: { option: Verdict; verdict: ApplicationForm['verdict'] } | undefined

function boxStyle(option: Verdict) {
  const fill = form.value.verdictFills?.[option]
  return fill ? { backgroundColor: fill, color: verdictInk(fill) } : undefined
}

function remember(event: MouseEvent, option: Verdict) {
  // Two native clicks precede dblclick, including clicks forwarded by the label.
  if (event.detail === 1) firstPress = { option, verdict: form.value.verdict }
}

function openPicker(event: MouseEvent, option: Verdict) {
  if (firstPress?.option === option) form.value.verdict = firstPress.verdict
  firstPress = undefined
  focusTarget = (event.currentTarget as HTMLElement).querySelector('input')
  active.value = option
}

function closePicker() {
  active.value = undefined
  void nextTick(() => focusTarget?.focus({ preventScroll: true }))
}

function apply(option: Verdict, color?: string) {
  const fills = { ...form.value.verdictFills }
  if (color) fills[option] = color
  else delete fills[option]
  if (Object.keys(fills).length) form.value.verdictFills = fills
  else delete form.value.verdictFills
  closePicker()
}

function reset() {
  active.value = undefined
  firstPress = undefined
  focusTarget = null
}
watch(form, reset)
onDeactivated(reset)
</script>

<template>
  <div class="verdict" role="group" aria-label="总判定">
    <PopoverRoot v-for="{ id, value, label } in verdictOptions" :key="id" :open="active === value"
      @update:open="show => { if (!show && active === value) active = undefined }">
      <PopoverAnchor as-child>
        <label title="单击勾选，双击设置方框填充颜色" @mousedown.left="remember($event, value)"
          @dblclick.prevent="openPicker($event, value)">
          <input type="checkbox" :value="value" :checked="form.verdict === value"
            aria-description="单击勾选或取消，双击选择填充颜色"
            class="verdict-box" :style="boxStyle(value)"
            @change="form.verdict = form.verdict === value ? '' : value">{{ label }}
        </label>
      </PopoverAnchor>
      <PopoverPortal>
        <PopoverContent side="top" align="start" :side-offset="6" :collision-padding="10"
          :aria-label="names[value] + '方框填充颜色'" class="qae-verdict-picker"
          @close-auto-focus.prevent @escape-key-down="closePicker">
          <header>
            <PaintBucket :size="15" aria-hidden="true" />
            <strong>{{ names[value] }}方框填充颜色</strong>
            <button type="button" aria-label="关闭选色" @click="closePicker"><X :size="15" /></button>
          </header>
          <div class="swatches">
            <button v-for="[name, hex] in colors" :key="hex" type="button" :aria-label="name" :title="name"
              :aria-pressed="form.verdictFills?.[value] === hex" :style="{ backgroundColor: hex, color: verdictInk(hex) }"
              @click="apply(value, hex)">
              <Check v-if="form.verdictFills?.[value] === hex" :size="16" aria-hidden="true" />
            </button>
          </div>
          <footer>
            <label><Pipette :size="14" aria-hidden="true" />自定义颜色
              <input type="color" :value="form.verdictFills?.[value] || '#ffffff'" aria-label="自定义颜色"
                @change="apply(value, ($event.target as HTMLInputElement).value)">
            </label>
            <button type="button" @click="apply(value)">清除填充</button>
          </footer>
        </PopoverContent>
      </PopoverPortal>
    </PopoverRoot>
  </div>
</template>

<style scoped>
.verdict { display: grid; grid-template-columns: 237fr 262fr 325fr; grid-column: 2 / 13; user-select: none; }
:global(.qae-verdict-picker) {
  z-index: 100; width: min(254px, calc(100vw - 20px)); padding: 10px 12px;
  color: #183344; background: white; border: 1px solid #d5e1e5; border-radius: 12px;
  box-shadow: 0 5px 24px #0f233422; font: 13px/1.4 "Microsoft YaHei", sans-serif;
}
.qae-verdict-picker header, .qae-verdict-picker footer, .qae-verdict-picker label, .qae-verdict-picker button {
  display: flex; align-items: center; gap: 6px;
}
.qae-verdict-picker label, .qae-verdict-picker button { cursor: pointer; justify-content: center; border-radius: 5px; }
.qae-verdict-picker header button { margin-left: auto; width: 24px; height: 24px; }
.swatches { display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; padding: 10px 2px 12px; }
.swatches button { aspect-ratio: 1; box-shadow: inset 0 0 0 1px #0f233416; }
.swatches button:is(:hover, [aria-pressed="true"]), .qae-verdict-picker button:focus-visible, .qae-verdict-picker label:focus-within {
  outline: 2px solid #087368; outline-offset: 2px;
}
.qae-verdict-picker footer { justify-content: space-between; padding-top: 7px; border-top: 1px solid #e2e8f0; }
.qae-verdict-picker footer :is(label,button) { position: relative; padding: 5px 7px; color: #056458; font-size: 12px; }
.qae-verdict-picker footer :is(label,button):hover, .qae-verdict-picker header button:hover { background: #ebf8f6; }
.qae-verdict-picker input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
</style>
