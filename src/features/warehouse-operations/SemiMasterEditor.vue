<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { Settings2 } from '@lucide/vue'
import { isAxiosError } from 'axios'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import {
  semiMasterApi,
  type SemiMasterInput,
  type SemiMasterKind,
  type SemiMasterRecord,
  type SemiPartnerType,
} from '@/api/semiMaster'
import { getApiErrorMessage } from '@/lib/http'
import { warehouseRequestId } from './requestIdentity'
import { semiIdentityKey as norm, semiMasterLabels, semiPartnerLabels } from './semiPresentation'

const props = defineProps<{
  kind: SemiMasterKind
  record?: SemiMasterRecord
  records: SemiMasterRecord[]
  partnerType?: SemiPartnerType
}>()
const emit = defineEmits<{ close: []; saved: [record: SemiMasterRecord]; busy: [value: boolean] }>()
const record = props.record
const input = ref<SemiMasterInput>({
  factory_id: 'huakang-c',
  request_id: warehouseRequestId(),
  expected_revision: record?.revision ?? 0,
  id: record?.id ?? '',
  code: record?.code ?? '',
  name: record?.name ?? '',
  status: record?.status ?? 'ACTIVE',
  kind: props.kind,
  position: record?.position,
  style_no: record?.style_no,
  part: record?.part,
  unit_code: record?.unit_code,
  partner_type: record?.partner_type ?? props.partnerType,
  contact: record?.contact,
  phone: record?.phone,
  source_evidence: record?.source_evidence,
  impact_version: record?.usage?.version,
})
const units = computed(() =>
  props.records.filter((item) => item.kind === 'UNIT' && (item.status === 'ACTIVE' || item.code === record?.unit_code)),
)
const unitSelection = computed({
  get: () => units.value.find((unit) => unit.code === input.value.unit_code)?.id ?? 'none',
  set: (value) => {
    input.value.unit_code = units.value.find((unit) => unit.id === value)?.code ?? ''
  },
})
const formId = `semi-master-form-${useId()}`
const saving = ref(false),
  frozen = ref(false),
  error = ref(''),
  discardAsked = ref(false)
function draftKey() {
  const fields = { ...input.value }
  if (!fields.source_evidence) fields.source_evidence = record?.source_evidence
  if (fields.name === record?.name) {
    delete fields.rename_confirmed
    delete fields.rename_reason
  }
  return JSON.stringify(fields, (_key, value) => (value === '' ? undefined : value))
}
const initialDraft = draftKey()
const dirty = computed(() => draftKey() !== initialDraft)
watch(
  input,
  () => {
    if (!saving.value && !frozen.value) error.value = ''
  },
  { deep: true },
)
const used = computed(() => !!record && (!!record.usage?.document_count || !!record.usage?.stock_batches))
const lockedName = computed(() => used.value && props.kind === 'PROCESS_STATE')
const protectedFacts = computed(() =>
  !used.value
    ? ''
    : props.kind === 'PRODUCT'
      ? '已有业务引用，部位、默认单位保持原值。'
      : props.kind === 'PARTNER'
        ? '已有业务引用，单位类型保持原值。'
        : lockedName.value
          ? '已有业务引用，加工状态名称保持原值。'
          : '',
)
const checking = ref(false),
  unitIssue = ref('')
