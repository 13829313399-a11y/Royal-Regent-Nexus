<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { ArrowDownNarrowWide, ArrowUpNarrowWide, ChevronDown, CircleAlert, CircleCheck, CircleHelp, Clock3,
  FileText, Maximize2, Minimize2, Pause, Power, Printer, ScanLine, Thermometer, WifiOff } from '@lucide/vue'
import { useDialogFocus } from '@/composables/useDialogFocus'
import { acquireBodyScrollLock } from '@/lib/bodyScrollLock'
import { useWorkspaceContext } from '../context'
import { revealFocusedControl, usePrinterFleet } from '../composables/usePrinterFleet'
import { effectiveState, hasLayers, hasProgress, isPrinterPreparing, machineNumber,
  isRunoutPause, machineStatusText, machineTone, needsAttention, printerPreparationText, taskActive, temperature } from '../printerPresentation'
import { completionLabel, orderByRemaining, remainingLabel, type FleetOrder } from '../printerTiming'
import PrinterFileName from './PrinterFileName.vue'

defineProps<{ summary?: boolean }>()
const { selectedPrinter, stateLabel, openPrinter, live, updateError } = useWorkspaceContext()
const { fleet, running, attention, connected } = usePrinterFleet()
const root = ref<HTMLElement | null>(null)
const monitorButton = ref<HTMLButtonElement | null>(null)
const immersive = ref(false)
const expanded = ref(true)
const order = ref<FleetOrder>('machine')
const orders = [
  { id: 'machine', label: '按机号', icon: undefined },
  { id: 'shortest', label: '剩余最短', icon: ArrowUpNarrowWide },
  { id: 'longest', label: '剩余最长', icon: ArrowDownNarrowWide },
] as const
const gridId = useId()
const onlyAttention = ref(false)
const sorted = computed(() => orderByRemaining(onlyAttention.value ? attention.value : fleet.value, order.value))
const cards = computed(() => sorted.value.map(p => {
  const state = effectiveState(p)
  return { p, state, tone: machineTone(state), online: !['STALE','OFFLINE'].includes(state) } as const
}))
const columns = computed(() => fleet.value.length > 24 ? 7 : fleet.value.length > 16 ? 6 : 4)
useDialogFocus(() => immersive.value, root, {
  onEscape: () => { immersive.value = false },
  initialFocus: () => monitorButton.value,
  returnFocus: () => monitorButton.value,
  inertBackground: true,
})
watch(immersive, (active, _, cleanup) => {
  if (active) cleanup(acquireBodyScrollLock())
})
const icons = { fault: CircleAlert, complete: CircleCheck, preparing: FileText, running: Printer,
  offline: WifiOff, idle: Power, paused: Pause, uncertain: Clock3 }
