<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { isAxiosError } from 'axios'
import { Button } from '@/components/ui/button'
import SemiUnfinishedDesk from './SemiUnfinishedDesk.vue'
import { Input } from '@/components/ui/input'
import { getApiErrorMessage } from '@/lib/http'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { semiInventorySetupApi as api, type SemiInventorySetup, type SemiOpeningReview } from '@/api/semiInventorySetup'
import { warehouseRequestId } from './requestIdentity'
import { bucketName, safeInventoryText as safe, shanghaiToday } from './semiInventorySetup'
import './semi-inventory-setup.css'

const today = shanghaiToday()
const cutoff = ref(today), source = ref(''), file = ref<File>(), picker = ref<HTMLInputElement>()
const state = ref<SemiInventorySetup>(), review = ref<SemiOpeningReview>()
const error = ref(''), success = ref(''), expanded = ref(''), busy = ref(false), loading = ref(false)
const frozen = ref<FormData>()
const mayImport = computed(() => !!state.value?.permissions.correct)
const outcome = { NEW: '新增期初', SKIP: '已登记，跳过', ERROR: '资料有误' }
let loadVersion = 0

async function load() {
  const ticket = ++loadVersion
  loading.value = true
  try {
    const value = await api.workspace()
    if (ticket === loadVersion) state.value = value
  } catch (failure) {
    if (ticket === loadVersion) { state.value = undefined; error.value = getApiErrorMessage(failure) }
  } finally {
    if (ticket === loadVersion) loading.value = false
  }
}
onMounted(load)
function leave() {
  return !busy.value && (!frozen.value || window.confirm('尚未收到导入结果。离开后请在导入历史中核对。现在离开吗？'))
}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate(leave)
function unload(event: BeforeUnloadEvent) {
  if (busy.value || frozen.value) { event.preventDefault(); event.returnValue = '' }
}
window.addEventListener('beforeunload', unload)
onBeforeUnmount(() => { loadVersion++; window.removeEventListener('beforeunload', unload) })
watch([cutoff, source, file], () => { review.value = undefined; error.value = ''; success.value = '' })

async function download() {
  try {
    const href = URL.createObjectURL(await api.template())
    const link = document.createElement('a')
    link.href = href; link.download = '半成品期初库存模板.xlsx'; link.click()
    setTimeout(() => URL.revokeObjectURL(href), 1000)
  } catch (failure) { error.value = getApiErrorMessage(failure) }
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
  if (!mayImport.value || busy.value || !file.value || frozen.value) return
  busy.value = true; review.value = undefined; error.value = ''; success.value = ''
  try { review.value = await api.preview(form()) }
  catch (failure) { error.value = getApiErrorMessage(failure) }
  finally { busy.value = false }
}
async function post() {
  if (!mayImport.value || !review.value || review.value.error_count || !review.value.rows.length || busy.value) return
  const body = frozen.value ?? form()
  if (!frozen.value) {
    body.set('token', review.value.token)
    body.set('request_id', warehouseRequestId())
    body.set('confirmed', 'true')
  }
  busy.value = true; error.value = ''
  try {
    const result = await api.apply(body)
    frozen.value = undefined; file.value = undefined; review.value = undefined
    if (picker.value) picker.value.value = ''
    await load()
    success.value = `期初入账完成，新增 ${result.new_count} 个批次，跳过 ${result.skip_count} 条。`
  } catch (failure) {
    const status = isAxiosError(failure) ? failure.response?.status : undefined
    if (!status || status >= 500 || status === 408) {
      frozen.value = body
      error.value = '暂未收到入账结果。请使用原内容重试，系统会核对本次是否已经保存。'
    } else {
      frozen.value = undefined
      error.value = getApiErrorMessage(failure)
      if (status === 409) review.value = undefined
    }
  } finally { busy.value = false }
}
</script>