const conflict = computed(() => {
  const item = input.value
  const others = props.records.filter((r) => r.id !== item.id && r.kind === item.kind)
  if (!item.code || !item.name) return ''
  const changedName = record?.name !== item.name
  if (!record && others.some((r) => norm(r.code) === norm(item.code))) return '编码已存在，请维护原资料。'
  if (
    item.kind === 'UNIT' &&
    changedName &&
    others.some((r) =>
      [r.name, r.code, r.ledger_name, ...(r.aliases || [])].some((value) =>
        [norm(item.name), norm(item.code)].includes(norm(value)),
      ),
    )
  )
    return '与其他单位的现名、旧称或编码重复，请维护原资料。'
  if (item.kind === 'PROCESS_STATE' && changedName && others.some((r) => norm(r.name) === norm(item.name)))
    return '已有同名加工状态，请维护原资料。'
  if (
    item.kind === 'PARTNER' &&
    item.partner_type &&
    (changedName || record?.partner_type !== item.partner_type) &&
    others.some(
      (r) =>
        r.partner_type === item.partner_type && [r.name, ...(r.aliases || [])].some((n) => norm(n) === norm(item.name)),
    )
  )
    return '同类往来单位已有该名称，请核对原资料。'
  if (
    item.kind === 'PRODUCT' &&
    item.style_no &&
    item.part &&
    (changedName || record?.style_no !== item.style_no || record?.part !== item.part) &&
    others.some(
      (r) =>
        norm(r.style_no) === norm(item.style_no) &&
        norm(r.part) === norm(item.part) &&
        norm(r.name) === norm(item.name),
    )
  )
    return '同款同部位同规格已建档，请使用原资料。'
  return unitIssue.value
})
const changedUsedUnit = computed(
  () =>
    props.kind === 'UNIT' &&
    !!record &&
    record.name !== input.value.name &&
    !!(record.usage?.document_count || record.usage?.stock_batches),
)
watch(
  () => input.value.name,
  (name, _old, onCleanup) => {
    if (saving.value || frozen.value) return
    if (props.kind === 'UNIT') {
      input.value.rename_confirmed = false
      input.value.rename_reason = ''
    }
    unitIssue.value = ''
    checking.value = false
    if (!record || !name || !changedUsedUnit.value) return
    checking.value = true
    let expired = false
    const timer = setTimeout(async () => {
      try {
        const res = await semiMasterApi.checkUnitName(record.id, name)
        if (!expired) unitIssue.value = res.issue
      } catch (e) {
        if (!expired) unitIssue.value = getApiErrorMessage(e)
      } finally {
        if (!expired) checking.value = false
      }
    }, 220)
    onCleanup(() => {
      expired = true
      clearTimeout(timer)
    })
  },
  { flush: 'sync' },
)
const blocked = computed(
  () =>
    (!!record && !dirty.value) ||
    !input.value.code ||
    !input.value.name ||
    !!conflict.value ||
    checking.value ||
    (props.kind === 'PARTNER' && !input.value.partner_type) ||
    (changedUsedUnit.value && (!input.value.rename_confirmed || !input.value.rename_reason)),
)
const labels = Object.entries(semiPartnerLabels) as [SemiPartnerType, string][]
function close() {
  if (!saving.value && !frozen.value) {
    if (dirty.value) discardAsked.value = true
    else emit('close')
  }
}
defineExpose({ requestClose: close })
async function save() {
  if (saving.value || (!frozen.value && blocked.value)) return
  saving.value = true
  error.value = ''
  emit('busy', true)
  try {
    const result = await semiMasterApi.save(input.value)
    frozen.value = false
    emit('saved', result)
  } catch (e) {
    const status = isAxiosError(e) ? e.response?.status : undefined
    frozen.value = !status || status === 408 || status >= 500
    error.value = frozen.value ? '保存结果待确认。请用原内容重试。' : getApiErrorMessage(e)
  } finally {
    saving.value = false
    emit('busy', frozen.value)
  }
}
</script>

