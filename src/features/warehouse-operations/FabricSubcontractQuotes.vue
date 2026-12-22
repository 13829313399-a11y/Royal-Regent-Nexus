<script setup lang="ts">
import { computed, reactive, ref, watch, useId } from 'vue'
import { Button } from '@/components/ui/button'
import { warehouseDay, type Processor, type Quote, type SubWorkspace } from '@/api/fabricSubcontract'
import { pricePattern } from './fabricSubcontractPrices'

const props = defineProps<{ processor: Processor; data: SubWorkspace; locked: boolean }>()
const emit = defineEmits<{ save: [path: string, body: Record<string, unknown>]; cancel: [] }>()
const processes = computed(() => props.processor.processes.filter(p => p === '捆条' || p === '贴合'))
const editing = ref(false), query = ref(''), listId = useId()
const catalog = computed(() => (props.data.quotes ?? []).filter(row => row.processor_id === props.processor.id))
const filtered = computed(() => catalog.value.filter(row =>
  [row.process, row.item_code, row.specification, row.basis].join(' ').toLowerCase().includes(query.value.toLowerCase()))
  .sort((a,b) => b.effective_date.localeCompare(a.effective_date)))
const canAdd = computed(() => props.data.can_manage && props.processor.active && processes.value.length > 0)
const draft = reactive({ process:'', item_code:'', specification:'', unit:'码', unit_price:'', minimum:'', effective_date:'', basis:'' })
const previous = ref<Quote>()
const submitted = ref(false)
function begin(old?: Quote) {
  previous.value = old
  Object.assign(draft, { process:old?.process ?? processes.value[0], item_code:old?.item_code ?? '',
    specification:old?.specification ?? '', unit:old?.unit ?? '码', unit_price:'', minimum:old?.minimum ?? '',
    effective_date:warehouseDay(), basis:'' })
  editing.value = true
}
function save() {
  if (!canAdd.value || props.locked || !(draft.item_code || draft.specification)) return
  submitted.value = true
  emit('save','/quotes',{ processor_id:props.processor.id, ...draft })
}
watch(() => props.locked, locked => {
  if (locked || !submitted.value) return
  submitted.value = false
  const exists = catalog.value.some(q => q.process === draft.process && q.item_code === draft.item_code &&
    q.specification === draft.specification && q.effective_date === draft.effective_date && q.unit === draft.unit &&
    q.unit_price === draft.unit_price && q.minimum === draft.minimum && q.basis === draft.basis)
  if (exists) { editing.value = false; query.value = '' }
})
</script>

<template>
  <section aria-label="加工报价表">
    <header class="sub-head">
      <div><small>{{ processor.code }} · {{ processor.name }}</small><h2>加工报价表</h2></div>
      <div class="sub-print-actions">
        <Button variant="outline" :disabled="locked || editing" @click="emit('cancel')">返回加工厂</Button>
        <Button v-if="canAdd && !editing" :disabled="locked" @click="begin()">新增报价</Button>
      </div>
    </header>
    <form v-if="editing && canAdd" class="sub-card" @submit.prevent="save">
      <fieldset :disabled="locked">
        <header class="sub-head">
          <div><h3>{{ previous ? '正式调价' : '新增报价' }}</h3>
            <small v-if="previous">原含税价 {{ previous.unit_price }} 元/{{ previous.unit }} · {{ previous.effective_date }} 生效。调价保留历史版本。</small>
            <small v-else>填写产物料号或规格。两项都填时，开单须同时匹配。</small>
          </div>
          <Button type="button" variant="ghost" @click="editing=false">取消</Button>
        </header>
        <div class="sub-grid">
          <label>适用工艺<select v-model="draft.process" :disabled="!!previous" required>
            <option v-for="p in processes" :key="p">{{ p }}</option></select></label>
          <label>产物料号<input v-model.trim="draft.item_code" :readonly="!!previous" :list="listId" maxlength="128" :required="!draft.specification" /></label>
          <datalist :id="listId"><option v-for="m in data.materials" :key="m.id" :value="m.item_code">{{ m.item_name }} · {{ m.unit }}</option></datalist>
          <label>适用规格<input v-model.trim="draft.specification" :readonly="!!previous" maxlength="255" :required="!draft.item_code" /></label>
          <label>生效日期<input v-model="draft.effective_date" type="date" required /></label>
          <label>计价单位<input v-model.trim="draft.unit" :readonly="!!previous" :list="listId+'-units'" maxlength="32" required /></label>
          <datalist :id="listId+'-units'"><option>码</option><option>匹</option><option v-if="draft.process==='贴合'">米</option></datalist>
          <label>含税单价（元）<input v-model.trim="draft.unit_price" inputmode="decimal" :pattern="pricePattern" required /></label>
          <label>最低消费（元）<input v-model.trim="draft.minimum" inputmode="decimal" placeholder="无最低消费填 0" pattern="(?:0|[1-9][0-9]{0,11})(?:[.][0-9]{1,2})?" required /></label>
          <label class="basis">报价依据<input v-model.trim="draft.basis" maxlength="500" placeholder="填写报价单号或约定出处" required /></label>
        </div>
        <footer><Button type="submit" :disabled="!draft.basis || !(draft.item_code || draft.specification)">保存报价</Button></footer>
      </fieldset>
    </form>
    <label class="filter">查询历史报价<input type="search" v-model.trim="query" placeholder="工艺、料号、规格或依据" /></label>
    <div v-if="filtered.length" class="sub-table">
      <table><thead><tr><th>生效日期</th><th>工艺 / 计价单位</th><th>适用料号 / 规格</th>
        <th>含税单价</th><th>最低消费</th><th>报价依据 / 录入人</th><th v-if="canAdd">操作</th>
      </tr></thead>
      <tbody><tr v-for="q in filtered" :key="q.id">
        <td>{{ q.effective_date }}</td><td>{{ q.process }} · {{ q.unit }}</td>
        <td>{{ q.item_code || '按规格' }}<small>{{ q.specification }}</small></td>
        <td><strong>{{ q.unit_price }} 元</strong></td><td>{{ q.minimum }} 元</td>
        <td>{{ q.basis }}<small>{{ q.actor }} · {{ q.recorded_at.slice(0,10) }}</small></td>
        <td v-if="canAdd"><Button v-if="processor.processes.includes(q.process)" size="sm" variant="outline" :disabled="locked || editing" @click="begin(q)">调价</Button></td>
      </tr></tbody></table>
    </div>
    <p v-else class="sub-empty">{{ query ? '没有匹配的报价。' : '尚未登记报价。' }}</p>
  </section>
</template>

<style scoped>
.filter { max-width: 26rem; }
td { max-width: 24rem; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
td:nth-child(1), td:nth-child(2), td:nth-child(4), td:nth-child(5) { white-space: nowrap; }
.basis { grid-column: 1 / -1; }
</style>
