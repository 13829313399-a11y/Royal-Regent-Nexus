<script setup lang="ts">
import { computed, ref } from 'vue'
import { Download } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { subcontractApi, warehouseDay, type Processor } from '@/api/fabricSubcontract'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ processors: Processor[] }>()
const busy = ref(false), error = ref(''), processor = ref('')
const mode = ref<'month' | 'range'>('month'), month = ref(warehouseDay().slice(0, 7)), start = ref(''), end = ref('')
const valid = computed(() => mode.value === 'month' ? !!month.value : !!start.value && !!end.value && end.value >= start.value)
async function download() {
  if (!valid.value || busy.value) return
  error.value = ''; busy.value = true
  try {
    const dates = mode.value === 'month' ? { month: month.value } : { date_from: start.value, date_to: end.value }
    const blob = await subcontractApi.export({ processor_id: processor.value, ...dates })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = '加工厂月份收发数量汇总表-' + (month.value || start.value) + '.xlsx'
    anchor.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (failure) {
    error.value = getApiErrorMessage(failure)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <details class="sub-report">
    <summary aria-label="导出加工厂收发数量" title="导出加工厂收发数量">
      <Download :size="16" aria-hidden="true" />
      <span class="report-compact">导出收发量</span><span class="report-full">导出加工厂收发数量</span>
    </summary>
    <form @submit.prevent="download">
      <div class="sub-grid">
        <label>加工厂<select v-model="processor" aria-label="导出加工厂"><option value="">全部加工厂</option>
          <option v-for="item in props.processors" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select></label>
        <label>导出期间<select v-model="mode" aria-label="导出期间"><option value="month">按月份</option><option value="range">按业务日期</option></select></label>
        <label v-if="mode === 'month'">月份<input v-model="month" type="month" required /></label>
        <template v-else><label>开始业务日期<input v-model="start" type="date" required :max="end || undefined" /></label>
          <label>结束业务日期<input v-model="end" type="date" required :min="start || undefined" /></label></template>
      </div>
      <p v-if="error" role="alert" class="sub-error">{{ error }}</p>
      <Button type="submit" :disabled="busy || !valid">{{ busy ? '正在生成…' : '导出 Excel' }}</Button>
    </form>
  </details>
</template>

<style scoped>
.sub-report{position:relative;border:1px solid var(--border);border-radius:8px;background:var(--card);padding:3px 12px}
.sub-report summary{display:flex;gap:7px;align-items:center;cursor:pointer;font-size:13px;font-weight:600;min-height:28px}
.sub-report form{display:grid;gap:10px;margin-top:12px}.sub-report form > button{justify-self:start}
@media(max-width:640px){.sub-report summary{min-height:36px}.sub-report :is(input,select,button){min-height:44px}}
.sub-report form { position: absolute; z-index: 5; inset: calc(100% + 6px) 0 auto auto; width: min(400px, 84vw); margin: 0; padding: 16px; border: 1px solid var(--border); border-radius: 10px; background: var(--card); box-shadow: 0 6px 20px #17332f18; }
@media (max-width: 960px) { .sub-report[open] { flex-basis: 100%; } .sub-report form { position: static; width: auto; } }
</style>
