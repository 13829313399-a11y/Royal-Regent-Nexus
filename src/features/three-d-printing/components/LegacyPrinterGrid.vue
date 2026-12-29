<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { ChevronDown, CircleAlert, CircleCheck, CircleHelp, Clock3, FileText, Maximize2, Minimize2,
  Pause, Power, Printer, ScanLine, Thermometer, Timer, WifiOff } from '@lucide/vue'
import { useDialogFocus } from '@/composables/useDialogFocus'
import { acquireBodyScrollLock } from '@/lib/bodyScrollLock'
import { useWorkspaceContext } from '../context'
import { revealFocusedControl, usePrinterFleet } from '../composables/usePrinterFleet'
import { effectiveState, hasLayers, hasProgress, hasRemaining, isPrinterPreparing, machineNumber,
  machineTone, needsAttention, printerPreparationText, printerStateText, taskActive, temperature } from '../printerPresentation'

defineProps<{ summary?: boolean }>()
const { selectedPrinter, stateLabel, openPrinter, live, updateError } = useWorkspaceContext()
const { fleet, running, attention, connected } = usePrinterFleet()
const root = ref<HTMLElement | null>(null)
const monitorButton = ref<HTMLButtonElement | null>(null)
const immersive = ref(false)
const expanded = ref(false)
const gridId = useId()
const onlyAttention = ref(false)
const cards = computed(() => (onlyAttention.value ? attention.value : fleet.value).map(p => {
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
const filename = (name: string) => (name || '').replace(/(?:\.gcode)?\.3mf$|\.gcode$/i, '')
const remaining = (m: number) => m >= 60 ? Math.floor(m / 60) + 'h' + (m % 60) + 'm' : m + 'm'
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
        <span v-if="immersive" class="monitor-sync" role="status">{{ updateError ? '更新失败' : live?.connected.value ? '实时同步中' : '定时同步中' }}</span>
        <button v-if="summary" type="button" class="toggle-monitor" :aria-expanded="expanded" :aria-controls="expanded ? gridId : undefined" @click="expanded = !expanded">
          {{ expanded ? '收起状态' : '展开状态' }}<ChevronDown :size="16" aria-hidden="true"/>
        </button>
        <button v-else ref="monitorButton" type="button" class="toggle-monitor" :aria-pressed="immersive" @click="immersive = !immersive">
          <component :is="immersive ? Minimize2 : Maximize2" :size="16" aria-hidden="true" />{{ immersive ? '退出监控' : '沉浸监控' }}
        </button>
      </header>
      <div v-if="summary && !expanded && fleet.length" class="quick-machines">
        <button v-for="p in fleet" :key="p.id" type="button" :class="'tone-' + machineTone(effectiveState(p))"
          :data-printer="p.id" :aria-label="p.machine_no + ' 号机 · ' + printerStateText(effectiveState(p))"
          :title="p.machine_no + ' 号机 · ' + printerStateText(effectiveState(p))" aria-haspopup="dialog" @click="openPrinter(p.id)">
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
                <component :is="state === 'UNKNOWN' ? CircleHelp : icons[tone]" :size="13" aria-hidden="true"/>{{ label(state) }}
              </span>
            </Transition>
          </span>
          <span class="machine-model">{{ p.model || p.printer_type || '机型未登记' }}</span>
          <span class="machine-file" :title="online ? p.current_file : undefined">{{
            online && (taskActive(p) || state === 'FINISH' || isPrinterPreparing(state))
              ? filename(p.current_file) || '文件名待上报'
              : !online ? state === 'STALE' ? '最近上报已过期' : '尚无实时连接'
              : p.error_text || (state === 'IDLE' ? '等待任务' : '请核对机台状态')
          }}</span>
          <template v-if="taskActive(p)">
            <span class="machine-detail">
              <Transition name="tdp-reading">
                <b :key="p.progress_percent">{{ hasProgress(p.progress_percent) ? p.progress_percent + '%' : '进度待上报' }}</b>
              </Transition>
              <span v-if="hasRemaining(p.remaining_minutes)"><Timer :size="12" aria-hidden="true"/> 剩余{{ remaining(p.remaining_minutes) }}</span>
            </span>
            <span v-if="state === 'RUNNING' && hasProgress(p.progress_percent)" class="machine-progress" role="progressbar"
              aria-label="打印进度" :aria-valuenow="p.progress_percent" aria-valuemin="0" aria-valuemax="100">
              <i :style="{ width: p.progress_percent + '%' }"/>
            </span>
          </template>
          <span v-else-if="online && isPrinterPreparing(state)" class="machine-note">{{ printerPreparationText }}</span>
          <span v-else-if="!online" class="machine-note">实际状态待确认</span>
          <span v-if="online" class="machine-heat">
            <Thermometer :size="13" aria-hidden="true"/>喷头 {{ temperature(p.nozzle_temperature) }} · 热床 {{ temperature(p.bed_temperature) }}
            <span v-if="taskActive(p) && hasLayers(p)">{{ p.layer_num }}/{{ p.total_layers }} 层</span>
          </span>
        </button>
      </div>
      <p v-if="!cards.length" class="monitor-empty" role="status">{{ fleet.length ? '暂无需关注的机台' : '暂无机台数据' }}</p>
    </section>
  </Teleport>
</template>
<style src="../styles/monitor.css"></style>
