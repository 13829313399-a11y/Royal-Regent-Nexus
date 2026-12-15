<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from 'vue'
import CartonSpecialPurchaseOrders from './CartonSpecialPurchaseOrders.vue'
import CartonQuickAssetLibrary from './CartonQuickAssetLibrary.vue'
import { cartonSpecialRequestsApi as api, type SpecialRequest } from '@/api/cartonSpecialRequests'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string; viewerKey?: string; supplier?: boolean; supplierReadOnly?: boolean;
  requestId?: string; previewRequest?: SpecialRequest; receiving?: boolean; mode?: string }>()
const selected = ref<SpecialRequest | null>(null)
const loading = ref(false)
const error = ref('')
const purchaseOpen = ref(false)
let generation = 0
let controller = new AbortController()
async function load() {
  const token = ++generation
  controller.abort()
  controller = new AbortController()
  error.value = ''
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
      <h3 class="text-base font-bold">{{ selected.request_no }} · 历史只读</h3>
      <dl class="grid grid-cols-2 gap-3">
        <div><dt>客户</dt><dd>{{ selected.customer_name || '未填写' }}</dd></div>
        <div><dt>提报人</dt><dd>{{ selected.requester_name || '未填写' }}</dd></div>
        <div><dt>计划交期</dt><dd>{{ selected.required_date || '未填写' }}</dd></div>
        <div><dt>承诺交期</dt><dd>{{ selected.promised_date || '未填写' }}</dd></div>
      </dl>
      <p v-if="selected.purpose">{{ selected.purpose }}</p>
      <ul><li v-for="(line, index) in selected.lines" :key="line.id || index" class="border-t py-2">{{ line.packaging_type }} · {{ line.paper_quality }} · {{ line.specification }} {{ line.dimension_unit }} · {{ line.quantity }} {{ line.unit }}</li></ul>
      <template v-if="!previewRequest">
        <button v-if="selected.permissions.can_view_order_resources !== false" type="button" @click="purchaseOpen = true">查看历史采购单</button>
        <CartonSpecialPurchaseOrders v-if="purchaseOpen" :factory-id="factoryId" :request-id="selected.id" :order-no="selected.request_no" :supplier="supplier" @close="purchaseOpen = false" />
        <CartonQuickAssetLibrary aria-label="本单关联箱唛原件" v-if="selected.permissions.can_view_order_resources !== false" :factory-id="factoryId"
          :audience="supplier ? 'supplier' : 'warehouse'" :document-context="{ source: 'ARCHIVE', kind: selected.kind === 'SAMPLE' ? 'SAMPLE' : 'MISC', id: selected.id, issue_id: selected.current_version_id }" read-only />
        <details v-if="selected.shipments.length">
          <summary>送货与收料记录</summary>
          <div v-for="shipment in selected.shipments" :key="shipment.id" class="mt-2">
            {{ shipment.delivery_note_no }} · {{ shipment.delivery_date }}
            <p v-for="receipt in shipment.receipts" :key="receipt.id">{{ receipt.receipt_no || receipt.id }} · {{ receipt.status }}</p>
          </div>
        </details>
        <details v-if="selected.history.length"><summary>版本记录</summary><p v-for="(item,index) in selected.history" :key="item.id || index">{{ item.created_at }} · {{ item.action }} · {{ item.actor_name }}</p></details>
        <p v-for="note in selected.messages" :key="note.id">{{ note.created_at }} · {{ note.actor_name }} · {{ note.body }}</p>
      </template>
    </template>
  </section>
</template>
