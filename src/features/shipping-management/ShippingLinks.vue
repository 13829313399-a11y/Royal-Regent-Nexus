<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronDown, Link2, RefreshCw, Trash2 } from '@lucide/vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import {
  dismissShippingLinkIssues, getShippingTrace, rematchShippingLinks, shippingLinkIssues,
  type LinkedMail, type LinkIssue, type ShippingLinkTarget, type ShippingTrace, type ShipmentModule,
} from '@/api/shippingMail'

const props = defineProps<{ factoryId: string; showIssues: boolean }>()
const emit = defineEmits<{
  changed: []
  mail: [mail: LinkedMail]
  schedule: [ids: string[]]
  shipment: [id: string, module: ShipmentModule]
}>()
const auth = useAuthStore()
const canRead = computed(() => auth.can('shipping:read', props.factoryId))
const writable = computed(() => props.showIssues && canRead.value && auth.can('shipping:write', props.factoryId))
const issues = ref<LinkIssue[]>([])
const canDismiss = computed(() => writable.value && issues.value.every(row => !!row.revision))
const expanded = ref(false)
const loaded = ref(false)
const rematching = ref(false)
const deleting = ref(false)
const busy = computed(() => rematching.value || deleting.value)
const error = ref('')
const result = ref('')
const target = ref<ShippingLinkTarget>()
const detail = ref<ShippingTrace>()
const failure = ref('')
const confirmId = ref('')
const search = ref('')
const query = computed(() => search.value.trim().toLowerCase())
const visible = computed(() => issues.value.filter(row =>
  [row.so, row.subject, row.filename, row.contract, row.company].some(v => String(v).toLowerCase().includes(query.value))))
const selected = ref(new Set<string>())
const checked = computed(() => visible.value.filter(row => selected.value.has(row.revision)))
const allChecked = computed(() => visible.value.length > 0 && checked.value.length === visible.value.length)
const deletion = ref<{ scope: string; items: Pick<LinkIssue, 'id' | 'revision'>[] }>()
const labels: Record<string, string> = {
  matched: '已关联', waiting: '待匹配', ambiguous: '多条候选', conflict: '需核对', ready: '可匹配',
  missing: '来源缺失', pending: '待确认', packing: '装箱明细', independent: '未关联',
}
const modules = { so_dk: 'DK 柜单', so_w217: 'W 柜单', so_zuru: 'ZURU 柜单', supplement: '补料单', truck_bulk: '散货车单', truck_buzzbee: '客上车单', loading: '柜货单', truck_export: '车单/散货单' }
const states: Record<string, string> = { review: '待复核', waiting: '待通知', shipment: '待出货', completed: '已完成', cancelled: '已取消' }
let listRequest = 0
let detailRequest = 0
let generation = 0
let trigger: HTMLElement | null = null
const bar = ref<HTMLButtonElement>()

function resetSelection() {
  selected.value.clear()
  deletion.value = undefined
}
watch([query, writable, () => props.showIssues], resetSelection, { flush: 'sync' })

function toggleAll() {
  selected.value = new Set(allChecked.value ? [] : visible.value.map(row => row.revision))
}

function askDelete(all: boolean, event: MouseEvent) {
  const rows = all ? visible.value : checked.value
  if (!canDismiss.value || busy.value || !rows.length) return
  trigger = event.currentTarget as HTMLElement
  result.value = error.value = ''
  deletion.value = {
    scope: all ? (query.value ? '搜索结果中的' : '本厂全部') : '选中的',
    items: rows.map(({ id, revision }) => ({ id, revision })),
  }
}

async function confirmDelete() {
  if (!deletion.value || busy.value || !canDismiss.value) return
  const scope = generation
  deleting.value = true
  try {
    const { deleted } = await dismissShippingLinkIssues(props.factoryId, deletion.value.items)
    if (scope !== generation) return
    resetSelection()
    result.value = `已删除 ${deleted} 条待核对提醒`
    await reload()
  } catch (cause) {
    if (scope !== generation) return
    deletion.value = undefined
    error.value = getApiErrorMessage(cause)
  } finally {
    if (scope === generation) deleting.value = false
  }
}

