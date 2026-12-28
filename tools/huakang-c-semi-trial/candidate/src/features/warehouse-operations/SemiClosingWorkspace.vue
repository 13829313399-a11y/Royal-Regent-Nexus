<script setup lang="ts">
import SemiFeeWorkspace from './SemiFeeWorkspace.vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { ClipboardCheck, Download, RefreshCw } from '@lucide/vue'
import { isAxiosError } from 'axios'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import StatusPill from '@/components/common/StatusPill.vue'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { getApiErrorMessage } from '@/lib/http'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { useAuthStore } from '@/stores/auth'
import { semiClosingApi as api, type MonthlyReport, type PeriodCommand, type PeriodReport, type ReconciliationReport, type SemiClosingView } from '@/api/semiClosing'
import { warehouseRequestId } from './requestIdentity'
import { safeInventoryText, shanghaiToday } from './semiInventorySetup'
import SemiClosingReports from './SemiClosingReports.vue'
import SemiClosingSelect from './SemiClosingSelect.vue'
import './semi-closing.css'

const props = defineProps<{ view: SemiClosingView }>()
const auth = useAuthStore()
const route = useRoute()
const archiveVersion = computed(() => typeof route.query.archive_version === 'string' && props.view !== 'records' ? route.query.archive_version : '')
const routedMonth = () => typeof route.query.month === 'string' && /^\d{4}-(0[1-9]|1[0-2])$/.test(route.query.month) ? route.query.month : undefined
const month = ref(routedMonth() ?? shanghaiToday().slice(0, 7))
function reportLink(view: SemiClosingView, archive?: string) {
  return { path: route.path, query: { factory: 'huakang-c', view, month: month.value, ...(archive ? { archive_version: archive } : {}) } }
}
watch(() => route.query.month, () => { if (routedMonth()) month.value = routedMonth()! })
const warehouse = ref('any'), processState = ref('any'), bucket = ref('any'), unit = ref('any')
const party = ref('any'), partyStatus = ref('any'), search = ref('')
const monthly = ref<MonthlyReport>(), reconciliation = ref<ReconciliationReport>(), records = ref<PeriodReport>()
const monthlyOptions = ref<MonthlyReport['options']>(), counterparties = ref<string[]>([])
const error = ref(''), success = ref(''), loading = ref(false), exporting = ref(false), saving = ref(false)
const dialog = ref<'lock' | 'unlock'>(), checked = ref(false), note = ref(''), dialogError = ref('')
const pending = ref<PeriodCommand>()
const currentCheck=ref<PeriodReport>(), checkingCurrent=ref(false), currentCheckError=ref('')
async function checkCurrentWithoutDiscard() {
  if(!pending.value||checkingCurrent.value||!auth.currentUser?.id)return
  const owner=auth.currentUser.id,request=pending.value.request_id,gen=getAuthenticationGeneration()
  checkingCurrent.value=true;currentCheckError.value=''
  try{
    const report=await api.records(pending.value.month)
    if(auth.currentUser?.id===owner&&pending.value?.request_id===request&&getAuthenticationGeneration()===gen)currentCheck.value=report
  }catch(e){if(auth.currentUser?.id===owner)currentCheckError.value=getApiErrorMessage(e)}
  finally{checkingCurrent.value=false}
}
watch(()=>[auth.currentUser?.id,auth.authorizationVersion],()=>{currentCheck.value=undefined;currentCheckError.value=''})

