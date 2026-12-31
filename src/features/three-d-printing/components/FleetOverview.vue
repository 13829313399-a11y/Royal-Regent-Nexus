<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowUpRight, ChevronRight, Clock3, Layers3, Radio, Thermometer, TriangleAlert } from '@lucide/vue'
import { useWorkspaceContext } from '../context'
import { usePrinterFleet } from '../composables/usePrinterFleet'
import { chinaTime, effectiveState, hasProgress, machineNumber, machineStatusText, machineTone,
  printerStateText, taskActive, temperature } from '../printerPresentation'
import { completionLabel, remainingLabel } from '../printerTiming'
import LayerModel from './LayerModel.vue'

const { activeTab, openPrinter, dashboard, selectedPrinter, live, updateError } = useWorkspaceContext()
const { fleet, attention, running, connected } = usePrinterFleet()
const choice = ref('')
const focus = computed(() => fleet.value.find(p => p.id === choice.value))
watch([fleet, selectedPrinter], ([rows, id]) => {
  if (id && rows.some(p => p.id === id)) choice.value = id
  else if (!rows.some(p => p.id === choice.value)) choice.value = (running.value[0] ?? attention.value[0] ?? rows[0])?.id ?? ''
}, { immediate: true })
const state = computed(() => focus.value ? effectiveState(focus.value) : 'UNKNOWN')
const online = computed(() => !['OFFLINE','STALE'].includes(state.value))
const network = computed(() => dashboard.value?.network_health)
function move(event: KeyboardEvent, index: number) {
  if (!event.key.startsWith('Arrow')) return
  const root = (event.currentTarget as HTMLElement).parentElement
  const columns = root ? getComputedStyle(root).gridTemplateColumns.split(' ').length : 7
  const steps: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columns, ArrowDown: columns }
  const delta = steps[event.key]
  if (!delta) return
  event.preventDefault()
  const target = fleet.value[index + delta]
  if (target) {
    choice.value = target.id
    root?.querySelectorAll('button')[index + delta]?.focus()
  }
}
</script>
<template>
  <section class="tdp-fleet" aria-label="机群实时概览" data-yl-help="three-d-printing.machines">
    <article class="focus-bay">
      <template v-if="focus">
        <div class="selected-machine" :key="focus.id" :class="'tone-' + machineTone(state)">
          <div class="bay-label"><Radio :size="16" />{{ updateError ? '更新失败' : live.connected.value ? '实时机台' : '定时同步' }}</div>
          <div class="machine-title"><h2>#{{ machineNumber(focus.machine_no) }}</h2>
            <span class="bay-state">{{ machineStatusText(focus) }}</span>
          </div>
          <p class="bay-model">{{ focus.model || focus.name || '机型未登记' }}</p>
          <p class="bay-file" :title="focus.current_file">
            <span v-if="!online || ['IDLE', 'FINISH'].includes(state)">最近任务 · </span>{{ focus.current_file || '暂无任务文件' }}
          </p>
          <template v-if="taskActive(focus)">
            <div class="bay-progress">
              <strong v-if="hasProgress(focus.progress_percent)" :key="focus.progress_percent">{{ focus.progress_percent }}<small>%</small></strong>
              <span v-else>进度待上报</span>
              <span>{{ remainingLabel(focus) }}</span>
            </div>
            <div v-if="hasProgress(focus.progress_percent)" class="bay-track" role="progressbar" aria-label="打印进度" :aria-valuenow="focus.progress_percent" aria-valuemin="0" aria-valuemax="100">
              <i :style="{ width: focus.progress_percent + '%' }" />
            </div>
            <p class="bay-finish"><Clock3 :size="14" aria-hidden="true"/>预计完成
              <strong>{{ completionLabel(focus) }}</strong>
            </p>
          </template>
          <p v-else class="bay-notice">{{ !online ? '状态未知，请核对现场' : focus.error_text || printerStateText(state) }}</p>
          <div v-if="online" class="bay-readings"><Thermometer :size="15"/> 喷头 {{ temperature(focus.nozzle_temperature) }} <span/> 热床 {{ temperature(focus.bed_temperature) }}</div>
          <p v-else class="bay-readings">最后上报 {{ chinaTime(focus.last_seen_at) }}</p>
        </div>
        <LayerModel :key="focus.id" :printer="focus" />
        <button type="button" class="bay-open" :data-printer="focus.id" aria-haspopup="dialog" @click="openPrinter(focus.id)">机台详情 <ArrowUpRight :size="15"/></button>
      </template>
      <div v-else class="bay-empty"><Layers3 :size="38"/><strong>暂无机台数据</strong>等待机群上报</div>
    </article>
    <article class="panel-card fleet-summary">
      <header><h2>机群概览</h2><button type="button" @click="activeTab = 'machines'">全部机台 <ChevronRight :size="15"/></button></header>
      <div class="fleet-totals">
        <span>在线机器 <b>{{ connected }} / {{ fleet.length }}</b></span>
        <span>正在打印 <b>{{ running.length }}</b></span>
        <span>需关注 <b>{{ attention.length }}</b></span>
      </div>
      <div class="fleet-map" role="group" aria-label="选择机台，可用方向键切换">
        <button v-for="(p, index) in fleet" :key="p.id" type="button"
          :aria-label="p.machine_no + ' 号机 · ' + machineStatusText(p)"
          :title="p.machine_no + ' 号机 · ' + machineStatusText(p)"
          :class="'tone-' + machineTone(effectiveState(p))" :aria-pressed="p.id === choice"
          @click="choice = p.id" @keydown="move($event, index)"><i />{{ machineNumber(p.machine_no) }}</button>
      </div>
      <div v-if="attention.length" class="fleet-alerts">
        <TriangleAlert :size="15" aria-label="需关注"/>
        <button v-for="p in attention" type="button" :key="p.id" :class="'tone-' + machineTone(effectiveState(p))"
          @click="choice = p.id">#{{ machineNumber(p.machine_no) }} {{ effectiveState(p) === 'STALE' ? '待更新' : machineStatusText(p).replace('设备','').replace('打印已暂停','暂停') }}</button>
      </div>
      <p v-else class="fleet-quiet">{{ fleet.length ? '当前未收到异常、暂停或离线状态' : '暂无可选机台' }}</p>
    </article>
    <details v-if="network && network.status !== 'healthy'" class="fleet-network">
      <summary>网络检测提示 · {{ network.message || network.status || '暂无检测结果' }}</summary>
      <p>检测状态 {{ network.status || '未知' }} · 未通过机号 {{ network.failed_machine_numbers?.join('、') || '无' }} · {{ chinaTime(network.observed_at) }}</p>
    </details>
  </section>
</template>