function label(state: string) {
  return state === 'STALE' ? '等待状态更新' : state === 'OFFLINE' ? '离线' : stateLabel(state)
}
</script>
<template>
  <Teleport to="body" :disabled="!immersive">
    <section ref="root" class="tdp-monitor tdp-theme" :class="{ 'night-shift': immersive, 'daily-fleet': summary }"
      :role="immersive ? 'dialog' : undefined" :aria-modal="immersive || undefined"
      @focusin="immersive && revealFocusedControl($event)"
      :aria-label="immersive ? '沉浸式机台监控' : '机台状态'" data-yl-help="three-d-printing.machines">
      <header class="monitor-bar">
        <strong><ScanLine :size="18" aria-hidden="true" />{{ immersive ? '华康 A · 机器状态' : summary ? '机台速查' : '机台总览' }}</strong>
        <div class="monitor-metrics">
          <span>在线 <b>{{ connected }}/{{ fleet.length }}</b></span>
          <span>打印中 <b>{{ running.length }}</b></span>
          <span v-if="summary">需关注 <b>{{ attention.length }}</b></span>
          <button v-else type="button" :aria-pressed="onlyAttention" @click="onlyAttention = !onlyAttention">
            <CircleAlert :size="14" aria-hidden="true"/>{{ onlyAttention ? '查看全部' : '只看需关注' }} · {{ onlyAttention ? fleet.length : attention.length }}
          </button>
        </div>
        <div v-if="summary" class="tdp-switch fleet-order" role="group" aria-label="按剩余打印时间排序">
          <button v-for="option in orders" :key="option.id" type="button" :aria-pressed="order === option.id"
            @click="order = option.id">
            <component :is="option.icon" v-if="option.icon" :size="15" aria-hidden="true"/>{{ option.label }}
          </button>
        </div>
        <slot v-if="summary" name="jump" />
        <span v-if="immersive" class="monitor-sync" role="status">{{ updateError ? '更新失败' : live?.connected.value ? '实时同步中' : '定时同步中' }}</span>
        <button v-if="summary" type="button" class="toggle-monitor" :aria-expanded="expanded" :aria-controls="expanded ? gridId : undefined" @click="expanded = !expanded">
          {{ expanded ? '收起状态' : '展开状态' }}<ChevronDown :size="16" aria-hidden="true"/>
        </button>
        <button v-else ref="monitorButton" type="button" class="toggle-monitor" :aria-pressed="immersive" @click="immersive = !immersive">
          <component :is="immersive ? Minimize2 : Maximize2" :size="16" aria-hidden="true" />{{ immersive ? '退出监控' : '沉浸监控' }}
        </button>
      </header>
      <div v-if="summary && !expanded && fleet.length" class="quick-machines">
        <button v-for="p in sorted" :key="p.id" type="button" :class="'tone-' + machineTone(effectiveState(p))"
          :data-printer="p.id" :aria-label="p.machine_no + ' 号机 · ' + machineStatusText(p)"
          :title="p.machine_no + ' 号机 · ' + machineStatusText(p)" aria-haspopup="dialog" @click="openPrinter(p.id)">
          {{ machineNumber(p.machine_no) }}<i v-if="needsAttention(effectiveState(p))" aria-hidden="true">!</i>
        </button>
      </div>
      <div v-if="!summary || expanded" :id="gridId" class="legacy-machine-grid" :class="{ 'few-devices': cards.length <= columns * 2 }" :style="{ '--columns': columns }">
        <button v-for="{ p, state, tone, online } in cards" :key="p.id"
          type="button" class="legacy-machine" :class="'tone-' + tone" :data-printer="p.id"
          :aria-expanded="selectedPrinter === p.id" aria-haspopup="dialog" @click="openPrinter(p.id)">
          <span class="machine-number">
            <strong>#{{ machineNumber(p.machine_no) }}</strong>
            <Transition name="tdp-reading">
              <span class="machine-state" :key="state">
                <component :is="state === 'UNKNOWN' ? CircleHelp : icons[tone]" :size="13" aria-hidden="true"/>{{ isRunoutPause(p) ? '缺料暂停' : label(state) }}
              </span>
            </Transition>
          </span>
          <span class="machine-spec">
            <span class="machine-model" :title="p.model || p.printer_type">{{ p.model || p.printer_type || '机型未登记' }}</span>
            <span v-if="taskActive(p) && hasLayers(p)">{{ p.layer_num }}/{{ p.total_layers }} 层</span>
          </span>
          <PrinterFileName v-if="online && (taskActive(p) || state === 'FINISH' || isPrinterPreparing(state))"
            :name="p.current_file" />
          <span v-else class="machine-file">{{
            !online ? state === 'STALE' ? '最近上报已过期' : '尚无实时连接'
              : p.error_text || (state === 'IDLE' ? '等待任务' : '请核对机台状态')
          }}</span>
          <template v-if="taskActive(p)">
            <span class="machine-detail">
              <Transition name="tdp-reading">
                <b :key="p.progress_percent">{{ hasProgress(p.progress_percent) ? p.progress_percent + '%' : '进度待上报' }}</b>
              </Transition>
              <span>{{ remainingLabel(p, true) }}</span>
            </span>
            <span v-if="state === 'RUNNING' && hasProgress(p.progress_percent)" class="machine-progress" role="progressbar"
              aria-label="打印进度" :aria-valuenow="p.progress_percent" aria-valuemin="0" aria-valuemax="100">
              <i :style="{ width: p.progress_percent + '%' }"/>
            </span>
            <span class="machine-finish"><Clock3 :size="13" aria-hidden="true"/>预计完成
              <b>{{ completionLabel(p, true) }}</b>
            </span>
          </template>
          <span v-else-if="online && isPrinterPreparing(state)" class="machine-note">{{ printerPreparationText }}</span>
          <span v-else-if="!online" class="machine-note">实际状态待确认</span>
          <span v-if="online" class="machine-heat">
            <Thermometer :size="13" aria-hidden="true"/>喷头 {{ temperature(p.nozzle_temperature) }} · 热床 {{ temperature(p.bed_temperature) }}
          </span>
        </button>
      </div>
      <p v-if="!cards.length" class="monitor-empty" role="status">{{ fleet.length ? '暂无需关注的机台' : '暂无机台数据' }}</p>
    </section>
  </Teleport>
</template>
<style src="../styles/monitor.css"></style>
