<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { Settings2 } from '@lucide/vue'
import { isAxiosError } from 'axios'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { semiMasterApi, type SemiMasterInput, type SemiMasterKind, type SemiMasterRecord, type SemiPartnerType } from '@/api/semiMaster'
import { getApiErrorMessage } from '@/lib/http'
import { warehouseRequestId } from './requestIdentity'
import { semiMasterLabels, semiPartnerLabels } from './semiPresentation'

const props = defineProps<{ kind: SemiMasterKind; record?: SemiMasterRecord; records: SemiMasterRecord[]; partnerType?: SemiPartnerType }>()
const emit = defineEmits<{ close: []; saved: [record: SemiMasterRecord]; busy: [value: boolean] }>()
const record = props.record
const input = ref<SemiMasterInput>({ factory_id: 'huakang-c', request_id: warehouseRequestId(), expected_revision: record?.revision ?? 0,
  id: record?.id ?? '', code: record?.code ?? '', name: record?.name ?? '', status: record?.status ?? 'ACTIVE', kind: props.kind,
  position: record?.position, style_no: record?.style_no, part: record?.part, unit_code: record?.unit_code,
  partner_type: record?.partner_type ?? props.partnerType, contact: record?.contact, phone: record?.phone })
const units = computed(() => props.records.filter(item => item.kind === 'UNIT' && (item.status === 'ACTIVE' || item.code === record?.unit_code)))
const unitSelection = computed({
  get: () => units.value.find(unit => unit.code === input.value.unit_code)?.id ?? 'none',
  set: value => { input.value.unit_code = units.value.find(unit => unit.id === value)?.code ?? '' },
})
const formId = `semi-master-form-${useId()}`
const saving = ref(false), frozen = ref(false), error = ref('')
const lockedName = computed(() => !!record && ['UNIT', 'PROCESS_STATE'].includes(props.kind))
const labels = Object.entries(semiPartnerLabels) as [SemiPartnerType, string][]
function close() { if (!saving.value && !frozen.value) emit('close') }
async function save() {
  if (saving.value) return
  saving.value = true; error.value = ''; emit('busy', true)
  try {
    const result = await semiMasterApi.save(input.value)
    frozen.value = false
    emit('saved', result)
  } catch (e) {
    const status = isAxiosError(e) ? e.response?.status : undefined
    frozen.value = !status || status === 408 || status >= 500
    error.value = frozen.value ? '保存结果待确认。请用原内容重试。' : getApiErrorMessage(e)
  } finally { saving.value = false; emit('busy', frozen.value) }
}
</script>

<template>
  <WarehouseDetailDialog :title="`${record ? '维护' : '新增'}${semiMasterLabels[kind]}`" :icon="Settings2" close-label="关闭基础资料" @close="close">
    <form :id="formId" class="semi-editor-fields" @submit.prevent="save">
      <label>编码<Input v-model.trim="input.code" maxlength="128" required :readonly="!!record" :disabled="saving || frozen" /></label>
      <label>{{ kind === 'PRODUCT' ? '名称规格' : '名称' }}<Input v-model.trim="input.name" :maxlength="kind === 'UNIT' ? 32 : kind === 'PROCESS_STATE' ? 64 : 255" required :readonly="lockedName" :disabled="saving || frozen" /></label>
      <label v-if="kind === 'PROCESS_STATE'">顺序<Input v-model.number="input.position" type="number" min="0" max="10000" :disabled="saving || frozen" /></label>
      <template v-if="kind === 'PRODUCT'">
        <label>货号 / 款号<Input v-model.trim="input.style_no" maxlength="128" :disabled="saving || frozen" /></label>
        <label>常用部位<Input v-model.trim="input.part" maxlength="128" :disabled="saving || frozen" /></label>
        <label>默认单位<Select v-model="unitSelection" :disabled="saving || frozen"><SelectTrigger aria-label="默认单位"><SelectValue /></SelectTrigger><SelectContent class="semi-modal-select z-[160]"><SelectItem value="none">未设置</SelectItem><SelectItem v-for="unit in units" :key="unit.id" :value="unit.id">{{ unit.name }}</SelectItem></SelectContent></Select></label>
      </template>
      <template v-if="kind === 'PARTNER'">
        <label>单位类型<Select v-model="input.partner_type" :disabled="saving || frozen"><SelectTrigger aria-label="单位类型"><SelectValue placeholder="选择类型" /></SelectTrigger><SelectContent class="semi-modal-select z-[160]"><SelectItem v-for="[key, label] in labels" :key="key" :value="key">{{ label }}</SelectItem></SelectContent></Select></label>
        <label>联系人<Input v-model.trim="input.contact" maxlength="128" :disabled="saving || frozen" /></label>
        <label>电话<Input v-model.trim="input.phone" type="tel" maxlength="64" :disabled="saving || frozen" /></label>
      </template>
      <label v-if="record">状态<Select v-model="input.status" :disabled="saving || frozen"><SelectTrigger aria-label="资料状态"><SelectValue /></SelectTrigger><SelectContent class="semi-modal-select z-[160]"><SelectItem value="ACTIVE">启用</SelectItem><SelectItem value="INACTIVE">停用</SelectItem></SelectContent></Select></label>
    </form>
    <p v-if="error" class="mt-3 text-sm text-destructive" role="alert">{{ error }}</p>
    <template #actions><Button variant="outline" :disabled="saving || frozen" @click="close">取消</Button><Button type="submit" :form="formId" :disabled="saving">{{ frozen ? '重试保存' : '保存资料' }}</Button></template>
  </WarehouseDetailDialog>
</template>
