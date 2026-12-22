<script setup lang="ts">
import type { JpEnquiryLedgerLine } from '@/api/customerOrderLedger'

defineProps<{ enquiry: JpEnquiryLedgerLine; original?: boolean }>()

const enquiryHeaders = {
  order_number: '问单编号', po_no: '客户 P/O', received_date: '来单日期',
  parent_product_no: '母货号', child_product_no: '子货号', customs_item: '报关货号',
  long_code: '长货号', product_name: '产品名称', product_version: '版本',
  quantity: '订单数量', units_per_carton: '装箱数', unit_price_hkd: '单价（HKD）',
  requested_ship_date: '客户要求交期（截数期）', planned_inspection_date: '验货日期（行 Q 期）',
  country: '国家', merchandiser: '跟单员', note: '备注',
}
</script>

<template>
  <div class="jp-enquiry">
    <p v-if="enquiry.jp_conflict" role="status">同一订单编号对应多条明细，已保留各行，请核对。</p>
    <p v-if="enquiry.jp_schedule">{{ enquiry.jp_schedule.as_of }} 排期显示「{{ enquiry.jp_schedule.stage }}」。走货以台账确认记录为准。</p>
    <p v-if="original">以下为原问单记录。数量、单价和交期以正单为准。</p>
    <p v-else-if="enquiry.data.unit_price_hkd">问单单价待核对，正式订单价格另行确认。</p>
    <dl>
      <dt>生成时间</dt><dd>{{ enquiry.created_at?.slice(0, 19).replace('T', ' ') || '—' }}</dd>
      <dt>客户</dt><dd>{{ enquiry.customer_name || '—' }}</dd>
      <template v-for="(label, key) in enquiryHeaders" :key="key">
        <dt>{{ label }}</dt><dd>{{ enquiry.data[key] || '—' }}</dd>
      </template>
    </dl>
  </div>
</template>

<style scoped>
.jp-enquiry { overflow-wrap: anywhere; }
.jp-enquiry p { margin: 8px 0; color: #4b5364; font-size: 13px; }
.jp-enquiry dl { display: grid; grid-template-columns: minmax(90px, 34%) 1fr; gap: 8px 12px; font-size: 13px; }
.jp-enquiry dt { color: #4b5364; }
.jp-enquiry dd { margin: 0; min-width: 0; }
</style>
