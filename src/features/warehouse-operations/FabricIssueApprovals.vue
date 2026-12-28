<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { ClipboardCheck } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { getApiErrorMessage } from '@/lib/http'
import { warehouseOperationsApi as api, type WarehouseOperationsWorkspace, type FabricIssueApproval } from '@/api/warehouseOperations'
import { fabricQuantity } from './fabricDisplay'
import { fabricRecord } from './fabricRollIssue'

const props = defineProps<{ workspace: WarehouseOperationsWorkspace; initialId?: string }>()
const emit = defineEmits<{ close: []; follow: []; updated: [] }>()
const selected = ref(props.initialId || ''), decisionNote = ref(''), error = ref(''), busy = ref(false)
const result = shallowRef<FabricIssueApproval>()
const approvals = computed(() => props.workspace.issue_approvals ?? [])
const detail = computed(() => result.value?.id === selected.value ? result.value : approvals.value.find(item => item.id === selected.value))
const records = computed(() => new Map(props.workspace.documents.map(doc => [doc.id, doc])))
const state = (item: FabricIssueApproval) => item.status === 'PENDING' ? '待审批，尚未发料' : item.status === 'APPROVED' ? '已批准并登记实发' : '已退回，须重新选卷'
const unit = (id: string) => records.value.get(id)?.data.unit || detail.value?.items.find(item => item.original_id === id)?.unit || ''
watch(selected, () => { error.value = ''; decisionNote.value = '' })
async function decide(decision: 'APPROVE' | 'RETURN') {
  if (!detail.value || !props.workspace.permissions.approve_issue || busy.value || detail.value.status !== 'PENDING') return
  const key = detail.value.id
  busy.value = true; error.value = ''
  try {
    result.value = await api.decideIssue(key, decision, decisionNote.value.trim())
    emit('updated')
  } catch (failure) { error.value = getApiErrorMessage(failure) }
  finally { busy.value = false }
}
</script>

<template>
  <WarehouseDetailDialog :title="detail ? '整卷超发审批' : '整卷超发复核'" :icon="ClipboardCheck" close-label="关闭超发复核" @close="!busy && emit('close')">
    <article v-if="detail" class="over-review">
      <div class="over-title"><h3>{{ state(detail) }}</h3><span>{{ detail.business_date }} · {{ detail.submitted_by }}</span></div>
      <p>{{ detail.reason }}</p>
      <div v-for="row in detail.excesses" :key="row.original_id" class="over-document">
        <RouterLink :to="fabricRecord(row.original_id, true)" @click="emit('follow')">{{ records.get(row.original_id)?.data.source_no || row.original_id }}</RouterLink>
        <span>原申请 {{ fabricQuantity(row.requested_quantity) }} {{ unit(row.original_id) }} · 已发 {{ fabricQuantity(row.previously_issued) }} · 拟发 {{ fabricQuantity(row.planned_quantity) }}</span>
        <strong>累计超发 {{ fabricQuantity(row.extra_quantity) }} {{ unit(row.original_id) }} · {{ row.percentage }}%</strong>
      </div>
      <section class="over-rolls" :aria-label="detail.status === 'PENDING' ? '冻结拟发卷' : '原拟发卷'">
        <h4>{{ detail.status === 'PENDING' ? '冻结拟发卷' : '原拟发卷' }}</h4>
        <div v-for="(row, index) in detail.items" :key="`${row.batch_id}:${index}`" class="over-document">
          <strong>{{ row.roll_no || row.batch_id }}</strong><span>{{ row.lot }} · {{ row.location }} · {{ row.mode === 'WHOLE' ? '整卷' : row.mode === 'CUT' ? '散剪' : '按量' }}</span>
          <b>{{ fabricQuantity(row.quantity) }} {{ row.unit }}</b>
        </div>
      </section>
      <p v-if="detail.decision_note" role="status">{{ detail.decision_note }}</p>
      <p v-if="detail.decided_by">审批经办 {{ detail.decided_by }}</p>
      <RouterLink v-for="id in detail.documents" :key="id" :to="fabricRecord(id)" @click="emit('follow')">查看实际发料单 {{ records.get(id)?.data.roll_no || id }}</RouterLink>
      <label v-if="detail.status === 'PENDING' && workspace.permissions.approve_issue">审批备注或退回原因
        <textarea v-model="decisionNote" rows="2" maxlength="1000" :disabled="busy" />
      </label>
      <p v-if="error" role="alert" class="over-error">{{ error }}</p>
    </article>
    <section v-else class="over-review">
      <h3>提交主管审批</h3>
      <button v-for="item in approvals" :key="item.id" class="over-link" @click="selected = item.id"><strong>{{ state(item) }}</strong><span>{{ item.submitted_by }} · {{ item.business_date }}</span></button>
      <p v-if="!approvals.length">暂无提审记录。</p>
      <h3>超发复核清单</h3>
      <div v-for="item in workspace.over_issue_review" :key="`${item.original_id}:${item.documents[0]?.id}`" class="over-document">
        <RouterLink :to="fabricRecord(item.original_id, true)" @click="emit('follow')">{{ records.get(item.original_id)?.data.source_no || item.original_id }}</RouterLink>
        <strong>超发 {{ fabricQuantity(item.extra_quantity) }} {{ unit(item.original_id) }} · {{ item.percentage }}%</strong>
        <span>{{ item.date }} · {{ item.actor_name }} · {{ item.reason }}</span>
        <RouterLink v-for="doc in item.documents" :key="doc.id" :to="fabricRecord(doc.id)" @click="emit('follow')">{{ doc.reversed ? '查看已冲销实发' : '查看实发' }}</RouterLink>
      </div>
      <p v-if="!workspace.over_issue_review?.length">暂无已发的整卷尾差记录。</p>
    </section>
    <template #actions>
      <Button v-if="detail" variant="outline" :disabled="busy" @click="selected = ''">返回复核清单</Button>
      <template v-if="detail?.status === 'PENDING' && workspace.permissions.approve_issue">
        <Button variant="outline" :disabled="busy || !decisionNote.trim()" @click="decide('RETURN')">退回重选</Button>
        <Button :disabled="busy" @click="decide('APPROVE')">{{ busy ? '校验中…' : '批准并发料' }}</Button>
      </template>
    </template>
  </WarehouseDetailDialog>
</template>

<style scoped>
.over-review{display:grid;gap:10px;font-size:.875rem}.over-review h3,.over-review h4{font-weight:700;color:var(--foreground)}.over-title,.over-document,.over-link{border:1px solid var(--border);border-radius:7px;padding:9px 12px;display:grid;gap:4px;overflow-wrap:anywhere}.over-title{background:var(--muted)}.over-review h3{font-size:1rem}.over-link{text-align:left}.over-link:hover{border-color:var(--primary)}.over-document strong{color:var(--foreground)}.over-review a{color:var(--primary);text-decoration:underline}.over-review textarea{display:block;width:100%;margin-top:4px;border:1px solid var(--input);border-radius:6px;padding:7px}.over-rolls{display:grid;gap:6px}.over-error{color:var(--destructive)}
</style>
