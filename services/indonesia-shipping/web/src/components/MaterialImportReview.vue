<script setup lang="ts">
import { ref, watch } from 'vue'
import type { Material } from '../api/client'
import type { ImportChoice } from '../utils/materialImportMerge'
import IndoBadge from './ui/IndoBadge.vue'
import IndoButton from './ui/IndoButton.vue'
import IndoTableShell from './ui/IndoTableShell.vue'
const props = defineProps<{ rows: Material[]; pending: Material[]; recommended: ImportChoice[] }>()
const emit = defineEmits<{ change: [choices: ImportChoice[]] }>()
const choices = ref<ImportChoice[]>([]),
  search = ref('')
watch(
  () => props.recommended,
  (recommended) => {
    choices.value = [...recommended]
  },
  { immediate: true },
)
function update(next: ImportChoice[]) {
  choices.value = next
  emit('change', next)
}
function select(index: number, event: Event) {
  const v = (event.target as HTMLSelectElement).value
  update(choices.value.map((c, i) => (i !== index ? c : v === 'add' || v === 'skip' ? v : Number(v))))
}
</script>
<template>
  <div class="action-line">
    <IndoBadge tone="blue">覆盖 {{ choices.filter((c) => typeof c === 'number').length }}</IndoBadge>
    <IndoBadge>新增 {{ choices.filter((c) => c === 'add').length }}</IndoBadge>
    <IndoBadge tone="slate">跳过 {{ choices.filter((c) => c === 'skip').length }}</IndoBadge>
    <IndoButton size="sm" variant="outline" @click="update([...recommended])">恢复推荐</IndoButton>
    <IndoButton size="sm" variant="ghost" @click="update(pending.map(() => 'skip'))">全部跳过</IndoButton>
    <input
      name="material-review-search"
      v-model="search"
      type="search"
      placeholder="搜索旧物料"
      aria-label="搜索旧物料"
    />
  </div>
  <IndoTableShell label="待核对导入物料">
    <template #head>
      <tr>
        <th>导入物料</th>
        <th>规格</th>
        <th>处理方式 / 对应旧物料</th>
      </tr>
    </template>
    <tr v-for="(m, i) in pending" :key="i">
      <td>
        <b>{{ m.name_zh }}</b>
      </td>
      <td>{{ m.spec || '未填规格' }}</td>
      <td>
        <select
          :name="'material-choice-' + i"
          :value="choices[i]"
          :aria-label="'处理物料 ' + (i + 1)"
          @change="select(i, $event)"
        >
          <option value="skip">跳过（不导入）</option>
          <option value="add">作为新物料添加</option>
          <template v-for="(r, j) in rows" :key="j">
            <option
              v-if="choices[i] === j || [r.name_zh, r.spec, r.id].join(' ').includes(search)"
              :value="j"
              :disabled="choices.some((c, k) => k !== i && c === j)"
            >
              覆盖：{{ r.name_zh || '未命名' }} · {{ r.spec || '无规格' }} (#{{ r.id || j + 1 }})
            </option>
          </template>
        </select>
      </td>
    </tr>
  </IndoTableShell>
  <p class="small-note">保留旧记录关联、启停状态及手工装箱资料。无新图时保留旧图，确认后仍需保存货号。</p>
</template>
