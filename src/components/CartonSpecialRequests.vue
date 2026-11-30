<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { RouterLink } from 'vue-router'
import { Button } from '@/components/ui/button'
import CartonSpecialStockActionDialog from './CartonSpecialStockActionDialog.vue'
import { cartonSupplierChangesApi } from '@/api/cartonSupplierChanges'
import { useAuthStore } from '@/stores/auth'
import { createRandomUuid } from '@/lib/randomUuid'
import { formatBusinessDate } from '@/lib/dateTime'
import CartonSpecialPurchaseOrders from './CartonSpecialPurchaseOrders.vue'
import CartonQuickAssetLibrary from './CartonQuickAssetLibrary.vue'
import { cartonSpecialRequestsApi as api, type SpecialRequest } from '@/api/cartonSpecialRequests'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string; viewerKey?: string; supplier?: boolean; supplierReadOnly?: boolean;
  requestId?: string; previewRequest?: SpecialRequest; receiving?: boolean; mode?: string }>()
const emit = defineEmits<{ changed: []; 'open-delivery': [id: string] }>()
const auth = useAuthStore()
const selected = ref<SpecialRequest | null>(null)
const returning = ref(false)
const shipping = ref(false)
const busy = ref(false)
const actionMessage = ref('')
const commandKeys = new Map<string, string>()
const note = ref('')
const deliveryDay = ref('')
const promisedDay = ref('')
const quantities = ref<Record<string, string>>({})
const prices = ref<Record<string, string>>({})
const shipLines = computed(() => selected.value?.lines.filter(line => line.id && Number(line.remaining_to_ship) > 0) ?? [])
const canRespond = computed(() => !!(props.supplier && !props.supplierReadOnly && selected.value?.continuation
  && selected.value.current_version_id && !['ACCEPTED', 'SUPPLIER_ORIGIN'].includes(selected.value.supplier_confirmation?.status || '')
  && auth.can('carton_supplier:approve', props.factoryId, '*')))

function requestId(action: string, body: object) {
  const key = JSON.stringify([props.factoryId, selected.value?.id, action, body])
  if (!commandKeys.has(key)) commandKeys.set(key, createRandomUuid())
  return commandKeys.get(key)!
}

function beginShipping() {
  quantities.value = {}; prices.value = {}; note.value = ''; deliveryDay.value = formatBusinessDate(new Date().toISOString())
  shipping.value = true
}