async function reload() {
  if (!props.showIssues || !canRead.value) return
  const request = ++listRequest
  error.value = ''
  try {
    const rows = await shippingLinkIssues(props.factoryId)
    if (request !== listRequest) return
    const current = new Set(rows.map(row => row.revision))
    selected.value = new Set([...selected.value].filter(revision => current.has(revision)))
    if (deletion.value?.items.some(item => !current.has(item.revision))) deletion.value = undefined
    issues.value = rows
    loaded.value = true
  } catch (cause) {
    if (request !== listRequest) return
    resetSelection()
    loaded.value = false
    issues.value = []
    error.value = getApiErrorMessage(cause)
  }
}

function clear() {
  generation++
  listRequest++
  detailRequest++
  issues.value = []
  loaded.value = false
  resetSelection()
  rematching.value = deleting.value = false
  target.value = undefined
  detail.value = undefined
  expanded.value = false
  error.value = result.value = failure.value = search.value = confirmId.value = ''
}
watch([() => props.factoryId, () => auth.currentUser?.id, canRead], clear, { flush: 'sync' })
onBeforeUnmount(clear)

async function show(to: ShippingLinkTarget) {
  if (!target.value) trigger = document.activeElement as HTMLElement | null
  const request = ++detailRequest
  target.value = to
  detail.value = undefined
  failure.value = confirmId.value = ''
  try {
    const data = await getShippingTrace(props.factoryId, to)
    if (request === detailRequest) detail.value = data
  } catch (cause) {
    if (request === detailRequest) failure.value = getApiErrorMessage(cause)
  }
}

function restoreFocus() {
  void nextTick(() => (trigger?.isConnected && !trigger.matches(':disabled') ? trigger : bar.value)?.focus({ preventScroll: true }))
}

function close() {
  if (busy.value) return
  detailRequest++
  target.value = undefined
  detail.value = undefined
  restoreFocus()
}

async function rematch(single: boolean, scheduleId?: string) {
  const itemId = single ? detail.value?.retryId : undefined
  if (!writable.value || busy.value || (single && !itemId)) return
  const scope = generation
  rematching.value = true
  failure.value = result.value = error.value = ''
  confirmId.value = ''
  try {
    const revision = scheduleId ? detail.value?.schedules.find(row => row.id === scheduleId)?.revision : undefined
    const data = await rematchShippingLinks(props.factoryId, itemId, scheduleId, revision)
    if (scope !== generation) return
    result.value = data.matched ? `本次已关联 ${data.matched} 封邮件` : '没有新增关联，请核对候选或补充排期。'
    emit('changed')
    await Promise.all([reload(), target.value ? show(target.value) : undefined])
  } catch (cause) {
    if (scope !== generation) return
    if (single) failure.value = getApiErrorMessage(cause)
    else error.value = getApiErrorMessage(cause)
  } finally {
    if (scope === generation) rematching.value = false
  }
}

function open(to: ShippingLinkTarget) {
  if (busy.value) return
  result.value = ''
  void show(to)
}
defineExpose({ open, reload })
</script>

