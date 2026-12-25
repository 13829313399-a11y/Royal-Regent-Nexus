<script setup lang="ts">
import InternalQuoteTargetInput from './InternalQuoteTargetInput.vue'
import { parseTargetPrice, pendingIndonesiaFreight } from '@/features/internal-quote/priceInputs'
import { Pencil, X } from '@lucide/vue'
import { computed, reactive, ref, watch } from 'vue'
import type { InternalQuoteHeaderUpdateRequest } from '@/api/internalQuote'
import type { InternalQuote, InternalQuoteBusinessOwner } from '@/types/internalQuoteDesk'
import type { QuoteSuggestion } from '@/features/assistant/quotePrefill'

const props = withDefaults(defineProps<{
  open: boolean
  quote: InternalQuote
  businessOwners: InternalQuoteBusinessOwner[]
  customers: string[]
  busy?: boolean
  editable?: boolean
  externalError?: string
  assistantSuggestion?: QuoteSuggestion
}>(), { busy: false, editable: true, externalError: '' })

const emit = defineEmits<{
  close: []
  confirm: [payload: InternalQuoteHeaderUpdateRequest]
}>()

const localError = ref('')
const series = computed(() => (props.quote.documentProductCount ?? props.quote.batchSize ?? 1) > 1)
const unifyCustomer = ref(false)
const suggestionApplied = ref(false)
const suggestionMatches = computed(()=>props.assistantSuggestion?.quoteId===props.quote.id && props.assistantSuggestion.factoryId===props.quote.factoryId && props.assistantSuggestion.headerRevision===props.quote.headerRevision)
const ownerLocked = computed(() => props.quote.moduleVersion === 'v4' && props.quote.sections?.some(
  section => section.isRequired && (section.filledAt || section.revision > 1 || section.status !== 'draft'),
))
const form = reactive({
  region: '' as InternalQuote['regionCode'],
  productName: '', customer: '', quantity: 1, businessOwnerId: '', businessOwnerName: '',
  targetCustomerPrice: '无', targetDate: '', remark: '',
})

watch(() => [props.open, props.quote.headerRevision] as const, ([open]) => {
  if (!open) return
  localError.value = ''
  suggestionApplied.value = false
  unifyCustomer.value = false
  Object.assign(form, {
    productName: props.quote.productName,
    region: props.quote.regionCode,
    customer: props.quote.customer,
    quantity: props.quote.quantity,
    businessOwnerId: props.quote.businessOwnerId,
    businessOwnerName: props.quote.businessOwner,
    targetCustomerPrice: props.quote.targetCustomerPrice,
    targetDate: props.quote.targetDate,
    remark: props.quote.remark,
  })
}, { immediate: true })

function selectOwner() {
  form.businessOwnerName = props.businessOwners.find((owner) => owner.id === form.businessOwnerId)?.displayName ?? ''
}

function appendSuggestion() {
  const suggestion=props.assistantSuggestion
  if(!suggestion || props.busy || !props.editable || suggestionApplied.value || suggestion.quoteId!==props.quote.id || suggestion.factoryId!==props.quote.factoryId || suggestion.headerRevision!==props.quote.headerRevision) return
  const next=[form.remark.trimEnd(),suggestion.text].filter(Boolean).join('\n\n')
  if(next.length>4000) {localError.value='追加后超过备注4000字上限，请先精简原备注或建议。';return}
  form.remark=next; suggestionApplied.value=true; localError.value=''
}

const restoredFreight = computed(() => {
  if (props.quote.moduleVersion !== 'v4' || form.region !== 'indonesia' || props.quote.regionCode === 'indonesia') return ''
  const sales = props.quote.sections?.find(s => s.code === 'sales')?.payload
  if (!sales || pendingIndonesiaFreight('indonesia', sales)) return ''
  return '切回印尼价将沿用已保存运费 HKD ' + sales.indonesia_freight_hkd + '/件，请核对金额。'
})

