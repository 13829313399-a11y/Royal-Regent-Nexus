<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Layers2, TriangleAlert } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { getApiErrorMessage } from '@/lib/http'
import { fabricApprovalsApi, type FabricStockStatus } from '@/api/fabricApprovals'
import { warehouseDay } from '@/api/fabricSubcontract'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { fabricApprovalLink, productionStateLabels, stockPolicyReasons, stockStatusLabels } from './fabricApprovalLinks'
import { fabricQuantity } from './fabricDisplay'
import { warehouseRequestId } from './requestIdentity'
import './fabric-approvals.css'

const props = defineProps<{ batchId: string; action: 'PRICE' | 'STATUS' }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const router = useRouter()
const info = ref<Awaited<ReturnType<typeof fabricApprovalsApi.stock>>>()
const loading = ref(true), busy = ref(false), error = ref('')
const status = ref<FabricStockStatus>()
const impairment = ref('')
const unitPrice = ref(''), currency = ref('CNY'), reason = ref(''), reasonCode = ref('')
const authorizer = ref(''), basis = ref(''), day = ref(warehouseDay())
const newCommon = computed(() => props.action === 'STATUS' && status.value === 'COMMON' && !info.value?.shared_ownership)
const warning = computed(() => newCommon.value && ['IN_PRODUCTION', 'UNKNOWN'].includes(info.value?.production.state ?? ''))
const currencies = computed(() => [...new Set(info.value?.valuation.map(row => row.currency).filter(Boolean) ?? [])])
const applicable = computed(() => !!info.value?.can_operate && !loading.value && !busy.value && !!reason.value.trim()
  && (props.action === 'PRICE' ? /^\d{1,12}(\.\d{1,6})?$/.test(unitPrice.value) && currencies.value.length < 2
    : !!status.value && (status.value !== info.value.status || (status.value === 'IMPAIRMENT' && !!impairment.value))
      && (!newCommon.value || !!reasonCode.value)
      && (status.value !== 'IMPAIRMENT' || !impairment.value || (currencies.value.length === 1 && /^\d{1,12}(\.\d{1,6})?$/.test(impairment.value))))
  && (!warning.value || (!!authorizer.value.trim() && !!basis.value.trim())))
let lastCommand = '', requestId = ''

async function load() {
  loading.value = true
  error.value = ''
  try {
    info.value = await fabricApprovalsApi.stock(props.batchId)
    unitPrice.value = info.value.valuation.find(row => row.unit_price)?.unit_price ?? ''
    currency.value = currencies.value[0] || 'CNY'
    status.value = info.value.status
  } catch (failure) { error.value = getApiErrorMessage(failure) }
  finally { loading.value = false }
}
void load()

async function save() {
  if (!applicable.value || !info.value) return
  const data = {
    factory_id: 'huakang-c', expected_revision: info.value.revision, business_date: day.value, reason: reason.value,
    ...(props.action === 'PRICE' ? { unit_price: unitPrice.value, currency: currency.value }
      : { status: status.value, reason_code: newCommon.value ? reasonCode.value : null,
          authorizer: warning.value ? authorizer.value : '', authorization_basis: warning.value ? basis.value : '',
          ...(status.value === 'IMPAIRMENT' && impairment.value ? { impairment_unit_price: impairment.value } : {}) }),
  }
  const signature = JSON.stringify(data)
  if (signature !== lastCommand) { lastCommand = signature; requestId = warehouseRequestId() }
  busy.value = true
  error.value = ''
  try {
    const direct = info.value.can_correct
    const result = await fabricApprovalsApi.post(props.action, props.batchId, { ...data, request_id: requestId }, direct)
    if (direct) emit('saved')
    else await router.push(fabricApprovalLink('mine', result.approval_id, true))
  } catch (failure) { error.value = getApiErrorMessage(failure) }
  finally { busy.value = false }
}
</script>

