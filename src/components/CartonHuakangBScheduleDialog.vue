<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef } from 'vue'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import { prepareHuakangBHeyuan, downloadHuakangBHeyuan, releaseHuakangBPreview, confirmHuakangBSchedule, listHuakangBEvidence, mapHuakangBSchedule, previewHuakangBSchedule, type HuakangBEvidence, type HuakangBScheduleResult } from '@/api/cartonHuakangBSchedule'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'

const props = defineProps<{ origin: 'business' | 'warehouse'; readOnly?: boolean }>()
const emit = defineEmits<{ close: []; imported: [result: HuakangBScheduleResult] }>()
const file = shallowRef<File>()
const asOfDate = ref('')
const draft = shallowRef<Awaited<ReturnType<typeof previewHuakangBSchedule>>>()
const result = shallowRef<HuakangBScheduleResult>()
const busy = ref(false)
const error = ref('')
const downloaded = ref(false)
const downloadError = ref('')
const reviewedDraft = shallowRef<typeof draft.value>()
const proposed = ref<Record<string, string>>({})
const confirmed = ref<Record<string, string>>({})
const onlyUnresolved = ref(false)
const evidence = shallowRef<HuakangBEvidence[]>()
const saved = shallowRef<HuakangBEvidence>()
const summary = ref<HTMLElement>()
let operation: AbortController | undefined
const preview = computed(() => saved.value ?? result.value?.preview ?? draft.value?.preview)
const expanded = ref(false)
const holds = computed(() => Object.values(preview.value?.jp_changes?.holds ?? {}))
const mapping = computed(() => {
  const current = preview.value
  if (!current) return []
  return onlyUnresolved.value && current.unresolved_count
    ? current.mapping.filter(row => row.state !== 'MAPPED') : current.mapping
})
const labels = { MAPPED: '已匹配', AMBIGUOUS: '有多个客户候选', UNMATCHED: '未识别客户', RESTRICTED: '需由客户负责人办理' }

const business = computed(() => props.origin === 'business')
const reading = ref(false)
const converting = ref(false)
const conversionError = ref('')
const workbook = shallowRef<Blob>()
const inferred = ref('')
let conversion: AbortController | undefined
let pendingId: string | undefined

const needsDateReview = computed(() => business.value && !!draft.value && draft.value.preview.as_of_date !== asOfDate.value)
const hasChanges = computed(() => Object.keys(proposed.value).length > 0)
const alreadyUnified = ref(false)
const itemFile = computed(() => alreadyUnified.value || (!!draft.value && !draft.value.preview.source_sheet))
// Only a writable, identified original has both a workbook and a publication step.
// An existing ITEM already is the workbook. A read-only export never publishes.
const generateAndSync = computed(() => business.value && !props.readOnly &&
  !!draft.value?.preview.source_sheet && !!draft.value.preview.customer_count)
const needsReview = computed(() => {
  const plan = draft.value?.preview
  return business.value && !!plan?.customer_count && !!(
    plan.unresolved_count || plan.held_items?.length || plan.jp_complete === false ||
    Object.keys(plan.jp_changes?.holds ?? {}).length)
})
const reviewed = computed({
  get: () => !!draft.value && reviewedDraft.value === draft.value,
  set: (value: boolean) => { reviewedDraft.value = value ? draft.value : undefined },
})
const needsPublishCheck = computed(() => (needsReview.value && !reviewed.value) ||
  (generateAndSync.value && !workbook.value))
const canDownloadOnly = computed(() => !generateAndSync.value || !asOfDate.value || !!result.value)
const actionLabel = computed(() => {
  if (reading.value) return '正在识别…'
  if (busy.value) return '正在处理…'
  if (!draft.value) return business.value && file.value ? '重新识别' : '预览客户归属'
  if (needsDateReview.value) return '复核版本日期'
  if (hasChanges.value) return '复核调整后的归属'
  if (!preview.value?.customer_count) return '仅保存待核实记录'
  if (generateAndSync.value) return converting.value ? '正在准备统一表…' : '生成河源统一表'
  return business.value ? '确认入账并同步纸箱仓' : '确认并分批导入'
})

