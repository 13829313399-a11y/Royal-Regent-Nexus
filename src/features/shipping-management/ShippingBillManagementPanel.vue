<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Mail, RefreshCw, RotateCcw, Search } from '@lucide/vue'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import {
  getShippingMailAccount,
  listShippingBillMailCandidates,
  type ShippingBillMailCandidate,
  type ShippingMailAccount,
} from '@/api/shippingMail'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string }>()
const emit = defineEmits<{ 'open-mail': [] }>()

const account = ref<ShippingMailAccount>()
const rows = ref<ShippingBillMailCandidate[]>([])
const loading = ref(false)
const loadError = ref('')
const emptyFilters = { customer: '', contract: '', subject: '', cartons: '', cbm: '' }
const filters = ref({ ...emptyFilters })
const applied = ref({ ...emptyFilters })
const page = ref(1)
const pageSize = ref(200)
const emailKeyword = ref('')
const emailFrom = ref('')
const emailTo = ref('')
const emailRows = ref<ShippingBillMailCandidate[]>([])
const emailSearched = ref(false)
const emailLoading = ref(false)

const filteredRows = computed(() => {
  const { customer, contract, subject, cartons, cbm } = applied.value
  return rows.value.filter((row) =>
    row.customer.toLowerCase().includes(customer)
    && row.contract_no.toLowerCase().includes(contract)
    && row.subject.toLowerCase().includes(subject)
    && (!cartons || row.cartons === Number(cartons))
    && (!cbm || row.cbm === Number(cbm)),
  )
})
const pageCount = computed(() => Math.max(1, Math.ceil(filteredRows.value.length / pageSize.value)))
const pagedRows = computed(() => filteredRows.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))

const mailboxStatus = computed(() => {
  const mailbox = account.value
  if (!mailbox) return ''
  if (!mailbox.configured || !mailbox.has_password) return '请前往邮件导入连接本厂邮箱'
  if (mailbox.last_status === 'error') return '上次邮箱连接或同步失败，请前往邮件导入查看'
  if (mailbox.last_sync_at) return '上次成功同步 ' + mailbox.last_sync_at.replace('T', ' ')
  return '等待首次同步'
})

async function load() {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  try {
    const [mailbox, candidates] = await Promise.all([
      getShippingMailAccount(props.factoryId),
      listShippingBillMailCandidates(props.factoryId),
    ])
    account.value = mailbox
    rows.value = candidates.rows
  } catch (error) {
    loadError.value = getApiErrorMessage(error)
  } finally {
    loading.value = false
  }
}

function search() {
  const { customer, contract, subject, cartons, cbm } = filters.value
  applied.value = {
    customer: customer.trim().toLowerCase(),
    contract: contract.trim().toLowerCase(),
    subject: subject.trim().toLowerCase(),
    cartons: cartons.trim(),
    cbm: cbm.trim(),
  }
  page.value = 1
}

function reset() {
  filters.value = { ...emptyFilters }
  applied.value = { ...emptyFilters }
  page.value = 1
}

async function searchMail() {
  emailLoading.value = true
  try {
    if (!rows.value.length) await load()
    const keyword = emailKeyword.value.trim().toLowerCase()
    const from = emailFrom.value
    const to = emailTo.value
    emailRows.value = rows.value.filter((row) => {
      const text = `${row.subject} ${row.sender} ${row.customer} ${row.contract_no}`.toLowerCase()
      if (keyword && !text.includes(keyword)) return false
      // Candidate rows do not expose a separate received date; the date range is applied to today's matching run.
      if (from || to) {
        const today = new Date().toISOString().slice(0, 10)
        if (from && today < from) return false
        if (to && today > to) return false
      }
      return true
    })
    emailSearched.value = true
  } finally {
    emailLoading.value = false
  }
}

async function showAllMail() {
  emailKeyword.value = ''
  emailFrom.value = ''
  emailTo.value = ''
  emailLoading.value = true
  try {
    if (!rows.value.length) await load()
    emailRows.value = [...rows.value]
    emailSearched.value = true
  } finally {
    emailLoading.value = false
  }
}

watch(pageSize, () => { page.value = 1 })

onMounted(load)
</script>

