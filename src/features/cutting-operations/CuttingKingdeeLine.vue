<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Button } from '@/components/ui/button'
import { cuttingApi, errorMessage, type MasterRecord, type MaterialData } from './api'
import type { KingdeeStyle } from './bomImportApi'
import type { EditableLine } from './kingdeeEditor'

const props = defineProps<{ line: EditableLine; source: KingdeeStyle }>()
const emit = defineEmits<{ done: [line?: EditableLine] }>()
const draft = ref({ ...props.line })
const field = ref<HTMLInputElement>()
const query = ref('')
const results = ref<MasterRecord[]>([])
const page = ref(0)
const total = ref(0)
const error = ref('')
const busy = ref(false)
const selected = ref('')
const original = props.line.original
const sourceUnit = computed(() => props.source.lines.find(l => l.row === draft.value.source_row)?.unit ?? original?.unit)
function pickSource(event: Event) {
  const row = Number((event.target as HTMLSelectElement).value)
  const source = props.source.lines.find(l => l.row === row)
  if (!source) return
  selected.value = ''
  Object.assign(draft.value, { source_row: row === draft.value.row ? undefined : row, material_id: undefined,
    version: undefined, name: source.name, code: source.code, attribute: source.attribute,
    fabric: source.fabric, unit: source.unit })
  if (!source.fabric && draft.value.department === '裁床') draft.value.department = '手工／车缝'
}
const unitLocked = computed(() => !!draft.value.material_id || draft.value.department === '裁床')
async function search(next = 1) {
  busy.value = true
  error.value = ''
  selected.value = ''
  results.value = []
  page.value = 0
  try {
    const response = await cuttingApi.list('material', next, query.value.trim())
    results.value = response.data.filter(x => x.status === 'active')
    page.value = next
    total.value = response.total
  } catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
function pick() {
  const item = results.value.find(r => r.id === selected.value)
  if (!item) return
  const data = item.data as MaterialData
  Object.assign(draft.value, { material_id: item.id, version: item.version, source_row: undefined, code: item.code, name: data.name,
    unit: data.unit, fabric: data.category === 'fabric', attribute: '物料库' })
  if (!draft.value.fabric && draft.value.department === '裁床') draft.value.department = '手工／车缝'
}
function save() {
  const line = draft.value
  if (!line.code) error.value = '请从本款原表或物料库选择物料。'
  else if (!/^[0-9]{1,9}(\.[0-9]{1,6})?$/.test(line.quantity) || !(Number(line.quantity) > 0 && Number(line.quantity) <= 100000000))
    error.value = '每套用量须大于 0，最多六位小数，上限为 1 亿。'
  else if (!line.unit) error.value = '请填写用量单位。'
  else if (line.department === '裁床' && (!line.part || !line.fabric)) error.value = '请为裁床布料选择所属裁片。'
  else emit('done', line)
}
onMounted(() => {
  field.value?.focus()
  if (!props.line.code) void search()
})
</script>

<template>
  <form class="entry" @submit.prevent="save" @keydown.esc.prevent="emit('done')">
    <strong>{{ line.row ? '编辑第 ' + line.row + ' 行' : line.code ? '编辑新增行' : '新增物料' }} · {{ source.name }}</strong>
    <p v-if="original">原表　{{ original.code }} · {{ original.name }}　{{ original.quantity }} {{ original.unit }} · {{ original.department }}</p>
    <label>复用本款原表物料
      <select :value="draft.material_id ? '' : draft.source_row || draft.row || ''" @change="pickSource">
        <option value="" disabled>选择原表行，或在下方查询物料库</option>
        <option v-for="r in source.lines" :key="r.row" :value="r.row">第 {{ r.row }} 行 · {{ r.code }} · {{ r.name }}（{{ r.unit }}）</option>
      </select>
    </label>
    <div class="lookup">
      <label>物料库查询<input ref="field" v-model="query" :disabled="busy" placeholder="编码或名称" maxlength="80" @keydown.enter.prevent="search()" /></label>
      <Button type="button" variant="outline" :disabled="busy" @click="search()">查询</Button>
      <label>选择有效物料<select v-model="selected" :disabled="busy" @change="pick">
        <option disabled value="">{{ busy ? '查询中…' : page && !results.length ? '本页没有有效物料' : '选择物料版本' }}</option>
        <option v-for="m in results" :key="m.id" :value="m.id">{{ m.code }} · {{ m.data.name }} / V{{ m.version }}</option>
      </select></label>
      <Button v-if="page > 1" type="button" variant="outline" @click="search(page-1)">上一页</Button>
      <Button v-if="page && page*50 < total" type="button" variant="outline" @click="search(page+1)">下一页</Button>
    </div>
    <b v-if="draft.code">{{ draft.code }} · {{ draft.name }} {{ draft.version ? 'V' + draft.version : '' }}</b>
    <div class="fields">
      <label>每套用量<input v-model.trim="draft.quantity" inputmode="decimal" maxlength="16" /></label>
      <label>单位<input v-model.trim="draft.unit" :readonly="unitLocked" maxlength="120" /></label>
      <label>领料部门<select v-model="draft.department" @change="draft.department === '裁床' && !draft.material_id && sourceUnit && (draft.unit = sourceUnit)">
        <option v-if="draft.fabric">裁床</option><option>手工</option><option>车缝</option><option>手工／车缝</option><option>委外</option><option>其他</option>
      </select></label>
      <label>所属裁片<select v-model="draft.part">
        <option :value="null">{{ draft.department === '裁床' ? '请选择裁片' : '无关联裁片' }}</option>
        <option v-for="p in source.parts" :key="p.code" :value="p.code">{{ p.name }} · {{ p.code }}</option>
      </select></label>
    </div>
    <p v-if="unitLocked">单位随物料版本确定，更换单位请重新选料并核对净用量。系统不自动换算。</p>
    <p v-if="error" role="alert" class="cutting-error">{{ error }}</p>
    <div class="lookup"><Button type="submit" :disabled="busy">应用修改</Button><Button type="button" variant="outline" @click="emit('done')">取消</Button></div>
  </form>
</template>

<style scoped>
.entry { display:grid; gap:12px; background:var(--accent); border-left:3px solid var(--primary); padding:16px; font-size:14px; }
.lookup, .fields { display:flex; flex-wrap:wrap; align-items:flex-end; gap:10px; }
.lookup :deep(button) { align-self:flex-end; }
.lookup label, .fields label { flex:1 1 110px; }
.lookup label:last-of-type, .fields label:last-of-type { flex:3 1 210px; }
.entry p { font-size:13px; }
.entry b { color:var(--primary); }
</style>