// Infer only a single, complete calendar date. The operator can correct it before confirming.
function filenameDate(name: string) {
  const matches = [...name.matchAll(/(?:^|[^0-9])(20\d\d)(?:([-._/])(\d{1,2})\2(\d{1,2})|(\d{2})(\d{2})|年(\d{1,2})月(\d{1,2})日?)(?!\d)/g)]
  if (matches.length !== 1) return ''
  const [, year,, m, d, mm, dd, month, day] = matches[0]
  const date = [year, (m || mm || month).padStart(2, '0'), (d || dd || day).padStart(2, '0')].join('-')
  const parsed = new Date(date + 'T00:00:00Z')
  const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().startsWith(date) && date <= today ? date : ''
}

function chooseFile(event: Event) {
  const selected = (event.target as HTMLInputElement).files?.[0]
  if (busy.value || result.value) return
  operation?.abort()
  reading.value = false
  error.value = ''
  clearDraft()
  expanded.value = false
  if (business.value) {
    inferred.value = filenameDate(selected?.name ?? '')
    asOfDate.value = inferred.value || (file.value ? '' : asOfDate.value)
  }
  file.value = selected
  if (!selected || !business.value) return
  if (props.readOnly) void prepareWorkbook()
  else void readFile()
}

function releasePreview() {
  if (pendingId) void releaseHuakangBPreview(pendingId)
  pendingId = undefined
}

function clearDraft() {
  conversion?.abort()
  converting.value = downloaded.value = alreadyUnified.value = false
  conversionError.value = downloadError.value = ''
  workbook.value = undefined
  reviewedDraft.value = undefined
  releasePreview()
  draft.value = undefined
  onlyUnresolved.value = false
  saved.value = undefined
  proposed.value = {}
  confirmed.value = {}
}

function changeDate() {
  error.value = ''
  if (!business.value) clearDraft()
  else if (draft.value && needsDateReview.value && asOfDate.value && !saved.value && !busy.value) void reviewDate()
}

async function reviewDate() {
  const current = draft.value
  if (!current || !business.value || !asOfDate.value || result.value || saved.value || busy.value) return
  operation = new AbortController()
  const { signal } = operation
  busy.value = true
  error.value = ''
  try {
    const reviewed = await mapHuakangBSchedule(current.id, confirmed.value, signal, asOfDate.value)
    if (!signal.aborted) draft.value = { id: current.id, preview: reviewed }
  } catch (cause) {
    if (!signal.aborted) reportError(cause)
  } finally {
    if (!signal.aborted) busy.value = false
  }
}

function reportError(cause: unknown) {
  const status = (cause as { response?: {status?: number} } | null)?.response?.status
  if (status === 409 || status === 410) clearDraft()
  error.value = getApiErrorMessage(cause)
}

async function readFile() {
  const selected = file.value
  if (!selected || props.readOnly || busy.value || reading.value || saved.value || result.value) return
  operation = new AbortController()
  const { signal } = operation
  error.value = ''
  reading.value = true
  try {
    const pending = business.value ? {
      id: pendingId,
      failed: releasePreview,
      started: (id: string) => {
        if (signal.aborted) void releaseHuakangBPreview(id)
        else pendingId = id
      },
    } : undefined
    const next = await previewHuakangBSchedule(selected, props.origin, asOfDate.value, signal, pending)
    if (signal.aborted) return
    draft.value = next
    if (business.value && next.preview.source_sheet) void prepareWorkbook()
  } catch (cause) {
    if (signal.aborted) return
    reportError(cause)
    // An accepted file may still convert if the separate customer lookup failed.
    reading.value = false
    if (business.value && pendingId) void prepareWorkbook()
  } finally {
    if (!signal.aborted) reading.value = false
  }
}

async function prepareWorkbook() {
  if (!business.value || !file.value || itemFile.value || converting.value || workbook.value || reading.value && !draft.value) return
  conversion = new AbortController()
  const { signal } = conversion
  converting.value = true
  conversionError.value = ''
  try {
    const data = await prepareHuakangBHeyuan(draft.value?.id ?? pendingId ?? file.value, signal)
    if (!signal.aborted) workbook.value = data
  } catch (cause) {
    const message = signal.aborted ? '' : await getApiErrorMessageAsync(cause)
    if (signal.aborted) return
    if (props.readOnly && message.includes('文件已有 ITEM 表')) {
      alreadyUnified.value = true
      return
    }
    if ((cause as { response?: {status?: number} })?.response?.status === 410 && pendingId) {
      clearDraft()
      error.value = '预览已过期，请重新识别文件并核对客户。'
    }
    conversionError.value = message
  } finally {
    if (!signal.aborted) converting.value = false
  }
}

