<script setup lang="ts">
import { ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { errorMessage } from './api'
import { orderHistoryTime } from './orderDisplay'
import { reportingApi, reportLabels, type ProductionInput } from './reportingApi'

const props = defineProps<{ lineId:string; version:number }>()
const page = ref(1)
const history = ref<Awaited<ReturnType<typeof reportingApi.corrections>>>()
const error = ref('')
const retry = ref(0)
watch(() => [props.lineId, props.version], () => { page.value = 1 })
watch(() => [props.lineId, props.version, page.value, retry.value], async (_, __, onCleanup) => {
  let active = true
  onCleanup(() => { active = false })
  history.value = undefined
  error.value = ''
  try {
    const result = await reportingApi.corrections(props.lineId, props.version, page.value)
    if (active) history.value = result
  } catch (e) {
    if (active) error.value = errorMessage(e)
  }
}, { immediate:true })

function figures(entry:ProductionInput) {
  if (entry.kind==='daily' && entry.mode==='parts') {
    return entry.parts.map(p=>p.code+' · 合格 '+p.good+' / 不良 '+p.rejected+' / 报废 '+p.scrap+' 片').join('，')
  }
  return entry.sets+' 套 · 不良 '+entry.rejected+' · 报废 '+entry.scrap
}
</script>
<template>
  <section class="corrections" aria-label="更正记录">
    <div v-if="error" role="alert">{{error}} <Button variant="outline" @click="retry++">重试</Button></div>
    <p v-else-if="!history" role="status">正在读取更正记录…</p>
    <p v-else-if="!history.total" class="cutting-no-records">暂无更正记录。</p>
    <template v-else>
      <article v-for="{event,original,original_version,voided} in history.data" :key="event.id">
        <header><strong>{{reportLabels[event.data.entry.kind]}} · {{event.data.context.task_name}}</strong>
          <span v-if="voided">此单已作废</span>
          <span>{{event.actor_id}} · {{orderHistoryTime(event.created_at)}}</span>
        </header>
        <p>更正前 V{{original_version}}　{{original.day}} · {{figures(original)}}</p>
        <p class="after">更正后 V{{event.version}}　{{event.data.entry.day}} · {{figures(event.data.entry)}}</p>
        <p>更正原因　{{event.reason || event.data.entry.exception_reason || '未记录'}}</p>
      </article>
      <nav class="cutting-pagination" aria-label="更正记录分页">
        <span>第 {{page}} 页 · 共 {{history.total}} 条</span>
        <Button variant="outline" :disabled="page<=1" @click="page--">上一页</Button>
        <Button variant="outline" :disabled="page*history.page_size>=history.total" @click="page++">下一页</Button>
      </nav>
    </template>
  </section>
</template>
<style scoped>
.corrections article { padding:14px; border-bottom:1px solid var(--border); overflow-wrap:anywhere; line-height:1.8 }
header { display:flex; align-items:baseline; gap:6px 14px; flex-wrap:wrap; margin-bottom:6px }
header span { color:var(--muted-foreground); font-size:13px }
header span:last-child { margin-left:auto }
.after { color:var(--primary); font-weight:600 }
nav span { margin-right:auto }
</style>
