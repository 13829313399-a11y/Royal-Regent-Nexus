<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { RefreshCw, Trash2 } from '@lucide/vue'
import { deleteScheduleRows, listScheduleImports, type ScheduleImportBatch } from '@/api/shippingMail'
import { getApiErrorMessage } from '@/lib/http'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'

const props = defineProps<{ factoryId: string; factoryLabel: string }>()
const emit = defineEmits<{ deleted: [count: number]; deleting: [value: boolean] }>()
const batches = shallowRef<ScheduleImportBatch[]>([])
const selectedId = ref('')
const current = computed(() => batches.value.find(b => b.id === selectedId.value))
const keyword = ref('')
const selected = ref(new Set<string>())
const page = ref(1)
const pageSize = 40
const loading = ref(false)
const deleting = ref(false)
const error = ref('')
const message = ref('')
const confirmation = shallowRef<{ tokens: string[]; batch: ScheduleImportBatch; all: boolean } | null>(null)
const generation = getAuthenticationGeneration()
let active = true
const isCurrent = () => active && generation === getAuthenticationGeneration()
onBeforeUnmount(() => { active = false })
const filtered = computed(() => {
  const match = keyword.value.trim().toLowerCase()
  return (current.value?.rows ?? []).filter(row => !match ||
    [row.sheet, row.contract, row.code, row.customer, row.po, row.name, row.date].join(' ').toLowerCase().includes(match))
})
const pages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize)))
const visible = computed(() => filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const eligible = computed(() => filtered.value.filter(r => !r.protected))
const protectedCount = computed(() => current.value?.rows.filter(row => row.protected).length ?? 0)
const allSelected = computed(() => !!eligible.value.length && selected.value.size === eligible.value.length)

watch([keyword, selectedId], () => {
  page.value = 1
  selected.value = new Set()
  confirmation.value = null
}, { flush: 'sync' })

async function load() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  confirmation.value = null
  selected.value = new Set()
  page.value = 1
  try {
    const data = await listScheduleImports(props.factoryId)
    if (!isCurrent()) return
    batches.value = data
    if (!current.value) {
      selectedId.value = data[0]?.id ?? ''
      keyword.value = ''
    }
  } catch (err) {
    if (isCurrent()) {
      batches.value = []
      error.value = '读取失败，请刷新重试。' + getApiErrorMessage(err)
    }
  } finally {
    loading.value = false
  }
}
onMounted(load)

function confirmSelection(all: boolean) {
  const batch = current.value
  if (!batch || loading.value || deleting.value) return
  const tokens = all ? batch.rows.filter(r => !r.protected).map(r => r.token) : [...selected.value]
  if (tokens.length) confirmation.value = { tokens, batch, all }
}