function exportHeyuan() {
  if (!business.value || !file.value || saved.value) return
  if (!workbook.value) { void prepareWorkbook(); return }
  downloadError.value = ''
  try {
    downloadHuakangBHeyuan(workbook.value, file.value.name)
    downloaded.value = true
  } catch {
    downloadError.value = result.value ? '入账和同步已完成。下载未启动，请重新下载，无需再入账。' : '下载未启动，请重试。'
  }
}

async function loadEvidence() {
  operation = new AbortController()
  const { signal } = operation
  error.value = ''
  busy.value = true
  try { evidence.value = await listHuakangBEvidence(props.origin, signal) }
  catch (cause) { if (!signal.aborted) error.value = getApiErrorMessage(cause) }
  finally { busy.value = false }
}

async function advance() {
  if (props.readOnly) return
  if (!file.value || busy.value || reading.value || result.value || saved.value) return
  if (!draft.value) {
    if (business.value || asOfDate.value) await readFile()
    return
  }
  if (!asOfDate.value) return
  if (needsDateReview.value) return reviewDate()
  if (!hasChanges.value && needsPublishCheck.value) return
  const day = business.value ? asOfDate.value : undefined
  operation = new AbortController()
  const { signal } = operation
  error.value = ''
  busy.value = true
  try {
    if (hasChanges.value) {
      const overrides = { ...confirmed.value, ...proposed.value }
      const reviewed = await mapHuakangBSchedule(draft.value.id, overrides, signal, day)
      if (signal.aborted) return
      draft.value = { id: draft.value.id, preview: reviewed }
      confirmed.value = overrides
      proposed.value = {}
      onlyUnresolved.value = reviewed.unresolved_count > 0 && onlyUnresolved.value
      return
    }
    const receipt = await confirmHuakangBSchedule(draft.value.id, draft.value.preview.fingerprint, confirmed.value, signal, day)
    if (signal.aborted) return
    // Commit the receipt first. A browser download may be blocked or fail independently.
    result.value = receipt
    if (generateAndSync.value) exportHeyuan()
    emit('imported', receipt)
  } catch (cause) {
    if (signal.aborted) return
    reportError(cause)
  } finally {
    busy.value = false
    if (!signal.aborted) {
      await nextTick()
      summary.value?.focus()
    }
  }
}

onBeforeUnmount(() => {
  operation?.abort()
  conversion?.abort()
  releasePreview()
})
</script>

