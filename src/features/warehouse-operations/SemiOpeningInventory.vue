<script setup lang="ts">
import { useTemplateRef } from 'vue'
import SemiDecisionDialog from './SemiDecisionDialog.vue'
import { computed, onBeforeUnmount, ref, watch, nextTick } from 'vue'
import { RouterLink, useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { isAxiosError } from 'axios'
import { Button } from '@/components/ui/button'
import SemiOpeningPreview from './SemiOpeningPreview.vue'
import SemiCarryOpening from './SemiCarryOpening.vue'
import SemiUnfinishedDesk from './SemiUnfinishedDesk.vue'
import { Input } from '@/components/ui/input'
import { getApiErrorMessage } from '@/lib/http'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { semiInventorySetupApi as api, type SemiInventorySetup, type SemiOpeningReview } from '@/api/semiInventorySetup'
import { warehouseRequestId } from './requestIdentity'
import { safeInventoryText as safe, shanghaiToday } from './semiInventorySetup'
import './semi-inventory-setup.css'

const today = shanghaiToday()
const router = useRouter()
const lanes = { carry: '逐笔承接', excel: 'Excel 导入实物', clues: '缺单待核' }
type Lane = keyof typeof lanes
const lane = computed<Lane>(() =>
  focusBatch.value
    ? 'excel'
    : route.query.carry
      ? 'carry'
      : route.query.opening_lane === 'clues'
        ? 'clues'
        : route.query.opening_lane === 'excel'
          ? 'excel'
          : 'carry',
)
function changeLane(next: Lane) {
  if (next === lane.value || busy.value || frozen.value) return
  void router.replace({
    query: {
      ...route.query,
      opening_lane: next,
      opening_batch: undefined,
      carry: undefined,
      carry_status: undefined,
      clue: undefined,
    },
  })
}

const route = useRoute(),
  carryRefresh = ref(0),
  historyRef = ref<HTMLElement>()
const focusBatch = computed(() => (typeof route.query.opening_batch === 'string' ? route.query.opening_batch : ''))
const cutoff = ref(today),
  source = ref(''),
  file = ref<File>(),
  picker = ref<HTMLInputElement>()
const state = ref<SemiInventorySetup>(),
  review = ref<SemiOpeningReview>()
const error = ref(''),
  success = ref(''),
  expanded = ref(''),
  busy = ref(false),
  loading = ref(false)
const loadingError = ref('')
const carry = ref<InstanceType<typeof SemiCarryOpening>>()
const clues = ref<InstanceType<typeof SemiUnfinishedDesk>>()
const otherBusy = computed(() => !!carry.value?.working || !!clues.value?.working)
const refreshing = computed(() => loading.value || otherBusy.value || busy.value)
function refresh() {
  if (lane.value === 'excel') {
    review.value = undefined
    error.value = ''
    void load()
  } else carryRefresh.value++
}

const frozen = ref<FormData>()
const visibleOpenings = computed(() => {
  const rows = state.value?.openings || []
  return focusBatch.value
    ? [...rows.filter((r) => r.batch_no === focusBatch.value), ...rows.filter((r) => r.batch_no !== focusBatch.value)]
    : rows
})
const cutoffState = computed(() =>
  lane.value === 'carry' ? carry.value?.cutoffState : lane.value === 'excel' ? state.value?.cutoff_state : undefined,
)
const fixedCutoff = computed(() => cutoffState.value?.cutoff || '')
const lockedThrough = computed(() => state.value?.locked_months?.at(-1) || '')
const protectedSheet = computed(() => !!cutoff.value && cutoff.value.slice(0, 7) <= lockedThrough.value)
const mixed = computed(() => cutoffState.value?.status === 'CONFLICT')
const mayPreview = computed(() => !!(state.value?.permissions.operate || state.value?.permissions.correct))
const mayImport = computed(() => !!state.value?.permissions.correct)
const outcome = { NEW: '新增期初', SKIP: '已登记，跳过', ERROR: '资料有误' }
let loadVersion = 0,
  disposed = false

async function load() {
  const ticket = ++loadVersion
  loading.value = true
  loadingError.value = ''
  try {
    const value = await api.workspace('opening')
    if (ticket === loadVersion) {
      state.value = value
      if (value.cutoff_state?.cutoff && !frozen.value) cutoff.value = value.cutoff_state.cutoff
      void nextTick(() => focusHistory())
    }
  } catch (failure) {
    if (ticket === loadVersion) {
      state.value = undefined
      loadingError.value = getApiErrorMessage(failure)
    }
  } finally {
    if (ticket === loadVersion) loading.value = false
  }
}
function focusHistory() {
  if (!focusBatch.value) return
  const row = Array.from(historyRef.value?.querySelectorAll<HTMLElement>('[data-opening-batch]') || []).find(
    (el) => el.dataset.openingBatch === focusBatch.value,
  )
  if (row) {
    expanded.value = focusBatch.value
    row.scrollIntoView?.({ block: 'center' })
    row.focus({ preventScroll: true })
  }
}
watch(focusBatch, () => void nextTick(focusHistory))

async function leave() {
  return (
    !busy.value &&
    (!frozen.value ||
      !!(await decisionPrompt.value?.ask(
        '离开期初导入？',
        '还未收到本次导入结果。离开后请先查导入历史，避免重复提交。',
        '离开并稍后核对',
        '留在此页',
      )))
  )
}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate(leave)
function unload(event: BeforeUnloadEvent) {
  if (busy.value || frozen.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}
window.addEventListener('beforeunload', unload)
onBeforeUnmount(() => {
  disposed = true
  loadVersion++
  window.removeEventListener('beforeunload', unload)
})
watch([cutoff, source, file], () => {
  review.value = undefined
  error.value = ''
  success.value = ''
})
watch(
  lane,
  (next) => {
    success.value = ''
    error.value = ''
    loadingError.value = ''
    expanded.value = ''
    // Each tab reads its own data. Never reuse a preview after unrelated work changed the books.
    review.value = undefined
    if (next === 'excel') void load()
    else {
      loadVersion++
      loading.value = false
      state.value = undefined
    }
  },
  { immediate: true },
)

async function download() {
  try {
    const contents = await api.template()
    if (disposed || lane.value !== 'excel') return
    const href = URL.createObjectURL(contents)
    const link = document.createElement('a')
    link.href = href
    link.download = '半成品期初库存模板.xlsx'
    link.click()
    setTimeout(() => URL.revokeObjectURL(href), 1000)
  } catch (failure) {
    error.value = getApiErrorMessage(failure)
  }
}
function form() {
  const body = new FormData()
  body.set('factory_id', 'huakang-c')
  if (file.value) body.set('file', file.value)
  body.set('cutoff_date', cutoff.value)
  body.set('source_no', source.value.trim())
  return body
}
async function preview() {
  if (
    !mayPreview.value ||
    mixed.value ||
    protectedSheet.value ||
    busy.value ||
    loading.value ||
    !file.value ||
    !source.value.trim() ||
    !cutoff.value ||
    frozen.value
  )
    return
  if (!/\.xlsx$/i.test(file.value.name) || file.value.size > 2 * 1024 * 1024) {
    error.value = '请选择不超过 2 MiB 的 .xlsx 期初库存文件。'
    return
  }
  busy.value = true
  review.value = undefined
  error.value = ''
  success.value = ''
  try {
    const value = await api.preview(form())
    if (disposed) return
    if (value.cutoff_state && state.value) {
      state.value = { ...state.value, cutoff_state: value.cutoff_state }
      if (value.cutoff_state.cutoff && cutoff.value !== value.cutoff_state.cutoff) {
        cutoff.value = value.cutoff_state.cutoff
        await nextTick()
        error.value = '统一截止日已变更，已按原清单带入，请重新预览。'
        return
      }
    }
    review.value = value
  } catch (failure) {
    error.value = getApiErrorMessage(failure)
  } finally {
    busy.value = false
  }
}
async function post() {
  if (
    !mayImport.value ||
    mixed.value ||
    (protectedSheet.value && !frozen.value) ||
    !review.value ||
    review.value.error_count ||
    !review.value.rows.length ||
    !review.value.new_count ||
    busy.value ||
    loading.value
  )
    return
  const body = frozen.value ?? form()
  if (!frozen.value) {
    body.set('token', review.value.token)
    body.set('request_id', warehouseRequestId())
    body.set('confirmed', 'true')
  }
  busy.value = true
  error.value = ''
  try {
    const result = await api.apply(body)
    if (disposed) return
    frozen.value = undefined
    file.value = undefined
    review.value = undefined
    source.value = ''
    if (picker.value) picker.value.value = ''
    await load()
    success.value = `期初入账完成，新增 ${result.new_count} 个批次，跳过 ${result.skip_count} 条。`
  } catch (failure) {
    if (disposed) return
    const status = isAxiosError(failure) ? failure.response?.status : undefined
    if (!status || status >= 500 || status === 408) {
      frozen.value = body
      error.value = '暂未收到入账结果。请使用原内容重试，系统会核对本次是否已经保存。'
    } else {
      frozen.value = undefined
      if (status === 409) {
        review.value = undefined
        await load()
        await nextTick()
      }
      error.value = getApiErrorMessage(failure)
    }
  } finally {
    busy.value = false
  }
}
const decisionPrompt = useTemplateRef<InstanceType<typeof SemiDecisionDialog>>('decisionPrompt')
</script>

<template>
  <div class="semi-inventory-setup warehouse-operations-live">
    <SemiDecisionDialog ref="decisionPrompt" />
    <nav class="semi-section-tabs" aria-label="期初库存办理方式">
      <button
        v-for="(label, key) in lanes"
        :key="key"
        type="button"
        :aria-pressed="lane === key"
        :disabled="busy || !!frozen || otherBusy"
        @click="changeLane(key)"
      >
        {{ label }}
      </button>
    </nav>

    <div v-if="lane !== 'carry'" class="warehouse-table-heading">
      <div>
        <h2>期初库存</h2>
        <p v-if="fixedCutoff">统一截止 {{ fixedCutoff }} · 逐笔与表格共用</p>
        <p v-else-if="lane !== 'clues'">首次确认后，逐笔和表格沿用同一天的库存余额。</p>
        <p v-else>原件不全的旧业务仅在此留线索，核实后再按原单承接。</p>
      </div>
      <div class="warehouse-heading-actions">
        <RouterLink
          v-if="route.query.return_month"
          class="semi-source-link"
          :to="{
            path: '/modules/pmc-warehouse/semi-finished-warehouse/closing',
            query: { factory: 'huakang-c', view: 'records', month: route.query.return_month, check_open: '1' },
          }"
          >返回原月结</RouterLink
        >
        <Button variant="outline" :disabled="refreshing || !!frozen" @click="refresh">刷新</Button>
        <Button v-if="lane === 'excel' && state?.permissions.read" variant="outline" @click="download"
          >下载标准模板</Button
        >
        <Button
          v-if="lane === 'clues' && clues?.mayCreate"
          variant="outline"
          :disabled="refreshing || clues.editing"
          @click="clues.begin()"
          >登记待核线索</Button
        >
      </div>
    </div>
    <p v-if="loadingError" class="fabric-row-error semi-setup-feedback" role="alert">{{ safe(loadingError) }}</p>
    <p v-if="error" class="fabric-row-error semi-setup-feedback" role="alert">{{ safe(error) }}</p>
    <p v-if="success" class="fabric-message semi-setup-feedback" role="status">{{ success }}</p>

    <p v-if="mixed" class="fabric-row-error" role="alert">
      历史期初的截止日不一致（{{
        cutoffState?.dates.join('、')
      }}）。请先核对原证。暂停新增期初，正常收发和盘点不受影响。
    </p>
    <SemiCarryOpening v-if="lane === 'carry'" ref="carry" :refresh-key="carryRefresh">
      <template #tools>
        <h2 class="sr-only">逐笔承接期初库存</h2>
        <div class="semi-record-actions">
          <span class="semi-action-help">{{
            fixedCutoff ? '统一截止 ' + fixedCutoff + ' · 逐笔与表格共用' : '首次确认后统一截止日'
          }}</span>
          <RouterLink
            v-if="route.query.return_month"
            class="semi-source-link"
            :to="{
              path: '/modules/pmc-warehouse/semi-finished-warehouse/closing',
              query: { factory: 'huakang-c', view: 'records', month: route.query.return_month, check_open: '1' },
            }"
            >返回原月结 ↗</RouterLink
          >
          <Button variant="outline" :disabled="refreshing || !!frozen" @click="refresh">刷新</Button>
          <Button v-if="carry?.mayCreate" :disabled="refreshing || mixed || carry.editing" @click="carry.open()"
            >登记开账原单</Button
          >
        </div>
      </template>
    </SemiCarryOpening>
    <SemiUnfinishedDesk v-else-if="lane === 'clues'" ref="clues" :refresh-key="carryRefresh" />
    <template v-else>
      <p v-if="protectedSheet" class="semi-setup-feedback" role="status">
        截至 {{ lockedThrough }} 已锁账，不能补录影响原期的库存。请核对原清单及月结记录。
      </p>
      <form
        v-if="mayPreview && !mixed && (!fixedCutoff || !protectedSheet || frozen)"
        class="semi-opening-form"
        @submit.prevent="preview"
      >
        <div class="semi-setup-toolbar">
          <label class="opening-file-label"
            >期初库存文件
            <span class="opening-file-control"
              ><span class="semi-cn-file-picker"
                ><span>选择 Excel 文件</span
                ><input
                  ref="picker"
                  type="file"
                  accept=".xlsx"
                  aria-label="期初库存文件"
                  :disabled="busy || !!frozen"
                  @click="($event.target as HTMLInputElement).value = ''"
                  @change="file = ($event.target as HTMLInputElement).files?.[0]" /></span
              ><span class="semi-cn-file-name" aria-live="polite">{{
                file ? '已选：' + file.name : '尚未选择文件'
              }}</span></span
            >
          </label>
          <label
            >库存截止日<Input
              v-model="cutoff"
              type="date"
              required
              :max="today"
              :disabled="busy || !!frozen"
              :readonly="!!fixedCutoff"
              aria-label="库存截止日"
          /></label>
          <label
            >原始库存清单编号<Input
              v-model.trim="source"
              placeholder="按原件填写，补导沿用同一编号"
              required
              maxlength="128"
              :disabled="busy || !!frozen"
              aria-label="原始库存清单编号"
          /></label>
          <Button
            type="submit"
            :variant="review ? 'outline' : 'default'"
            :disabled="mixed || protectedSheet || !file || !source || !cutoff || refreshing || !!frozen"
            >预览核对</Button
          >
          <p v-if="!review" class="opening-file-note">
            使用标准 .xlsx 模板，每份不超过 2 MiB、1,000 行。仓管可预览，主管核实后入账。
          </p>
        </div>
      </form>
      <section v-if="review" class="semi-setup-card opening-panel" aria-label="期初预览">
        <div class="opening-review-head">
          <h3>清单核对</h3>
          <span>新增 {{ review.new_count }} · 跳过 {{ review.skip_count }} · 报错 {{ review.error_count }}</span>
          <p v-if="review.error_count" role="alert" class="fabric-row-error">请按原表行修正，整批尚未入账。</p>
          <p v-if="!review.error_count && !review.new_count && review.rows.length" role="status">
            全部明细均已登记，无需再次入账。
          </p>
          <p v-if="!mayImport && review.new_count && !review.error_count">请交主管核对同一份原清单后入账。</p>
          <Button
            v-if="mayImport"
            :disabled="
              mixed ||
              (protectedSheet && !frozen) ||
              refreshing ||
              !!review.error_count ||
              !review.rows.length ||
              !review.new_count
            "
            @click="post"
            >{{ frozen ? '用原内容重试' : '确认期初入账' }}</Button
          >
        </div>
        <SemiOpeningPreview v-if="review.rows.length" :review="review" />
        <p v-else class="semi-setup-empty" role="status">模板没有可入账的明细。</p>
      </section>
      <section ref="historyRef" v-if="state || loading" class="semi-setup-card opening-panel" aria-label="期初导入历史">
        <div class="opening-review-head">
          <h3>期初导入历史</h3>
          <span v-if="!loading">{{ visibleOpenings.length }} 批</span>
        </div>
        <p
          v-if="focusBatch && !loading && !visibleOpenings.some((b) => b.batch_no === focusBatch)"
          class="semi-setup-feedback"
          role="status"
        >
          未找到记录中的原批次，请按清单核对。
        </p>
        <p v-if="loading" class="semi-setup-empty" role="status">正在读取导入历史…</p>
        <div v-else-if="state?.openings.length" class="semi-setup-table opening-history">
          <table>
            <thead>
              <tr>
                <th>原始库存清单</th>
                <th>库存截止日</th>
                <th>导入时间 / 经办人</th>
                <th>入账结果</th>
                <th>来源证据</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="batch in visibleOpenings" :key="batch.batch_no">
                <tr
                  :data-opening-batch="batch.batch_no"
                  :class="{ 'opening-focused': focusBatch === batch.batch_no }"
                  tabindex="-1"
                >
                  <td data-label="原始库存清单">
                    {{ safe(batch.source_no) }}<small v-if="focusBatch === batch.batch_no">操作日志定位的原清单</small
                    ><small>{{ safe(batch.filename) }}</small>
                  </td>
                  <td data-label="库存截止日">{{ batch.business_date }}</td>
                  <td data-label="导入时间 / 经办人">
                    {{ formatBusinessDateTime(batch.imported_at) }}<small>{{ safe(batch.actor_name) }}</small>
                  </td>
                  <td data-label="入账结果">新增 {{ batch.new_count }} · 跳过 {{ batch.skip_count }}</td>
                  <td data-label="来源证据">
                    <Button
                      size="sm"
                      variant="outline"
                      :aria-expanded="expanded === batch.batch_no"
                      @click="expanded = expanded === batch.batch_no ? '' : batch.batch_no"
                      >{{ expanded === batch.batch_no ? '收起来源' : '查看来源' }}</Button
                    >
                  </td>
                </tr>
                <tr v-if="expanded === batch.batch_no">
                  <td colspan="5">
                    <ul class="max-h-48 overflow-auto">
                      <li v-for="row in batch.rows" :key="row.row_number">
                        期初库存 · 原表第 {{ row.row_number }} 行 · 来源行 {{ safe(row.source_line) }} ·
                        {{ outcome[row.action] }}
                      </li>
                    </ul>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
        <p v-else class="semi-setup-empty" role="status">暂无期初导入记录。</p>
      </section>
    </template>
    <details v-if="lane === 'carry' && !carry?.editing" class="semi-setup-card" aria-label="期初承接范围">
      <summary>核对已承接的加工、返修与包装原单</summary>
      <div class="semi-setup-toolbar">
        <RouterLink
          class="semi-source-link"
          :to="{
            path: '/modules/pmc-warehouse/semi-finished-warehouse/receipts',
            query: { factory: 'huakang-c', view: 'processing', followup: 'pending' },
          }"
          >核对加工在外原单</RouterLink
        >
        <RouterLink
          class="semi-source-link"
          :to="{
            path: '/modules/pmc-warehouse/semi-finished-warehouse/exceptions',
            query: { factory: 'huakang-c', view: 'rework', rework_lane: 'sends', followup: 'pending' },
          }"
          >核对返修在外</RouterLink
        >
        <RouterLink
          class="semi-source-link"
          :to="{
            path: '/modules/pmc-warehouse/semi-finished-warehouse/inventory',
            query: { factory: 'huakang-c', view: 'packaging', followup: 'pending' },
          }"
          >核对待签收原单</RouterLink
        >
        <span>未结费用单独核对，不计入实物、不自动确认或付款。</span>
      </div>
    </details>
  </div>
