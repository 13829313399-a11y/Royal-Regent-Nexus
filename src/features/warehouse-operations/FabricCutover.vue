<script lang="ts">
import type { CutoverAction as PreviewFilter, CutoverCheck as PreviewCheck, CutoverCommand as PreviewCommand, CutoverPreview as Preview } from '@/api/fabricCutover'

let returnPreview: { actor: string; command: PreviewCommand; file: File; preview: Preview; page: number;
  filter: PreviewFilter; confirmations: PreviewCheck[] } | undefined
</script>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { RouterLink, onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { Archive, ArrowDownToLine, ArrowUpRight, Building2, CheckCircle2, ClipboardCheck, FolderOpen, Package, Truck } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { cutoverChecks, fabricCutoverApi as api, type CutoverAction, type CutoverBatch,
  type CutoverCheck, type CutoverCommand, type CutoverPreview } from '@/api/fabricCutover'
import { BUSINESS_TIME_ZONE, formatBusinessDateTime } from '@/lib/dateTime'
import { getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import { warehouseRequestId } from './requestIdentity'
import './fabric-cutover.css'

const props = defineProps<{ traceOnly?: boolean }>()
const route = useRoute(), router = useRouter(), auth = useAuthStore()
const categories = [
  { title: '活跃基础资料', icon: Building2, tabs: ['资料-物料', '资料-单位', '资料-供应商', '资料-加工厂', '资料-仓位'] },
  { title: '期初实物', icon: Package, tabs: ['期初库存'] },
  { title: '在途待收', icon: Truck, tabs: ['在途待收'] },
  { title: '在办委外', icon: ClipboardCheck, tabs: ['在办委外'] },
] as const
const checkHelp = {
  已退待补: '核对原退货、实补和待补数量。',
  裁床已发未签: '核对领料原单、实发和未签收数量。',
  待审业务: '核对未办申请及现行审批编号。',
}
const outcome = { NEW: '可导入', LINKED: '关联现有资料', VERIFIED: '已核对', ERROR: '须修正' }
const today = new Intl.DateTimeFormat('sv-SE', { timeZone: BUSINESS_TIME_ZONE }).format(new Date())
const cutoff = ref(today), sourceNo = ref(''), file = ref<File>()
const state = ref<CutoverPreview>(), imports = ref<CutoverBatch[]>([])
const batchId = computed(() => typeof route.query.cutover_batch === 'string' ? route.query.cutover_batch : '')
const canImport = ref(false), busy = ref(false), loading = ref(true), showConfirm = ref(false)
const error = ref(''), notice = ref('')
const confirmations = ref<CutoverCheck[]>([]), page = ref(1), action = ref<CutoverAction>('ALL')
const requestId = ref(warehouseRequestId())
const resultsTitle = ref<HTMLElement>()
interface Pending {
  command: CutoverCommand
  token: string
  hash: string
  filename: string
  confirmations: CutoverCheck[]
}
const pending = ref<Pending>()
const checkedMissing = ref(false)
const storageKey = computed(() => auth.currentUser?.id ? 'fabric:cutover:' + auth.currentUser.id : '')
const submitReady = computed(() => !!state.value && !batchId.value && !state.value.error_count
  && confirmations.value.length === cutoverChecks.length && canImport.value && !pending.value)
const lastPage = computed(() => Math.max(1, Math.ceil((state.value?.visible_total ?? 0) / 50)))
const change = (query: Record<string, string | undefined>) => router.push({ path: route.path, query: { ...route.query, ...query } })

function remember(value?: Pending) {
  pending.value = value
  if (!storageKey.value) return
  try {
    if (value) sessionStorage.setItem(storageKey.value, JSON.stringify(value))
    else sessionStorage.removeItem(storageKey.value)
  } catch { /* The active form still retains the request. */ }
}
watch(storageKey, key => {
  pending.value = undefined
  if (!key) return
  try {
    const saved = sessionStorage.getItem(key)
    if (saved) pending.value = JSON.parse(saved) as Pending
  } catch { /* Session storage may be disabled. */ }
}, { immediate: true })
onBeforeRouteLeave(() => !busy.value)
onBeforeRouteUpdate(() => !busy.value)

async function loadHistory() {
  const info = await api.history()
  canImport.value = info.can_import
  imports.value = info.history
}
onMounted(async () => {
  if (props.traceOnly) { loading.value = false; return }
  const saved = returnPreview
  if (!batchId.value && route.query.cutover_resume === '1' && saved && saved.actor === auth.currentUser?.id) {
    cutoff.value = saved.command.cutoff
    sourceNo.value = saved.command.source_no
    requestId.value = saved.command.request_id
    file.value = saved.file
    state.value = saved.preview
    page.value = saved.page
    action.value = saved.filter
    confirmations.value = saved.confirmations
    returnPreview = undefined
  }
  try { await loadHistory() }
  catch (cause) { error.value = getApiErrorMessage(cause) }
  finally { loading.value = false }
})

watch(batchId, async id => {
  state.value = undefined
  page.value = id && typeof route.query.cutover_page === 'string' ? Math.max(1, Number(route.query.cutover_page) || 1) : 1
  action.value = id && route.query.cutover_filter === 'ERROR' ? 'ERROR' : 'ALL'
  if (id) await inspect()
}, { immediate: true })

function invalidate() {
  if (pending.value) return
  returnPreview = undefined
  state.value = undefined
  confirmations.value = []
  requestId.value = warehouseRequestId()
  page.value = 1
  action.value = 'ALL'
  error.value = ''
  notice.value = ''
}
function chooseFile(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0]
  invalidate()
}
async function download() {
  error.value = ''
  try {
    const url = URL.createObjectURL(await api.template())
    const downloadLink = document.createElement('a')
    downloadLink.href = url
    downloadLink.download = '华康C布料仓-四类活账切账模板.xlsx'
    downloadLink.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (cause) { error.value = getApiErrorMessage(cause) }
}
function command() {
  return { cutoff: cutoff.value, source_no: sourceNo.value.trim(), request_id: requestId.value }
}
async function inspect(focus = false) {
  if (busy.value || (!batchId.value && !file.value)) return
  busy.value = true
  error.value = ''
  try {
    const result = batchId.value ? await api.batch(batchId.value, page.value, action.value)
      : await api.preview(command(), file.value!, page.value, action.value)
    if (!batchId.value && state.value && state.value.token !== result.token) {
      confirmations.value = []
      notice.value = '仓库资料有变化，已重新校验，请重新核对防漏事项。'
    }
    state.value = result
    if (focus) { await nextTick(); resultsTitle.value?.focus() }
  } catch (cause) { error.value = getApiErrorMessage(cause) }
  finally { busy.value = false }
}
async function filter(value: CutoverAction) { action.value = value; page.value = 1; await inspect() }
async function goTo(next: number) { page.value = next; await inspect() }
async function digestFile(upload: File) {
  const bytes = await crypto.subtle.digest('SHA-256', await upload.arrayBuffer())
  return Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('')
}
async function verify() {
  if (!pending.value || busy.value) return
  busy.value = true
  error.value = ''
  let id: string | null = null
  try {
    id = (await api.status(pending.value.command.request_id)).id
    checkedMissing.value = !id
    if (id) {
      remember()
      notice.value = '原请求已入账。'
      await loadHistory()
    }
  } catch (cause) { error.value = getApiErrorMessage(cause) }
  finally { busy.value = false }
  if (id) await change({ cutover_batch: id })
}
async function save() {
  if (busy.value || !file.value || (!submitReady.value && !checkedMissing.value)) return
  showConfirm.value = false
  busy.value = true
  error.value = ''
  let id: string | undefined
  try {
    const hash = await digestFile(file.value)
    if (pending.value && pending.value.hash !== hash) {
      error.value = '请重新选择上次提交的同一份工作簿。'
      return
    }
    const original = pending.value ?? { command: command(), token: state.value!.token, hash,
      filename: file.value.name, confirmations: confirmations.value.slice() }
    remember(original)
    const result = await api.apply(original.command, file.value, original.token, original.confirmations)
    id = result.id
    remember()
    checkedMissing.value = false
    file.value = undefined
    notice.value = '四类活账已在同一批次入账。'
    await loadHistory()
  } catch (cause) {
    const status = (cause as { response?: { status?: number } }).response?.status
    checkedMissing.value = false
    if (status !== undefined && status < 500 && status !== 408) {
      remember()
      invalidate()
      error.value = getApiErrorMessage(cause)
    } else {
      error.value = '提交结果待核对，请先查询原请求。'
    }
  } finally { busy.value = false }
  if (id) await change({ cutover_batch: id })
}
function rememberPreview() {
  if (auth.currentUser?.id && state.value && file.value && !batchId.value) {
    returnPreview = { actor: auth.currentUser.id, preview: state.value, command: command(), file: file.value,
      page: page.value, filter: action.value, confirmations: confirmations.value.slice() }
  }
}
function openOriginal(href: string) {
  const destination = new URL(href, location.origin)
  destination.searchParams.set('cutover_from', batchId.value || 'preview')
  destination.searchParams.set('cutover_page', String(page.value))
  destination.searchParams.set('cutover_filter', action.value)
  return destination.pathname + destination.search
}
</script>

<template>
  <div class="fabric-cutover">
    <header class="cutover-intro">
      <div><h2>活账切账</h2><p v-if="traceOnly">仅查看已入账的切账批次。</p><p v-else>核对截止日仍在库、在途或在办的记录，一次导入华康 C 布料仓。</p></div>
      <Button v-if="canImport" variant="outline" :disabled="busy" @click="download"><ArrowDownToLine aria-hidden="true" :size="17" /> 下载四类模板</Button>
    </header>
    <p v-if="loading" class="cutover-message" role="status">正在载入切账记录…</p>
    <p v-if="error" class="cutover-alert" role="alert">{{ error }}</p>
    <p v-if="notice" class="cutover-message" role="status">{{ notice }}</p>

    <div v-if="!loading && !batchId" class="cutover-layout">
      <form v-if="canImport && !pending" class="cutover-upload" @submit.prevent="inspect(true)">
        <h3><FolderOpen :size="18" aria-hidden="true" /> 提交工作簿预览</h3>
        <div class="cutover-form-row">
          <label>切账日<input v-model="cutoff" type="date" name="cutover_date" required :max="today" :disabled="busy" @change="invalidate" /></label>
          <label>切账批次编号<input v-model="sourceNo" name="cutover_batch_number" required maxlength="128" :disabled="busy" @input="invalidate" /></label>
        </div>
        <label class="cutover-file">四类活账工作簿<input type="file" name="cutover_file" accept=".xlsx" :required="!file" :disabled="busy" @change="chooseFile" /></label>
        <p>保留四类数据页、来源清单和防漏核对页，编号按文本填写。预览会标出每条问题的页名与行号。</p>
        <Button type="submit" :disabled="busy || !file || !sourceNo.trim() || !cutoff">{{ busy ? '正在校验…' : '预览全部活账' }}</Button>
      </form>
      <section v-else-if="pending" class="cutover-upload" aria-label="原请求核对">
        <h3>核对原切账请求</h3>
        <p>{{ pending.command.source_no }} · {{ pending.filename }}</p>
        <Button type="button" variant="outline" :disabled="busy" @click="verify">查询原请求</Button>
        <template v-if="checkedMissing">
          <p>暂未查询到入账。可选择同一份工作簿并使用原请求重试。</p>
          <label>原工作簿<input type="file" name="original_cutover_file" accept=".xlsx" @change="chooseFile" /></label>
          <Button type="button" :disabled="busy || !file" @click="save">用原请求重试</Button>
        </template>
      </section>
      <section v-else class="cutover-upload">
        <h3>查看活账切账记录</h3>
        <p>主管和有权经理可下载模板、预览和提交。已入账批次可回查原表与凭证。</p>
      </section>
      <div class="cutover-coverage" aria-label="工作簿覆盖范围">
        <div v-for="group in categories" :key="group.title" class="cutover-category">
          <component :is="group.icon" :size="18" aria-hidden="true" />
          <div><strong>{{ group.title }}</strong><span v-if="group.tabs.length > 1">物料、单位、供应商、加工厂、仓位</span></div>
          <span v-if="state" class="cutover-count">{{ group.tabs.reduce((sum, key) => sum + (state?.counts[key]?.rows ?? 0), 0) }} 行</span>
        </div>
      </div>
    </div>

    <section v-if="state" class="cutover-results" :aria-busy="busy">
      <header>
        <div>
          <h3 ref="resultsTitle" tabindex="-1">{{ batchId ? state.source_no : '工作簿核对结果' }}</h3>
          <p v-if="batchId">{{ state.cutoff }} · {{ state.actor_name }} · {{ state.filename }}</p>
          <p v-else-if="state.error_count">{{ state.error_count }} 项须修正。修完后重新选择文件预览。</p>
          <p v-else>来源清单与数据页逐项对照通过。核对三类未办凭证后可统一入账。</p>
        </div>
        <Button v-if="batchId && !traceOnly" variant="outline" :disabled="busy" @click="change({ cutover_batch: undefined })">返回切账</Button>
        <Button v-else-if="state.error_count" variant="outline" :disabled="busy" @click="filter(action === 'ALL' ? 'ERROR' : 'ALL')">{{ action === 'ALL' ? '仅看错误行' : '查看全部行' }}</Button>
      </header>
      <ul v-if="state.missing.length" class="cutover-missing">
        <li v-for="missing in state.missing" :key="missing.reference">
          {{ missing.kind }} · {{ missing.voucher || missing.reference }} · 未办 {{ missing.quantity }}
          <RouterLink :to="openOriginal(missing.href)" @click="rememberPreview">查看原单</RouterLink>
        </li>
      </ul>
      <div class="cutover-table" tabindex="0" aria-label="切账来源行核对" role="region">
        <table><thead><tr><th scope="col">工作表与行号</th><th scope="col">来源 ID</th><th scope="col">原表</th><th scope="col">核对结果</th></tr></thead>
          <tbody><tr v-for="row in state.rows" :key="row.sheet + ':' + row.row">
            <td>{{ row.sheet }} · 第 {{ row.row }} 行</td><td>{{ row.source_id || '—' }}</td>
            <td>{{ row.old_sheet ? row.old_sheet + ' · ' + row.old_row : '—' }}</td>
            <td>
              <ul v-if="row.errors.length" class="cutover-row-errors"><li v-for="reason in row.errors" :key="reason">{{ reason }}</li></ul>
              <RouterLink v-else-if="row.href" :to="openOriginal(row.href)">{{ row.label || '查看原单' }} <ArrowUpRight :size="13" aria-hidden="true" /></RouterLink>
              <span v-else>{{ outcome[row.action] }}</span>
            </td>
          </tr></tbody>
        </table>
      </div>
      <div v-if="lastPage > 1" class="cutover-pagination">
        <Button type="button" variant="outline" :disabled="busy || page === 1" @click="goTo(page - 1)">上一页</Button>
        <span aria-live="polite">{{ page }} / {{ lastPage }} · {{ state.visible_total }} 行</span>
        <Button type="button" variant="outline" :disabled="busy || page >= lastPage" @click="goTo(page + 1)">下一页</Button>
      </div>

      <fieldset v-if="!batchId && canImport" :disabled="!!state.error_count || busy || !!pending" class="cutover-checks">
        <legend>切账防漏核对</legend>
        <label v-for="check in cutoverChecks" :key="check">
          <input v-model="confirmations" name="cutover_confirmations" type="checkbox" :value="check" :aria-label="check" />
          <span><strong>{{ check }}</strong><small>{{ checkHelp[check] }}</small></span>
        </label>
      </fieldset>
      <div v-if="!batchId && canImport" class="cutover-commit">
        <Button type="button" :disabled="!submitReady || busy" @click="showConfirm = true"><CheckCircle2 :size="16" aria-hidden="true" /> 确认导入活账</Button>
      </div>
    </section>

    <section v-if="!batchId && !loading" class="cutover-history">
      <h3><Archive :size="17" aria-hidden="true" /> 已入账切账批次</h3>
      <p v-if="!imports.length">暂无已入账批次。</p>
      <ul v-else><li v-for="item in imports" :key="item.id">
        <RouterLink :to="{ path: route.path, query: { ...route.query, cutover_batch: item.id } }">{{ item.source_no }}</RouterLink>
        <span>{{ item.cutoff }} · {{ item.actor_name }} · {{ formatBusinessDateTime(item.occurred_at) }}</span>
      </li></ul>
    </section>
    <WarehouseDetailDialog v-if="showConfirm" title="确认整套活账入账" :icon="CheckCircle2" :description="sourceNo + ' · ' + cutoff"
      close-label="关闭整套导入确认" @close="showConfirm = false">
      <div class="cutover-confirm"><p>这次会写入经核对的四类活账和切账记录。确认后，请从原批次回查明细。</p>
        <Button variant="outline" @click="showConfirm = false">返回核对</Button>
        <Button @click="save">确认整套入账</Button>
      </div>
    </WarehouseDetailDialog>
  </div>
</template>
