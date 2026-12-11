<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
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
const truncated = ref(false)
const loading = ref(false)
const loadError = ref('')
const emptyFilters = { customer: '', contract: '', subject: '', cartons: '', cbm: '' }
const filters = ref({ ...emptyFilters })
const applied = ref({ ...emptyFilters })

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
    truncated.value = candidates.truncated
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
}

function reset() {
  filters.value = { ...emptyFilters }
  applied.value = { ...emptyFilters }
}

onMounted(load)
</script>

<template>
  <section aria-label="提单管理" class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
    <h2 class="text-[18px] font-bold text-slate-900">提单管理</h2>
    <Tabs default-value="mail" class="mt-3">
      <TabsList aria-label="提单管理页签">
        <TabsTrigger value="draft">预提单</TabsTrigger>
        <TabsTrigger value="checked">核对提单</TabsTrigger>
        <TabsTrigger value="mail">从邮件识别提单</TabsTrigger>
      </TabsList>

      <TabsContent value="draft">
        <p class="py-8 text-center text-sm text-slate-600">暂无预提单</p>
      </TabsContent>
      <TabsContent value="checked">
        <p class="py-8 text-center text-sm text-slate-600">暂无已核对提单</p>
      </TabsContent>
      <TabsContent value="mail" :aria-busy="loading">
        <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
          <div class="min-w-0">
            <p class="break-all font-semibold text-slate-800">
              {{ account?.username ? '当前同步邮箱 ' + account.username : '船务邮箱' }}
            </p>
            <p v-if="mailboxStatus" class="mt-0.5 text-xs text-slate-600">{{ mailboxStatus }}</p>
          </div>
          <div class="flex flex-wrap gap-2">
            <button type="button" class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 hover:border-teal-400 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-600 disabled:opacity-50" :disabled="loading" @click="load">
              <RefreshCw class="size-3.5" aria-hidden="true" />刷新列表
            </button>
            <button type="button" class="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-800 px-2.5 text-xs font-semibold text-white hover:bg-emerald-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-600" @click="emit('open-mail')">
              <Mail class="size-3.5" aria-hidden="true" />前往邮件导入
            </button>
          </div>
        </div>

        <p v-if="loadError" role="alert" class="mt-3 text-xs text-rose-700">读取提单邮件失败。{{ loadError }}</p>
        <p v-else-if="loading" role="status" class="mt-3 text-xs text-slate-600">正在读取已同步邮件…</p>
        <p v-else-if="!rows.length" role="status" class="py-8 text-center text-sm text-slate-600">暂无已同步的提单候选</p>

        <template v-else>
          <form class="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-7" @submit.prevent="search">
            <input v-model="filters.customer" aria-label="客户" placeholder="客户（模糊）" class="h-9 min-w-0 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs">
            <input v-model="filters.contract" aria-label="合同号" placeholder="合同号（模糊）" class="h-9 min-w-0 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs">
            <input v-model="filters.subject" aria-label="邮件主题" placeholder="邮件主题（关键词）" class="h-9 min-w-0 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs">
            <input v-model="filters.cartons" aria-label="件数（箱）" placeholder="件数（箱）" inputmode="numeric" class="h-9 min-w-0 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs">
            <input v-model="filters.cbm" aria-label="CBM" placeholder="CBM（精确）" inputmode="decimal" class="h-9 min-w-0 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs">
            <button type="submit" class="inline-flex h-9 items-center justify-center gap-1 rounded-lg bg-emerald-800 px-3 text-xs font-semibold text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-600">
              <Search class="size-3.5" aria-hidden="true" />搜索
            </button>
            <button type="button" class="inline-flex h-9 items-center justify-center gap-1 rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-600" @click="reset">
              <RotateCcw class="size-3.5" aria-hidden="true" />重置
            </button>
          </form>

          <div class="mt-3 overflow-x-auto rounded-lg border border-slate-200">
            <table class="w-full min-w-[720px] text-left text-xs">
              <thead class="bg-slate-50 text-slate-600">
                <tr>
                  <th scope="col" class="px-3 py-2">客户</th>
                  <th scope="col" class="px-3 py-2">合同号</th>
                  <th scope="col" class="px-3 py-2">邮件主题</th>
                  <th scope="col" class="whitespace-nowrap px-3 py-2 text-right">件数（箱）</th>
                  <th scope="col" class="px-3 py-2 text-right">CBM</th>
                  <th scope="col" class="px-3 py-2">识别依据</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-100">
                <tr v-for="row in filteredRows" :key="row.id" class="hover:bg-slate-50">
                  <td class="max-w-48 break-words px-3 py-2">{{ row.customer || '—' }}</td>
                  <td class="max-w-48 break-words px-3 py-2">{{ row.contract_no || '—' }}</td>
                  <td class="max-w-96 break-words px-3 py-2">
                    <div>{{ row.subject || '无主题' }}</div>
                    <div v-if="row.sender" class="mt-0.5 text-[11px] text-slate-600">{{ row.sender }}</div>
                  </td>
                  <td class="px-3 py-2 text-right tabular-nums">{{ row.cartons ?? '—' }}</td>
                  <td class="px-3 py-2 text-right tabular-nums">{{ row.cbm?.toFixed(2) ?? '—' }}</td>
                  <td class="max-w-60 break-words px-3 py-2">{{ row.attachment || '邮件主题' }}</td>
                </tr>
                <tr v-if="!filteredRows.length"><td colspan="6" class="px-3 py-6 text-center text-slate-600">没有符合条件的邮件</td></tr>
              </tbody>
            </table>
          </div>
          <p role="status" class="mt-2 text-xs text-slate-600">
            {{ filteredRows.length }} 封候选邮件{{ truncated ? ' · 搜索范围为最近同步的 200 封候选' : '' }}
          </p>
        </template>
      </TabsContent>
    </Tabs>
  </section>
</template>