async function runCommand(action: 'send' | 'approve' | 'ship' | 'accept') {
  const row = selected.value
  if (!row || busy.value || props.previewRequest) return
  const token = generation
  const base = { factory_id: row.factory_id, expected_revision: row.revision }
  busy.value = true; error.value = ''; actionMessage.value = ''
  try {
    if (action === 'accept') {
      if (!promisedDay.value) { error.value = '请填写承诺交期。'; return }
      const body = { ...base, source_id: row.current_version_id, source_kind: 'SPECIAL' as const,
        action: 'ACCEPT' as const, promised_date: promisedDay.value, expected_acceptance_id: row.supplier_confirmation?.acceptance_id || undefined }
      await cartonSupplierChangesApi.respond({ ...body, request_id: requestId(action, body) }, controller.signal)
    } else {
      let extra: Record<string, unknown> = {}
      if (action === 'approve') extra = { quote_version_id: row.quote_version_id }
      if (action === 'ship') {
        const lines = shipLines.value.flatMap(line => {
          const id = line.id!
          const quantity = quantities.value[id]?.trim()
          const price = prices.value[id]?.trim()
          return quantity && Number(quantity) > 0 ? [{ line_id: id, quantity, unit_price: price || null,
            free_confirmed: Boolean(price) && Number(price) === 0 }] : []
        })
        if (!note.value.trim() || !deliveryDay.value || !lines.length || lines.some(line => line.unit_price == null)) {
          error.value = '请填写原送货单号、送货日期、实际数量和单价。免费纸品填写 0。'; return
        }
        extra = { delivery_note_no: note.value.trim(), delivery_date: deliveryDay.value, version_id: row.current_version_id, lines }
      }
      const body = { ...base, ...extra }
      const updated = await api.action(row.id, action, { ...body, request_id: requestId(action, body) }, props.supplier, controller.signal)
      if (token !== generation) return
      selected.value = updated
    }
    if (token !== generation) return
    shipping.value = false
    if (action === 'accept') await load(false)
    if (props.factoryId !== row.factory_id || props.requestId !== row.id) return
    actionMessage.value = { send: '已沿用原需求单发送给供应商。', approve: '原需求报价已确认。', ship: '已按原需求登记送货，请仓库按此送货单收料。', accept: '已确认接单，可以按原需求登记送货。' }[action]
    emit('changed')
  } catch (cause) {
    if (token === generation) error.value = getApiErrorMessage(cause)
  } finally { if (token === generation || props.factoryId === row.factory_id && props.requestId === row.id) busy.value = false }
}
const loading = ref(false)
const error = ref('')
const purchaseOpen = ref(false)
let generation = 0
let controller = new AbortController()
async function load(reset = true) {
  const token = ++generation
  controller.abort()
  controller = new AbortController()
  error.value = ''
  if (reset) { commandKeys.clear(); returning.value = false; shipping.value = false; busy.value = false; actionMessage.value = '' }
  purchaseOpen.value = false
  selected.value = null
  loading.value = false
  if (props.previewRequest?.factory_id === props.factoryId && !props.requestId) {
    selected.value = props.previewRequest
    return
  }
  if (!props.requestId) return
  loading.value = true
  try {
    const row = await api.detail(props.factoryId, props.requestId, props.supplier, controller.signal, props.receiving)
    if (token === generation && row.factory_id === props.factoryId) selected.value = row
  } catch (cause) { if (token === generation) error.value = getApiErrorMessage(cause) }
  finally { if (token === generation) loading.value = false }
}
watch(() => [props.factoryId, props.viewerKey, props.supplier, props.requestId, props.previewRequest, props.receiving], () => void load(), { immediate: true, flush: 'sync' })
onBeforeUnmount(() => { generation++; controller.abort() })
</script>
<template>
  <section class="space-y-4 text-[13px]" aria-label="历史订单明细">
    <p v-if="loading" role="status">正在读取历史订单…</p>
    <p v-if="error" role="alert">{{ error }} <button type="button" @click="load()">重新读取</button></p>
    <template v-if="selected">
      <h3 class="text-base font-bold">{{ selected.request_no }} · {{ selected.continuation ? '旧单续办' : '历史只读' }}</h3>
      <p v-if="actionMessage" role="status" class="text-teal-800">{{ actionMessage }}</p>
      <dl class="grid grid-cols-2 gap-3">
        <div><dt>客户</dt><dd>{{ selected.customer_name || '未填写' }}</dd></div>
        <div><dt>提报人</dt><dd>{{ selected.requester_name || '未填写' }}</dd></div>
        <div><dt>计划交期</dt><dd>{{ selected.required_date || '未填写' }}</dd></div>
        <div><dt>承诺交期</dt><dd>{{ selected.promised_date || '未填写' }}</dd></div>
      </dl>
      <p v-if="selected.purpose">{{ selected.purpose }}</p>
      <ul><li v-for="(line, index) in selected.lines" :key="line.id || index" class="border-t py-2">{{ line.packaging_type }} · {{ line.paper_quality }} · {{ line.specification }} {{ line.dimension_unit }} · {{ line.quantity }} {{ line.unit }}</li></ul>
      <template v-if="!previewRequest">
        <div v-if="selected.continuation || selected.permissions.can_return_stock" class="flex flex-wrap items-end gap-2">
          <Button v-if="selected.permissions.can_send" type="button" size="sm" :disabled="busy" @click="runCommand('send')">发送原需求单</Button>
          <Button v-if="selected.permissions.can_approve" type="button" size="sm" :disabled="busy" @click="runCommand('approve')">确认原报价</Button>
          <Button v-if="selected.permissions.can_return_stock" type="button" size="sm" variant="outline" :disabled="busy" @click="returning = true">按原收料退货</Button>
          <label v-if="canRespond">承诺交期<input v-model="promisedDay" type="date" aria-label="旧单承诺交期" class="ml-2 rounded border px-2 py-1"></label>
          <Button v-if="canRespond" type="button" size="sm" :disabled="busy" @click="runCommand('accept')">确认接单</Button>
          <Button v-if="supplier && !supplierReadOnly && selected.permissions.can_ship && !shipping" type="button" size="sm" :disabled="busy" @click="beginShipping">按原需求登记送货</Button>
        </div>
        <form v-if="shipping && selected.permissions.can_ship" class="space-y-2 rounded border p-3" aria-label="旧原单送货" @submit.prevent="runCommand('ship')">
          <fieldset class="space-y-2" :disabled="busy">
            <div class="flex flex-wrap gap-2">
              <label>送货单号<input v-model="note" aria-label="旧单送货单号" required class="ml-2 rounded border px-2 py-1"></label>
              <label>送货日期<input v-model="deliveryDay" type="date" aria-label="旧单送货日期" required class="ml-2 rounded border px-2 py-1"></label>
            </div>
            <div v-for="line in shipLines" :key="line.id" class="grid items-center gap-2 sm:grid-cols-3">
              <span>{{ line.packaging_type }} · {{ line.specification }} · 待送 {{ line.remaining_to_ship }} {{ line.unit }}</span>
              <label>本次送货<input v-model="quantities[line.id!]" type="number" min="0" :max="line.remaining_to_ship" step="0.0001" class="w-full rounded border px-2 py-1"></label>
              <label>本次单价<input v-model="prices[line.id!]" type="number" min="0" step="0.000001" class="w-full rounded border px-2 py-1" placeholder="免费请填写 0"></label>
            </div>
            <Button type="submit" size="sm">确认送货</Button>
            <Button type="button" size="sm" variant="ghost" class="ml-2" @click="shipping = false">返回</Button>
          </fieldset>
        </form>
        <CartonSpecialStockActionDialog v-if="returning && selected.permissions.can_return_stock" :factory-id="factoryId"
          :request-id="selected.id" :request-no="selected.request_no" action="RETURN" :viewer-key="viewerKey"
          @close="returning = false" @changed="emit('changed')" />
        <button v-if="selected.permissions.can_view_order_resources !== false" type="button" @click="purchaseOpen = true">查看历史采购单</button>
        <CartonSpecialPurchaseOrders v-if="purchaseOpen" :factory-id="factoryId" :request-id="selected.id" :order-no="selected.request_no" :supplier="supplier" @close="purchaseOpen = false" />
        <CartonQuickAssetLibrary aria-label="本单关联箱唛原件" v-if="selected.permissions.can_view_order_resources !== false" :factory-id="factoryId"
          :audience="supplier ? 'supplier' : 'warehouse'" :document-context="{ source: 'ARCHIVE', kind: selected.kind === 'SAMPLE' ? 'SAMPLE' : 'MISC', id: selected.id, issue_id: selected.current_version_id }" read-only />
        <details v-if="selected.shipments.length" :open="selected.permissions.can_receive || undefined">
          <summary>送货与收料记录</summary>
          <div v-for="shipment in selected.shipments" :key="shipment.id" class="mt-2">
            {{ shipment.delivery_note_no }} · {{ shipment.delivery_date }}
            <RouterLink v-if="selected.permissions.can_receive && shipment.lines.some(line => Number(line.remaining_quantity) > 0)"
              class="ml-2 font-semibold text-teal-800 underline"
              :to="{ name: 'carton-procurement', query: { factory: factoryId, tab: 'receipts', receipt_page: 'supplier', shipment: shipment.delivery_group_id || 'SPECIAL:' + shipment.id } }"
              @click="emit('open-delivery', shipment.delivery_group_id || 'SPECIAL:' + shipment.id)">按此原单收货</RouterLink>
            <p v-for="receipt in shipment.receipts" :key="receipt.id">{{ receipt.receipt_no || receipt.id }} · {{ receipt.status }}</p>
          </div>
        </details>
        <details v-if="selected.history.length"><summary>版本记录</summary><p v-for="(item,index) in selected.history" :key="item.id || index">{{ item.created_at }} · {{ item.action }} · {{ item.actor_name }}</p></details>
        <p v-for="note in selected.messages" :key="note.id">{{ note.created_at }} · {{ note.actor_name }} · {{ note.body }}</p>
      </template>
    </template>
  </section>
</template>
