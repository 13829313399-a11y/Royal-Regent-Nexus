<script setup lang="ts">
import { Boxes, LibraryBig, FileClock, ListTree } from '@lucide/vue'
import { ref, watch, computed, nextTick } from 'vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import MasterFields from './MasterFields.vue'
import { shanghaiTime } from './display'
import { Button } from '@/components/ui/button'

const props = defineProps<{ api: PlanningApi; actions: string[]; initialKind?:string; initialId?:string; initialVersion?:number }>()
const emit = defineEmits<{ dirty: [boolean] }>()
const kinds = {
  machine: '机台档案',
  mold_definition: '工模定义',
  mold_instance: '实体模',
  process: '工程工艺',
  demand: '需求身份',
  workshop: '车间',
  settings: '厂区配置',
  shift: '班次时段',
  calendar: '厂区日历',
  customer_warehouse: '客户仓库',
  price_rule: '工程价格',
}
type Kind = keyof typeof kinds
type Price = { amount?: string; currency?: string; evidence?: string }
type Master = {
  id: string
  code: string
  version: number
  version_id: string
  status: string
  fields: Record<string, unknown>
  prices?: Price
}
const initialId = ref(props.initialId || '')
const kind = ref<Kind>(Object.hasOwn(kinds, props.initialKind || '') ? props.initialKind as Kind : 'machine'),
  rows = ref<Master[]>([]),
  selected = ref<Master>(),
  q = ref(''),
  offset = ref(0),
  revision = ref(0)
const editing = ref(false),
  error = ref(''),
  listError = ref(''),
  historyError = ref(''),
  pending = ref(false),
  saved = ref('')
const editTarget = ref<Master>(),
  sent = ref<{ key: string; body: Record<string, unknown> }>()
const editRevision = ref(0)
const statusLabels: Record<string, string> = {
  review_required: '待核实',
  confirmed: '已核实',
  inactive: '停用',
}
const effectiveFrom = ref(''),
  effectiveUntil = ref('')
const code = ref(''),
  name = ref(''),
  status = ref('review_required'),
  reason = ref(''),
  evidence = ref(''),
  extra = ref('{}')
const amount = ref(''),
  currency = ref(''),
  priceEvidence = ref(''),
  priceChanged = ref(false)
const history = ref<
  {
    id: string
    version: number
    status: string
    reason: string
    effective_from: string
    effective_until: string | null
    fields: Record<string, unknown>
  }[]
>([])
const historyDetail = ref('')
const historyOffset = ref(0),
  showHistory = ref(false)