<template>
  <div class="semi-inventory-setup warehouse-operations-live">
    <div class="warehouse-table-heading">
      <div><h2>期初库存</h2><p>登记尚未入账的历史实物。账实差异请到库存盘点核对。</p></div>
      <div class="warehouse-heading-actions">
        <Button variant="outline" :disabled="loading || busy" @click="load">刷新</Button>
        <Button v-if="state?.permissions.read" variant="outline" @click="download">下载标准模板</Button>
      </div>
    </div>
    <p v-if="error" class="fabric-row-error semi-setup-feedback" role="alert">{{ safe(error) }}</p>
    <p v-if="success" class="fabric-message semi-setup-feedback" role="status">{{ success }}</p>
    <section class="semi-setup-card" aria-label="期初承接范围">
      <div class="warehouse-table-heading"><div><h3>期初实物与未完业务分开</h3><p>这里只导入仓内实物（正常库存、待处理不良），不会同时登记首收或在外数量。</p></div></div>
      <div class="semi-setup-toolbar">
        <RouterLink class="semi-source-link" :to="{path:'/modules/pmc-warehouse/semi-finished-warehouse/receipts',query:{factory:'huakang-c',view:'processing',followup:'pending'}}">核对加工在外原单</RouterLink>
        <RouterLink class="semi-source-link" :to="{path:'/modules/pmc-warehouse/semi-finished-warehouse/exceptions',query:{factory:'huakang-c',view:'rework',rework_lane:'sends',followup:'pending'}}">核对返修在外</RouterLink>
        <RouterLink class="semi-source-link" :to="{path:'/modules/pmc-warehouse/semi-finished-warehouse/inventory',query:{factory:'huakang-c',view:'packaging',followup:'pending'}}">核对待签收原单</RouterLink>
        <span>未结费用：待财务口径确定；不在实物期初中计费或入账。</span>
      </div>
    </section>
    <SemiUnfinishedDesk />
    <form v-if="mayImport" class="semi-setup-card" @submit.prevent="preview">
      <div class="semi-setup-toolbar">
        <label>期初库存文件
          <input ref="picker" type="file" accept=".xlsx" aria-label="期初库存文件" :disabled="busy || !!frozen"
            @change="file = ($event.target as HTMLInputElement).files?.[0]">
          <small class="text-muted-foreground">使用标准 .xlsx 模板，最多 2 MiB、1,000 行。</small>
        </label>
        <label>库存截止日<Input v-model="cutoff" type="date" required :max="today" :disabled="busy || !!frozen" aria-label="库存截止日" /></label>
        <label>原始库存清单编号<Input v-model.trim="source" required maxlength="128" :disabled="busy || !!frozen" aria-label="原始库存清单编号" /></label>
        <Button type="submit" :variant="review ? 'outline' : 'default'" :disabled="!file || !source || !cutoff || busy || !!frozen">预览核对</Button>
      </div>
    </form>
    <section v-if="review" class="semi-setup-card" aria-label="期初预览">
      <div class="warehouse-table-heading">
        <div><h3>{{ safe(review.filename) }}</h3><p>新增 {{ review.new_count }} · 跳过 {{ review.skip_count }} · 报错 {{ review.error_count }}</p></div>
        <Button v-if="mayImport" :disabled="busy || !!review.error_count || !review.rows.length" @click="post">{{ frozen ? '用原内容重试' : '确认期初入账' }}</Button>
      </div>
      <div v-if="review.rows.length" class="semi-setup-table">
        <table>
          <thead><tr><th>原表行 / 来源行号</th><th>产品名称 / 编码</th><th>仓位 / 批号</th><th>库存类型 / 期初数量</th><th>核对结果</th></tr></thead>
          <tbody><tr v-for="row in review.rows" :key="row.row_number">
            <td>第 {{ row.row_number }} 行<small>{{ safe(row.data.source_line) }}</small></td>
            <td>{{ safe(row.data.item_name) }}<small>{{ safe(row.data.item_code) }} · {{ safe(row.data.process_state) }}</small></td>
            <td>{{ safe(row.data.warehouse) }}／{{ safe(row.data.bin_code) }}<small>{{ safe(row.data.lot) }}</small></td>
            <td>{{ row.data.batch_bucket ? bucketName(row.data.batch_bucket) : '类型待核对' }}<small>{{ safe(row.data.quantity) }} {{ safe(row.data.unit) }}</small></td>
            <td><strong :class="{ 'fabric-row-error': row.errors.length }">{{ outcome[row.action] }}</strong>
              <small v-for="issue in row.errors" :key="issue">{{ safe(issue) }}</small></td>
          </tr></tbody>
        </table>
      </div>
      <p v-else class="semi-setup-empty" role="status">模板没有可入账的明细。</p>
    </section>
    <section v-if="state || loading" class="semi-setup-card" aria-label="期初导入历史">
      <div class="warehouse-table-heading"><h3>期初导入历史</h3></div>
      <p v-if="loading" class="semi-setup-empty" role="status">正在读取导入历史…</p>
      <div v-else-if="state?.openings.length" class="semi-setup-table">
        <table>
          <thead><tr><th>原始库存清单</th><th>库存截止日</th><th>导入时间 / 经办人</th><th>入账结果</th><th>来源证据</th></tr></thead>
          <tbody><template v-for="batch in state.openings" :key="batch.batch_no">
            <tr><td>{{ safe(batch.source_no) }}<small>{{ safe(batch.filename) }}</small></td><td>{{ batch.business_date }}</td>
              <td>{{ formatBusinessDateTime(batch.imported_at) }}<small>{{ safe(batch.actor_name) }}</small></td>
              <td>新增 {{ batch.new_count }} · 跳过 {{ batch.skip_count }}</td>
              <td><Button size="sm" variant="outline" :aria-expanded="expanded === batch.batch_no" @click="expanded = expanded === batch.batch_no ? '' : batch.batch_no">{{ expanded === batch.batch_no ? '收起来源' : '查看来源' }}</Button></td></tr>
            <tr v-if="expanded === batch.batch_no"><td colspan="5"><ul class="max-h-48 overflow-auto">
              <li v-for="row in batch.rows" :key="row.row_number">期初库存 · 原表第 {{ row.row_number }} 行 · 来源行 {{ safe(row.source_line) }} · {{ outcome[row.action] }}</li>
            </ul></td></tr>
          </template></tbody>
        </table>
      </div>
      <p v-else class="semi-setup-empty" role="status">暂无期初导入记录。</p>
    </section>
  </div>
</template>
