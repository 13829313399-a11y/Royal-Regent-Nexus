<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { processes, subcontractApi, warehouseDay, type Process, type SubWorkspace, type Output } from '@/api/fabricSubcontract'
import { getApiErrorMessage } from '@/lib/http'
import { warehouseRequestId } from './requestIdentity'
import { applicableQuotes, choiceReady, newChoice, priceSelection } from './fabricSubcontractPrices'
import FabricSubcontractPriceChoice from './FabricSubcontractPriceChoice.vue'

const props = defineProps<{ data: SubWorkspace; locked: boolean }>()
const emit = defineEmits<{ save: [path: string, body: Record<string, unknown>]; cancel: []; refresh: [] }>()
const process = ref<Process>('捆条'), processorId = ref('')
const businessDate = ref(warehouseDay()), due = ref(''), source = ref(''), fkbNo = ref(''), previous = ref('')
const engineering = computed(() => process.value === '电绣' || process.value === '丝印')
const factories = computed(() => props.data.processors.filter(p => p.active && p.processes.includes(process.value)))
const materials = computed(() => props.data.materials.filter(material => process.value !== '捆条' || material.unit === '码'))
const requirements = reactive([{ id: '', quantity: '' }])
let nextLine = 0
const product = () => ({ key: nextLine++, id:'', quantity:'', article_no:'', specification:'', choice:newChoice() })
const outputs = reactive([product()])
const amountPattern = '(?:0|[1-9][0-9]{0,11})(?:[.][0-9]{1,6})?'
const units = computed(() => new Map(materials.value.map(m => [m.id, m.unit])))
function complete(lines: typeof requirements) {
  return lines.length > 0 && lines.length <= 100 && lines.every(line => units.value.has(line.id)
    && new RegExp('^' + amountPattern + '$').test(line.quantity) && Number(line.quantity) > 0)
}
const duplicate = computed(() => {
  const articles = new Map<string, Set<string>>()
  for (const row of outputs) {
    if (!row.id) continue
    const entered = articles.get(row.id) ?? new Set<string>()
    const article = row.article_no.toLowerCase()
    if (entered.size && (!article || entered.has('') || entered.has(article))) return true
    entered.add(article)
    articles.set(row.id, entered)
  }
  return false
})
const demandReady = computed(() => complete(outputs) && !duplicate.value)
const matches = computed(() => outputs.map(row => applicableQuotes(props.data.quotes, processorId.value,
  process.value, businessDate.value, materials.value.find(m => m.id === row.id), row.specification)))
const priced = computed(() => matches.value.some(rows => rows.length > 0))
const ready = computed(() => !engineering.value && !!source.value && !!businessDate.value
  && !!due.value && due.value >= businessDate.value && factories.value.some(p => p.id === processorId.value)
  && demandReady.value && complete(requirements)
  && new Set(requirements.map(line => line.id)).size === requirements.length
  && outputs.every((line,i) => choiceReady(matches.value[i]!, line.choice)))