async function remove() {
  const choice = confirmation.value
  if (!choice || deleting.value || !isCurrent()) return
  deleting.value = true
  emit('deleting', true)
  error.value = message.value = ''
  try {
    const result = await deleteScheduleRows(props.factoryId, choice.batch.id, choice.tokens)
    if (!isCurrent()) return
    message.value = '已删除 ' + result.deleted + ' 条排期明细。'
    emit('deleted', result.deleted)
    await load()
  } catch (err) {
    if (isCurrent()) {
      confirmation.value = null
      error.value = getApiErrorMessage(err) + ' 请刷新核对后再操作。'
    }
  } finally {
    deleting.value = false
    if (active) emit('deleting', false)
  }
}
</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col text-xs text-slate-700">
    <div class="flex flex-wrap items-end gap-2 px-5 py-3">
      <label class="grid min-w-0 flex-[2_1_280px] gap-1 font-medium">文件批次
        <select v-model="selectedId" :disabled="loading || !!confirmation || !batches.length" class="h-9 w-full min-w-0 rounded-lg border border-slate-300 bg-white px-2" @change="keyword = ''">
          <option v-for="batch in batches" :key="batch.id" :value="batch.id">{{ batch.at.replace('T', ' ') }} · {{ batch.filename }}（{{ batch.rows.length }} 条）</option>
        </select>
      </label>
      <input v-model="keyword" :disabled="!!confirmation || loading" type="search" aria-label="筛选批次内的排期" placeholder="合同号、备案号、客户或 PO" class="h-9 min-w-0 flex-[1_1_190px] rounded-lg border border-slate-300 px-2">
      <button type="button" class="inline-flex h-9 items-center gap-1 rounded-lg border border-slate-300 px-3" :disabled="loading || !!confirmation" @click="load">
        <RefreshCw class="size-3.5" />刷新
      </button>
    </div>
    <p v-if="error" class="px-5 pb-2 text-rose-800" role="alert">{{ error }}</p>
    <p v-if="message" class="px-5 pb-2 text-emerald-800" role="status">{{ message }}</p>
    <p v-if="loading" class="p-8 text-center" role="status">正在读取本厂文件批次…</p>
    <template v-else-if="current">
      <div class="flex flex-wrap items-center justify-between gap-2 px-5 pb-3 leading-5">
        <p v-if="current.id.startsWith('legacy-')" class="text-amber-900">旧记录按创建日期归类，无法还原原文件。请核对后勾选明细。</p>
        <p v-else>每行归入最后新增或修改它的文件。重复导入且内容未变的明细留在原批次。</p>
        <span class="font-semibold">{{ filtered.length }} 条匹配 · 本批受保护 {{ protectedCount }} 条</span>
      </div>
      <div class="min-h-0 flex-1 overflow-auto border-y border-slate-200">
        <table class="w-full min-w-[770px] text-left leading-5">
          <thead class="sticky top-0 bg-emerald-50 text-emerald-950">
            <tr>
              <th class="w-10 text-center"><input type="checkbox" aria-label="选中所有匹配的可删明细" :checked="allSelected"
                :indeterminate="selected.size > 0 && !allSelected" :disabled="!!confirmation || !eligible.length"
                @change="selected = allSelected ? new Set() : new Set(eligible.map(r => r.token))"></th>
              <th>工作表 / 行</th><th>合同号 / 备案号</th><th>客户 / PO</th><th>产品名称</th><th>数量</th><th>走货期</th><th>状态</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="r in visible" :key="r.token" :class="selected.has(r.token) ? 'bg-emerald-50/60' : 'hover:bg-slate-50'">
              <td class="text-center"><input v-model="selected" type="checkbox" :value="r.token" :disabled="!!r.protected || !!confirmation"
                :aria-label="'选择 ' + r.contract + ' ' + r.code + ' ' + (r.row || '')"></td>
              <td class="max-w-28 break-words">{{ r.sheet || '—' }} {{ r.row }}</td>
              <td class="max-w-44 break-all font-medium">{{ r.contract }}<div class="font-normal text-slate-600">{{ r.code }}</div></td>
              <td class="max-w-36 break-all">{{ r.customer || '—' }}<div class="text-slate-600">{{ r.po || '—' }}</div></td>
              <td class="max-w-44 break-words">{{ r.name || '—' }}</td>
              <td class="tabular-nums">{{ r.quantity ?? '—' }}</td><td>{{ r.date || '待定' }}</td>
              <td :class="r.protected ? 'text-amber-800' : 'text-emerald-800'">{{ r.protected || '可删除' }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!visible.length" class="p-6 text-center">本批次没有匹配的明细</p>
      </div>
      <div v-if="confirmation" role="alert" class="flex flex-wrap items-center gap-2 bg-rose-50 px-5 py-3 text-rose-900">
        <p class="min-w-0 flex-[1_1_350px] break-words leading-5">
          确认从{{ factoryLabel }}删除「{{ confirmation.batch.filename }}」（{{ confirmation.batch.at.replace('T', ' ') }}）{{ confirmation.all ? '整批可删' : '已选' }}的
          <b>{{ confirmation.tokens.length }} 条</b>排期？删除后无法撤销，受保护的排期和映射保留。
        </p>
        <button type="button" class="h-8 rounded-lg border border-rose-300 px-3" :disabled="deleting" @click="confirmation = null">取消</button>
        <button type="button" class="h-8 rounded-lg bg-rose-700 px-3 font-semibold text-white" :disabled="deleting" @click="remove">{{ deleting ? '删除中…' : '确认删除' }}</button>
      </div>
      <div v-else class="flex flex-wrap items-center gap-3 px-5 py-3 tabular-nums">
        <button type="button" :disabled="page <= 1" @click="page--">上一页</button>
        {{ page }} / {{ pages }}
        <button type="button" :disabled="page >= pages" @click="page++">下一页</button>
        <span v-if="pages > 1" class="text-slate-600">全选包括所有页中匹配的可删明细</span>
        <span class="ml-auto font-medium">已选 {{ selected.size }} 条</span>
        <button v-if="!current.id.startsWith('legacy-') && !keyword.trim()" type="button" class="h-8 rounded-lg border border-rose-200 px-3 font-semibold text-rose-800"
          :disabled="!eligible.length" @click="confirmSelection(true)">删除整批</button>
        <button type="button" class="inline-flex h-8 items-center gap-1 rounded-lg bg-rose-700 px-3 font-semibold text-white"
          :disabled="!selected.size" @click="confirmSelection(false)"><Trash2 class="size-3.5" />删除所选</button>
      </div>
    </template>
    <p v-else-if="!error" class="p-10 text-center text-slate-600">当前厂区暂无 Excel 导入明细。邮件和厂区总排期不在此列。</p>
  </div>
</template>

<style scoped>
th, td { padding: 6px 8px; }
button:disabled, select:disabled { opacity: .5; }
input[type=checkbox] { accent-color: #047857; }
</style>