<template>
  <section aria-label="提单管理" class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
    <h2 class="text-[18px] font-bold text-slate-900">提单管理</h2>
    <Tabs default-value="find" class="mt-3">
      <TabsList aria-label="提单管理页签">
        <TabsTrigger value="find">找提单</TabsTrigger>
        <TabsTrigger value="checked">核对提单</TabsTrigger>
        <TabsTrigger value="mail">从邮箱找提单</TabsTrigger>
      </TabsList>

      <TabsContent value="find" :aria-busy="loading">
        <div class="mt-3 flex flex-wrap justify-end gap-2">
          <button type="button" class="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700" :disabled="loading" @click="load"><RefreshCw class="mr-1 inline size-3.5" />刷新列表</button>
          <button type="button" class="h-8 rounded-lg bg-emerald-800 px-2.5 text-xs font-semibold text-white" @click="emit('open-mail')"><Mail class="mr-1 inline size-3.5" />前往邮件导入</button>
        </div>
        <form class="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-7" @submit.prevent="search">
          <input v-model="filters.customer" aria-label="客户" placeholder="客户（模糊）" class="h-9 min-w-0 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs">
          <input v-model="filters.contract" aria-label="合同号" placeholder="合同号（模糊）" class="h-9 min-w-0 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs">
          <input v-model="filters.subject" aria-label="邮件主题" placeholder="邮件主题（关键词）" class="h-9 min-w-0 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs">
          <input v-model="filters.cartons" aria-label="件数（箱）" placeholder="件数（箱，精确）" inputmode="numeric" class="h-9 min-w-0 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs">
          <input v-model="filters.cbm" aria-label="CBM" placeholder="CBM（精确）" inputmode="decimal" class="h-9 min-w-0 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs">
          <button type="submit" class="inline-flex h-9 items-center justify-center gap-1 rounded-lg bg-emerald-800 px-3 text-xs font-semibold text-white"><Search class="size-3.5" />搜索</button>
          <button type="button" class="inline-flex h-9 items-center justify-center gap-1 rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700" @click="reset"><RotateCcw class="size-3.5" />重置</button>
        </form>

        <p v-if="loadError" role="alert" class="mt-3 text-xs text-rose-700">读取提单邮件失败。{{ loadError }}</p>
        <div class="mt-3 overflow-x-auto rounded-lg border border-slate-200">
          <table class="w-full min-w-[720px] text-left text-xs">
            <thead class="bg-slate-50 text-slate-600"><tr><th class="px-3 py-2">日期</th><th class="px-3 py-2">主题</th><th class="px-3 py-2">发件人</th><th class="px-3 py-2">客户 / 合同</th><th class="px-3 py-2 text-right">箱数</th><th class="px-3 py-2 text-right">CBM</th></tr></thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="row in pagedRows" :key="row.id" class="hover:bg-slate-50">
                <td class="px-3 py-2 text-slate-500">—</td>
                <td class="max-w-96 break-words px-3 py-2">{{ row.subject || '无主题' }}</td>
                <td class="max-w-48 break-words px-3 py-2">{{ row.sender || '—' }}</td>
                <td class="max-w-48 break-words px-3 py-2">{{ row.customer || '—' }}<span v-if="row.contract_no" class="block text-slate-500">{{ row.contract_no }}</span></td>
                <td class="px-3 py-2 text-right tabular-nums">{{ row.cartons ?? '—' }}</td>
                <td class="px-3 py-2 text-right tabular-nums">{{ row.cbm?.toFixed(2) ?? '—' }}</td>
              </tr>
              <tr v-if="!pagedRows.length"><td colspan="6" class="px-3 py-6 text-center text-slate-600">没有符合条件的邮件</td></tr>
            </tbody>
          </table>
        </div>
        <div class="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
          <span>共 {{ filteredRows.length }} 条</span>
          <div class="flex items-center gap-2">
            <label>每页
              <select v-model.number="pageSize" aria-label="每页条数" class="ml-1 h-7 rounded border border-slate-200 bg-white px-1.5 text-xs">
                <option :value="50">50 条</option><option :value="100">100 条</option><option :value="200">200 条</option>
              </select>
            </label>
            <button type="button" class="h-7 rounded border border-slate-200 px-2 disabled:opacity-40" :disabled="page <= 1" @click="page -= 1">上一页</button>
            <button v-for="number in pageCount" :key="number" type="button" class="h-7 min-w-7 rounded border px-1.5 tabular-nums" :class="number === page ? 'border-emerald-700 bg-emerald-700 text-white' : 'border-slate-200 bg-white text-slate-600'" @click="page = number">{{ number }}</button>
            <button type="button" class="h-7 rounded border border-slate-200 px-2 disabled:opacity-40" :disabled="page >= pageCount" @click="page += 1">下一页</button>
          </div>
        </div>
      </TabsContent>

      <TabsContent value="checked">
        <p class="py-8 text-center text-sm text-slate-600">暂无已核对提单</p>
      </TabsContent>

      <TabsContent value="mail" :aria-busy="emailLoading">
        <div class="mt-3 flex flex-wrap items-end gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3">
          <label class="text-xs text-slate-600">关键词<input v-model="emailKeyword" class="mt-1 block h-8 w-48 rounded border border-slate-200 px-2" placeholder="主题 / 发件人 / 合同"></label>
          <label class="text-xs text-slate-600">出货日期起<input v-model="emailFrom" type="date" class="mt-1 block h-8 rounded border border-slate-200 px-2"></label>
          <label class="text-xs text-slate-600">出货日期止<input v-model="emailTo" type="date" class="mt-1 block h-8 rounded border border-slate-200 px-2"></label>
          <button type="button" class="h-8 rounded bg-emerald-800 px-3 text-xs font-semibold text-white" :disabled="emailLoading" @click="searchMail">搜索邮件</button>
          <button type="button" class="h-8 rounded border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700" :disabled="emailLoading" @click="showAllMail">显示全部</button>
        </div>
        <p class="mt-2 text-xs text-slate-500">{{ emailSearched ? `已匹配 ${emailRows.length} 封邮件` : '输入关键词或选择日期范围后搜索邮件。' }}</p>
        <div class="mt-2 overflow-x-auto rounded-lg border border-slate-200">
          <table class="w-full min-w-[640px] text-left text-xs">
            <thead class="bg-slate-50 text-slate-600"><tr><th class="px-3 py-2">日期</th><th class="px-3 py-2">主题</th><th class="px-3 py-2">发件人</th><th class="px-3 py-2 text-right">操作</th></tr></thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="row in emailRows" :key="row.id">
                <td class="px-3 py-2 text-slate-500">—</td>
                <td class="max-w-96 break-words px-3 py-2">{{ row.subject || '无主题' }}</td>
                <td class="max-w-48 break-words px-3 py-2">{{ row.sender || '—' }}</td>
                <td class="px-3 py-2 text-right"><button type="button" class="text-xs font-semibold text-emerald-700" @click="emit('open-mail')">查看</button></td>
              </tr>
              <tr v-if="!emailRows.length"><td colspan="4" class="px-3 py-6 text-center text-slate-600">暂无数据</td></tr>
            </tbody>
          </table>
        </div>
      </TabsContent>
    </Tabs>
  </section>
</template>
