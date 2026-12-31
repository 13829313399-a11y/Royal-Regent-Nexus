<script setup lang="ts">
import { onDeactivated, ref, shallowRef, watch } from 'vue'
import { Check, ChevronDown, Pipette, X } from '@lucide/vue'
import { PopoverAnchor, PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { verdictInk } from './application'

const props = defineProps<{ target?: { label: string; column: string; color?: string | null } }>()
const emit = defineEmits<{ apply: [color?: string]; column: [] }>()
const palette = [
  ['黑色', '#000000'], ['深灰', '#475569'], ['灰色', '#808080'], ['浅灰', '#CBD5E1'],
  ['白色', '#FFFFFF'], ['深红', '#C00000'], ['红色', '#FF0000'], ['橙色', '#FFC000'],
  ['黄色', '#FFFF00'], ['浅绿', '#92D050'], ['绿色', '#00B050'], ['青色', '#00B0F0'],
  ['天蓝', '#0070C0'], ['蓝色', '#0000FF'], ['深蓝', '#002060'], ['紫色', '#7030A0'],
  ['棕色', '#92400E'], ['橙红', '#EA580C'], ['深绿', '#166534'], ['墨绿', '#00665C'],
  ['蓝绿', '#0E7490'], ['靛蓝', '#4338CA'], ['紫红', '#A21CAF'], ['玫红', '#DB2777'],
] as const
const last = ref('#0000FF')
const open = ref(false)
const anchor = shallowRef<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
function show(cell: HTMLElement) {
  anchor.value = cell
  open.value = true
}
function close() {
  open.value = false
  anchor.value = undefined
}
function apply(color?: string) {
  if (!props.target || trigger.value?.closest('fieldset:disabled')) return
  if (color) last.value = color.toUpperCase()
  emit('apply', color?.toUpperCase())
  close()
}
watch(() => !!props.target, active => { if (!active) close() })
onDeactivated(close)
defineExpose({ show })
</script>

<template>
  <PopoverRoot :open="open" @update:open="value => value ? open = true : close()">
    <PopoverAnchor as-child :reference="anchor">
      <div class="font-tool" role="group" aria-label="运输报告字体颜色">
        <button type="button" class="quick" :disabled="!target" :aria-label="'应用字体颜色 ' + last"
          :title="target ? '使用上次颜色 ' + last : '请先选中运输报告单元格'" @click="apply(last)">
          <span :style="{ borderColor: last }">A</span>
        </button>
        <PopoverTrigger as-child>
          <button ref="trigger" type="button" class="choose" aria-label="字体颜色" title="单击选格，拖动或按住 Shift 点击可多选">
            字体颜色<ChevronDown :size="14" aria-hidden="true" />
          </button>
        </PopoverTrigger>
      </div>
    </PopoverAnchor>
    <PopoverPortal>
      <PopoverContent class="transport-color-popup" aria-label="选择字体颜色" align="start" :side-offset="6"
        :collision-padding="10" @close-auto-focus="anchor && $event.preventDefault()">
        <div class="title">
          <strong>{{ target?.label ?? '字体颜色' }}</strong>
          <button type="button" class="close" aria-label="关闭选色" @click="close"><X :size="16" /></button>
        </div>
        <template v-if="target">
          <div class="options">
            <button type="button" class="automatic" title="恢复该格默认字体颜色" @click="apply()">
              <span aria-hidden="true"></span>自动颜色
              <Check v-if="target.color === undefined" :size="14" aria-hidden="true" />
            </button>
            <button type="button" :title="'选中整列 · ' + target.column" @click="emit('column')">选中整列</button>
          </div>
          <div class="swatches">
            <button v-for="[name, hex] in palette" :key="hex" type="button" :aria-label="name" :title="name"
              :style="{ backgroundColor: hex, color: verdictInk(hex) }" :aria-pressed="target.color?.toUpperCase() === hex"
              @click="apply(hex)">
              <Check v-if="target.color?.toUpperCase() === hex" :size="16" aria-hidden="true" />
            </button>
          </div>
          <label class="custom">
            <Pipette :size="15" aria-hidden="true" />自定义颜色
            <input type="color" :value="target.color || last" aria-label="自定义字体颜色"
              @change="apply(($event.target as HTMLInputElement).value)">
          </label>
        </template>
        <p v-else>先点选运输报告的单元格，再选择颜色。按住 Shift 点击另一格可选中一片区域。</p>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>

<style scoped>
.font-tool {
  display: inline-flex; align-items: stretch; background: white; border: 1px solid #cbdcde;
  border-radius: 7px; color: #123c39; font: 600 13px/1.3 var(--font-sans, sans-serif); white-space: nowrap;
}
.font-tool button, .transport-color-popup button, .custom {
  display: inline-flex; align-items: center; justify-content: center; gap: 5px; cursor: pointer;
  border-radius: 5px; padding: 4px 7px;
}
.quick { width: 32px; }
.quick span { border-bottom: 4px solid; font: 600 16px/16px Arial, sans-serif; width: 17px; }
.quick:disabled { opacity: .55; cursor: default; }
.font-tool .choose { border-left: 1px solid #dce6e7; border-radius: 0 6px 6px 0; }
.font-tool button:is(:hover:not(:disabled), [aria-expanded=true]), .transport-color-popup button:hover,
.custom:hover { background: #e6f7f3; }
.font-tool button:focus-visible, .transport-color-popup button:focus-visible, .custom:focus-within {
  outline: 2px solid #007568; outline-offset: 1px;
}
:global(.transport-color-popup) {
  z-index: 120; width: min(272px, calc(100vw - 20px)); padding: 10px 12px; box-sizing: border-box;
  color: #183344; background: white; border: 1px solid #d5e1e5; border-radius: 12px;
  box-shadow: 0 8px 26px #14354924; font: 500 14px/1.5 var(--font-sans, sans-serif);
}
.title, .options { display: flex; align-items: center; justify-content: space-between; gap: 4px; }
.title { margin-bottom: 6px; }
.close { color: #536778; }
.options { color: #00665c; }
.automatic span { width: 15px; height: 15px; border: 1px solid #aaa; background: black; }
.swatches {
  margin-block: 8px; padding-block: 11px; display: grid; grid-template-columns: repeat(8, 1fr); gap: 7px;
  border-block: 1px solid #dfebee;
}
.swatches button { aspect-ratio: 1; min-width: 0; padding: 0; border: 1px solid #0f172a24; border-radius: 4px; }
.swatches button:hover, .swatches button[aria-pressed=true] { outline: 2px solid #00665c; outline-offset: 1px; }
.custom { position: relative; color: #00665c; }
.custom input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
p { color: #465e70; line-height: 1.65; }
</style>
