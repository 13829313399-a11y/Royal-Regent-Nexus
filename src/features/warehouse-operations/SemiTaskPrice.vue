<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { semiFeesApi, type TaskPrice, type TaskPriceRequest } from '@/api/semiFees'
import type { WarehouseDocumentInput } from '@/api/warehouseOperations'
import { WAREHOUSE_FACTORY } from './navigation'

const props = defineProps<{ plan: Partial<WarehouseDocumentInput>; editable?: boolean; disabled?: boolean }>()
const emit = defineEmits<{ purpose: [value: string] }>()
const pinia = getActivePinia()
const auth = pinia ? useAuthStore(pinia) : undefined
const allowed = (op: string) => auth?.can?.('semi_operations:' + op, WAREHOUSE_FACTORY, 'pmc-warehouse')
const request = computed<TaskPriceRequest | undefined>(() => {
  const p = props.plan
  if (!auth?.currentUser || auth.isConfirmingSession || !allowed('read') || !(allowed('operate') || allowed('correct')))
    return
  if (
    p.task_origin !== 'EXTERNAL' ||
    !p.semi_processor_id ||
    !p.business_date ||
    !p.item_code ||
    !p.unit ||
    !p.process_state
  )
    return
  return {
    business_date: p.business_date,
    processor_id: p.semi_processor_id,
    item_code: p.item_code.trim(),
    unit: p.unit.trim(),
    process_state: p.process_state.trim(),
    purpose: p.purpose?.trim() || '',
    quantity: p.quantity?.trim() || '',
  }
})

const price = ref<TaskPrice>()
const error = ref('')
const retry = ref(0)
const loading = ref(false)
const identity = computed(() =>
  [auth?.currentUser?.id, auth?.authorizationVersion, auth?.isConfirmingSession].join('/'),
)
watch(
  [request, identity, retry],
  ([next], _, onCleanup) => {
    price.value = undefined
    error.value = ''
    loading.value = !!next
    if (!next) return
    const controller = new AbortController()
    const timer = setTimeout(async () => {
      try {
        const result = await semiFeesApi.taskPrice(next, controller.signal)
        if (!controller.signal.aborted) price.value = result
      } catch (e) {
        if (!controller.signal.aborted) {
          const detail = getApiErrorMessage(e)
          error.value =
            detail &&
            /[一-龥]/.test(detail) &&
            !/(?:Exception|Traceback|https?:|[{}]|后端|服务器|网络|超时|接口|数据库)/i.test(detail)
              ? detail
              : '暂时查不到工序报价，请稍后重试。'
        }
      } finally {
        if (!controller.signal.aborted) loading.value = false
      }
    }, 250)
    onCleanup(() => {
      clearTimeout(timer)
      controller.abort()
    })
  },
  { immediate: true, flush: 'sync' },
)
</script>

<template>
  <div v-if="request" class="task-price" role="status" aria-live="polite">
    <span v-if="loading">正在按开单日核对工序报价…</span>
    <template v-else-if="error">
      <span>{{ error }}</span>
      <button type="button" :disabled="disabled" @click="retry++">重新核价</button>
      <small
        >{{
          editable ? '已保留填写内容，连接恢复后可提交方案。' : '请先核对原方案，连接恢复后再审批。'
        }}开单时重新取价，未核价不计应付。</small
      >
    </template>
    <template v-else-if="price">
      <template v-if="price.rate !== null">
        <strong v-if="price.free">本工序免费</strong>
        <template v-else>
          <span
            >工序单价 <b>{{ price.rate }} 元 / {{ request.unit }}</b></span
          >
          <span v-if="price.total"
            >计划加工费 <b>{{ price.total }} 元</b></span
          >
          <span v-else-if="request.quantity">金额不足一分，待核价</span>
        </template>
        <small>开单时取价，按实际计费量核对。</small>
      </template>
      <template v-else-if="editable && price.purposes.length">
        <span>{{ request.purpose ? '工序未匹配，可选已有报价' : '按报价选工序' }}</span>
        <button
          v-for="purpose in price.purposes.slice(0, 4)"
          :key="purpose"
          type="button"
          :disabled="disabled"
          @click="emit('purpose', purpose)"
        >
          {{ purpose }}
        </button>
        <select
          v-if="price.purposes.length > 4"
          aria-label="选择其他已报价工序"
          :disabled="disabled"
          value=""
          @change="emit('purpose', ($event.target as HTMLSelectElement).value)"
        >
          <option value="" disabled>其他工序</option>
          <option v-for="purpose in price.purposes.slice(4)" :key="purpose">{{ purpose }}</option>
        </select>
        <small v-if="request.purpose">保留当前工序将按待核价办理。</small>
      </template>
      <span v-else>暂无匹配报价，开单后待核价。</span>
    </template>
  </div>
</template>

<style scoped>
.task-price {
  grid-column: 1/-1;
  display: flex;
  gap: 6px 16px;
  flex-wrap: wrap;
  align-items: center;
  background: var(--muted);
  padding: 8px 12px;
  border-radius: var(--radius);
  font-size: 13px;
  overflow-wrap: anywhere;
}
.task-price b,
.task-price strong {
  font-variant-numeric: tabular-nums;
  color: var(--primary);
}
.task-price small {
  color: var(--muted-foreground);
  font-size: 12px;
}
.task-price :is(button, select) {
  max-width: 100%;
  min-height: 30px;
  background: var(--card);
  border: 1px solid var(--border);
  color: var(--primary);
  border-radius: var(--radius);
  padding: 2px 10px;
  font-weight: 600;
}
.task-price button:hover {
  border-color: var(--primary);
}
</style>
