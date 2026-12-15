<script setup lang="ts">
import CartonFilterBar from '@/components/CartonFilterBar.vue'
import { GitBranch } from '@lucide/vue'
import type { AuditTabModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: AuditTabModel }>()
const {
  auditDateFrom, auditDateTo, auditSort, hasAuditFilters, clearAuditFilters, auditTotal,
  visibleAuditRecords, auditLoading, loadAuditPage, auditActorFilter, auditActorOptions,
  auditEventFilter, auditEventOptions, auditEventLabel, auditEntityLabel, expandAudit,
  auditDetailBusy, auditDetailErrors, auditDetails, auditDetailSummary, auditError, auditPage,
} = props.model
</script>

<template>
  <section class="space-y-4">
    <div class="rounded-xl border border-violet-200 bg-violet-50 p-4"><div class="flex items-center gap-2 font-bold text-violet-950"><GitBranch class="size-4" />统一操作日志</div><p class="mt-1 text-[11px] leading-5 text-violet-800">发送供应商、追加、退单、修改、收料和出入库均写入同一份不可变日志，统一记录时间、操作人、操作、业务对象和关键变更。</p></div>
    <CartonFilterBar label="操作日志筛选" :active-more="[auditDateFrom, auditDateTo, auditSort !== 'DESC']">
      <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">操作人</span><select v-model="auditActorFilter" aria-label="操作日志操作人" class="h-9 min-w-36 rounded-lg border border-slate-200 bg-white px-3 text-[11px]"><option value="ALL">全部操作人</option><option v-for="actor in auditActorOptions" :key="actor.id" :value="actor.id">{{ actor.name }}</option></select></label>
      <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">操作</span><select v-model="auditEventFilter" aria-label="操作日志操作" class="h-9 min-w-36 rounded-lg border border-slate-200 bg-white px-3 text-[11px]"><option value="ALL">全部操作</option><option v-for="eventType in auditEventOptions" :key="eventType" :value="eventType">{{ auditEventLabel(eventType) }}</option></select></label>
      <template #more>
        <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">开始日期</span><input v-model="auditDateFrom" aria-label="操作日志开始日期" type="date" class="h-9 rounded-lg border border-slate-200 px-3 text-[11px]"></label>
        <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">结束日期</span><input v-model="auditDateTo" aria-label="操作日志结束日期" type="date" class="h-9 rounded-lg border border-slate-200 px-3 text-[11px]"></label>
        <label >排序<select v-model="auditSort" aria-label="操作日志排序" class="h-9 rounded-lg border px-3 text-xs"><option value="DESC">最新操作优先</option><option value="ASC">最早操作优先</option></select></label>
      </template>
      <template #actions>
        <button type="button" aria-label="清空筛选" :disabled="!hasAuditFilters" @click="clearAuditFilters">清空筛选</button>
      </template>
      <template #toolbar>
        <span class="mr-auto rounded-lg bg-slate-100 px-3 py-2 text-[11px] font-bold text-slate-600">共 {{ auditTotal }} 条（本页 {{ visibleAuditRecords.length }} 条）</span>
        <button type="button" :disabled="auditLoading" @click="loadAuditPage">刷新日志</button>
      </template>
    </CartonFilterBar>
    <div class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"><div class="overflow-x-auto carton-table-wrap"><table class="min-w-[1120px] w-full text-left carton-table-fit"><thead class="bg-slate-50 text-[10px] font-bold text-slate-500"><tr><th class="px-4 py-3">时间</th><th class="px-4 py-3">操作人</th><th class="px-4 py-3">操作</th><th class="px-4 py-3">业务对象</th><th class="px-4 py-3">变更内容</th></tr></thead><tbody class="divide-y divide-slate-100"><tr v-for="row in visibleAuditRecords" :key="row.id" class="hover:bg-slate-50/80"><td data-label="时间" class="px-4 py-3"><div class="font-semibold">{{ row.created_at.replace('T', ' ').slice(0, 16) }}</div><div class="mt-0.5 font-mono text-[9px] text-slate-400">#{{ row.sequence }}</div></td><td data-label="操作人" class="px-4 py-3"><div class="font-semibold">{{ row.actor_name || row.actor_user_id }}</div><div class="mt-0.5 font-mono text-[9px] text-slate-400">{{ row.actor_user_id }}</div></td><td data-label="操作" class="px-4 py-3"><span class="rounded-full bg-violet-50 px-2 py-1 text-[10px] font-bold text-violet-700 ring-1 ring-inset ring-violet-200">{{ auditEventLabel(row.event_type) }}</span></td><td data-label="业务对象" class="px-4 py-3"><div class="font-semibold">{{ auditEntityLabel(row) }}</div><div class="text-[9px] text-slate-400">{{ row.entity_type }} · {{ row.entity_id }}</div></td><td data-label="变更内容" class="max-w-[480px] px-4 py-3 text-[11px] leading-5 text-slate-600"><details @toggle="expandAudit(row, $event)"><summary class="cursor-pointer font-semibold text-teal-700">查看变更内容</summary><p v-if="auditDetailBusy[row.id]" class="mt-2">正在读取…</p><p v-else-if="auditDetailErrors[row.id]" role="alert" class="mt-2 text-red-700">{{ auditDetailErrors[row.id] }}；收起后可重新展开重试。</p><p v-else-if="auditDetails[row.id]" class="mt-2 whitespace-pre-wrap">{{ auditDetailSummary(auditDetails[row.id]!.detail) }}</p></details></td></tr><tr v-if="!visibleAuditRecords.length"><td colspan="5" class="px-4 py-12 text-center text-slate-400">没有符合当前筛选条件的操作日志</td></tr></tbody></table></div></div>
    <p v-if="auditError" role="alert" class="rounded-lg bg-red-50 p-3 text-xs text-red-700">{{ auditError }}</p><p v-if="auditLoading" class="text-xs text-slate-500">正在查询操作日志…</p><div class="flex items-center justify-end gap-3 text-xs"><button type="button" :disabled="auditLoading || auditPage <= 1" class="rounded-lg border px-3 py-2 disabled:opacity-40" @click="auditPage--">上一页</button><span>第 {{ auditPage }} / {{ Math.max(1, Math.ceil(auditTotal / 50)) }} 页</span><button type="button" :disabled="auditLoading || auditPage * 50 >= auditTotal" class="rounded-lg border px-3 py-2 disabled:opacity-40" @click="auditPage++">下一页</button></div>
  </section>
</template>
