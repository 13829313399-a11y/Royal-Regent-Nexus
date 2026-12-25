<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, useId, watch } from 'vue'
import { Building2, History, Plus, RefreshCw, Search, X } from '@lucide/vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import {
  listShippingFactories, saveShippingFactory, shippingFactoryHistory,
  type FactoryChange, type FactoryCustomer, type FactoryOperation, type FactoryRow, type ShippingFactoryData,
} from '@/api/shippingMail'
import { getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import type { ShippingFactoryProfile } from './contracts'
import { factoryNameKey } from './factoryAttribution'
import ShippingOptionMenu from './ShippingOptionMenu.vue'

const props = defineProps<{ profile: ShippingFactoryProfile }>()
const emit = defineEmits<{ notify: [message: string] }>()
const auth = useAuthStore()
const site = computed(() => props.profile.factoryId)
const canWrite = computed(() => auth.can('shipping:write', site.value) && auth.can('shipping:read', site.value))
const rows = ref<FactoryRow[]>([])
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const formError = ref('')
const query = ref('')
const status = ref('all')
const formOpen = ref(false)
const selected = ref<FactoryRow>()
const review = ref<FactoryRow>()
const changes = ref<FactoryChange[]>([])
const reviewing = ref(false)
const reviewError = ref('')
const confirmation = ref<{ row: FactoryRow; action: Exclude<FactoryOperation, 'save'> }>()
const form = reactive({ english: '', chinese: '', local: true, aliases: '', titles: '', carriers: '', customers: [] as FactoryCustomer[] })
const activeRows = computed(() => rows.value.filter(row => row.active))
const carrierOptions = computed(() => activeRows.value.flatMap(row => row.carriers))
const customerOptions = computed(() => activeRows.value.flatMap(row => row.customers.map(c => c.customer).filter(Boolean)))
const actions = { create: '新增', save: '修改', enable: '启用', disable: '停用', delete: '删除' }
const field = 'block w-full rounded-md border border-emerald-200 bg-white px-2.5 py-2 text-xs font-normal text-slate-900 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100'
const secondary = 'rounded-md border border-emerald-200 bg-white px-3 py-2 font-medium text-emerald-800 hover:bg-emerald-50 disabled:opacity-50'
const primary = 'inline-flex items-center justify-center gap-1 rounded-md bg-emerald-700 px-3 py-2 font-semibold text-white hover:bg-emerald-800 disabled:opacity-50'
const visible = computed(() => rows.value.filter(row => {
  if (status.value !== 'all' && row.active !== (status.value === 'active')) return false
  const values = [row.english, row.chinese, ...row.aliases, ...row.titles, ...row.carriers, ...row.customers.flatMap(c => Object.values(c))]
  return values.join(' ').toLowerCase().includes(query.value.trim().toLowerCase())
}))
let scope = 0
let focusTarget: HTMLElement | null = null
const addButton = ref<HTMLButtonElement>()
const carrierInput = ref<HTMLTextAreaElement>()
const carrierId = useId()
const split = (text: string) => text.split(/[\n；;]+/).map(v => v.trim()).filter(Boolean)
const carrierNames = computed(() => split(form.carriers))

async function appendCarrier(name: string) {
  if (carrierNames.value.some(value => factoryNameKey(value) === factoryNameKey(name))) return
  form.carriers = [...carrierNames.value, name].join('\n')
  await nextTick()
  if (carrierInput.value) carrierInput.value.scrollTop = carrierInput.value.scrollHeight
}

function addCustomer() {
  form.customers.push({ customer: '', tradingHouse: '', brand: '', country: '' })
}

// Keep pre-existing multi-field rules intact until the user removes the entire rule.
function hasConditions(c: FactoryCustomer) {
  return Boolean(c.tradingHouse || c.brand || c.country)
}

async function load() {
  const ticket = ++scope
  loading.value = true
  error.value = ''
  try {
    const result = await listShippingFactories(site.value)
    if (ticket !== scope) return
    rows.value = result
  } catch (cause) {
    if (ticket === scope) error.value = getApiErrorMessage(cause)
  } finally {
    if (ticket === scope) loading.value = false
  }
}
watch([site, () => auth.currentUser?.id, canWrite, () => auth.can('shipping:read', site.value)], () => {
  scope++
  rows.value = []
  changes.value = []
  saving.value = formOpen.value = false
  selected.value = review.value = confirmation.value = undefined
  query.value = error.value = ''
  status.value = 'all'
  if (auth.can('shipping:read', site.value)) void load()
}, { immediate: true, flush: 'sync' })
onBeforeUnmount(() => { scope++ })

function focusBack(e: Event) {
  e.preventDefault()
  const target = focusTarget?.isConnected ? focusTarget : addButton.value
  target?.focus({ preventScroll: true })
}

function edit(event: MouseEvent, row?: FactoryRow) {
  if (!canWrite.value) return
  focusTarget = event.currentTarget as HTMLElement
  selected.value = row
  formError.value = ''
  Object.assign(form, {
    english: row?.english ?? '',
    chinese: row?.chinese ?? '',
    local: row?.local ?? true,
    aliases: row?.aliases.join('\n') ?? '', titles: row?.titles.join('\n') ?? '',
    carriers: row?.carriers.join('\n') ?? '', customers: row?.customers.map(c => ({ ...c })) ?? [],
  })
  if (form.customers.every(hasConditions)) addCustomer()
  formOpen.value = true
}

function confirm(event: MouseEvent, row: FactoryRow, action: Exclude<FactoryOperation, 'save'>) {
  focusTarget = event.currentTarget as HTMLElement
  formError.value = ''
  confirmation.value = { row, action }
}

async function save(action: FactoryOperation, row?: FactoryRow) {
  if (saving.value || !canWrite.value) return
  const ticket = scope
  const data: ShippingFactoryData = {
    english: form.english.trim(), chinese: form.chinese.trim(), local: form.local,
    aliases: split(form.aliases), titles: split(form.titles), carriers: carrierNames.value,
    customers: form.customers.filter(c => Object.values(c).some(value => value.trim())),
  }
  if (action === 'save') {
    if (!data.english || !data.chinese) {
      formError.value = '请填写英文名称和中文简称。'
      return
    }
    const names = data.customers.filter(c => !hasConditions(c)).map(c => factoryNameKey(c.customer))
    if (names.includes('') || new Set(names).size !== names.length) {
      formError.value = '请检查客户名称，移除无效或重复的客户。'
      return
    }
  }
  saving.value = true
  formError.value = ''
  try {
    const updated = await saveShippingFactory(site.value, action, row, action === 'save' ? data : undefined)
    if (ticket !== scope) return
    if (action === 'delete') rows.value = rows.value.filter(r => r.id !== row?.id)
    else if (row) rows.value = rows.value.map(r => r.id === row.id ? updated : r)
    else rows.value.unshift(updated)
    formOpen.value = false
    confirmation.value = undefined
    emit('notify', '已' + (action === 'save' ? '保存' : actions[action]) + '工厂映射 · ' + updated.chinese)
  } catch (cause) {
    if (ticket === scope) formError.value = getApiErrorMessage(cause)
  } finally {
    if (ticket === scope) saving.value = false
  }
}

async function showHistory(event: MouseEvent, row: FactoryRow) {
  const ticket = scope
  focusTarget = event.currentTarget as HTMLElement
  changes.value = []
  review.value = row
  reviewing.value = true
  reviewError.value = ''
  try {
    const result = await shippingFactoryHistory(site.value, row.id)
    if (ticket === scope && review.value === row) changes.value = result
  } catch (cause) {
    if (ticket === scope && review.value === row) reviewError.value = getApiErrorMessage(cause)
  } finally {
    if (ticket === scope && review.value === row) reviewing.value = false
  }
}

function describe(data: FactoryChange['before']): Record<string, string> {
  if (!data) return {}
  return {
    '中文简称': data.chinese, '英文名称': data.english, '本厂': data.local ? '是' : '否',
    '英文别名': data.aliases.join('\n'), '贸易抬头': data.titles.join('\n'), '运输公司': data.carriers.join('\n'),
    '关联客户': data.customers.map(c => [c.customer, c.tradingHouse, c.brand, c.country].map(s => s || '—').join(' / ')).join('\n'),
    '状态': data.active ? '启用' : '停用',
  }
}
function differences(event: FactoryChange) {
  const old = describe(event.before)
  const next = describe(event.after)
  return Object.keys(next).filter(k => (old[k] ?? '') !== next[k]).map(k => ({ key: k, old: old[k], next: next[k] }))
}
</script>

<template>
  <section class="enterprise-panel overflow-hidden rounded-xl bg-white text-xs" aria-label="工厂映射管理">
    <header class="flex flex-wrap items-center gap-3 border-b border-emerald-100 p-4">
      <div class="mr-auto flex items-center gap-2">
        <Building2 class="size-4 text-emerald-700" aria-hidden="true" />
        <h2 class="text-base font-bold text-emerald-950">工厂映射管理</h2>
        <span class="rounded-full bg-emerald-100 px-2 py-0.5 font-semibold tabular-nums text-emerald-900">{{ rows.length }}</span>
      </div>
      <label class="relative min-w-40 grow sm:max-w-64">
        <Search class="absolute left-2.5 top-2.5 size-3.5 text-slate-400" />
        <input v-model="query" type="search" aria-label="搜索工厂映射" placeholder="搜索厂名、客户或运输公司" class="h-9 w-full rounded-md border border-emerald-200 pl-8 pr-1">
      </label>
      <select v-model="status" aria-label="工厂映射状态" class="h-9 rounded-md border border-emerald-200 px-2">
        <option value="all">全部状态</option><option value="active">启用中</option><option value="inactive">已停用</option>
      </select>
      <button type="button" :class="secondary" aria-label="刷新工厂映射" title="刷新" :disabled="loading || saving" @click="load"><RefreshCw class="size-4" :class="{ 'animate-spin': loading }" /></button>
      <button v-if="canWrite" ref="addButton" type="button" :class="primary" :disabled="loading || !!error" @click="edit($event)"><Plus class="size-4" />新增工厂</button>
    </header>
    <p v-if="error" role="alert" class="p-4 text-rose-800">{{ error }} <button class="underline" @click="load">重新读取</button></p>
    <div class="overflow-x-auto p-3">
      <table class="w-full min-w-[790px] table-fixed border-collapse text-left leading-5">
        <thead class="bg-emerald-50 font-semibold text-emerald-950">
          <tr><th class="w-[15%]">中文简称</th><th class="w-[25%]">英文名称 / 贸易抬头</th><th class="w-[18%]">运输公司</th><th>关联客户</th><th class="w-36 text-center">操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in visible" :key="row.id" class="align-top hover:bg-emerald-50/40" :class="!row.active && 'bg-slate-50 text-slate-500'">
            <td>
              <strong class="text-sm text-emerald-950">{{ row.chinese }}</strong>
              <div class="mt-1 flex flex-wrap items-center gap-1 text-[11px]">
                <span class="rounded border border-slate-200 px-1 text-slate-600">{{ row.local ? '本厂' : '外厂' }}</span>
                <span v-if="!row.active" class="rounded bg-amber-100 px-1 text-amber-900">已停用</span>
                <span v-else-if="row.used" class="text-teal-700">已使用</span>
              </div>
            </td>
            <td><div>{{ row.english }}</div>
              <div v-for="name in row.aliases" :key="name"><span class="mr-1 text-slate-500">别名</span>{{ name }}</div>
              <div v-for="title in row.titles" :key="title" class="mt-1"><span class="mr-1 text-teal-700">抬头</span>{{ title }}</div>
            </td>
            <td><div v-for="company in row.carriers" :key="company">{{ company }}</div><span v-if="!row.carriers.length" class="text-slate-400">—</span></td>
            <td>
              <div v-for="(c, index) in row.customers" :key="index" class="mb-1 border-b border-slate-100 pb-1 last:mb-0 last:border-0 last:pb-0">
                <div v-if="c.customer || c.tradingHouse"><strong>{{ c.customer }}</strong><span v-if="c.tradingHouse" class="ml-1 text-slate-600">洋行 {{ c.tradingHouse }}</span></div>
                <div class="text-slate-600">{{ [c.brand && '品牌 ' + c.brand, c.country && '目的国 ' + c.country].filter(Boolean).join(' · ') }}</div>
              </div>
              <span v-if="!row.customers.length" class="text-slate-400">—</span>
            </td>
            <td>
              <div class="flex flex-wrap justify-center gap-x-3 gap-y-1 font-medium text-emerald-800 [&_button:hover]:underline">
                <button v-if="canWrite" type="button" @click="edit($event, row)">编辑</button>
                <button type="button" class="inline-flex items-center gap-1" @click="showHistory($event, row)"><History class="size-3.5" />修改记录</button>
                <template v-if="canWrite">
                  <button type="button" :class="row.active && 'text-amber-800'" @click="confirm($event, row, row.active ? 'disable' : 'enable')">{{ row.active ? '停用' : '启用' }}</button>
                  <button v-if="!row.used" type="button" class="text-rose-700" @click="confirm($event, row, 'delete')">删除</button>
                </template>
              </div>
            </td>
          </tr>
          <tr v-if="!visible.length"><td colspan="5" class="py-10 text-center text-slate-500">{{ loading ? '正在读取工厂映射…' : error ? '暂时无法读取工厂' : '暂无符合条件的工厂' }}</td></tr>
        </tbody>
      </table>
    </div>
  </section>

  <Dialog :open="formOpen" @update:open="v => { if (!saving) formOpen = v }">
    <DialogContent class="max-h-[90dvh] max-w-3xl gap-2 overflow-y-auto bg-white text-xs" :show-close-button="!saving" @close-auto-focus="focusBack">
      <DialogTitle class="text-emerald-950">{{ selected ? '编辑工厂映射' : '新增工厂' }}</DialogTitle>
      <DialogDescription class="text-xs">英文别名和贸易抬头每行填一个。运输公司可选多家，邮件指定的公司优先。</DialogDescription>
      <form class="mt-2 space-y-4" @submit.prevent="save('save', selected)">
        <fieldset :disabled="saving" class="grid gap-3 font-medium text-slate-700 sm:grid-cols-6">
          <label class="sm:col-span-2">中文简称<input v-model="form.chinese" required maxlength="200" class="mt-1" :class="field"></label>
          <label class="sm:col-span-3">英文名称<input v-model="form.english" required maxlength="200" class="mt-1" :class="field"></label>
          <label class="inline-flex items-center gap-1.5 sm:mt-5"><input v-model="form.local" type="checkbox" class="accent-emerald-700">本厂</label>
          <label v-for="(label, key) in { aliases: '英文别名', titles: '贸易抬头' }" :key="key" class="sm:col-span-2">
            {{ label }}<textarea v-model="form[key]" :aria-label="label" class="mt-1" :class="field" rows="3" placeholder="每行一个，选填"></textarea>
          </label>
          <div class="min-w-0 sm:col-span-2">
            <label :for="carrierId">运输公司</label>
            <div class="relative mt-1 rounded-md border border-emerald-200 bg-white pr-8 focus-within:border-emerald-500 focus-within:ring-2 focus-within:ring-emerald-100">
              <textarea :id="carrierId" ref="carrierInput" v-model="form.carriers" rows="3" aria-label="运输公司" placeholder="下拉选择或每行填一家"
                class="block w-full resize-y rounded-l-md px-2.5 py-2 text-xs font-normal text-slate-900 focus:outline-none"></textarea>
              <ShippingOptionMenu :factory-id="site" kind="factoryCarrier" label="运输公司" :options="carrierOptions"
                :model-value="carrierNames.length === 1 ? carrierNames[0] : ''" :selected-values="carrierNames"
                :option-key="factoryNameKey" @update:model-value="appendCarrier" />
            </div>
          </div>
        </fieldset>
        <fieldset :disabled="saving" class="rounded-lg border border-emerald-100 bg-emerald-50/40 p-3">
          <div class="flex items-center justify-between"><strong class="text-sm text-emerald-950">关联客户</strong>
            <button type="button" :class="secondary" @click="addCustomer">＋ 添加客户</button>
          </div>
          <div v-for="(customer, i) in form.customers" :key="i" class="mt-2 flex items-center gap-2" role="group" :aria-label="'第' + (i + 1) + '组关联客户'">
            <div v-if="hasConditions(customer)" class="min-w-0 flex-1 break-words text-slate-600">
              <span class="mr-2 font-medium text-slate-800">原有条件</span>
              {{ [customer.customer, customer.tradingHouse && '洋行 ' + customer.tradingHouse, customer.brand && '品牌 ' + customer.brand, customer.country && '目的国 ' + customer.country].filter(Boolean).join(' · ') }}
            </div>
            <div v-else class="relative min-w-0 flex-1">
              <input v-model="customer.customer" aria-label="客户" placeholder="填写或选择客户" maxlength="200" :class="field" class="pr-10">
              <ShippingOptionMenu v-model="customer.customer" :factory-id="site" kind="factoryCustomer" label="客户"
                :options="customerOptions" :option-key="factoryNameKey" />
            </div>
            <button type="button" class="rounded p-2 text-rose-700 hover:bg-rose-50" :aria-label="'删除第' + (i + 1) + '组关联客户'" @click="form.customers.splice(i, 1)"><X class="size-4" /></button>
          </div>
        </fieldset>
        <p v-if="formError" role="alert" class="text-rose-800">{{ formError }}</p>
        <div class="flex items-center justify-end gap-2"><button type="button" :class="secondary" :disabled="saving" @click="formOpen = false">取消</button><button type="submit" :class="primary" :disabled="saving">{{ saving ? '保存中…' : '保存' }}</button></div>
      </form>
    </DialogContent>
  </Dialog>

  <Dialog :open="!!confirmation" @update:open="v => { if (!v && !saving) confirmation = undefined }">
    <DialogContent v-if="confirmation" class="max-w-sm bg-white text-xs" @close-auto-focus="focusBack">
      <DialogTitle>{{ actions[confirmation.action] }}「{{ confirmation.row.chinese }}」</DialogTitle>
      <DialogDescription>{{ confirmation.action === 'enable' ? '启用后可用于新单据。' : confirmation.action === 'delete'
        ? '删除后会从列表移除，无法在本页恢复。如需保留资料，请改用停用。'
        : '新单据将不再使用此工厂，历史单据保留生成时的资料。停用后可重新启用。' }}</DialogDescription>
      <p v-if="formError" role="alert" class="text-rose-800">{{ formError }}</p>
      <div class="flex justify-end gap-2"><button type="button" :class="secondary" :disabled="saving" @click="confirmation = undefined">取消</button>
        <button type="button" :class="primary" :disabled="saving" @click="save(confirmation.action, confirmation.row)">确认{{ actions[confirmation.action] }}</button></div>
    </DialogContent>
  </Dialog>

  <Dialog :open="!!review" @update:open="v => { if (!v) review = undefined }">
    <DialogContent v-if="review" class="max-h-[85dvh] max-w-2xl overflow-y-auto bg-white text-xs" @close-auto-focus="focusBack">
      <DialogTitle>{{ review.chinese }} · 修改记录</DialogTitle>
      <DialogDescription class="text-xs">按北京时间倒序排列，仅展示变动字段。关联客户按客户、洋行、品牌、目的国排列。</DialogDescription>
      <p v-if="reviewError" role="alert" class="text-rose-800">{{ reviewError }}</p>
      <p v-else-if="reviewing || !changes.length" class="py-4 text-center text-slate-500">{{ reviewing ? '正在读取…' : '暂无修改记录' }}</p>
      <article v-for="change in changes" :key="change.version">
        <div class="mb-2 flex flex-wrap gap-2"><strong class="text-emerald-800">{{ actions[change.action] }}</strong><span>{{ change.actor }} · {{ change.actorId }}</span><time class="ml-auto text-slate-500">{{ change.at.replace('T', ' ').slice(0, 19) }}</time></div>
        <table class="w-full table-fixed border-collapse text-left"><thead class="bg-emerald-50"><tr><th class="w-24">字段</th><th>修改前</th><th>修改后</th></tr></thead>
          <tbody><tr v-for="diff in differences(change)" :key="diff.key"><td>{{ diff.key }}</td><td class="whitespace-pre-line text-slate-600">{{ diff.old || '—' }}</td><td class="whitespace-pre-line">{{ diff.next || '—' }}</td></tr></tbody>
        </table>
      </article>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
th, td { padding: 0.625rem 0.75rem; border: 1px solid var(--color-emerald-100, #d1fae5); overflow-wrap: anywhere; }
button:not(:disabled) { cursor: pointer; }
</style>
