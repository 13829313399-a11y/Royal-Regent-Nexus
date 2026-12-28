<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Printer } from '@lucide/vue'
import { encode } from 'uqr'
import { isLocalAddress, machineUrl, floorMachine } from './machineLink'
import { plants, type Machine } from './model'

const props = defineProps<{ factory: string; machines: Machine[]; initial: string }>()
const router = useRouter()
const sheet = ref<HTMLElement>()
const chosen = ref(props.initial)
const sample = isLocalAddress(window.location.hostname)
const host = window.location.host
const plant = computed(() => plants[props.factory])
const machines = computed(() =>
  [...props.machines].sort((a, b) => a.id.localeCompare(b.id, 'zh-CN', { numeric: true })),
)
const labels = computed(() =>
  machines.value
    .filter((m) => !chosen.value || m.id === chosen.value)
    .map(({ id }) => {
      try {
        if (!floorMachine(id)) throw new Error('无效机号')
        const href = machineUrl(router, props.factory, id)
        // SVG keeps the quiet zone and stays sharp in the print frame, with no remote image request.
        const { data, size } = encode(href, { ecc: 'Q', border: 5 })
        const path = data
          .map((row, y) => row.map((dark, x) => (dark ? `M${x} ${y}h1v1h-1z` : '')).join(''))
          .join('')
        return { id, href, size, path }
      } catch {
        return { id, href: '', size: 0, path: '' }
      }
    }),
)
const invalid = computed(() => labels.value.filter((label) => !label.path))
function print() {
  if (!sheet.value || !labels.value.length || invalid.value.length) return
  const frame = document.createElement('iframe')
  frame.title = '机台标签打印'
  frame.style.cssText = 'position:fixed;bottom:0;right:0;width:1px;height:1px;border:0'
  document.body.appendChild(frame)
  const doc = frame.contentDocument!
  const win = frame.contentWindow!
  doc.title = plant.value + '机台二维码'
  const style = doc.createElement('style')
  style.textContent = `
    @page { size: A4 portrait; margin: 10mm }
    body { margin: 0; font: 11pt "Microsoft YaHei", sans-serif; color: black }
    .ic-labels { display: grid; grid-template-columns: repeat(2, 94mm); gap: 2mm }
    article { display: flex; align-items: center; height: 52mm; padding: 3mm;
      border: 0.25mm dashed #888; box-sizing: border-box; break-inside: avoid; gap: 3mm }
    svg, a { display: block; width: 44mm; height: 44mm; flex: none }
    article > div { min-width: 0 }
    b { display: block; font-size: 21pt; line-height: 1.15; margin: 2mm 0; overflow-wrap: anywhere }
    b.long { font-size: 12pt }
    small { font-size: 9pt }
  `
  doc.head.appendChild(style)
  doc.body.appendChild(sheet.value.cloneNode(true))
  win.onafterprint = () => window.setTimeout(() => frame.remove(), 500)
  win.print()
  window.setTimeout(() => frame.remove(), 120000)
}
</script>

<template>
  <div class="ic-body">
    <div class="ic-inline">
      <label
        >打印范围
        <select v-model="chosen" aria-label="打印范围">
          <option value="">{{ plant }}全部机台（{{ machines.length }}）</option>
          <option v-for="m in machines" :key="m.id" :value="m.id">
            {{ m.id }} 机 {{ m.workshop }}
          </option>
        </select>
      </label>
      <span class="ic-spacer" />
      <small>A4 纵向 · 每页 10 张</small>
    </div>
    <div v-if="sample" role="status" class="ic-alert">
      当前为本机地址，样张仅供预览。请从手机可访问的系统地址打开本页后再打印现场标签。
    </div>
    <p v-else>贴码前请用手机试扫一张，核对厂区和机号。排期更新后可继续使用原标签。</p>
    <p v-if="invalid.length" class="risk" role="alert">
      以下机台无法生成二维码，请核对机号和网址长度。{{ invalid.map((m) => m.id).join('、') }}
    </p>
    <div ref="sheet" class="ic-labels">
      <article v-for="label in labels" :key="label.id">
        <a
          v-if="label.path"
          :href="label.href"
          target="_blank"
          rel="noopener"
          :aria-label="plant + ' ' + label.id + ' 机，打开换模安排（新窗口）'"
        >
          <svg
            :viewBox="'0 0 ' + label.size + ' ' + label.size"
            shape-rendering="crispEdges"
            aria-hidden="true"
          >
            <rect width="100%" height="100%" fill="white" />
            <path :d="label.path" fill="black" />
          </svg>
        </a>
        <div>
          {{ plant }} · 注塑
          <b :class="{ long: label.id.length > 5 }">{{ label.id }} 机</b>
          <small>{{ sample ? '样张 · 仅本机预览' : '扫码查看换模安排' }}</small>
        </div>
      </article>
    </div>
  </div>
  <footer>
    <small>{{ host }}</small>
    <div class="ic-spacer" />
    <button class="ic-btn primary" :disabled="!!invalid.length || !labels.length" @click="print">
      <Printer />{{ sample ? '打印样张' : '打印标签' }}（{{ labels.length }} 张）
    </button>
  </footer>
</template>

<style scoped>
.ic-labels {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 350px), 1fr));
  margin: 16px auto 0;
  gap: 12px;
}
.ic-labels article {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 5%;
  padding: 12px;
  border: 1px dashed #96a6b7;
  background: white;
  overflow-wrap: anywhere;
}
.ic-labels article:only-child {
  width: min(100%, 460px);
  justify-self: center;
}
.ic-labels article a {
  display: block;
  width: 46%;
  flex: none;
}
.ic .ic-labels svg {
  width: 100%;
  height: auto;
  display: block;
}
.ic-labels b {
  display: block;
  font-size: clamp(22px, 4vw, 32px);
  line-height: 1.2;
  margin: 8px 0;
}
.ic-labels b.long {
  font-size: 18px;
}
.ic-labels small,
footer small {
  color: #425872;
  overflow-wrap: anywhere;
}
.ic .ic-alert {
  padding: 8px 12px;
  font-size: 13px;
}
</style>
