<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef } from 'vue'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import { exportHuakangBHeyuan, confirmHuakangBSchedule, listHuakangBEvidence, mapHuakangBSchedule, previewHuakangBSchedule, type HuakangBEvidence, type HuakangBScheduleResult } from '@/api/cartonHuakangBSchedule'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'

const props = defineProps<{ origin: 'business' | 'warehouse'; readOnly?: boolean }>()
const emit = defineEmits<{ close: []; imported: [result: HuakangBScheduleResult] }>()
const file = shallowRef<File>()
const asOfDate = ref('')
const draft = shallowRef<Awaited<ReturnType<typeof previewHuakangBSchedule>>>()
const result = shallowRef<HuakangBScheduleResult>()
const busy = ref(false)
const error = ref('')
const exporting = ref(false)
const downloaded = ref(false)
const proposed = ref<Record<string, string>>({})
const confirmed = ref<Record<string, string>>({})
const onlyUnresolved = ref(false)
const evidence = shallowRef<HuakangBEvidence[]>()
const saved = shallowRef<HuakangBEvidence>()
const summary = ref<HTMLElement>()
let operation: AbortController | undefined
const preview = computed(() => saved.value ?? result.value?.preview ?? draft.value?.preview)
const mapping = computed(() => {
  const current = preview.value
  if (!current) return []
  return onlyUnresolved.value && current.unresolved_count
    ? current.mapping.filter(row => row.state !== 'MAPPED') : current.mapping
})
const labels = { MAPPED: '已匹配', AMBIGUOUS: '有多个客户候选', UNMATCHED: '未识别客户', RESTRICTED: '需由客户负责人办理' }

function chooseFile(event: Event) {
  downloaded.value = false
  file.value = (event.target as HTMLInputElement).files?.[0]
  clearDraft()
  result.value = undefined
  saved.value = undefined
  error.value = ''
}