<template>
  <section v-if="showIssues && (loaded || error)" aria-label="邮件与排期关联" class="mb-3 overflow-hidden rounded-xl border bg-white text-xs"
    :class="issues.length || error ? 'border-amber-200' : 'border-emerald-100'">
    <div class="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
      <button ref="bar" type="button" class="flex items-center gap-2 font-semibold text-emerald-950" :aria-expanded="expanded" @click="expanded = !expanded">
        <Link2 class="size-4" />邮件与排期
        <span v-if="loaded" class="rounded-full px-2 py-1 tabular-nums" :class="issues.length ? 'bg-amber-50 text-amber-900' : 'bg-emerald-50 text-emerald-800'">
          {{ issues.length ? issues.length + ' 封待核对' : '暂无异常' }}
        </span>
        <ChevronDown class="size-3.5" :class="{ 'rotate-180': expanded }" />
      </button>
      <span v-if="result && !target" role="status" class="text-emerald-800">{{ result }}</span>
      <div v-if="writable && loaded" class="flex flex-wrap items-center gap-2">
        <button type="button" class="inline-flex h-8 items-center gap-1 rounded-lg border border-rose-200 px-2.5 font-semibold text-rose-700 enabled:hover:bg-rose-50 disabled:opacity-50"
          :disabled="busy || !canDismiss || !checked.length" @click="askDelete(false, $event)">
          <Trash2 class="size-3.5" aria-hidden="true" />选择删除{{ checked.length ? ` (${checked.length})` : '' }}
        </button>
        <button type="button" class="inline-flex h-8 items-center gap-1 rounded-lg border border-rose-200 px-2.5 font-semibold text-rose-700 enabled:hover:bg-rose-50 disabled:opacity-50"
          :disabled="busy || !canDismiss || !visible.length" @click="askDelete(true, $event)">
          <Trash2 class="size-3.5" aria-hidden="true" />一键删除{{ query ? ` (${visible.length})` : '' }}
        </button>
        <button type="button" class="inline-flex h-8 items-center gap-1 rounded-lg border border-emerald-200 px-2.5 font-semibold text-emerald-800 hover:bg-emerald-50 disabled:opacity-50"
          :disabled="busy" @click="rematch(false)"><RefreshCw class="size-3.5" :class="{ 'animate-spin': rematching }" />{{ rematching ? '匹配中…' : '重新匹配' }}</button>
      </div>
    </div>
    <p v-if="error" class="px-4 pb-3 text-rose-800" role="alert">{{ error }} <button type="button" class="font-medium underline" @click="reload">重新读取</button></p>
    <div v-if="expanded && loaded" class="border-t border-slate-100 px-4 pb-2">
      <div class="flex flex-wrap items-center justify-between gap-2 py-2 text-slate-600">
        <label v-if="canDismiss && issues.length" class="inline-flex min-h-8 cursor-pointer items-center gap-2 font-medium text-emerald-900">
          <input type="checkbox" class="size-4 accent-emerald-700" aria-label="全选当前待核对提醒"
            :disabled="busy || !visible.length" :checked="allChecked" :indeterminate="checked.length > 0 && !allChecked" @change="toggleAll">
          {{ query ? '全选搜索结果' : '全选' }}
        </label>
        <p class="min-w-0 flex-1 basis-60">本厂已确认邮件按 SO 或同一行的货物编号组合匹配。多条候选需人工选择。</p>
        <input v-if="issues.length" v-model="search" aria-label="搜索待核对邮件" type="search" class="h-8 w-full rounded-md border border-slate-200 px-2 sm:w-56" placeholder="查 SO、合同号、公司或邮件">
      </div>
      <div class="max-h-60 overflow-auto">
        <p v-if="!visible.length" class="py-2 text-slate-500">{{ issues.length ? '没有符合条件的邮件' : '暂无待核对的邮件' }}</p>
        <div v-for="item in visible" :key="item.id" class="flex items-start gap-2 border-t border-slate-100 py-2" :class="{ 'bg-emerald-50/70': selected.has(item.revision) }">
          <input v-if="canDismiss" v-model="selected" type="checkbox" :value="item.revision" :disabled="busy"
            :aria-label="`选择 ${item.so || '未填 SO'} ${item.subject || item.filename}`" class="mt-0.5 size-4 shrink-0 cursor-pointer accent-emerald-700">
          <div class="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1">
            <div class="min-w-0 flex-1 basis-48 break-words"><strong>{{ item.so || '未填 SO' }}</strong><span class="ml-2 text-amber-800">{{ labels[item.state] }}</span>
              <div class="mt-1 truncate text-slate-500" :title="item.subject || item.filename">{{ item.subject || item.filename }}</div>
            </div>
            <p class="flex-[2] basis-56 leading-5 text-slate-600">{{ item.reason }}</p>
            <button type="button" class="py-1 font-semibold text-teal-800 hover:underline" @click="open({ kind: 'mail', id: item.id })">查看关联</button>
          </div>
        </div>
      </div>
    </div>
  </section>

  <Dialog :open="!!deletion" @update:open="v => { if (!v && !deleting) deletion = undefined }">
    <DialogContent v-if="deletion" :show-close-button="false" class="max-w-sm gap-3 bg-white p-5" @close-auto-focus.prevent="restoreFocus">
      <DialogTitle class="text-base font-bold text-slate-900">删除{{ deletion.scope }} {{ deletion.items.length }} 条待核对提醒？</DialogTitle>
      <DialogDescription class="text-sm leading-6 text-slate-600">
        这些提醒将从本厂的共享列表中移除。原邮件、工厂排期、出货单和已有的关联都会保留，后续仍会自动匹配。
      </DialogDescription>
      <div class="mt-1 flex justify-end gap-2 text-sm font-medium">
        <button type="button" class="rounded-lg border border-slate-200 px-4 py-2 text-slate-700 hover:bg-slate-50" :disabled="deleting" @click="deletion = undefined">取消</button>
        <button type="button" class="rounded-lg bg-rose-700 px-4 py-2 text-white hover:bg-rose-800 disabled:opacity-60" :disabled="deleting" @click="confirmDelete">
          {{ deleting ? '删除中…' : '确认删除' }}
        </button>
      </div>
    </DialogContent>
  </Dialog>

  <Dialog :open="!!target" @update:open="v => { if (!v) close() }">
    <DialogContent v-if="target" :show-close-button="!busy" class="max-h-[88dvh] max-w-2xl gap-4 overflow-y-auto bg-white p-5 text-xs text-slate-700 [overflow-wrap:anywhere]" @close-auto-focus.prevent>
      <DialogTitle class="pr-7 text-base font-bold text-emerald-950">查看关联</DialogTitle>
      <DialogDescription class="-mt-2 text-xs text-slate-500">邮件识别 → 工厂排期 → 出货单管理</DialogDescription>
      <p v-if="failure" role="alert" class="rounded-lg bg-rose-50 p-3 text-rose-800">{{ failure }} <button class="ml-1 underline" @click="show(target)">重新读取</button></p>
      <p v-else-if="!detail" role="status">正在读取关联记录…</p>
      <template v-if="detail && !failure">
        <div class="flex flex-wrap items-center justify-between gap-2 rounded-lg p-3 leading-5"
          :class="detail.state === 'matched' ? 'bg-emerald-50 text-emerald-900' : 'bg-amber-50 text-amber-900'">
          <div class="min-w-0 flex-1 basis-56"><strong class="mr-2">{{ labels[detail.state] }}</strong>{{ detail.reason }}</div>
          <button v-if="writable && detail.retryId" type="button" class="rounded-lg border border-current px-2 py-1 font-medium disabled:opacity-50" :disabled="busy" @click="rematch(true)">重新匹配此邮件</button>
        </div>
        <p v-if="result" role="status" class="text-emerald-800">{{ result }}</p>
        <section>
          <h3 class="mb-1 font-bold text-slate-900">邮件识别 · {{ detail.mails.length }}</h3>
          <p v-if="!detail.mails.length" class="text-slate-500">暂无可追溯的邮件记录</p>
          <article v-for="item in detail.mails" :key="item.id" class="border-b border-slate-100 py-2 leading-5">
            <button type="button" class="text-left font-semibold text-teal-800 hover:underline" :disabled="busy" @click="close(); emit('mail', item)">{{ item.subject || item.filename }} ↗</button>
            <p>{{ item.sender || '手动上传' }} · {{ item.receivedAt.replace(/^(\d{4}-\d\d-\d\d)T/, '$1 ') }}</p>
            <p>订舱号 {{ item.so || '—' }}　合同 {{ item.contract || '—' }}　运输公司 {{ item.company || '—' }}</p>
          </article>
        </section>
        <section>
          <h3 class="mb-1 font-bold text-slate-900">工厂排期 · 已关联 {{ detail.schedules.filter(row => row.linked).length }}<span v-if="detail.schedules.some(row => !row.linked)" class="ml-2 text-amber-800">候选 {{ detail.schedules.filter(row => !row.linked).length }}</span></h3>
          <p v-if="!detail.schedules.length" class="text-slate-500">尚未找到独立的工厂排期</p>
          <article v-for="row in detail.schedules" :key="row.id" class="border-b border-slate-100 py-2 leading-5">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span><strong :class="row.linked ? 'text-teal-800' : 'text-amber-800'">{{ row.linked ? '已关联' : '候选' }}</strong>　{{ row.customer || '客户未填' }} · {{ row.plannedDate || '走货期待定' }} · {{ row.port || '港口未填' }} · {{ states[row.status] }}</span>
              <button class="font-semibold text-teal-800 hover:underline" :disabled="busy" @click="close(); emit('schedule', [row.id])">查看排期 ↗</button>
            </div>
            <p>排期参考号 {{ row.so || '—' }}</p>
            <div class="max-h-36 overflow-auto">
              <div v-for="(line, i) in row.lines" :key="i" class="text-slate-600">合同 {{ line.contract || '—' }}　备案货号 {{ line.code || '—' }}　PO {{ line.po || '—' }}　数量 {{ line.quantity ?? '—' }}</div>
            </div>
            <div v-if="detail.state === 'ambiguous' && detail.retryId && writable && row.available" class="mt-1">
              <button v-if="confirmId !== row.id" type="button" :disabled="busy" class="font-semibold text-teal-800 hover:underline" @click="confirmId = row.id">选择此排期</button>
              <div v-else class="flex flex-wrap items-center gap-2 rounded-md bg-slate-50 p-2">
                <span>关联至这条排期，保留原出货单和出货状态。</span>
                <button type="button" class="rounded-md bg-emerald-700 px-3 py-1 text-white" :disabled="busy" @click="rematch(true, row.id)">确认关联</button>
                <button type="button" class="px-2 py-1" @click="confirmId = ''">取消</button>
              </div>
            </div>
          </article>
        </section>
        <section v-if="factoryId === 'huaxing'">
          <h3 class="mb-1 font-bold text-slate-900">出货单管理 · {{ detail.shipments.length }}</h3>
          <p v-if="!detail.shipments.length" class="text-slate-500">暂无关联出货单</p>
          <div v-for="row in detail.shipments" :key="row.module + ':' + row.id" class="flex flex-wrap justify-between gap-2 border-b border-slate-100 py-2">
            <span>{{ modules[row.module] }} · {{ row.so || '未填 SO' }} · {{ row.createdAt.replace('T', ' ').slice(0, 16) }}</span>
            <strong v-if="row.current" class="text-emerald-800">当前单据</strong>
            <button v-else type="button" class="font-semibold text-teal-800 hover:underline" :disabled="busy" @click="close(); emit('shipment', row.id, row.module)">查看单据 ↗</button>
          </div>
        </section>
        <section v-for="refRow in detail.references" :key="refRow.so" class="rounded-lg bg-slate-50 p-3 leading-6">
          <h3 class="font-bold">SO {{ refRow.so }} · 仅供核对，未建立直接关联</h3>
          <p v-if="!refRow.mails.length && !refRow.schedules.length">暂无同号记录</p>
          <button v-for="item in refRow.mails" :key="item.id" type="button" :disabled="busy" class="block text-left text-teal-800 hover:underline" @click="close(); emit('mail', item)">邮件 · {{ item.subject || item.filename }} ↗</button>
          <button v-for="row in refRow.schedules" :key="row.id" type="button" :disabled="busy" class="block text-left text-teal-800 hover:underline" @click="close(); emit('schedule', [row.id])">排期 · {{ row.customer }} {{ row.plannedDate }} {{ row.so }} ↗</button>
        </section>
      </template>
    </DialogContent>
  </Dialog>
</template>