<template>
  <WarehouseDetailDialog
    :title="`${record ? '维护' : '新增'}${semiMasterLabels[kind]}`"
    :icon="Settings2"
    close-label="关闭基础资料"
    @close="close"
  >
    <form :id="formId" class="semi-editor-fields" @submit.prevent="save">
      <p v-if="protectedFacts" class="full semi-field-reason">{{ protectedFacts }}</p>
      <label
        >编码<Input
          v-model.trim="input.code"
          maxlength="128"
          required
          :readonly="!!record"
          :disabled="saving || frozen"
      /></label>
      <label
        >{{ kind === 'PRODUCT' ? '名称规格' : '名称'
        }}<Input
          v-model.trim="input.name"
          :maxlength="kind === 'UNIT' ? 32 : kind === 'PROCESS_STATE' ? 64 : 255"
          required
          :readonly="lockedName"
          :disabled="saving || frozen"
      /></label>
      <label v-if="kind === 'PROCESS_STATE'"
        >顺序<Input v-model.number="input.position" type="number" min="0" max="10000" :disabled="saving || frozen"
      /></label>
      <template v-if="kind === 'PRODUCT'">
        <label>货号 / 款号<Input v-model.trim="input.style_no" maxlength="128" :disabled="saving || frozen" /></label>
        <label
          >常用部位<Input v-model.trim="input.part" maxlength="128" :readonly="used" :disabled="saving || frozen"
        /></label>
        <label
          >默认单位<Select v-model="unitSelection" :disabled="saving || frozen || used"
            ><SelectTrigger aria-label="默认单位"><SelectValue /></SelectTrigger
            ><SelectContent class="semi-modal-select z-[160]"
              ><SelectItem value="none">未设置</SelectItem
              ><SelectItem v-for="unit in units" :key="unit.id" :value="unit.id">{{
                unit.name
              }}</SelectItem></SelectContent
            ></Select
          ></label
        >
      </template>
      <template v-if="kind === 'PARTNER'">
        <label
          >单位类型<Select v-model="input.partner_type" :disabled="saving || frozen || used"
            ><SelectTrigger aria-label="单位类型"><SelectValue placeholder="选择类型" /></SelectTrigger
            ><SelectContent class="semi-modal-select z-[160]"
              ><SelectItem v-for="[key, label] in labels" :key="key" :value="key">{{
                label
              }}</SelectItem></SelectContent
            ></Select
          ></label
        >
        <label>联系人<Input v-model.trim="input.contact" maxlength="128" :disabled="saving || frozen" /></label>
        <label>电话<Input v-model.trim="input.phone" type="tel" maxlength="64" :disabled="saving || frozen" /></label>
      </template>
      <label
        >资料依据{{ record?.source_evidence ? '（留空保留原依据）' : '（选填）'
        }}<Input v-model.trim="input.source_evidence" maxlength="128" :disabled="saving || frozen"
      /></label>
      <p v-if="checking" role="status" class="full text-muted-foreground text-sm">正在核对单位名称…</p>
      <p v-else-if="conflict" role="alert" class="full text-destructive text-sm">{{ conflict }}</p>
      <div v-if="record?.usage && (changedUsedUnit || input.status === 'INACTIVE')" class="full semi-field-reason">
        <p v-if="changedUsedUnit">
          名称由「{{ record.name }}」改为「{{ input.name }}」。原来
          {{ record.usage.document_count }} 笔单据保留历史名称。
        </p>
        <p v-if="input.status === 'INACTIVE'">停用后不再用于新单，已有库存和在办原单按原记录续办。</p>
        <p>
          现存 {{ record.usage.stock_batches }} 批<span v-for="q in record.usage.stock_totals" :key="q.unit">
            · {{ q.quantity }} {{ q.unit }}</span
          >，未完 {{ record.usage.unfinished_count }} 笔。
        </p>
        <details v-if="record.usage.unfinished.length">
          <summary>查看未完原单</summary>
          <p v-for="u in record.usage.unfinished" :key="u.id">
            {{ u.source_no || '未填原号' }} · {{ u.quantity }} {{ u.unit }}
          </p>
        </details>
      </div>
      <template v-if="changedUsedUnit && !checking && !conflict"
        ><label
          >更名原因<Input
            v-model.trim="input.rename_reason"
            required
            maxlength="1000"
            :disabled="saving || frozen" /></label
        ><label class="rename-confirm"
          ><input
            type="checkbox"
            v-model="input.rename_confirmed"
            required
            :disabled="saving || frozen"
          />已核实同一计量含义，保留原编码、数量和历史旧称，不换算</label
        ></template
      >
      <label v-if="record"
        >状态<Select v-model="input.status" :disabled="saving || frozen"
          ><SelectTrigger aria-label="资料状态"><SelectValue /></SelectTrigger
          ><SelectContent class="semi-modal-select z-[160]"
            ><SelectItem value="ACTIVE">启用</SelectItem><SelectItem value="INACTIVE">停用</SelectItem></SelectContent
          ></Select
        ></label
      >
    </form>
    <p v-if="error" class="mt-3 text-sm text-destructive" role="alert">{{ error }}</p>
    <template #actions
      ><template v-if="discardAsked"
        ><span role="alert" class="text-sm flex-1">资料尚未保存，确认放弃当前填写？</span
        ><Button variant="outline" @click="discardAsked = false">继续填写</Button
        ><Button variant="destructive" @click="emit('close')">放弃本次填写</Button></template
      ><template v-else
        ><span v-if="!frozen && (!input.code || !input.name)" class="text-sm text-muted-foreground flex-1" role="status"
          >还需填写编码、名称</span
        ><Button variant="outline" :disabled="saving || frozen" @click="close">取消</Button
        ><Button
          :variant="record?.status === 'ACTIVE' && input.status === 'INACTIVE' ? 'destructive' : 'default'"
          type="submit"
          :form="formId"
          :disabled="saving || (!frozen && blocked)"
          >{{ frozen ? '重试保存' : '保存资料' }}</Button
        ></template
      ></template
    >
  </WarehouseDetailDialog>
</template>

<style scoped>
.semi-field-reason {
  border-radius: 7px;
  background: var(--muted);
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.65;
}
.semi-editor-fields :deep(input[readonly]),
.semi-editor-fields :deep(button:disabled) {
  background: var(--muted);
  color: var(--muted-foreground);
  cursor: default;
  opacity: 1;
}
.semi-editor-fields .rename-confirm {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: 8px;
}
.rename-confirm input {
  width: 18px;
  min-width: 18px;
  height: 18px;
  flex: none;
}
.semi-editor-fields .full {
  grid-column: 1/-1;
}
</style>