const dialogOwner = ref<string>(), reviewedVersion = ref(''), reviewedLock = ref(''), staleReview = ref(false)
let saveEpoch = 0
const pendingStorageKey = 'semi-closing-pending-huakang-c'
type StoredCommand = { owner: string; action: 'lock' | 'unlock'; command: PeriodCommand }
function readStored(): StoredCommand | undefined {
  try {
    const result = JSON.parse(sessionStorage.getItem(pendingStorageKey) || 'null') as StoredCommand | null
    return result && result.owner && result.command?.request_id && ['lock','unlock'].includes(result.action) ? result : undefined
  } catch { return undefined }
}
function storeCommand(owner: string, action: 'lock' | 'unlock', command: PeriodCommand) {
  try { sessionStorage.setItem(pendingStorageKey, JSON.stringify({ owner, action, command })) } catch { /* In-memory pending still guards retry. */ }
}
function clearStored(owner?: string, request?: string) {
  const current = readStored()
  if (current && (!owner || current.owner === owner) && (!request || current.command.request_id === request)) {
    try { sessionStorage.removeItem(pendingStorageKey) } catch { /* Storage disabled. */ }
  }
}
function restorePending() {
  const owner = auth.currentUser?.id
  if (!owner || auth.isConfirmingSession) return
  const stored = readStored()
  if (!stored) return
  if (stored.owner !== owner) { clearStored(); return }
  if (props.view !== 'records' || dialog.value) return
  month.value = stored.command.month
  dialogOwner.value = owner; dialog.value = stored.action; pending.value = stored.command
  checked.value = 'confirmed' in stored.command && stored.command.confirmed
  note.value = 'note' in stored.command ? stored.command.note : stored.command.reason
  reviewedVersion.value = 'expected_version' in stored.command ? stored.command.expected_version : ''
  reviewedLock.value = 'expected_lock_version' in stored.command ? stored.command.expected_lock_version : ''
  staleReview.value = false
  dialogError.value = '上次提交结果未明，请先查当前账，或使用原内容和请求号重试。'
}

const titles = { monthly: '收发存月报', reconciliation: '加工交接对账', records: '月结记录' }
const descriptions = {
  monthly: '按北京时间业务日归月，分仓库、加工状态、库存类型和原单位核对期末结余。',
  reconciliation: '按加工方看发出、回货、退回和待核销数量，按承修方核对返修在外。',
  records: '主管核对实物数量后确认月结。锁账后补录和冲销须先留痕解锁。',
}
const bucketOptions = [{ value: 'NORMAL', label: '正常库存' }, { value: 'DEFECT_PENDING', label: '待处理不良' }]
const statusOptions = [{ value: 'OPEN', label: '进行中' }, { value: 'CLOSED', label: '已完成' }]
const metricFields = [
  ['open_tasks', '加工在外未回任务'], ['pending_pack', '包装待签收单'],
  ['defect_batches', '待处理不良批次'], ['documents', '当月业务单据'],
] as const
const selected = computed(() => records.value?.periods.find(period => period.month === month.value))
const selectedEvents = computed(() => records.value?.history.filter(event => event.month === month.value) ?? [])
const mayChange = computed(() => !!records.value?.permissions.correct && !!selected.value)
const hasDrafts = computed(() => Number(records.value?.metrics.drafts ?? 0) > 0)
const hasExport = computed(() => !!(monthly.value?.rows.length || reconciliation.value?.tasks.length || reconciliation.value?.reworks.length))
const options = (values?: string[]) => (values ?? []).map(value => ({ value, label: value }))
const sentValue = (value: string) => value === 'any' ? undefined : value
const monthlyQuery = () => ({ month: month.value, ...(archiveVersion.value ? { archive_version: archiveVersion.value } : {}), warehouse: sentValue(warehouse.value), unit: sentValue(unit.value),
  process_state: sentValue(processState.value), batch_bucket: sentValue(bucket.value), search: search.value.trim() })
const reconciliationQuery = () => ({ month: month.value, ...(archiveVersion.value ? { archive_version: archiveVersion.value } : {}), counterparty: sentValue(party.value), status: sentValue(partyStatus.value), search: search.value.trim() })
const basis = computed(() => (monthly.value ?? reconciliation.value ?? records.value)?.basis)
let epoch = 0
let timer: ReturnType<typeof setTimeout> | undefined

