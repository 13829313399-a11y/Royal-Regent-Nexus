<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { processes, warehouseDay, type Process, type SubWorkspace } from '@/api/fabricSubcontract'

const props = defineProps<{ data: SubWorkspace; locked: boolean }>()
const emit = defineEmits<{ save: [path: string, body: Record<string, unknown>]; cancel: [] }>()
const process = ref<Process>('捆条'), processorId = ref('')
const businessDate = ref(warehouseDay()), due = ref(''), source = ref(''), previous = ref('')
const engineering = computed(() => process.value === '电绣' || process.value === '丝印')
const factories = computed(() => props.data.processors.filter(p => p.active && p.processes.includes(process.value)))
const materials = computed(() => props.data.materials.filter(material => process.value !== '捆条' || material.unit === '码'))
const requirements = reactive([{ id: '', quantity: '' }])
const outputs = reactive([{ id: '', quantity: '' }])
const amountPattern = '(?:0|[1-9][0-9]{0,11})(?:[.][0-9]{1,6})?'
const units = computed(() => new Map(materials.value.map(m => [m.id, m.unit])))
function complete(lines: typeof outputs) {
  return lines.length > 0 && lines.length <= 100 && lines.every(line => units.value.has(line.id)
    && new RegExp('^' + amountPattern + '$').test(line.quantity) && Number(line.quantity) > 0)
    && new Set(lines.map(line => line.id)).size === lines.length
}
const demandReady = computed(() => complete(outputs))
const ready = computed(() => !engineering.value && !!source.value && !!businessDate.value
  && !!due.value && due.value >= businessDate.value && factories.value.some(p => p.id === processorId.value)
  && demandReady.value && complete(requirements))
watch(process, () => {
  processorId.value = ''
  for (const line of [...outputs, ...requirements]) {
    if (!units.value.has(line.id)) line.id = ''
  }
})
function submit() {
  if (!ready.value || props.locked) return
  const snapshot = (lines: typeof outputs) => lines.map(line => ({
    ...line, revision: materials.value.find(m => m.id === line.id)?.revision,
  }))
  emit('save', '/orders', { process: process.value, processor_id: processorId.value, business_date: businessDate.value,
    due_date: due.value, source_no: source.value, previous_order_id: previous.value || null, inputs: [], outputs: snapshot(outputs), requirements: snapshot(requirements) })
}
</script>
<template>
  <form class="sub-card sub-paper" aria-label="新建委外单" @submit.prevent="submit">
    <header class="sub-head"><div><h2>新建委外单</h2><small>首个收货仓 · 华康 C 布料仓</small></div><Button type="button" variant="outline" :disabled="locked" @click="emit('cancel')">返回台账</Button></header>
    <fieldset :disabled="locked"><div class="sub-grid paper-meta">
      <label>工程单号<input v-model.trim="source" maxlength="128" placeholder="按工程纸单填写" required /></label>
      <label>委外工艺<select v-model="process"><option v-for="p in processes" :key="p">{{ p }}</option></select></label>
      <label v-if="!engineering">加工厂<select v-model="processorId" required><option value="">请选择加工厂</option><option v-for="p in factories" :key="p.id" :value="p.id">{{ p.code }} · {{ p.name }}</option></select></label>
      <label v-else>工程指定加工厂<input value="待工程系统带出" readonly /></label>
      <label>开单日期<input v-model="businessDate" type="date" :max="warehouseDay()" required /></label>
      <label>要求交期<input v-model="due" type="date" :min="businessDate" required /></label>
      <label v-if="data.orders.length">前序委外单（选填）<select v-model="previous"><option value="">无前序单</option><option v-for="o in data.orders" :value="o.id" :key="o.id">{{ o.id }} · {{ o.process }} · {{ o.processor.name }}</option></select></label>
    </div>
    <p v-if="engineering" class="sub-note" role="status">该工艺由工程指定加工厂。待工程资料接入后方可开单。</p>
    <p v-else-if="!factories.length" class="sub-note">请先在「基础资料 → 加工厂」启用适用该工艺的加工厂。</p>
    <section class="paper-group">
      <header><h3>1　加工需求</h3><Button type="button" size="sm" variant="outline" :disabled="outputs.length >= 100" @click="outputs.push({id:'',quantity:''})">添加产物</Button></header>
      <div v-for="(line, i) in outputs" :key="i" class="paper-row">
        <label>加工产物<select v-model="line.id" required><option value="">选择工程单上的加工产物</option><option v-for="m in materials" :key="m.id" :value="m.id" :disabled="outputs.some(r => r !== line && r.id === m.id)">{{ m.item_code }} · {{ m.item_name }}（{{ m.unit }}）</option></select></label>
        <label>应回数量{{ line.id ? '（'+units.get(line.id)+'）' : '' }}<input v-model="line.quantity" inputmode="decimal" :pattern="amountPattern" required /></label>
        <Button v-if="outputs.length > 1" type="button" variant="ghost" @click="outputs.splice(i,1)">移除</Button>
      </div>
    </section>
    <section class="paper-group">
      <header><h3>2　工程用料清单</h3><Button type="button" size="sm" variant="outline" :disabled="!demandReady || requirements.length >= 100" @click="requirements.push({id:'',quantity:''})">添加用料</Button></header>
      <p v-if="!demandReady" class="sub-note">先填写加工产物和应回数量，再按工程单录入用料。</p>
      <template v-else>
        <div v-for="(line, i) in requirements" :key="i" class="paper-row">
          <label>原料<select v-model="line.id" required><option value="">选择工程单指定的原料</option><option v-for="m in materials" :key="m.id" :value="m.id" :disabled="requirements.some(r => r !== line && r.id === m.id)">{{ m.item_code }} · {{ m.item_name }}（{{ m.unit }}）</option></select></label>
          <label>工程用量{{ line.id ? '（'+units.get(line.id)+'）' : '' }}<input v-model="line.quantity" inputmode="decimal" :pattern="amountPattern" required /></label>
          <Button v-if="requirements.length > 1" type="button" variant="ghost" @click="requirements.splice(i,1)">移除</Button>
        </div>
      </template>
    </section>
    <footer><span>请核对工程纸单。开单后料号和数量锁定，发料时再选库存卷。</span>
      <Button type="submit" :disabled="!ready">确认开单</Button></footer>
    </fieldset>
  </form>
</template>
