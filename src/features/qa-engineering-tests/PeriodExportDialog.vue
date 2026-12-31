<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { CalendarDays, Download, ListChecks } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { buildPeriodReport, buildSelectionReport, daysInMonth, type PeriodKind, type PeriodReport } from './periodReport'
import ReportSelection from './ReportSelection.vue'
import type { QaEngineeringTest } from './types'

const props = defineProps<{
  kind: PeriodKind
  factoryLabel: string
  moduleLabel: string
  today: string
  records: QaEngineeringTest[]
  error: string
}>()
const emit = defineEmits<{ cancel: []; confirm: [report: PeriodReport] }>()

const manual = ref(false)
const selected = ref(new Set<string>())
const year = ref(props.today.slice(0, 4))
const month = ref(props.today.slice(5, 7))
const day = ref(Number(props.today.slice(8)))
const yearMonth = computed(() => year.value + '-' + month.value)
const validYear = computed(() => /^[1-9]\d{3}$/.test(year.value))
const lastDay = computed(() => validYear.value ? daysInMonth(yearMonth.value) : 0)
const years = computed(() => [...new Set([props.today.slice(0, 4), ...props.records.map(row => row.createdAt.slice(0, 4))])].sort().reverse())
watch(yearMonth, value => {
  day.value = value === props.today.slice(0, 7) ? Number(props.today.slice(8)) : lastDay.value
})
const report = computed(() => {
  if (manual.value) return buildSelectionReport(props.kind, props.records, selected.value, props.today)
  if (!validYear.value || !day.value || day.value > lastDay.value) return null
  const anchor = yearMonth.value + '-' + String(day.value).padStart(2, '0')
  return buildPeriodReport(props.kind, anchor, props.records, props.today)
})
</script>

<template>
  <Dialog :open="true" @update:open="open => { if (!open) emit('cancel') }">
    <DialogContent class="qae-period-export gap-4 overflow-y-auto bg-white p-5"
      :class="manual ? 'sm:max-w-xl' : 'sm:max-w-md'">
      <DialogHeader>
        <DialogTitle>{{ manual ? '导出 CSV' : kind === 'week' ? '导出周报' : '导出月报' }}</DialogTitle>
        <DialogDescription>{{ factoryLabel }} · {{ moduleLabel }} · {{ manual ? '可跨月多选' : '按测试单创建日期统计' }}</DialogDescription>
      </DialogHeader>
      <div class="export-modes grid shrink-0 grid-cols-2 gap-1 rounded-lg bg-slate-100 p-1 text-sm" role="group" aria-label="导出方式">
        <button type="button" :aria-pressed="!manual" @click="manual = false">
          <CalendarDays aria-hidden="true" />按年月导出
        </button>
        <button type="button" :aria-pressed="manual" @click="manual = true">
          <ListChecks aria-hidden="true" />手动勾选
        </button>
      </div>
      <ReportSelection v-if="manual" v-model="selected" class="shrink-0" :records="records" />
      <div v-else class="grid gap-3" :class="kind === 'week' ? 'grid-cols-3' : 'grid-cols-2'">
        <label class="qae-field">
          <span>年份</span>
          <input v-model="year" type="text" inputmode="numeric" maxlength="4" list="qae-report-years"
            aria-label="年份" :aria-invalid="!validYear" @focus="($event.target as HTMLInputElement).select()">
          <datalist id="qae-report-years">
            <option v-for="value in years" :key="value" :value="value" />
          </datalist>
        </label>
        <label class="qae-field">
          <span>月份</span>
          <select v-model="month" aria-label="月份">
            <option v-for="m in 12" :key="m" :value="String(m).padStart(2, '0')">{{ m }} 月</option>
          </select>
        </label>
        <label v-if="kind === 'week'" class="qae-field">
          <span>周报截止日</span>
          <select v-model="day" :disabled="!validYear" aria-label="周报截止日">
            <option v-for="d in lastDay" :key="d" :value="d">{{ d }} 日</option>
          </select>
        </label>
      </div>
      <div v-if="manual" class="flex items-center justify-between gap-2 text-xs">
        <p role="status" class="text-slate-700">已选 <strong class="text-teal-800">{{ report?.total ?? 0 }}</strong> 条 · 汇总为一份 CSV</p>
        <button type="button" class="text-teal-800 hover:underline disabled:text-slate-400"
          :disabled="!report" @click="selected.clear()">清空已选</button>
      </div>
      <div v-else-if="report" role="status" class="rounded-lg border border-teal-100 bg-teal-50 p-3 text-teal-950">
        <div class="flex items-center gap-2 text-sm font-semibold tabular-nums">
          <CalendarDays class="size-4 shrink-0 text-teal-700" aria-hidden="true" />
          {{ report.start }} 至 {{ report.end }}
        </div>
        <p class="mt-1 text-xs leading-5">
          {{ kind === 'week' ? '连续 7 天' : '整月' }} · 共 {{ report.total }} 条测试单
          {{ report.total ? ' · CSV 汇总及明细' : ' · 仅导出汇总和表头' }}
        </p>
      </div>
      <p v-else role="alert" class="text-sm text-red-700">请输入四位年份。</p>
      <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>
      <DialogFooter class="mt-0 flex-row justify-end">
        <Button type="button" variant="outline" size="sm" @click="emit('cancel')">取消</Button>
        <Button type="button" size="sm" :disabled="!report" @click="report && emit('confirm', report)">
          <Download aria-hidden="true" />确认导出
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
.export-modes button {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 34px;
  color: #475569;
  border-radius: 6px;
}
.export-modes button[aria-pressed="true"] {
  color: #0f766e;
  background: white;
  font-weight: 600;
  box-shadow: 0 1px 3px #0f172a1a;
}
.export-modes svg { width: 16px; height: 16px; }
</style>