function invalidate() {
  epoch++; clearTimeout(timer)
  monthly.value = undefined; reconciliation.value = undefined; records.value = undefined
  error.value = ''; exporting.value = false; loading.value = true
}
async function load() {
  invalidate()
  const ticket = epoch
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(month.value)) {
    error.value = '请选择有效的核对月份。'; loading.value = false; return
  }
  try {
    if (props.view === 'monthly') {
      const result = await api.monthly(monthlyQuery())
      if (ticket === epoch) { monthly.value = result; monthlyOptions.value = result.options }
    } else if (props.view === 'reconciliation') {
      const result = await api.reconciliation(reconciliationQuery())
      if (ticket === epoch) { reconciliation.value = result; counterparties.value = result.counterparties }
    } else {
      const result = await api.records(month.value)
      if (ticket === epoch) records.value = result
    }
  } catch (failure) {
    if (ticket === epoch) error.value = getApiErrorMessage(failure)
  } finally {
    if (ticket === epoch) loading.value = false
  }
}
watch([() => props.view, () => auth.currentUser?.id, () => auth.authorizationVersion, month, archiveVersion,
  warehouse, processState, bucket, unit, party, partyStatus, search], () => {
  success.value = ''
  invalidate()
  timer = setTimeout(load, 140)
}, { flush: 'sync' })
watch(() => props.view, () => { search.value = '' })
watch(() => [auth.currentUser?.id, auth.authorizationVersion, auth.isConfirmingSession, props.view], () => {
  monthlyOptions.value = undefined; counterparties.value = []
  // A same-account session renewal must preserve an unresolved command and
  // its original review token; a different actual account must never inherit it.
  const id = auth.currentUser?.id
  if (id && dialogOwner.value && id !== dialogOwner.value) {
    saveEpoch++; saving.value = false; dialog.value = undefined; pending.value = undefined
    dialogOwner.value = undefined; reviewedVersion.value = ''; staleReview.value = false
    checked.value = false; note.value = ''; dialogError.value = ''
    clearStored()
  }
  restorePending()
}, { immediate: true })
void load()
onBeforeUnmount(() => { epoch++; saveEpoch++; clearTimeout(timer) })

async function download() {
  const view = props.view, result = monthly.value ?? reconciliation.value
  if (view === 'records' || !result || !hasExport.value || loading.value || exporting.value) return
  const ticket = epoch
  exporting.value = true; error.value = ''
  try {
    const data = await api.export(view, view === 'monthly' ? monthlyQuery() : reconciliationQuery(), result.version)
    if (ticket !== epoch) return
    const url = URL.createObjectURL(data)
    const link = document.createElement('a')
    link.href = url; link.download = `${view === 'monthly' ? '半成品收发存月报' : '半成品加工交接对账'}-${result.month}${result.archive_version ? '-签版-' + result.archive_version.slice(0,8) : result.archive_status === 'LEGACY_NO_SNAPSHOT' ? '-重算非原件' : ''}.xlsx`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 30000)
  } catch (failure) {
    if (ticket === epoch) error.value = isAxiosError(failure) && failure.response?.status === 409
      ? '仓库账本已变化，请刷新核对后再导出。' : getApiErrorMessage(failure)
  } finally {
    if (ticket === epoch) exporting.value = false
  }
}
function begin(action: 'lock' | 'unlock') {
  if (!mayChange.value || !auth.currentUser?.id || !records.value?.verification_version || (action === 'lock' && hasDrafts.value)) return
  dialogOwner.value = auth.currentUser.id; reviewedVersion.value = records.value.verification_version; reviewedLock.value = selected.value?.last_event?.lock_version || ''; staleReview.value = false
  dialog.value = action; checked.value = false; note.value = ''; dialogError.value = ''; pending.value = undefined
}
function mayLeave() { return !saving.value && !pending.value }
onBeforeRouteLeave(to => to.name === 'login' || !auth.currentUser || !mayChange.value || mayLeave())
onBeforeRouteUpdate(() => !auth.currentUser || mayLeave())
function closeDialog() {
  if (mayLeave() || !mayChange.value) { dialog.value = undefined; pending.value = undefined; saving.value = false; saveEpoch++ }
}
async function save() {
  const action = dialog.value
  if (!action || !mayChange.value || saving.value || staleReview.value || !auth.currentUser?.id || auth.currentUser.id !== dialogOwner.value || (action === 'lock' ? !checked.value : !note.value.trim())) return
  const draft = pending.value ?? {
    month: month.value, request_id: warehouseRequestId(),
    ...(action === 'lock' ? { confirmed: true, note: note.value.trim(), expected_version: reviewedVersion.value } : { reason: note.value.trim(), expected_lock_version: reviewedLock.value }),
  }
  const attempt = ++saveEpoch, owner = dialogOwner.value!
  const generation = getAuthenticationGeneration()
  storeCommand(owner, action, draft)
  saving.value = true; dialogError.value = ''
  try {
    const result = await api.changePeriod(action, draft)
    if (attempt !== saveEpoch || auth.currentUser?.id !== owner || getAuthenticationGeneration() !== generation) return
    dialog.value = undefined; pending.value = undefined
    clearStored(owner, draft.request_id)
    await load()
    success.value = result.locked ? `${result.month} 已完成月结锁账。` : `${result.month} 已解锁，已保留解锁依据。`
  } catch (failure) {
    if (attempt !== saveEpoch || auth.currentUser?.id !== owner || getAuthenticationGeneration() !== generation) return
    const status = isAxiosError(failure) ? failure.response?.status : undefined
    pending.value = !status || status >= 500 || status === 408 || status === 401 ? draft : undefined
    if (!pending.value) clearStored(owner, draft.request_id)
    if (status === 409) { staleReview.value = true; checked.value = false }
    dialogError.value = pending.value
      ? '暂未收到结果，请使用原内容重试。' : getApiErrorMessage(failure)
  } finally { if (attempt === saveEpoch) saving.value = false }
}
</script>

