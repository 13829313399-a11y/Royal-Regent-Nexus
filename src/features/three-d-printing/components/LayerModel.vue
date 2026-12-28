<script setup lang="ts">
import { computed, useId } from 'vue'
import type { ThreeDPrinter } from '@/types/threeDPrinting'
import { hasLayers, taskActive } from '../printerPresentation'

const props = defineProps<{ printer: ThreeDPrinter }>()
const id = useId()
const paint = (name: string) => 'url(#' + id + '-' + name + ')'
// Only a diagram of layer height. A missing observation leaves the bed empty.
const height = computed(() => taskActive(props.printer) && hasLayers(props.printer)
  ? 76 * props.printer.layer_num / props.printer.total_layers : null)
const outline = Array.from({ length: 14 }, (_, tooth) =>
  [64, 76, 76, 64].map((radius, i) => {
    const angle = Math.PI * 2 * (tooth + [0, .13, .55, .68][i]!) / 14
    return [Math.cos(angle) * radius, Math.sin(angle) * radius].map(n => n.toFixed(1)).join(',')
  }).join(' ')).join(' ')
const sections = computed(() => Math.ceil((height.value ?? 0) / 3))
</script>

<template>
  <figure class="layer-model">
    <svg viewBox="0 0 340 300" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient :id="id + '-rail'" x2="0" y2="1">
          <stop stop-color="#334d53"/><stop offset=".18" stop-color="#ddf8fb"/><stop offset=".36" stop-color="#719c9d"/>
          <stop offset=".77" stop-color="#153639"/><stop offset="1" stop-color="#62aaa3"/>
        </linearGradient>
        <linearGradient :id="id + '-alloy'" x2="1" y2=".25">
          <stop stop-color="#538686"/><stop offset=".2" stop-color="#d6f4f1"/><stop offset=".62" stop-color="#89b8b6"/>
          <stop offset=".82" stop-color="#416c71"/><stop offset="1" stop-color="#24484c"/>
        </linearGradient>
        <linearGradient :id="id + '-bed'" x2=".82" y2=".92">
          <stop stop-color="#56aaa0"/><stop offset=".54" stop-color="#17514e"/><stop offset="1" stop-color="#123234"/>
        </linearGradient>
        <linearGradient :id="id + '-wall'">
          <stop stop-color="#13a58f"/><stop offset=".2" stop-color="#65ffe1"/><stop offset=".34" stop-color="#16be9f"/>
          <stop offset=".54" stop-color="#138a76"/><stop offset=".8" stop-color="#26e6b9"/><stop offset="1" stop-color="#108c78"/>
        </linearGradient>
        <linearGradient :id="id + '-face'" x2=".52" y2="1">
          <stop stop-color="#dbfff7"/><stop offset=".45" stop-color="#63feda"/><stop offset="1" stop-color="#17bc99"/>
        </linearGradient>
        <radialGradient :id="id + '-halo'">
          <stop stop-color="#59ffc3" stop-opacity=".48"/><stop offset="1" stop-color="#00d7ba" stop-opacity="0"/>
        </radialGradient>
        <pattern :id="id + '-grid'" patternUnits="userSpaceOnUse" width="28" height="14">
          <path d="M0 0 28 14M0 14 28 0" fill="none" stroke="#a4fff0" stroke-width=".6" opacity=".46"/>
        </pattern>
        <polygon :id="id + '-gear'" :points="outline" />
        <path :id="id + '-plate'" d="M17 210Q11 207 18 203L156 134Q166 129 177 134L319 204Q326 207 319 211L181 281Q168 287 156 281Z"/>
      </defs>
      <ellipse cx="172" cy="214" rx="170" ry="89" :fill="paint('halo')"/>
      <g stroke-linejoin="round">
        <use :href="'#' + id + '-plate'" fill="#001b1c" transform="translate(0 12)"/>
        <path d="M14 207L169 281 322 207V218L171 295 14 218Z" :fill="paint('alloy')"/>
        <use :href="'#' + id + '-plate'" fill="#082627" stroke="#122f2f" transform="translate(0 6)"/>
        <use :href="'#' + id + '-plate'" fill="#17514f" stroke="#52d9bf" transform="translate(0 3)"/>
        <use :href="'#' + id + '-plate'" :fill="paint('bed')" stroke="#adefe6" stroke-width="1.5" />
        <use :href="'#' + id + '-plate'" :fill="paint('grid')" />
        <path d="M39 206 168 142 298 207 169 272Z" fill="none" stroke="#dbfff9" opacity=".48"/>
        <path d="m54 207 16 8m-16-8 16-8m196 0 16 8-16 8M150 255l18 9 18-9" fill="none" stroke="#d1fff8" stroke-width="2"/>
      </g>
      <g v-if="sections" transform="translate(166 201)">
        <ellipse rx="86" ry="40" fill="#042d29" opacity=".58"/>
        <use v-for="n in sections" :key="n" :href="'#' + id + '-gear'"
          :transform="'translate(0 '+ (3 - n * 3) +') scale(1 .5)'" :fill="paint('wall')" stroke="#043e37" stroke-opacity=".6" stroke-width="1.25"/>
        <g :style="{ transform: 'translateY(-' + height + 'px)' }">
          <g transform="scale(1 .5)">
            <use :href="'#' + id + '-gear'" :fill="paint('face')" stroke="#cefff3" stroke-width="2.2"/>
            <circle r="57" fill="none" stroke="#0fa088" stroke-width="2"/>
            <circle r="53" fill="none" stroke="#cefff5" stroke-width="1.2"/>
            <g v-for="i in 6" :key="i" :transform="'rotate(' + i * 60 + ')'">
              <circle cx="39" r="8.5" fill="#087964" stroke="#a2ffea" stroke-width="2"/>
              <path d="M32 1q7-7 14 0" fill="none" stroke="#064a43" stroke-width="3" />
            </g>
            <circle r="28" fill="#6affdc" stroke="#0aa589" stroke-width="2"/>
            <circle r="21" fill="#064e45" stroke="#effff8" stroke-width="2"/>
            <path d="M-20 3Q0-14 20 3Q0 35-20 3" fill="#0c8570"/>
          </g>
        </g>
      </g>
      <g v-else stroke="#b9fff2" stroke-dasharray="4 5" opacity=".58" fill="none">
        <ellipse cx="166" cy="201" rx="70" ry="35"/><path d="M76 201H256M166 159v84"/>
      </g>
      <g :style="{ transform: 'translateY(' + (76 - (height ?? 76)) + 'px)' }">
        <g transform="rotate(-12 208 50)">
          <rect x="55" y="25" width="267" height="9" rx="4" :fill="paint('rail')" />
          <rect x="55" y="48" width="267" height="9" rx="4" :fill="paint('rail')" />
          <path d="M55 41H320" stroke="#09292b" stroke-width="9"/>
          <path d="M55 39H320" stroke="#50797e" stroke-dasharray="1 3" stroke-width="4"/>
        </g>
        <path d="M201 17Q195-3 168-8" stroke="#9edbd0" stroke-width="4" fill="none"/>
        <path d="M167 24L211 10 242 24V73L198 87 167 71Z" fill="#1b393c" stroke="#7bbab4"/>
        <path d="M167 24L211 10 242 24 198 39Z" fill="#c1dedf"/>
        <path d="M167 24L198 39V87L167 71Z" :fill="paint('alloy')" />
        <path d="M198 39L242 24V73L198 87Z" fill="#102d31" stroke="#699b9f"/>
        <g transform="translate(220 54) skewY(-18)">
          <circle r="16" fill="#0d2026" stroke="#578486" stroke-width="2"/>
          <circle r="11" fill="none" stroke="#567e82" stroke-dasharray="2 2" stroke-width="6"/>
          <circle r="5" fill="#9bdad1"/>
        </g>
        <path d="M173 42l18 9M173 48l18 9M173 54l18 9" stroke="#24444a" stroke-width="2.5" />
        <path d="M202 80L226 73V89L202 97Z" :fill="paint('alloy')"/>
        <path d="M188 76L202 82V97L188 90Z" fill="#8eb6b0"/>
        <path d="M195 94L206 98 219 94 209 108H204Z" fill="#efb951" stroke="#fff0ae"/>
        <ellipse v-if="height !== null" cx="206" cy="110" rx="31" ry="19" :fill="paint('halo')" />
        <path v-if="height !== null" d="M206 108v6" stroke="#afffee" stroke-width="2.5"/>
      </g>
    </svg>
    <figcaption>层数示意<span class="layer-divider"> · </span><span class="layer-value">{{ height === null ? '暂无有效层数' : printer.layer_num + ' / ' + printer.total_layers + ' 层' }}</span></figcaption>
  </figure>
</template>

<style scoped>
.layer-model { display: grid; justify-items: center; align-content: center; min-width: 0; position: relative; }
.layer-model svg { width: 100%; max-height: 256px; overflow: hidden; }
.layer-model figcaption { color: #b7dfd8; font-size: 12px; margin-top: 6px; }
@media (min-width: 601px) {
  .layer-value { display: inline-block; min-width: 7em; text-align: left; }
}
@media (max-width: 600px) {
  .layer-divider { display: none; }
  .layer-value { display: block; font-variant-numeric: tabular-nums; font-size: 11px; }
}
</style>