let historySequence = 0
async function loadHistory(offset = 0) {
  const item = selected.value,
    k = kind.value
  if (!item) return
  const sequence = ++historySequence
  const isCurrent = () => selected.value?.id === item.id && k === kind.value && sequence === historySequence
  try {
    const data = await props.api.get<{ data: typeof history.value }>(
      '/master/' + k + '/' + item.id + '/versions',
      { offset, limit: 20 },
    )
    if (isCurrent()) {
      historyError.value = ''
      history.value = data.data
      historyOffset.value = offset
      showHistory.value = true
    }
  } catch {
    if (isCurrent()) historyError.value = '历史版本读取失败。'
  }
}
function selectRow(row: Master) {
  ++historySequence
  historyError.value = ''
  selected.value = row
  history.value = []
  showHistory.value = false
  historyDetail.value = ''
}
const rights = computed(
  () =>
    props.actions.includes(
      ['shift', 'calendar', 'settings'].includes(kind.value) ? 'settings_write' : 'master_write',
    ) &&
    (kind.value !== 'price_rule' || props.actions.includes('cost_write')),
)
let generation = 0
async function refresh() {
  const n = ++generation
  pending.value = true
  try {
    const result = await props.api.get<{ meta: { factory_revision: number }; data: Master[] }>(
      '/master/' + kind.value,
      { q: q.value, offset: offset.value, limit: 25, ident:initialId.value },
    )
    if (n === generation) {
      listError.value = ''
      rows.value = result.data
      revision.value = result.meta.factory_revision
      if (initialId.value) {
        const match = result.data.find(r => r.id === initialId.value)
        if (match) {
          selectRow(match)
          const targetVersion = props.initialVersion ?? match.version
          const targetPage = Math.floor(Math.max(0, match.version - targetVersion) / 20) * 20
          await loadHistory(targetPage)
          const wanted = history.value.find(v => v.version === targetVersion)
          if (wanted) {
            historyDetail.value = wanted.id
            if (targetVersion !== match.version) {
              await nextTick()
              const evidence = document.getElementById('master-evidence-' + wanted.id)
              evidence?.focus({ preventScroll: true })
              evidence?.scrollIntoView?.({ block: 'start', inline: 'nearest' })
            }
          } else historyError.value = '指定的来源版本暂不可读取，请重新核对。'
        } else listError.value = '该来源档案已变化或不可访问。'
        initialId.value = ''
      }
    }
  } catch {
    if (n === generation) listError.value = '档案载入失败，请重新查询。'
  } finally {
    if (n === generation) pending.value = false
  }
}
function close() {
  editing.value = false
  editTarget.value = undefined
  sent.value = undefined
  emit('dirty', false)
}
function choose(next: Kind) {
  if (next === kind.value) return
  if (editing.value && !window.confirm('放弃未保存的档案修改？')) return
  kind.value = next
  ++historySequence
  historyError.value = ''
  listError.value = ''
  error.value = ''
  close()
  selected.value = undefined
  rows.value = []
  offset.value = 0
  saved.value = ''
}
watch([kind, offset], refresh, { immediate: true })
function searchMasters() {
  if (offset.value) offset.value = 0
  else void refresh()
}
function edit(row?: Master) {
  if (editing.value && !window.confirm('放弃未保存的档案修改？')) return
  error.value = ''
  editTarget.value = row
  editRevision.value = revision.value
  sent.value = undefined
  effectiveFrom.value = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 19)
  effectiveUntil.value = ''
  selected.value = row
  code.value = row?.code ?? ''
  name.value = String(row?.fields.name ?? '')
  status.value = row?.status ?? 'review_required'
  evidence.value = String(row?.fields.identity_evidence ?? '')
  reason.value = ''
  const { name: _, identity_evidence: __, ...fields } = row?.fields ?? {}
  extra.value = JSON.stringify(fields, null, 2)
  const price = row?.prices as { amount?: string; currency?: string; evidence?: string } | undefined
  amount.value = price?.amount ?? ''
  currency.value = price?.currency ?? ''
  priceEvidence.value = price?.evidence ?? ''
  priceChanged.value = false
  editing.value = true
  saved.value = ''
  emit('dirty', true)
}
async function save() {
  if (pending.value) return
  error.value = ''
  const item = editTarget.value
  try {
    pending.value = true
    const fields = {
      ...JSON.parse(extra.value),
      name: name.value,
      identity_evidence: evidence.value || undefined,
    }
    const content = {
      id: item?.id,
      expected_revision: editRevision.value,
      expected_version: item?.version ?? 0,
      effective_from: effectiveFrom.value + '+08:00',
      effective_until: effectiveUntil.value ? effectiveUntil.value + '+08:00' : undefined,
      fields,
      code: code.value,
      status: status.value,
      reason: reason.value,
      ...(priceChanged.value
        ? {
            price:
              String(amount.value).trim() !== ''
                ? { amount: String(amount.value), currency: currency.value, evidence: priceEvidence.value }
                : null,
          }
        : {}),
    }
    const key = JSON.stringify(content)
    if (sent.value?.key !== key) sent.value = { key, body: { ...content, operation_id: crypto.randomUUID() } }
    await props.api.post('/master/' + kind.value + '/commands', sent.value.body)
    close()
    saved.value = '新版本已保存。'
    await refresh()
  } catch {
    error.value = '未保存。请核对字段、依据和当前版本，再重试。'
  } finally {
    pending.value = false
  }
}
</script>
<template>
  <section class="station-page role-desk master-desk">
    <header class="role-heading"><Boxes :size="21"/><h2>厂区基础资料</h2><span>{{ rights ? '档案维护' : '档案查阅' }}</span></header>
    <div class="master-layout">
    <nav class="master-categories" aria-label="基础资料分类"><h3><ListTree :size="16"/>档案分类</h3>
      <button
        v-for="(label, key) in kinds"
        v-show="key !== 'price_rule' || actions.includes('cost_read')"
        :key="key"
        :aria-pressed="kind === key"
        class="rounded-md border px-3 py-2 text-sm aria-pressed:border-primary aria-pressed:text-primary"
        @click="choose(key)"
      >
        {{ label }}
      </button>
    </nav>
      <section class="master-register desk-pane">
        <header class="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h2 class="pane-title"><LibraryBig :size="17"/>{{ kinds[kind] }}</h2>
          <Button v-if="rights" size="sm" @click="edit()">新增档案</Button>
        </header>
        <form class="mb-4 flex gap-2" @submit.prevent="searchMasters">
          <input
            v-model="q"
            aria-label="按档案编号查找"
            placeholder="查找档案编号"
            class="min-w-0 flex-1 rounded-md border px-3"
          /><Button variant="outline">查询</Button>
        </form>
        <p v-if="pending" role="status">正在读取…</p>
        <p v-else-if="!rows.length" class="py-6 text-sm text-muted-foreground">本厂暂无匹配档案。</p>
        <ul v-else class="divide-y">
          <li v-for="r in rows" :key="r.id" class="master-record" :data-selected="selected?.id === r.id">
            <button
              :disabled="editing"
              class="min-w-0 break-all text-left font-medium underline-offset-4 hover:underline"
              @click="selectRow(r)"
            >
              {{ r.code }} · {{ r.fields.name }}
            </button>
            <span class="record-status" :data-confirmed="r.status === 'confirmed'"
              >{{ statusLabels[r.status] }} · v{{ r.version }}</span
            >
          </li>
        </ul>
        <div class="mt-4 flex gap-2">
          <Button variant="outline" size="sm" :disabled="!offset || pending" @click="offset -= 25"
            >上一页</Button
          ><Button variant="outline" size="sm" :disabled="rows.length < 25 || pending" @click="offset += 25"
            >下一页</Button
          >
        </div>
      </section>
      <section class="master-files desk-pane space-y-3">
        <h2 class="pane-title"><FileClock :size="17"/>{{ editing ? '维护档案版本' : '档案详情' }}</h2>
        <form v-if="editing" class="master-form grid gap-3 text-sm" @submit.prevent="save">
          <label
            >档案编号<input v-model="code" required maxlength="180" class="block w-full rounded-md border p-2"
          /></label>
          <label
            >名称<input v-model="name" required maxlength="180" class="block w-full rounded-md border p-2"
          /></label>
          <label
            >核实状态<select v-model="status" class="block w-full rounded-md border p-2">
              <option value="review_required">待核实</option>
              <option value="confirmed">已核实</option>
              <option value="inactive">停用</option>
            </select></label
          >
          <label
            >核实依据<input
              v-model="evidence"
              :required="status === 'confirmed'"
              class="block w-full rounded-md border p-2"
          /></label>
          <label
            >生效开始（上海时间）<input
              type="datetime-local"
              step="1"
              required
              v-model="effectiveFrom"
              class="block w-full rounded-md border p-2"
          /></label>
          <label
            >生效结束（可留空）<input
              type="datetime-local"
              step="1"
              v-model="effectiveUntil"
              class="block w-full rounded-md border p-2"
          /></label>
          <MasterFields v-model="extra" :api="api" :kind="kind" />
          <details>
            <summary>其他工程字段</summary>
            <label
              >结构化字段<textarea
                v-model="extra"
                rows="5"
                class="block w-full rounded-md border p-2 font-mono"
              />
            </label>
          </details>
          <fieldset v-if="actions.includes('cost_write')" class="grid gap-2" @input="priceChanged = true">
            <legend>工程价格</legend>
            <label
              >每啤金额<input
                type="text"
                inputmode="decimal"
                v-model="amount"
                class="block w-full rounded-md border p-2"
            /></label>
            <label
              >核实币种<input v-model="currency" maxlength="3" class="block w-full rounded-md border p-2"
            /></label>
            <label>计价依据<input v-model="priceEvidence" class="block w-full rounded-md border p-2" /></label>
          </fieldset>
          <label
            >修订原因<input
              v-model="reason"
              required
              maxlength="600"
              class="block w-full rounded-md border p-2"
          /></label>
          <div class="flex gap-2">
            <Button :disabled="pending">保存版本</Button
            ><Button type="button" variant="outline" @click="close">取消</Button>
          </div>
        </form>
        <template v-else-if="selected"
          ><p class="break-all text-sm font-medium">
            {{ selected.code }} · {{ selected.fields.name }} · v{{ selected.version }} ·
            {{ statusLabels[selected.status] }}
          </p>
          <MasterFields :model-value="JSON.stringify(selected.fields)" :api="api" :kind="kind" readonly />
          <p v-if="actions.includes('cost_read') && selected.prices?.amount != null" class="text-sm">
            每啤金额 {{ selected.prices.amount }} {{ selected.prices.currency }} ·
            {{ selected.prices.evidence || '计价依据待核实' }}
          </p>
          <details class="text-xs text-muted-foreground">
            <summary>版本引用</summary>
            <p class="break-all">{{ selected.version_id }}</p>
          </details>
          <Button v-if="rights" variant="outline" @click="edit(selected)">修订档案</Button>
          <Button variant="outline" @click="loadHistory()">查看历史版本</Button>
          <ul v-if="showHistory" class="divide-y text-sm">
            <li v-for="v in history" :key="v.id" :id="'master-evidence-' + v.id" tabindex="-1" :aria-label="'档案版本 v' + v.version" class="scroll-mt-3 space-y-2 py-2">
              v{{ v.version }} · {{ statusLabels[v.status] }} · {{ shanghaiTime(v.effective_from) }} 至
              {{ v.effective_until ? shanghaiTime(v.effective_until) : '后续修订' }}
              <p>{{ v.reason }}</p>
              <button
                v-if="v.fields"
                type="button"
                class="underline"
                :aria-expanded="historyDetail === v.id"
                @click="historyDetail = historyDetail === v.id ? '' : v.id"
              >
                {{ historyDetail === v.id ? '收起版本资料' : '查看此版资料' }}
              </button>
              <MasterFields
                v-if="v.fields && historyDetail === v.id"
                :model-value="JSON.stringify(v.fields)"
                :api="api"
                :kind="kind"
                readonly
              />
            </li>
          </ul>
          <div v-if="showHistory" class="flex gap-2">
            <button type="button" :disabled="!historyOffset" @click="loadHistory(historyOffset - 20)">
              上一页版本</button
            ><button type="button" :disabled="history.length < 20" @click="loadHistory(historyOffset + 20)">
              下一页版本
            </button>
          </div></template
        >
        <p v-else class="text-sm text-muted-foreground">选择档案查看当前版本及核实依据。</p>
      </section>
    </div>
    <p v-if="error || historyError || listError" role="alert">{{ error || historyError || listError }}</p>
    <p v-if="saved" role="status">{{ saved }}</p>
  </section>
</template>
