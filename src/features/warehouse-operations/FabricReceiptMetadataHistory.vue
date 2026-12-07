<script setup lang="ts">
import { formatBusinessDateTime } from '@/lib/dateTime'
import type { ReceiptMetadataEvent } from '@/api/fabricReceiving'
import { fabricCustomerLabel } from './fabricDisplay'

defineProps<{ events: ReceiptMetadataEvent[] }>()
const fieldLabels = { delivery_reference: '送货单号 / 收料依据', note: '收料备注', dye_lot: '缸号', roll_no: '卷号', customer_name: '客户名称' }
</script>

<template>
  <section v-if="events.length" class="fabric-detail-section receipt-metadata-history" aria-label="标识更正记录">
    <h3>标识更正记录</h3>
    <ol>
      <li v-for="event in events" :key="event.id">
        <p><strong>{{ event.actor_name }}</strong> · {{ formatBusinessDateTime(event.occurred_at) }}</p>
        <ul>
          <li v-for="change in event.changes" :key="`${change.batch_id ?? ''}:${change.field}`">
            <span>{{ fieldLabels[change.field] }}</span>
            <small v-if="change.batch_id"> · 批次 {{ change.batch_id }}</small>
            <p><span>{{ change.field === 'customer_name' ? fabricCustomerLabel(change.before) : change.before || '未填写' }}</span>
              → <strong>{{ change.field === 'customer_name' ? fabricCustomerLabel(change.after) : change.after || '未填写' }}</strong></p>
          </li>
        </ul>
        <p>更正原因 · {{ event.reason }}</p>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.receipt-metadata-history ol { display:grid; gap:10px; margin-top:8px; }
.receipt-metadata-history ol > li { border:1px solid var(--border); border-radius:8px; padding:10px 12px; }
.receipt-metadata-history ul { display:grid; gap:6px; padding:8px 0; }
.receipt-metadata-history small { color:var(--muted-foreground); }
.receipt-metadata-history p,.receipt-metadata-history li { overflow-wrap:anywhere; }
</style>