<template>
  <section class="semi-closing">
    <header class="warehouse-table-heading semi-closing-heading">
      <div><h2>{{ titles[view] }}</h2><p>{{ descriptions[view] }}</p></div>
    </header>
    <div v-if="archiveVersion" class="semi-closing-notice" role="status">
      <strong class="semi-archive-title">{{ (monthly || reconciliation)?.archive_current ? '当前有效签时原件' : '历史签时原件' }} · {{ month }} · 签版 {{ archiveVersion.slice(0, 8) }}</strong><div class="semi-archive-actions">
      <RouterLink :to="reportLink('monthly', archiveVersion)" v-if="view !== 'monthly'">查看该签版收发存月报</RouterLink>
      <RouterLink :to="reportLink('reconciliation', archiveVersion)" v-if="view !== 'reconciliation'">查看该签版加工交接对账</RouterLink>
      <RouterLink :to="reportLink('records')">返回月结记录</RouterLink>
      <RouterLink :to="reportLink(view)">查看当前账</RouterLink>
      </div>
    </div>
    <p v-else-if="monthly || reconciliation" class="semi-closing-notice" role="status">{{ (monthly || reconciliation)?.archive_status === 'ARCHIVED' ? '当前有效签时原件' : (monthly || reconciliation)?.archive_status === 'LEGACY_NO_SNAPSHOT' ? '历史锁无快照 · 当前重算，不是签时原件' : '实时账 · 未签版' }}</p>
    <div class="semi-closing-filters" aria-label="月结筛选">
      <label class="semi-closing-field">核对月份<Input v-model="month" type="month" aria-label="月结核对月份" :disabled="saving || !!pending || !!archiveVersion" /></label>
      <template v-if="view === 'monthly'">
        <SemiClosingSelect v-model="warehouse" label="仓库" :options="options(monthlyOptions?.warehouses)" />
        <SemiClosingSelect v-model="processState" label="加工状态" :options="options(monthlyOptions?.process_states)" />
        <SemiClosingSelect v-model="bucket" label="库存类型" :options="bucketOptions" />
        <SemiClosingSelect v-model="unit" label="原单位" :options="options(monthlyOptions?.units)" />
      </template>
      <template v-else-if="view === 'reconciliation'">
        <SemiClosingSelect v-model="party" label="往来方" :options="options(counterparties)" />
        <SemiClosingSelect v-model="partyStatus" label="办理状态" :options="statusOptions" />
      </template>
      <label v-if="view !== 'records'" class="semi-closing-field semi-closing-search">查找
        <Input v-model="search" type="search" aria-label="查找月结记录" maxlength="128" :placeholder="view === 'monthly' ? '产品 / 编码' : '凭证 / 产品 / 往来方'" />
      </label>
      <div class="semi-closing-actions">
        <Button variant="outline" :disabled="loading || saving" @click="load"><RefreshCw aria-hidden="true" />刷新</Button>
        <Button v-if="view !== 'records' && (monthly || reconciliation)" :disabled="!hasExport || exporting || loading" @click="download">
          <Download aria-hidden="true" />{{ exporting ? '正在导出…' : '导出 Excel' }}
        </Button>
        <Button v-if="view === 'records' && mayChange && !selected?.locked && month <= (records?.current_month || '')"  :disabled="hasDrafts || loading || saving" :aria-describedby="hasDrafts ? 'semi-closing-drafts-notice' : undefined" @click="begin('lock')">确认月结</Button>
        <Button v-else-if="view === 'records' && mayChange && selected?.locked" variant="outline" @click="begin('unlock')">留痕解锁</Button>
      </div>
    </div>
    <p v-if="error" class="semi-closing-error semi-closing-notice" role="alert">{{ safeInventoryText(error) }}</p>
    <p v-if="success" class="semi-closing-notice" role="status">{{ success }}</p>
    <p v-if="loading" class="semi-closing-empty" role="status">正在读取月结数据…</p>
    <SemiClosingReports v-else-if="monthly || reconciliation" :monthly="monthly" :reconciliation="reconciliation" />
    <template v-else-if="records && selected">
      <section class="semi-closing-section" aria-label="锁账前核对">
        <div class="semi-closing-caption"><h3>{{ records.month }} 月结核对</h3>
          <StatusPill :label="selected.locked ? (records.archive_status === 'LEGACY_NO_SNAPSHOT' ? '已锁账 · 无历史快照' : '已锁账 · 签版原件') : '未锁账'" :tone="selected.locked ? 'teal' : 'slate'" /></div>
        <dl class="semi-closing-indicators">
          <div v-for="[key, label] in metricFields" :key="key"><dt>{{ label }}</dt><dd>{{ records.metrics[key] }}</dd></div>
        </dl>
        <div v-if="records.metrics.drafts" id="semi-closing-drafts-notice" class="semi-closing-notice semi-closing-error" role="status">还有 {{ records.metrics.drafts }} 张盘点草稿，完成过账或取消后才能锁账。<RouterLink class="semi-closing-drafts-link" :to="{ path: '/modules/pmc-warehouse/semi-finished-warehouse/inventory', query: { factory: 'huakang-c', view: 'stocktake' } }">查看未完盘点</RouterLink></div>
        <p v-if="records.metrics.anomalies" class="semi-closing-notice semi-closing-error">还有 {{ records.metrics.anomalies }} 项收发存待核对。</p>
      </section>
      <section class="semi-closing-section" aria-label="各月状态">
        <div class="semi-closing-caption"><h3>各月状态</h3></div>
        <div class="semi-closing-table" tabindex="0" aria-label="历月状态表">
          <table><thead><tr><th scope="col">月份</th><th scope="col">状态</th><th scope="col">最近操作人</th><th scope="col">北京时间</th></tr></thead>
            <tbody><tr v-for="period in records.periods" :key="period.month">
              <td><Button :variant="period.month === month ? 'secondary' : 'link'" size="sm" :aria-current="period.month === month || undefined" @click="month = period.month">{{ period.month }}</Button></td>
              <td>{{ period.locked ? '已锁账' : '未锁账' }}</td><td>{{ period.last_event?.actor_name || '—' }}</td>
              <td>{{ period.last_event?.recorded_at || '—' }}</td>
            </tr></tbody>
          </table>
        </div>
      </section>
      <section class="semi-closing-section" aria-label="月结办理记录">
        <div class="semi-closing-caption"><h3>{{ month }} 办理记录</h3></div>
        <div v-if="selectedEvents.length" class="semi-closing-table" tabindex="0" aria-label="月结办理记录表">
          <table><thead><tr><th scope="col">操作</th><th scope="col">经办人</th><th scope="col">北京时间</th><th scope="col">依据</th><th scope="col">签时原件</th></tr></thead>
            <tbody><tr v-for="(event, index) in selectedEvents" :key="index">
              <td>{{ event.action }}</td><td>{{ event.actor_name }}</td><td>{{ event.recorded_at }}</td><td>{{ event.note || '—' }}</td>
              <td><template v-if="event.archive_version">
                <div class="semi-archive-label"><strong>签版 {{ event.archive_version.slice(0,8) }}</strong><span>{{ selected?.locked && selected.last_event?.archive_version === event.archive_version ? '当前有效' : '历史签认' }}</span></div>
                <div class="semi-archive-actions"><RouterLink :to="reportLink('monthly', event.archive_version)">收发存月报</RouterLink><RouterLink :to="reportLink('reconciliation', event.archive_version)">加工交接对账</RouterLink></div></template><span v-else-if="event.locked">无签时快照</span><span v-else>—</span></td>
            </tr></tbody>
          </table>
        </div>
        <p v-else class="semi-closing-empty" role="status">暂无本月办理记录。</p>
      </section>
    </template>
    <p v-if="basis" class="semi-closing-basis">{{ basis }}</p>

    <SemiFeeWorkspace v-if="view==='reconciliation'&&auth.can?.('semi_operations:read','huakang-c','pmc-warehouse')&&(auth.can?.('semi_operations:master','huakang-c','pmc-warehouse')||auth.can?.('semi_operations:correct','huakang-c','pmc-warehouse'))" :month="month" :archive-version="archiveVersion" />
    <WarehouseDetailDialog v-if="dialog" :title="dialog === 'lock' ? '确认月结锁账' : '留痕解锁'" :description="month + ' · 华康 C 半成品仓'"
      :icon="ClipboardCheck" close-label="关闭月结操作" @close="closeDialog">
      <form id="semi-closing-period-form" class="semi-closing-dialog" @submit.prevent="save">
        <p>{{ dialog === 'lock' ? '锁账后该月的补录和冲销须由主管先解锁。' : '解锁后该月恢复补录和冲销，操作人与依据将保存到月结记录。' }}</p>
        <div v-if="pending" class="semi-closing-notice">
          <Button type="button" variant="outline" :disabled="checkingCurrent||saving" @click="checkCurrentWithoutDiscard">{{ checkingCurrent?'核对中…':'只读查看当前账与签认结果' }}</Button>
          <p>此查询不改原请求号和核对版本。未确认结果前不要重新建单。</p>
          <div v-if="currentCheck"><strong>当前 {{pending.month}}：{{currentCheck.periods.find(p=>p.month===pending?.month)?.locked?'已锁账':'未锁账'}}</strong><p>最近签认 {{currentCheck.periods.find(p=>p.month===pending?.month)?.last_event?.archive_version?.slice(0,8)||'—'}} · 本月单据 {{currentCheck.metrics.documents}} · 草稿 {{currentCheck.metrics.drafts}} · 勾稽异常 {{currentCheck.metrics.anomalies}}</p><Button type="button" variant="link" @click="currentCheck=undefined">返回原请求</Button></div>
          <p v-if="currentCheckError" role="alert">{{currentCheckError}}</p>
        </div>
        <label class="semi-closing-field">{{ dialog === 'lock' ? '月结备注（选填）' : '解锁依据（必填）' }}
          <Textarea v-model="note" rows="3" maxlength="1000" :aria-label="dialog === 'lock' ? '月结备注' : '解锁依据'" :disabled="saving || !!pending" />
        </label>
        <label v-if="dialog === 'lock'" class="semi-closing-confirm"><Checkbox v-model="checked" :disabled="saving || !!pending" aria-label="已核对本月账目" />已核对本月账目</label>
      </form>
      <template #actions>
        <p v-if="dialogError" class="semi-closing-error mr-auto" role="alert">{{ safeInventoryText(dialogError) }}<span v-if="staleReview"> 请关闭本框，刷新核对后重新发起。</span></p>
        <Button form="semi-closing-period-form" type="submit" :disabled="saving || staleReview || !mayChange || (dialog === 'lock' ? !checked : !note.trim())">
          {{ pending ? '用原内容重试' : dialog === 'lock' ? '锁定本月' : '确认解锁' }}
        </Button>
      </template>
    </WarehouseDetailDialog>
  </section>
</template>
