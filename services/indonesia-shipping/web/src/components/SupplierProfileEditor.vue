<script setup lang="ts">
import { ref } from 'vue'
import { api, type SupplierDict, type Dictionaries } from '../api/client'
import { mergeSupplierProfileEdit, supplierEditableFields } from '../utils/supplierProfileEdit'
import { toast } from './ui/toast'
import IndoModal from './ui/IndoModal.vue'
import IndoButton from './ui/IndoButton.vue'
const props = defineProps<{ name: string; disabled?: boolean }>()
const emit = defineEmits<{ saved: [profile: SupplierDict, previous: SupplierDict] }>()
const original = ref<SupplierDict | null>(null),
  draft = ref<SupplierDict>({ keyword: '' }),
  busy = ref(false)
async function open() {
  if (busy.value || props.disabled || !props.name.trim()) return
  const name = props.name.trim()
  busy.value = true
  try {
    const { data } = await api.get<Dictionaries>('/dictionaries')
    if (props.disabled || props.name.trim() !== name) return
    const matches = data.suppliers.filter((p) =>
      [p.keyword, p.full].some((v) => v?.trim().toLowerCase() === name.toLowerCase()),
    )
    if (matches.length > 1) {
      toast.warning('存在同名供应商，请先到供应商汇总核对')
      return
    }
    original.value = matches[0] || { keyword: name, full: name }
    draft.value = { ...original.value }
  } catch {
  } finally {
    busy.value = false
  }
}
async function save() {
  const previous = original.value
  if (!previous || busy.value || props.disabled) return
  if (!previous.id && !draft.value.full?.trim()) {
    toast.warning('请填写公司中文名称')
    return
  }
  busy.value = true
  try {
    const { data } = await api.get<Dictionaries>('/dictionaries')
    const latest = previous.id == null ? undefined : data.suppliers.find((p) => p.id === previous.id)
    if (previous.id != null && !latest) {
      toast.warning('供应商档案已不存在，请重新打开')
      return
    }
    const payload = mergeSupplierProfileEdit(latest, previous, draft.value)
    if (latest?.id) await api.put('/dictionaries/suppliers/' + latest.id, payload)
    else await api.post('/dictionaries/suppliers', payload)
    emit('saved', payload, previous)
    original.value = null
    toast.success('供应商档案已保存，当前物料关联仍需单独保存')
  } catch {
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <IndoButton
    size="xs"
    variant="ghost"
    :disabled="disabled || !name.trim()"
    :loading="busy && !original"
    @click="open"
  >
    编辑供应商资料
  </IndoButton>
  <IndoModal
    :open="!!original"
    title="编辑供应商基础资料"
    description="空白字段保留原资料。保存后，当前物料关联仍需单独保存。"
    size="lg"
    @update:open="!$event && !busy && (original = null)"
  >
    <fieldset class="form-grid" :disabled="busy || disabled">
      <label v-for="[key, label] in supplierEditableFields" :key="key">
        {{ label }}
        <input
          :name="'supplier-profile-' + key"
          v-model="draft[key]"
          :maxlength="key === 'keyword' ? 128 : key.startsWith('address') ? 1000 : 256"
        />
      </label>
    </fieldset>
    <template #footer>
      <IndoButton :loading="busy" :disabled="disabled" @click="save">保存本供应商档案</IndoButton>
    </template>
  </IndoModal>
</template>