<template>
  <CartonOrderDetailDialog title="华康 B 多客户排期" close-label="关闭华康 B 排期" :busy="busy"
    :description="readOnly ? '可下载统一表。确认入账需要订单写入权限。' : origin === 'business' ? '选择原表后，点「生成河源统一表」即可下载、入账并同步纸箱仓。已有统一表可直接同步。' : '先核对原表客名的归属，再按已确认的客户分批增量导入。'" @close="emit('close')">
    <form id="huakang-b-schedule" class="space-y-4" @submit.prevent>
      <div class="grid items-start gap-4" :class="{ 'sm:grid-cols-[minmax(0,1fr)_13rem]': !readOnly }">
        <label class="block min-w-0 space-y-1 text-sm font-semibold text-slate-800">
          <span>华康 B 排期文件（.xlsx）</span>
          <input type="file" accept=".xlsx" :disabled="busy || !!result" class="block w-full min-w-0 truncate text-sm font-normal file:mr-3 file:h-10 file:rounded-lg file:border file:border-slate-300 file:bg-white file:px-3 file:font-semibold file:text-teal-800"
            @change="chooseFile">
          <span class="block text-xs font-normal leading-5 text-slate-600">{{ business ? (readOnly ? '选择 Justplay 原表后自动生成河源统一表。' : '选文件后自动识别。JP 专用报表按整份归属，普通多客表逐项核对。') : 'JP 专用排期同步核对已验货及取消单。仓库补导不修改业务台账。' }}</span>
        </label>
        <label v-if="!readOnly" class="block min-w-0 space-y-1 text-sm font-semibold text-slate-800">
          <span>排期版本日期</span>
          <input v-model="asOfDate" type="date" required :disabled="busy || reading || !!result || !!saved" class="block h-10 w-full min-w-0 rounded-lg border border-slate-300 px-3 font-normal"
            @change="changeDate">
          <span v-if="business && !saved && !result" class="block text-xs font-normal leading-5 text-slate-600">{{ inferred && inferred === asOfDate ? '取自文件名，请核对' : !asOfDate ? '入账前填写，单独下载无需日期' : '用于区分排期版本' }}</span>
        </label>
      </div>
      <div v-if="business && !saved" class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-teal-100 bg-teal-50 p-3">
        <div class="min-w-0 flex-1 basis-60 text-xs leading-5 text-teal-900" role="status" aria-live="polite">
          <p class="text-sm font-semibold">{{ itemFile ? '已识别统一 ITEM 表' : workbook ? (result || readOnly || !generateAndSync ? '河源统一表已生成' : '河源统一表已就绪') : converting ? '正在生成河源统一表…' : reading ? '正在识别排期…' : conversionError ? '统一表生成失败' : '导出河源统一表' }}</p>
          <p v-if="conversionError" class="break-words text-red-800">{{ conversionError }}</p>
          <p v-else-if="downloadError" role="alert" class="text-red-800">{{ downloadError }}</p>
          <p v-else-if="itemFile">{{ readOnly ? '文件已有 ITEM 表，无需再次转换。' : result ? '本次使用已有统一表，无需重复下载。' : '请核对客户归属，已有统一表无需再次生成。' }}</p>
          <p v-else-if="result && downloaded">已发起下载。如未收到文件，可再次下载，不会重复入账。</p>
          <p v-else-if="generateAndSync && asOfDate">生成时自动下载 Excel，并将已归属的在排正单写入台账、同步纸箱仓。</p>
          <p v-else-if="downloaded">本次下载未写入台账或纸箱仓。可再次下载同一份文件。</p>
          <p v-else-if="readOnly || workbook">仅下载文件，不入账、不更新纸箱仓。</p>
          <p v-else>统一表保留问单、已验货和取消单分区。选文件只预览。</p>
        </div>
        <button v-if="!itemFile && file && ((workbook && canDownloadOnly) || conversionError || (!draft && error))" type="button" :disabled="busy || converting || reading"
          class="h-10 rounded-lg border border-teal-700 bg-white px-3 text-sm font-semibold text-teal-800 disabled:opacity-50"
          @click="exportHeyuan">{{ workbook ? (downloadError ? '重新下载' : downloaded ? '再次下载' : '下载河源统一表') : conversionError ? '重试转换' : '单独转换原表' }}</button>
      </div>
      <div v-if="!readOnly" class="flex flex-wrap items-center gap-2">
        <button type="button" class="h-9 rounded-lg border border-slate-200 px-3 text-xs font-semibold text-slate-700"
          :disabled="busy || reading" @click="loadEvidence">查看我的导入记录</button>
        <select v-if="evidence?.length" aria-label="我的导入记录" :disabled="busy || reading" class="min-w-0 max-w-full rounded-lg border border-slate-200 p-2 text-xs"
          :value="saved?.record_id ?? ''" @change="saved = evidence.find(record => record.record_id === ($event.target as HTMLSelectElement).value)">
          <option value="">选择一批记录</option>
          <option v-for="record in evidence" :key="record.record_id" :value="record.record_id">{{ record.as_of_date }} · {{ record.filename }}</option>
        </select>
        <span v-else-if="evidence" class="text-xs text-slate-600">暂无已保存的记录</span>
      </div>
      <p v-if="error" role="alert" class="rounded-lg bg-red-50 p-3 text-sm text-red-800">{{ error }}</p>
      <section v-if="preview" ref="summary" tabindex="-1" aria-label="客户归属预览" class="space-y-2">
        <p v-if="origin === 'business' && preview.ledger" role="status" class="text-sm font-semibold text-teal-900">
          订单台账新增 {{ preview.ledger.created }} 行，更新 {{ preview.ledger.updated }} 行，沿用 {{ preview.ledger.unchanged }} 行。
          <span v-if="(saved || result)?.batches.length">纸箱仓已收到 {{ (saved || result)?.batches.length }} 个客户批次，重复批次不再新增。</span>
          <span v-else>仅保存待核实记录。</span>
        </p>
        <p v-else-if="business && !preview.customer_count && preview.unresolved_count" class="text-sm font-semibold text-slate-800">
          还没有匹配到客户。请核对下方客名和客户档案，未归属的订单不会入账。
        </p>
        <p v-else-if="origin === 'business' && preview.order_count != null" class="text-sm font-semibold text-slate-800">
          已归属的在排正单共 {{ preview.order_count }} 行。入账后可在「各客排期」查询。
        </p>
        <div v-if="preview.jp_customer && preview.jp_changes" class="space-y-3 text-sm">
          <div class="rounded-lg border border-teal-200 bg-teal-50 p-3 text-teal-950">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <strong>整份归属 {{ preview.jp_customer }} · Justplay 专用排期</strong>
              <button type="button" class="rounded px-1 py-1 text-xs font-semibold text-teal-800 underline underline-offset-4"
                :aria-expanded="expanded" @click="expanded = !expanded">{{ expanded ? '收起原表客名' : '查看原表客名' }}</button>
            </div>
            <dl class="mt-2 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div v-for="([key, title]) in [['华康B','主表明细'], ['问单','问单'], ['华康B已验货','已验货'], ['取消单','取消单']]" :key="key">
                <dt class="text-xs text-teal-800">{{ title }}</dt>
                <dd class="mt-0.5 font-semibold tabular-nums">{{ preview.section_counts?.[key] ?? (preview.jp_complete ? 0 : '未提供') }}</dd>
              </div>
            </dl>
          </div>
          <p v-if="!preview.jp_complete" role="alert" class="text-amber-900">分区不全，请核实原表。缺行不能视作取消。</p>
          <p class="text-xs leading-5 text-slate-700">对照上版正单，转已验货 {{ preview.jp_changes.inspected }} 条，转取消 {{ preview.jp_changes.cancelled.length }} 条。已验货不代表已走货，现有采购和收货记录不变。</p>
          <div v-if="holds.length" role="alert" class="rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-950">
            <strong>{{ holds.length }} 条旧单需核对，{{ saved || result ? '本批已暂停旧单下单' : '确认后将暂停旧单下单' }}</strong>
            <ul class="mt-1 max-h-40 space-y-1 overflow-y-auto break-words text-xs leading-5">
              <li v-for="(reason, i) in holds" :key="i">{{ reason }}</li>
            </ul>
          </div>
          <details v-for="group in [
              { name: '取消单号', lines: preview.jp_changes.cancelled },
              { name: '恢复排期', lines: preview.jp_changes.restored },
              { name: '数量、包装及日期变动', lines: preview.jp_changes.changed },
            ].filter(g => g.lines.length)" :key="group.name" class="rounded-lg border border-slate-200 p-2.5">
            <summary class="cursor-pointer font-semibold text-slate-800">{{ group.name }} · {{ group.lines.length }} 条</summary>
            <ul class="mt-2 max-h-48 divide-y divide-slate-100 overflow-auto break-words text-xs leading-5 text-slate-700">
              <li v-for="(line, i) in group.lines" :key="i" class="py-1">{{ line }}</li>
            </ul>
          </details>
        </div>
        <p v-else class="rounded-lg bg-teal-50 p-3 text-sm text-teal-900" role="status">
          <span v-if="preview.source_sheet">「{{ preview.source_sheet }}」共 {{ preview.active_count }} 条明细（含非正单）</span>
          <span v-else>{{ preview.active_count }} 条在排、问单与取消 · {{ preview.history_count }} 条历史</span>
          · {{ preview.customer_count }} 个可归属客户
          <span v-if="preview.unresolved_count"> · {{ preview.unresolved_count }} 条留待核实</span>
        </p>
        <p v-if="result && !saved && !preview.ledger" role="status" class="text-sm font-semibold text-teal-900">
          已保存原件与核对结果，处理 {{ result.batches.length }} 个客户批次。
        </p>
        <div v-if="preview.held_items?.length" role="alert" class="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          <p class="font-semibold">{{ preview.held_items.length }} 条订单编号或子货号需核实，保留原记录，新行暂不入账、不新增采购需求</p>
          <ul class="mt-2"><li v-for="item in preview.held_items" :key="item">{{ item }}</li></ul>
        </div>
        <details v-if="preview.source_warnings?.length" class="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          <summary class="cursor-pointer">原表有 {{ preview.source_warnings.length }} 项提醒，保留原值，请核对</summary>
          <ul class="mt-2"><li v-for="warning in preview.source_warnings" :key="warning">{{ warning }}</li></ul>
        </details>
        <label v-if="preview.unresolved_count" class="flex items-center gap-2 text-xs text-slate-700">
          <input v-model="onlyUnresolved" type="checkbox"> 只看待核实客户
        </label>
        <div v-if="!preview.jp_customer || expanded" class="max-h-72 overflow-auto rounded-lg border border-slate-200">
          <table class="w-full text-left text-xs">
            <thead class="bg-slate-50 text-slate-700"><tr>
              <th scope="col" class="p-2">原表客名</th><th scope="col" class="p-2">归属客户</th>
              <th scope="col" class="p-2 text-right">{{ preview.source_sheet ? '原表明细' : '在排等' }}</th><th scope="col" class="p-2 text-right">历史</th>
            </tr></thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="row in mapping" :key="row.source_customer">
                <td class="break-words p-2">{{ row.source_customer || '原表客名为空' }}</td>
                <td class="break-words p-2" :class="row.state === 'MAPPED' ? 'text-slate-800' : 'text-amber-800'">
                  {{ row.customer_name || labels[row.state] }}
                  <span v-if="row.remembered" class="text-xs text-teal-700"> · 沿用上次归属</span>
                  <select v-if="draft?.preview.customers.length && row.source_customer && !saved && !result && (row.state === 'UNMATCHED' || row.state === 'AMBIGUOUS' || row.remembered)"
                    :aria-label="'选择客户归属 ' + row.source_customer" :disabled="busy" class="mt-1 block w-full max-w-64 rounded border border-slate-200 bg-white p-1.5 text-slate-800"
                    :value="proposed[row.source_customer] || ''" @change="event => {
                      const code = (event.target as HTMLSelectElement).value
                      if (code) proposed[row.source_customer] = code
                      else delete proposed[row.source_customer]
                    }">
                    <option value="">{{ row.remembered ? '沿用上次归属' : '留待核实' }}</option>
                    <option v-for="target in draft.preview.customers.filter(customer => row.state !== 'AMBIGUOUS' || row.candidate_codes.includes(customer.code))"
                      :key="target.code" :value="target.code">{{ target.name }} · {{ target.code }}</option>
                  </select>
                  <details v-if="row.state !== 'MAPPED'" class="mt-1">
                    <summary class="cursor-pointer">查看 {{ preview.source_sheet || 'ITEM' }} 行号</summary>
                    <p class="break-words">{{ [...row.source_rows, ...row.history_rows].join('、') }}</p>
                  </details>
                </td>
                <td class="p-2 text-right tabular-nums">{{ row.active_count }}</td>
                <td class="p-2 text-right tabular-nums">{{ row.history_count }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </form>
    <template #footer>
      <span v-if="business && draft && !result && !saved && !asOfDate" class="mr-auto text-xs text-amber-800">请补填排期版本日期</span>
      <label v-if="!readOnly && !result && !saved && needsReview && asOfDate && !hasChanges && !needsDateReview"
        class="order-first mr-auto flex min-h-9 items-center gap-2 text-xs font-semibold text-amber-900 max-sm:basis-full">
        <input v-model="reviewed" type="checkbox" :disabled="busy" class="size-4 shrink-0 accent-teal-700">
        我已核对异常，按预览结果同步
      </label>
      <button v-if="!readOnly && !result && !saved" :key="actionLabel" type="button"
        :disabled="!file || reading || busy || (!asOfDate && (!business || !!draft)) || (!needsDateReview && !hasChanges && needsPublishCheck)" @click="advance"
        class="h-9 rounded-lg bg-teal-700 px-4 text-sm font-semibold text-white disabled:opacity-40">
        {{ actionLabel }}
      </button>
    </template>
  </CartonOrderDetailDialog>
</template>
