<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, watch } from 'vue'
import ProductionActions from './ProductionActions.vue'
import { X, FileSpreadsheet, Wrench, History, ClipboardList } from '@lucide/vue'
import { failure, shown, stateName, type Detail } from './dailyTypes'
import type { PlanningApi } from '@/api/injectionPlanning'
const props = defineProps<{
  api: PlanningApi
  actions: string[]
  detail?: Detail
  loading: boolean
  error: string
  initialShift?: string
  businessDate?: string
}>()
const emit = defineEmits<{
  close: []
  retry: []
  changed: []
  dirty: [value: boolean]
}>()
const dialog = ref<HTMLDialogElement>(),
  tab = ref(props.initialShift ? 'operate' : 'facts'),
  dirty = ref(false)
function setDirty(v: boolean) {
  dirty.value = v
  emit('dirty', v)
}
function leave() {
  if (dirty.value && !window.confirm('放弃未登记的生产操作？')) return false
  setDirty(false)
  return true
}
function close() {
  if (leave()) emit('close')
}
function setTab(value: string) {
  if (value !== tab.value && leave()) tab.value = value
}
const evidence = ref<{
    sheet: string
    row_no: number
    cells: Record<string, { v?: string; f?: string }>
  }>(),
  sourceError = ref('')
let sourceRequest = 0
const sourceLoading = ref(false)
watch(
  () => props.detail?.row.id,
  () => {
    sourceRequest++
    sourceLoading.value = false
    evidence.value = undefined
    sourceError.value = ''
  },
)
onBeforeUnmount(() => {
  sourceRequest++
})
async function look(id: string) {
  const demand = props.detail?.row.id
  if (!demand) return
  const request = ++sourceRequest
  sourceLoading.value = true
  evidence.value = undefined
  sourceError.value = ''
  try {
    const result = await props.api.get<NonNullable<typeof evidence.value>>('/daily/' + demand + '/source/' + id)
    if (request === sourceRequest && props.detail?.row.id === demand) evidence.value = result
  } catch (e) {
    if (request === sourceRequest) sourceError.value = failure(e)
  } finally {
    if (request === sourceRequest) sourceLoading.value = false
  }
}
onMounted(() => dialog.value?.focus({ preventScroll: true }))
</script>
<template>
  <dialog
    ref="dialog"
    open
    tabindex="-1"
    class="p2-dialog inspection-pane"
    @keydown.esc.stop.prevent="close"
    aria-labelledby="detail-title"
    @cancel.prevent="close"
  >
    <header>
      <div>
        <div class="eyeline">作业检查</div>
        <h2 id="detail-title">{{ detail?.row.name || '读取需求' }}</h2>
      </div>
      <button aria-label="关闭详情" @click="close"><X :size="18" /></button>
    </header>
    <p v-if="loading" class="p2-notice">读取现场与工程依据…</p>
    <p v-if="error" role="alert" class="p2-error">{{ error }} <button @click="emit('retry')">重试</button></p>
    <template v-if="detail"
      ><div class="detail-ident">
        {{ detail.row.demand_code }} · {{ detail.row.machine || '待分配机台' }} ·
        {{ stateName[detail.row.actual] }}
      </div>
      <nav class="detail-tabs" aria-label="需求详情">
        <button
          v-for="t in [
            ['facts', '工模与机台'],
            ['source', '来源'],
            ['history', '生产记录'],
            ['operate', '岗位操作'],
          ]"
          :key="t[0]"
          :aria-pressed="tab === t[0]"
          @click="setTab(t[0]!)"
        >
          {{ t[1] }}
        </button>
      </nav>
      <div class="dialog-body">
        <template v-if="tab === 'facts'"
          ><h3><Wrench />机台与工程工艺</h3>
          <dl class="fact-list">
            <div
              v-for="[label, value] in [
                ['机号', detail.row.machine],
                ['实体工模', detail.row.mold],
                ['机安 A', detail.row.capability.machine_a],
                ['吨位 t', detail.row.capability.tonnage],
                ['机械手', detail.row.capability.robot_arm],
                ['材料', detail.process.material],
                ['颜色', detail.process.color],
                ['色粉', detail.process.pigment],
                ['整啤净重 g', detail.row.net_weight],
                ['预算用料 kg', detail.row.material_kg],
                ['预计新料 kg', detail.row.virgin_kg],
                ['预计水口料 kg', detail.row.recycled_kg],
                ...(actions.includes('cost_read')
                  ? [['预计剩余金额 ' + (detail.row.currency || '币种待核'), detail.row.remaining_amount]]
                  : []),
                ['工艺依据', detail.process.identity_evidence],
                ['调度备注', detail.row.note],
                ['工艺备注', detail.row.process_note],
              ]"
              :key="String(label)"
            >
              <dt>{{ label }}</dt>
              <dd>{{ shown(value) }}</dd>
            </div>
          </dl>
          <h3>逐胶件工程用量</h3>
          <p v-for="o in detail.process.outputs" :key="o.code">
            {{ o.code }} · 每啤 {{ o.per_shot }} 件 · 每套 {{ o.per_set }} 件
          </p>
          <p v-if="!detail.process.outputs?.length">工程输出待核实</p></template
        >
        <template v-if="tab === 'source'"
          ><h3><FileSpreadsheet />接管依据</h3>
          <p v-for="s in detail.sources" :key="s.id">
            {{ s.sheet }} · 第 {{ s.row_no }} 行 · {{ s.machine }} ·
            {{ s.mold }}
            <button v-if="actions.includes('import_preview')" @click="look(s.id)">查看原格</button>
          </p>
          <p v-if="sourceLoading" role="status">正在读取所选原格…</p>
          <p v-if="sourceError" role="alert">{{ sourceError }}</p>
          <dl v-if="evidence" class="fact-list">
            <div v-for="(cell, k) in evidence.cells" :key="k">
              <dt>{{ evidence.sheet }} · {{ String(k) + evidence.row_no }}</dt>
              <dd>
                {{ shown(cell.v) }}<small v-if="cell.f"> · 原公式 {{ cell.f }}</small>
              </dd>
            </div>
          </dl>
          <p v-if="!detail.sources.length">尚无已核实来源行。</p>
          <h3>期初账</h3>
          <p v-for="o in detail.openings" :key="o.measure">
            {{ o.measure === 'shots' ? '有效啤' : o.measure }} · 净额 {{ o.net }} 啤 · 截止
            {{ shown(o.cutoff, 'at') }}
          </p>
          <p v-if="!detail.openings.length">期初未确认。</p></template
        >
        <template v-if="tab === 'history'"
          ><h3><History />生产执行记录</h3>
          <p v-for="e in detail.events" :key="e.revision">
            {{ shown(e.occurred_at, 'at') }} · {{ stateName[e.kind] || e.kind }} · {{ e.reason }}
          </p>
          <p v-if="!detail.events.length">尚无执行记录。</p>
          <h3>班次实绩</h3>
          <p v-for="r in detail.reports" :key="r.id">
            {{ r.business_date }} {{ r.shift }} · 原报 {{ r.initial }} 啤 · 净额 {{ r.net }} 啤
          </p>
          <p v-if="!detail.reports.length">尚未登记班次。</p></template
        >
        <template v-if="tab === 'operate'"
          ><h3><ClipboardList />岗位操作</h3>
          <ProductionActions
            :business-date="businessDate"
            :initial-shift="initialShift"
            :api="api"
            :actions="actions"
            :detail="detail"
            @dirty="setDirty"
            @changed="emit('changed')"
        /></template></div
    ></template>
  </dialog>
</template>