</template>

<style scoped>
.semi-inventory-setup .opening-panel {
  margin: 0;
  border: 0;
  border-radius: 0;
}
.opening-panel + .opening-panel {
  border-top: 1px solid var(--border);
}
.opening-review-head {
  display: flex;
  gap: 10px 16px;
  flex-wrap: wrap;
  align-items: center;
  padding: 12px var(--semi-gutter);
  font-size: 14px;
}
.opening-review-head button {
  margin-left: auto;
}
.opening-review-head p {
  font-size: 13px;
}
.opening-review-head span {
  font-variant-numeric: tabular-nums;
}
.opening-focused {
  outline: 2px solid var(--primary);
  outline-offset: -2px;
  background: var(--accent);
}
.semi-opening-form {
  border-block: 1px solid var(--border);
  background: color-mix(in srgb, var(--primary) 3%, var(--card));
}
.semi-opening-form .semi-setup-toolbar {
  padding: 12px var(--semi-gutter);
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) minmax(10rem, 0.65fr) minmax(15rem, 1fr) auto;
}
.opening-file-label,
.opening-file-control {
  min-width: 0;
}
.opening-file-control {
  display: flex;
  gap: 10px;
  align-items: center;
}
.opening-file-note {
  grid-column: 1/-1;
  color: var(--muted-foreground);
  font-size: 13px;
}
.semi-opening-form :deep(input:not([type='file'])) {
  height: 38px;
  background: var(--card);
}
.semi-opening-form :deep(input[readonly]) {
  background: var(--muted);
  color: var(--muted-foreground);
}
@media (max-width: 1000px) {
  .semi-opening-form .semi-setup-toolbar {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  }
}
@media (max-width: 700px) {
  .semi-opening-form .semi-setup-toolbar {
    grid-template-columns: minmax(0, 1fr);
  }
  .opening-history table,
  .opening-history tbody {
    display: block;
    min-width: 0;
  }
  .opening-history thead {
    display: block;
    position: absolute;
    overflow: hidden;
    width: 1px;
    height: 1px;
    clip-path: inset(50%);
  }
  .opening-history tr {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    border-top: 1px solid var(--border);
    gap: 9px;
    padding: 12px;
  }
  .opening-history td {
    display: block;
    min-width: 0;
    border: 0;
    padding: 0;
  }
  .opening-history td:first-child {
    grid-column: 1/-1;
  }
  .opening-history td[data-label]::before {
    content: attr(data-label);
    display: block;
    font-size: 12px;
    color: var(--muted-foreground);
  }
}

.semi-cn-file-picker {
  display: inline-flex;
  flex-shrink: 0;
  position: relative;
  width: fit-content;
  max-width: 100%;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
}
.semi-cn-file-picker > span {
  padding: 8px 12px;
  min-height: 36px;
  display: inline-flex;
  align-items: center;
  cursor: pointer;
  color: var(--foreground);
}
.semi-cn-file-picker input[type='file'] {
  position: absolute;
  inset: 0;
  opacity: 0;
  width: 100%;
  height: 100%;
  cursor: pointer;
  padding: 0;
  border: 0;
}
.semi-cn-file-picker:focus-within {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
.semi-cn-file-picker:has(input:disabled) {
  opacity: 0.5;
  cursor: not-allowed;
}
.semi-cn-file-name {
  overflow-wrap: anywhere;
  font-size: 13px;
  color: var(--muted-foreground);
}
</style>