watch(process, () => {
  processorId.value = ''
  for (const line of [...outputs, ...requirements]) {
    if (!units.value.has(line.id)) line.id = ''
  }
})
function snapshot(line: { id:string; quantity:string }) {
  return { id:line.id, quantity:line.quantity, revision:materials.value.find(m => m.id === line.id)?.revision }
}
const body = computed(() => ({
  fee_version:1, process:process.value, processor_id:processorId.value, business_date:businessDate.value,
  due_date:due.value, source_no:source.value, ...(fkbNo.value ? { fkb_no:fkbNo.value } : {}),
  previous_order_id:previous.value || null, inputs:[],
  outputs:outputs.map((line,i) => ({
    ...snapshot(line), ...(line.article_no ? {article_no:line.article_no} : {}),
    ...(line.specification ? {specification:line.specification} : {}),
    ...priceSelection(matches.value[i]!, line.choice),
  })), requirements:requirements.map(snapshot),
}))
const preview = ref<Output[]>([]), failure = ref(''), attempt = ref(0)
const waiting = computed(() => ready.value && priced.value && !preview.value.length)
watch([body, ready, priced, () => props.data.revision, attempt], ([payload, complete, hasQuote, revision], _, onCleanup) => {
  preview.value = []
  failure.value = ''
  if (!complete || !hasQuote) return
  let stale = false
  const task = window.setTimeout(async () => {
    try {
      const result = await subcontractApi.preview({ ...payload, expected_revision:revision, factory_id:'huakang-c', request_id:warehouseRequestId() })
      if (!stale) preview.value = result.outputs
    } catch (error) {
      if (!stale) failure.value = getApiErrorMessage(error)
    }
  }, 300)
  onCleanup(() => { stale = true; window.clearTimeout(task) })
})
function submit() {
  if (!ready.value || props.locked || waiting.value) return
  emit('save', '/orders', body.value)
}
</script>
<template>
  <form class="sub-card sub-paper" aria-label="新建委外单" @submit.prevent="submit">
    <header class="sub-head"><div><h2>新建委外单</h2><small>首个收货仓 · 华康 C 布料仓</small></div><Button type="button" variant="outline" :disabled="locked" @click="emit('cancel')">返回台账</Button></header>
    <fieldset :disabled="locked"><div class="sub-grid paper-meta">
      <label>工程单号<input v-model.trim="source" maxlength="128" placeholder="按工程纸单填写" required /></label>
      <label>FKB 全号（选填）<input v-model.trim="fkbNo" maxlength="128" placeholder="按原单填写完整编号" /></label>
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
      <header><h3>1　加工需求</h3><Button type="button" size="sm" variant="outline" :disabled="outputs.length >= 100" @click="outputs.push(product())">添加产物</Button></header>
      <div v-for="(line, i) in outputs" :key="line.key" class="product-line">
        <div class="paper-row">
        <label>加工产物<select v-model="line.id" required><option value="">选择工程单上的加工产物</option><option v-for="m in materials" :key="m.id" :value="m.id">{{ m.item_code }} · {{ m.item_name }}（{{ m.unit }}）</option></select></label>
        <label>应回数量{{ line.id ? '（'+units.get(line.id)+'）' : '' }}<input v-model="line.quantity" inputmode="decimal" :pattern="amountPattern" required /></label>
        <Button v-if="outputs.length > 1" type="button" variant="ghost" @click="outputs.splice(i,1)">移除</Button>
        </div>
        <div v-if="line.id" class="sub-grid">
          <label>货号<input v-model.trim="line.article_no" maxlength="128" placeholder="同料不同货号分行填" /></label>
          <label>加工规格<input v-model.trim="line.specification" maxlength="255" placeholder="按报价约定填写" /></label>
        </div>
        <div v-if="line.id && processorId" class="product-price">
          <FabricSubcontractPriceChoice v-model="line.choice" :rows="matches[i]!" />
          <strong v-if="preview[i]?.estimated_amount != null">预计 {{ preview[i]!.estimated_amount }} 元</strong>
        </div>
      </div>
      <p v-if="duplicate" class="sub-error" role="alert">同料号请逐行填写不同货号，相同货号请合并数量。</p>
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
    <p v-if="failure" class="sub-error" role="alert">
      {{ failure }} <Button type="button" variant="outline" size="sm" @click="emit('refresh'); attempt++">刷新重算</Button>
    </p>
    <p v-else-if="waiting" class="sub-note" role="status">正在核对下单日报价并试算金额…</p>
    <div v-else-if="preview.length" class="estimate" role="status">
      <strong>预计加工费</strong>
      <span v-for="(line,i) in preview" :key="i">
        {{ line.article_no || line.item_code }}　{{ line.estimated_amount != null ? line.estimated_amount+' 元' : '待核价' }}
      </span>
    </div>
    <footer><span>请核对工程纸单。开单后料号和数量锁定，发料时再选库存卷。</span>
      <Button type="submit" :disabled="!ready || waiting">确认开单</Button></footer>
    </fieldset>
  </form>
</template>

<style scoped>
.product-line { display: grid; gap: .7rem; margin-top: .75rem; padding-block: .75rem; border-top: 1px solid var(--border); }
.product-line .paper-row { margin-top: 0; }
.product-price, .estimate { display: flex; flex-wrap: wrap; gap: .8rem; padding: .75rem; background: var(--muted); border-radius: .55rem; align-items: center; }
.product-price > :first-child { flex: 1 1 20rem; }
.product-price > strong, .estimate { font-variant-numeric: tabular-nums; }
.estimate { margin-top: 1rem; overflow-wrap: anywhere; font-size: .9rem; }
</style>