function submit() {
  if(props.busy || !props.editable) return
  localError.value = ''
  if (!form.productName.trim() || !form.customer.trim()) {
    localError.value = '产品名称和客户不能为空。'
    return
  }
  const updateSeries = series.value && (form.customer !== props.quote.customer || (props.quote.seriesCustomerMismatch && unifyCustomer.value))
  if (updateSeries && !props.quote.seriesCustomerRevision) {
    localError.value = '请重新读取整单客户资料后再修改。'
    return
  }
  if ((updateSeries || form.customer !== props.quote.customer) && !props.customers.includes(form.customer)) {
    localError.value = '请选择当前厂区客户资料中的客户。'
    return
  }
  if (!ownerLocked.value && !props.businessOwners.some((owner) => owner.id === form.businessOwnerId)) {
    localError.value = props.quote.moduleVersion === 'v4'
      ? '请选择当前厂区具备报价编辑权限的业务部人员。'
      : '请选择当前厂区具备审核权限的业务部人员。'
    return
  }
  if (!Number.isInteger(Number(form.quantity)) || Number(form.quantity) <= 0) {
    localError.value = '出货数量必须是大于 0 的整数。'
    return
  }
  if (!form.targetCustomerPrice.trim() || (form.targetCustomerPrice !== props.quote.targetCustomerPrice
    && /^(USD|RMB|HKD) /.test(form.targetCustomerPrice) && !parseTargetPrice(form.targetCustomerPrice))) {
    localError.value = '请核对金额与币种，或选择未提供。'
    return
  }
  const changingCost = form.customer !== props.quote.customer || Number(form.quantity) !== props.quote.quantity || form.region !== props.quote.regionCode
  const freightHint = restoredFreight.value ? restoredFreight.value + '\n' : ''
  if (updateSeries) {
    if (!window.confirm(freightHint + `确认将整单所有款式和方案版本的客户统一改为“${form.customer}”并重新核算？其他资料只修改当前款。请核对各款运费和倍率。`)) return
  } else if (changingCost && props.quote.moduleVersion === 'v4' && !window.confirm(freightHint + '更改客户、地区或数量会重新核算当前款。已指定的 MOQ 仍按选定档位使用，请核对地区运费和倍率。确认保存？')) return
  emit('confirm', {
    ...(form.region && form.region !== props.quote.regionCode ? { region_code: form.region } : {}),
    ...(updateSeries ? { series_customer_revision: props.quote.seriesCustomerRevision } : {}),
    revision: props.quote.headerRevision,
    product_name: form.productName.trim(),
    customer: form.customer,
    qty: Number(form.quantity),
    business_owner_id: form.businessOwnerId,
    business_owner_name: form.businessOwnerName,
    target_customer_price: form.targetCustomerPrice.trim(),
    target_date: form.targetDate,
    remark: form.remark.trim(),
  })
}
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="quote-header-backdrop" @mousedown.self="emit('close')">
      <section class="quote-header-dialog" role="dialog" aria-modal="true" aria-labelledby="quote-header-title">
        <header><span><Pencil aria-hidden="true" /></span><div><h2 id="quote-header-title">修改报价资料</h2><p>{{ quote.quoteNo }} · {{ quote.versionLabel }} · revision {{ quote.headerRevision }}</p></div><button type="button" aria-label="关闭" @click="emit('close')"><X aria-hidden="true" /></button></header>
        <div v-if="assistantSuggestion" class="quote-header-suggestion"><p>曜灵备注建议 · {{ suggestionApplied ? '已追加到本地表单，尚未保存' : '请核对后明确追加；原备注会保留' }}</p><p class="quote-header-suggestion-text">{{ assistantSuggestion.text }}</p><p v-if="!suggestionMatches || !editable">版本、状态或权限已改变，请重新核对原页面。</p><button type="button" :disabled="busy || !editable || suggestionApplied || !suggestionMatches" @click="appendSuggestion">追加到备注（未保存）</button></div>
        <div class="quote-header-grid">
          <label class="wide"><span>产品名称</span><input v-model="form.productName" type="text"></label>
          <label><span>{{ series ? '整单客户' : '客户' }}</span><select v-model="form.customer" :disabled="series && !quote.seriesCustomerRevision">
            <option v-if="!customers.includes(quote.customer)" :value="quote.customer" disabled>{{ quote.customer }}</option>
            <option v-for="customer in customers" :key="customer" :value="customer">{{ customer }}</option></select></label>
          <label><span>出货数量</span><input v-model.number="form.quantity" type="number" min="1" step="1"></label>
          <div v-if="series" class="wide series-note">
            <template v-if="!quote.seriesCustomerRevision">当前无法统一修改整单客户，请重新读取或核对权限。</template>
            <template v-else>变更客户会同步整单 {{ quote.documentProductCount ?? quote.batchSize }} 款及所有方案版本。
              <label v-if="quote.seriesCustomerMismatch && form.customer === quote.customer">
                <input v-model="unifyCustomer" type="checkbox">系列客户不一致，统一为“{{ quote.customer }}”
              </label>
            </template>
          </div>
          <label v-if="quote.moduleVersion === 'v4'"><span>报价地区</span><select v-model="form.region" :disabled="quote.quoteType === 'multi_region'">
            <option v-if="!quote.regionCode" value="" disabled>未分地区</option><option value="mainland">大陆价</option><option value="indonesia">印尼价</option>
          </select></label>
          <p v-if="restoredFreight" class="wide" role="status">{{ restoredFreight }}</p>
          <InternalQuoteTargetInput v-model="form.targetCustomerPrice" label="客人目标价" />
          <label class="wide"><span>业务负责人{{ ownerLocked ? "（已有部门填写，已锁定）" : "" }}</span><select :disabled="ownerLocked" v-model="form.businessOwnerId" @change="selectOwner"><option value="" disabled>请选择业务部审核人</option><option v-for="owner in businessOwners" :key="owner.id" :value="owner.id">{{ owner.displayName }}（{{ owner.username }}）</option></select></label>
          <label><span>预计完成日期</span><input v-model="form.targetDate" type="date"></label>
          <label class="wide"><span>备注</span><textarea v-model="form.remark" rows="3" /></label>
        </div>
        <p v-if="localError || externalError" class="quote-header-error" role="alert">{{ localError || externalError }}</p>
        <footer><button type="button" :disabled="busy" @click="emit('close')">取消</button><button type="button" class="primary" :disabled="busy || !editable" @click="submit">{{ busy ? '保存中…' : '保存报价资料' }}</button></footer>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.quote-header-backdrop{position:fixed;z-index:1300;display:grid;inset:0;place-items:center;background:rgb(15 23 42/.52);padding:20px;backdrop-filter:blur(3px)}.quote-header-dialog{width:min(720px,100%);overflow:hidden;border:1px solid #cbd5e1;border-radius:16px;background:#fff;box-shadow:0 26px 80px rgb(15 23 42/.3)}.quote-header-dialog>header{display:grid;grid-template-columns:42px 1fr 34px;align-items:center;gap:11px;border-bottom:1px solid #e2e8f0;background:#f8fafc;padding:15px 17px}.quote-header-dialog>header>span{display:grid;width:40px;height:40px;place-items:center;border-radius:11px;background:#ccfbf1;color:#0f766e}.quote-header-dialog>header svg{width:19px}.quote-header-dialog h2{margin:0;color:#0f172a;font-size:17px}.quote-header-dialog header p{margin:3px 0 0;color:#64748b;font-size:10px}.quote-header-dialog header button{display:grid;width:32px;height:32px;place-items:center;border:1px solid #e2e8f0;border-radius:8px;background:#fff;color:#64748b}.quote-header-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px;padding:17px}.quote-header-grid label{display:grid;gap:6px}.quote-header-grid label.wide{grid-column:1/-1}.quote-header-grid span{color:#475569;font-size:10px;font-weight:900}.quote-header-grid input,.quote-header-grid select,.quote-header-grid textarea{width:100%;box-sizing:border-box;border:1px solid #dbe5ea;border-radius:8px;background:#fff;padding:9px 10px;color:#0f172a;font-size:12px;outline:none}.quote-header-grid input,.quote-header-grid select{height:38px}.quote-header-grid input:focus,.quote-header-grid select:focus,.quote-header-grid textarea:focus{border-color:#14b8a6;box-shadow:0 0 0 3px rgb(20 184 166/.1)}.quote-header-error{margin:0 17px;border:1px solid #fecaca;border-radius:8px;background:#fef2f2;padding:9px 11px;color:#b91c1c;font-size:11px}.quote-header-dialog>footer{display:flex;justify-content:flex-end;gap:8px;padding:15px 17px}.quote-header-dialog footer button{height:37px;border:1px solid #dbe5ea;border-radius:8px;background:#fff;padding:0 15px;color:#475569;font-size:11px;font-weight:900}.quote-header-dialog footer button.primary{border-color:#0f766e;background:#0f766e;color:#fff}.quote-header-dialog footer button:disabled{cursor:wait;opacity:.55}@media(max-width:620px){.quote-header-grid{grid-template-columns:1fr}.quote-header-grid label.wide{grid-column:auto}}
</style>
<style scoped>
.quote-header-dialog{max-height:calc(100dvh - 40px);overflow:auto}.quote-header-suggestion{margin:14px 17px 0;padding:12px;border:1px solid #b9d9cf;border-radius:10px;background:#f1f8f5;font-size:12px;line-height:1.7;color:#254e43}.quote-header-suggestion p{margin:0 0 8px}.quote-header-suggestion-text{white-space:pre-wrap;max-height:120px;overflow:auto;overflow-wrap:anywhere}.quote-header-suggestion button{min-height:44px;border:1px solid #b9d9cf;border-radius:8px;padding:8px 12px;background:white;color:#145c4b}
</style>

<style scoped>
.quote-header-grid .series-note{grid-column:1/-1;color:#475569;font-size:13px;line-height:1.6}
.quote-header-grid .series-note label{display:flex;align-items:center;gap:6px;color:#92400e}
.quote-header-grid .series-note input{width:16px;height:16px}
</style>
