<script setup lang="ts">
import { computed, nextTick, onDeactivated, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { matchingShipmentLines, type ShipmentMatch } from '@/api/shippingMail'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { getApiErrorMessage } from '@/lib/http'
import { shipmentSources } from './shipmentSources'
import { planShipmentFill, shipmentMatchKey, type CargoLine } from './shipmentMatch'

const props = defineProps<{
  factoryId: string
  lines: readonly CargoLine[]
  countryFallback?: string
  disabled?: boolean
}>()
const emit = defineEmits<{ apply: [line: CargoLine, patch: ReturnType<typeof planShipmentFill>['patch']] }>()
const trigger = ref<HTMLButtonElement>()
const open = ref(false)
const index = ref(0)
const target = computed(() => props.lines[index.value])
const matches = shallowRef<ShipmentMatch[]>([])
const selected = shallowRef<ShipmentMatch>()
const busy = ref(false)
const failure = ref('')
const plan = computed(() => target.value && selected.value
  ? planShipmentFill(target.value, selected.value.values, props.countryFallback) : undefined)
const canApply = computed(() => plan.value && Object.keys(plan.value.patch).length > 0 && !busy.value && !props.disabled)
let request: AbortController | undefined
let session = 0

function ready(line: CargoLine) {
  return Object.values(shipmentMatchKey(line)).every(Boolean)
}

function reset() {
  request?.abort()
  busy.value = false
  failure.value = ''
  selected.value = undefined
  matches.value = []
}

function close() {
  if (!open.value) return
  open.value = false
  reset()
  window.removeEventListener('auth-session-boundary-changed', close)
  void nextTick(() => trigger.value?.focus({ preventScroll: true }))
}

function show() {
  if (props.disabled || props.factoryId !== 'huaxing') return
  session = getAuthenticationGeneration()
  window.addEventListener('auth-session-boundary-changed', close)
  index.value = Math.max(0, props.lines.findIndex(ready))
  open.value = true
  void load()
}

async function load(confirm = false) {
  if (!open.value || props.disabled || (confirm && !canApply.value)) return
  const row = target.value
  const source = confirm ? selected.value : undefined
  const preview = plan.value
  if (!confirm) reset()
  if (!row || !ready(row) || busy.value) return
  const controller = new AbortController()
  request = controller
  busy.value = true
  try {
    const items = await matchingShipmentLines(props.factoryId, shipmentMatchKey(row), controller.signal, source)
    if (controller.signal.aborted) return
    if (session !== getAuthenticationGeneration() || target.value !== row || props.disabled) return close()
    if (!source) {
      matches.value = items
      return
    }
    const current = items.find(item => item.id === source.id && item.module === source.module
      && item.revision === source.revision && item.lineNumber === source.lineNumber)
    if (!current || !preview || JSON.stringify(current.values) !== JSON.stringify(source.values)) {
      reset()
      failure.value = '这条出货明细已变化，请重新查询并核对。'
      return
    }
    close()
    emit('apply', row, preview.patch)
  } catch (error) {
    if (controller.signal.aborted) return
    reset()
    failure.value = getApiErrorMessage(error) || '无法读取出货单，请重新查询。'
  } finally {
    if (!controller.signal.aborted) busy.value = false
  }
}

watch([() => props.factoryId, () => props.lines, () => props.disabled], close, { flush: 'sync' })
watch(() => open.value && { index: index.value, row: target.value, country: props.countryFallback }, (next, previous) => {
  if (previous && next && previous.index === next.index) close()
}, { deep: true, flush: 'sync' })
onDeactivated(close)
onScopeDispose(close)
</script>

<template>
  <button ref="trigger" type="button" :disabled="disabled || !lines.length" aria-haspopup="dialog" title="从出货单管理补填同单明细"
    class="h-7 rounded-lg border border-emerald-200 bg-white px-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-50 disabled:opacity-50"
    @click="show">同单补填</button>
  <Dialog v-if="open" :open="open" @update:open="close">
    <DialogContent class="flex max-h-[90dvh] max-w-3xl flex-col gap-3 bg-white p-4 text-xs text-slate-800 sm:p-5">
      <div>
        <DialogTitle class="text-base text-emerald-950">从出货单管理补填</DialogTitle>
        <DialogDescription class="mt-1 text-xs text-slate-600">仅匹配洋行/客名、合同号、备案号和货物名称都相同的明细。确认后只补所选行的空白项。</DialogDescription>
      </div>
      <label class="flex min-w-0 items-center gap-3 font-semibold">补填到
        <select v-model="index" aria-label="补填到" :disabled="busy && !!selected"
          class="h-9 min-w-0 flex-1 rounded-lg border border-emerald-200 bg-white px-2" @change="load()">
          <option v-for="(line, i) in lines" :key="line.id" :value="i">第 {{ i + 1 }} 行 · {{ Object.values(shipmentMatchKey(line)).map(v => v || '未填').join(' / ') }}</option>
        </select>
      </label>
      <div class="min-h-0 overflow-y-auto">
        <p v-if="!target || !ready(target)" role="status" class="rounded-lg bg-amber-50 p-3 text-amber-900">请先填齐这一行的洋行/客名、合同号、备案号和货物名称。</p>
        <p v-else-if="failure" role="alert" class="rounded-lg bg-rose-50 p-3 text-rose-800">{{ failure }}
          <button type="button" class="ml-2 underline" @click="load()">重新查询</button>
        </p>
        <p v-else-if="busy && !selected" role="status" class="py-5 text-center">正在核对本厂出货单…</p>
        <p v-else-if="!matches.length" role="status" class="rounded-lg bg-slate-50 p-4 text-center">本厂出货单管理中没有四项都一致的明细。</p>
        <template v-else>
          <p class="mb-2 text-slate-600">找到 {{ matches.length }} 条明细，选择一条预览</p>
          <div class="max-h-40 divide-y divide-emerald-100 overflow-auto rounded-lg border border-emerald-100">
            <label v-for="item in matches" :key="[item.module, item.id, item.lineNumber].join(':')"
              class="flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-emerald-50" :class="{ 'bg-emerald-50': selected === item }">
              <input v-model="selected" name="shipment-match" type="radio" :value="item" :disabled="busy" class="size-4 shrink-0 accent-emerald-700">
              <span class="min-w-0 flex-1">
                <strong>{{ shipmentSources[item.module].label }}{{ item.customerPickup ? ' · 客上车' : '' }} · 第 {{ item.lineNumber }} 行</strong>
                <span class="ml-2 text-slate-500">{{ item.createdAt.replace('T', ' ').slice(0, 16) }}</span>
                <span class="mt-0.5 block break-all">历史 SO {{ item.soNo || '未填' }}</span>
              </span>
              <span class="text-right tabular-nums">数量 {{ item.values.quantity ?? '—' }}<br>箱数 {{ item.values.cartons ?? '—' }}</span>
            </label>
          </div>
          <template v-if="plan">
            <p v-if="plan.mismatch" class="mt-3 rounded-md bg-amber-50 px-3 py-2 text-amber-900">数量、装箱数或箱数不同，跳过历史合计。可按当前规格计算的项目已列在下方。</p>
            <table class="mt-3 w-full table-fixed text-left tabular-nums">
              <thead class="bg-slate-50 text-slate-600"><tr><th>字段</th><th>当前值</th><th>历史值</th><th>导入后</th><th>处理</th></tr></thead>
              <tbody class="divide-y divide-slate-100">
                <tr v-for="field in plan.preview" :key="field.label">
                  <td>{{ field.label }}</td><td>{{ field.before }}</td><td>{{ field.saved }}</td>
                  <td class="font-semibold">{{ field.next }}</td>
                  <td :class="field.action === '补入' || field.action === '按规格计算' ? 'font-semibold text-emerald-800' : 'text-slate-500'">{{ field.action }}</td>
                </tr>
              </tbody>
            </table>
          </template>
        </template>
      </div>
      <div class="flex items-center gap-2 border-t border-slate-100 pt-3">
        <span class="mr-auto text-slate-600">{{ plan && !canApply && !busy ? '没有可补填的空白项' : '历史 SO 仅供核对，当前 SO、表头和其他行保持不变' }}</span>
        <button type="button" class="h-9 rounded-lg border border-slate-200 px-3" @click="close">取消</button>
        <button type="button" class="h-9 rounded-lg bg-emerald-800 px-4 font-semibold text-white disabled:opacity-40" :disabled="!canApply"
          @click="load(true)">{{ busy && selected ? '正在复核…' : '确认导入' }}</button>
      </div>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
th, td { overflow-wrap: anywhere; padding: 6px 8px; }
</style>