function clearDraft() {
  draft.value = undefined
  onlyUnresolved.value = false
  saved.value = undefined
  proposed.value = {}
  confirmed.value = {}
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

async function exportHeyuan() {
  if (!file.value || busy.value || props.origin !== 'business') return
  operation = new AbortController()
  const { signal } = operation
  busy.value = exporting.value = true
  downloaded.value = false
  error.value = ''
  try {
    await exportHuakangBHeyuan(file.value, signal)
    downloaded.value = !signal.aborted
  } catch (cause) {
    if (!signal.aborted) error.value = await getApiErrorMessageAsync(cause)
  } finally {
    busy.value = exporting.value = false
  }
}

async function advance() {
  if (props.readOnly) return
  if (!file.value || !asOfDate.value || busy.value || result.value || saved.value) return
  operation = new AbortController()
  const { signal } = operation
  error.value = ''
  busy.value = true
  try {
    if (!draft.value) {
      draft.value = await previewHuakangBSchedule(file.value, props.origin, asOfDate.value, signal)
      return
    }
    if (Object.keys(proposed.value).length) {
      const overrides = { ...confirmed.value, ...proposed.value }
      const reviewed = await mapHuakangBSchedule(draft.value.id, overrides, signal)
      draft.value = { id: draft.value.id, preview: reviewed }
      confirmed.value = overrides
      proposed.value = {}
      onlyUnresolved.value = reviewed.unresolved_count > 0 && onlyUnresolved.value
      return
    }
    result.value = await confirmHuakangBSchedule(draft.value.id, draft.value.preview.fingerprint, confirmed.value, signal)
    emit('imported', result.value)
  } catch (cause) {
    if (signal.aborted) return
    const status = (cause as { response?: {status?: number} } | null)?.response?.status
    if (status === 409 || status === 410) clearDraft()
    error.value = getApiErrorMessage(cause)
  } finally {
    busy.value = false
    if (!signal.aborted) {
      await nextTick()
      summary.value?.focus()
    }
  }
}

onBeforeUnmount(() => operation?.abort())
</script>

<template>
  <CartonOrderDetailDialog title="华康 B 多客户排期" close-label="关闭华康 B 排期" :busy="busy"
    :description="readOnly ? '可将 Justplay 原表导出为河源统一表。确认入账需要订单写入权限。' : origin === 'business' ? '上传 Justplay 原表或华康 B 统一排期。核对客户并确认后，只有已归属的在排正单写入台账，同时同步纸箱仓。' : '先核对原表客名的归属，再按已确认的客户分批增量导入。'" @close="emit('close')">
    <form id="huakang-b-schedule" class="space-y-4" @submit.prevent="advance">
      <label class="block space-y-1 text-sm font-semibold text-slate-800">
        <span>华康 B 排期文件（.xlsx）</span>
        <span class="block text-xs font-normal leading-5 text-slate-600">Justplay 原表按「华康B」页识别，跳过汇总行。已有统一排期按 ITEM 表识别。</span>
        <input type="file" accept=".xlsx" :disabled="busy || !!result" class="block max-w-full text-sm file:mr-3 file:h-10 file:rounded-lg file:border file:border-slate-200 file:bg-white file:px-3"
          @change="chooseFile">
      </label>
      <div v-if="origin === 'business' && !saved" class="flex flex-wrap items-center gap-3 rounded-lg bg-teal-50 p-3">
        <button type="button" :disabled="busy || !file" class="h-10 rounded-lg border border-teal-700 bg-white px-3 text-sm font-semibold text-teal-800 disabled:opacity-50"
          @click="exportHeyuan">{{ exporting ? '正在转换…' : '导出河源统一表' }}</button>
        <p class="max-w-lg text-xs leading-5 text-teal-900" role="status">{{ downloaded ? '已生成河源统一表。本次下载未写入台账或纸箱仓。' : '仅转换 Justplay 原表，可直接下载，无需填写版本日期。导出不入账，问单、取消单和已验货分区保留。' }}</p>
      </div>
      <label v-if="!readOnly" class="block space-y-1 text-sm font-semibold text-slate-800">
        <span>排期版本日期</span>
        <input v-model="asOfDate" type="date" required :disabled="busy || !!result" class="block h-10 rounded-lg border border-slate-200 px-3"
          @change="clearDraft(); error = ''">
      </label>
      <div v-if="!readOnly" class="flex flex-wrap items-center gap-2">
        <button type="button" class="h-9 rounded-lg border border-slate-200 px-3 text-xs font-semibold text-slate-700"
          :disabled="busy" @click="loadEvidence">查看我的导入记录</button>
        <select v-if="evidence?.length" aria-label="我的导入记录" class="min-w-0 max-w-full rounded-lg border border-slate-200 p-2 text-xs"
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
        <p v-else-if="origin === 'business' && preview.order_count != null" class="text-sm font-semibold text-slate-800">
          已归属的在排正单共 {{ preview.order_count }} 行。确认后可在「各客排期」查询。
        </p>
        <p class="rounded-lg bg-teal-50 p-3 text-sm text-teal-900" role="status">
          <span v-if="preview.source_sheet">「{{ preview.source_sheet }}」共 {{ preview.active_count }} 条明细（含非正单）</span>
          <span v-else>{{ preview.active_count }} 条在排、问单与取消 · {{ preview.history_count }} 条历史</span>
          · {{ preview.customer_count }} 个可归属客户
          <span v-if="preview.unresolved_count"> · {{ preview.unresolved_count }} 条留待核实</span>
        </p>
        <p v-if="result && !saved && !preview.ledger" role="status" class="text-sm font-semibold text-teal-900">
          已保存原件与核对结果，处理 {{ result.batches.length }} 个客户批次。
        </p>
        <div v-if="preview.held_items?.length" role="alert" class="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          <p class="font-semibold">{{ preview.held_items.length }} 条订单编号或子货号需核实，保留旧单，本次不入账、不推送纸箱仓</p>
          <ul class="mt-2"><li v-for="item in preview.held_items" :key="item">{{ item }}</li></ul>
        </div>
        <details v-if="preview.source_warnings?.length" class="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          <summary class="cursor-pointer">原表有 {{ preview.source_warnings.length }} 项提醒，保留原值，请核对</summary>
          <ul class="mt-2"><li v-for="warning in preview.source_warnings" :key="warning">{{ warning }}</li></ul>
        </details>
        <label v-if="preview.unresolved_count" class="flex items-center gap-2 text-xs text-slate-700">
          <input v-model="onlyUnresolved" type="checkbox"> 只看待核实客户
        </label>
        <div class="overflow-x-auto rounded-lg border border-slate-200">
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
      <button v-if="!readOnly && !result && !saved" type="submit" form="huakang-b-schedule" :disabled="!file || !asOfDate || busy"
        class="h-9 rounded-lg bg-teal-700 px-4 text-sm font-semibold text-white disabled:opacity-40">
        {{ busy && !exporting ? (draft ? '正在处理…' : '正在读取…') : draft ? (Object.keys(proposed).length ? '复核调整后的归属' : preview?.customer_count ? (origin === 'business' ? '确认入账并同步纸箱仓' : '确认并分批导入') : '仅保存待核实记录') : '预览客户归属' }}
      </button>
    </template>
  </CartonOrderDetailDialog>
</template>
