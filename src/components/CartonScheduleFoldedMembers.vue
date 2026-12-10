<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, shallowRef } from 'vue'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import { readFoldedScheduleMembers, schedulePointKey, type FoldedScheduleMember, type SchedulePoint } from '@/features/carton-procurement/scheduleSummary'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string; representative: SchedulePoint; version: string; count: number }>()
const emit = defineEmits<{ source: [point: SchedulePoint] }>()
const members = shallowRef<FoldedScheduleMember[]>([])
const open = ref(false)
const busy = ref(false)
const error = ref('')
const trigger = ref<HTMLButtonElement | null>(null)
let request: AbortController | undefined

async function show() {
  request?.abort()
  const controller = new AbortController()
  request = controller
  open.value = true
  members.value = []
  error.value = ''
  busy.value = true
  try {
    const data = await readFoldedScheduleMembers(props.factoryId, props.representative, props.version, controller.signal)
    if (!controller.signal.aborted) members.value = data
  } catch (cause) {
    if (!controller.signal.aborted) error.value = getApiErrorMessage(cause)
  } finally {
    if (!controller.signal.aborted) busy.value = false
  }
}

function close(restore = true) {
  request?.abort()
  open.value = false
  if (restore) void nextTick(() => trigger.value?.focus())
}

async function showSource(member: FoldedScheduleMember) {
  close()
  await nextTick()
  emit('source', member)
}

onBeforeUnmount(() => request?.abort())
</script>

<template>
  <button ref="trigger" type="button" aria-haspopup="dialog" class="mt-1 rounded-full bg-teal-50 px-2 py-0.5 text-xs font-medium text-teal-800 hover:underline" @click="show">
    折叠 {{ count }} 个旧批次 <span aria-hidden="true">›</span>
  </button>
  <CartonOrderDetailDialog v-if="open" compact title="折叠成员证据" description="逐批核对原表页与行号" close-label="关闭折叠成员" @close="close()">
    <p v-if="busy" role="status" class="text-sm text-slate-600">正在读取旧批次明细…</p>
    <p v-else-if="error" role="alert" class="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{{ error }}</p>
    <ul v-else class="divide-y divide-slate-200 rounded-lg border border-slate-200">
      <li v-for="member in members" :key="schedulePointKey(member)" class="flex flex-wrap items-center justify-between gap-2 p-3">
        <span class="min-w-0 break-all text-sm"><strong>{{ member.filename }}</strong><br>{{ member.created_at }} · {{ member.source_sheet }} · 第 {{ member.source_row }} 行</span>
        <button type="button" class="text-sm font-semibold text-teal-800 hover:underline" @click="showSource(member)">查看原行</button>
      </li>
    </ul>
  </CartonOrderDetailDialog>
</template>