<template>
  <WarehouseDetailDialog :title="action === 'PRICE' ? '更正库存单价' : '变更库存状态'"
    :description="info?.item_name" :icon="Layers2" close-label="关闭库存变更" @close="!busy && emit('close')">
    <div class="fabric-policy-detail">
      <p v-if="loading" role="status">正在核对库存批次…</p>
      <p v-else-if="error && !info" class="fabric-approval-error" role="alert">{{ error }} <Button size="sm" variant="outline" @click="load">重新读取</Button></p>
      <template v-if="info">
        <section class="fabric-approval-trail">
          <h3>本次影响批次</h3>
          <dl class="fabric-policy-facts">
            <div><dt>批次 / 缸卷</dt><dd>{{ info.lot || '—' }} / {{ info.roll_no || '—' }}</dd></div>
            <div><dt>当前库存</dt><dd>{{ fabricQuantity(info.qty) }} {{ info.unit }} · {{ info.location || '未核实仓位' }}</dd></div>
            <div><dt>原客户</dt><dd>{{ info.customer_name || '未记录' }}</dd></div>
            <div><dt>原放产单</dt><dd>{{ info.production.release_no || '未挂放产单' }}</dd></div>
          </dl>
        </section>
        <p v-if="action === 'PRICE'">仅调整有计价依据的现存库存，保留实收与已办理流水。</p>
        <p v-if="action === 'PRICE' && currencies.length > 1" role="alert">此批包含不同原币，请沿委外原料来源分别核对价格。</p>
        <form id="fabric-stock-policy-form" class="fabric-policy-fields" @submit.prevent="save">
          <template v-if="action === 'PRICE'">
            <label>更正后单价<input v-model.trim="unitPrice" type="text" inputmode="decimal" maxlength="19" :disabled="busy" /></label>
            <label>币种<select v-model="currency" :disabled="busy || currencies.length > 0"><option v-for="code in ['CNY', 'HKD', 'USD', 'EUR']" :key="code">{{ code }}</option></select></label>
          </template>
          <label v-else>拟变更为<select v-model="status" :disabled="busy"><option v-for="(label, key) in stockStatusLabels" :key="key" :value="key">{{ label }}</option></select></label>
          <label v-if="action === 'STATUS' && status === 'IMPAIRMENT' && currencies.length === 1">已确认的减值后单价（选填）<input v-model.trim="impairment" inputmode="decimal" maxlength="19" :disabled="busy" :placeholder="currency" /></label>
          <label v-if="newCommon">转共用原因<select v-model="reasonCode" :disabled="busy"><option value="">请选择</option><option v-for="(label, key) in stockPolicyReasons" :key="key" :value="key">{{ label }}</option></select></label>
          <label :class="{ wide: action === 'PRICE' }">业务日期<input v-model="day" type="date" :max="warehouseDay()" required :disabled="busy" /></label>
          <label class="wide">{{ newCommon ? '转共用依据' : '变更原因' }}<textarea v-model="reason" rows="2" maxlength="1000" required :disabled="busy" /></label>
        </form>
      </template>
    </div>
    <template v-if="info" #actions>
      <div class="fabric-policy-submit">
        <div v-if="warning" class="fabric-policy-warning" role="alert">
          <TriangleAlert :size="19" aria-hidden="true" /><p><strong>{{ productionStateLabels[info.production.state] }}。</strong> 转出会改变原客户的库存归属，须凭主管特批办理。</p>
        </div>
        <div v-if="warning" class="fabric-policy-fields">
          <label>批准人<input v-model="authorizer" maxlength="128" :disabled="busy" required form="fabric-stock-policy-form" /></label>
          <label>批准依据<input v-model="basis" maxlength="1000" :disabled="busy" required form="fabric-stock-policy-form" /></label>
        </div>
        <p v-if="error" role="alert" class="fabric-approval-error">{{ error }}</p>
        <div><Button type="button" variant="outline" :disabled="busy" @click="emit('close')">取消</Button><Button type="submit" form="fabric-stock-policy-form" :disabled="!applicable">{{ busy ? '正在办理…' : info.can_correct ? '确认变更并入账' : '提交主管审批' }}</Button></div>
      </div>
    </template>
  </WarehouseDetailDialog>
</template>
