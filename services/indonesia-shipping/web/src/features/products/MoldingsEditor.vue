<script setup lang="ts">
import type { Molding, MoldingPart, Dictionaries } from '../../api/client'
import { currentProductionFactory, productionFactories } from '../../deployment'
import { askConfirm } from '../../components/ui/confirm'
import { toast } from '../../components/ui/toast'
import IndoButton from '../../components/ui/IndoButton.vue'
import IndoBadge from '../../components/ui/IndoBadge.vue'
import IndoTableShell from '../../components/ui/IndoTableShell.vue'
import IndoEmptyState from '../../components/ui/IndoEmptyState.vue'
import IndoNumber from '../../components/ui/IndoNumber.vue'
import ProductImageCell from './ProductImageCell.vue'
const models = defineModel<Molding[]>({ required: true })
const props = defineProps<{ dicts: Dictionaries; disabled: boolean }>()
defineEmits<{ pending: [change: number] }>()
const moldText = [
  ['moldId', '模具编号'],
  ['moldName', '模具名称'],
  ['materialName', '用料名称'],
  ['colorName', '颜色'],
  ['pigmentCode', '色粉号'],
  ['notes', '备注'],
] as const
const partText = [
  ['partCode', '件号'],
  ['partName', '中文名'],
  ['partNameEn', '英文名'],
  ['hsCN', '中国 HS'],
  ['hsID', '印尼 HS'],
] as const
const partNum = [
  ['ejections', '啤数'],
  ['usage', '用量'],
  ['grossPerPc', '毛重/件'],
  ['netPerPc', '净重/件'],
] as const
function add() {
  models.value.push({
    moldId: '',
    moldName: '',
    materialName: '',
    colorName: '',
    pigmentCode: '',
    netGramsPerShot: 0,
    setsPerShot: 1,
    workshop: currentProductionFactory(),
    notes: '',
    parts: [],
  })
}
function addPart(m: Molding) {
  ;(m.parts ??= []).push({
    category: /搪胶/.test(m.materialName || '') ? '搪胶' : '塑胶',
    partCode: '',
    partName: '',
    partNameEn: '',
    usage: 1,
    ejections: 1,
    netPerPc: 0,
    grossPerPc: 0,
  })
}
async function remove(m: Molding, p?: MoldingPart) {
  if (
    props.disabled ||
    !(await askConfirm({
      title: p ? '删除零件？' : '删除模具？',
      description: '保存货号后生效。',
      confirmLabel: '删除',
    }))
  )
    return
  if (p) m.parts = m.parts?.filter((v) => v !== p)
  else models.value = models.value.filter((v) => v !== m)
}
function fillHs() {
  const d = props.dicts.hs.filter((x) => x.keyword)
  if (!d.length) {
    toast.warning('字典里没有 HS 关键字')
    return
  }
  let n = 0
  for (const m of models.value)
    for (const p of m.parts || []) {
      const hit = d.find((x) => p.partName?.includes(x.keyword))
      if (hit) {
        const cn = hit.hsCN || p.hsCN,
          id = hit.hsID || p.hsID
        if (cn !== p.hsCN || id !== p.hsID) {
          p.hsCN = cn
          p.hsID = id
          n++
        }
      }
    }
  toast.success('零件 HS 已填充 ' + n + ' 件')
}
</script>
<template>
  <div class="action-line">
    <IndoButton size="sm" :disabled="disabled" @click="add">新增模具</IndoButton>
    <IndoButton size="sm" variant="outline" :disabled="disabled" @click="fillHs">HS 自动填充</IndoButton>
    <span class="small-note">HS 字典 {{ dicts.hs.length }} 条</span>
  </div>
  <IndoEmptyState v-if="!models.length" title="暂无模具" />
  <section v-for="(m, i) in models" :key="i" class="editor-panel">
    <div class="editor-heading">
      <IndoBadge tone="blue">模具 {{ i + 1 }}</IndoBadge>
      <strong>{{ m.moldName }}</strong>
      <IndoButton size="xs" variant="danger" :disabled="disabled" @click="remove(m)">删除模具</IndoButton>
    </div>
    <fieldset class="form-grid" :disabled="disabled">
      <label v-for="[k, l] in moldText" :key="k">
        {{ l }}
        <input :name="'molding-' + k" v-model="m[k]" />
      </label>
      <label>
        整啤净重（g）
        <IndoNumber v-model="m.netGramsPerShot" label="整啤净重" :step="0.01" />
      </label>
      <label>
        每啤套数
        <IndoNumber v-model="m.setsPerShot" label="每啤套数" :min="1" :fallback="1" :step="1" />
      </label>
      <label>
        生产厂区
        <select name="molding-workshop" v-model="m.workshop">
          <option value="">—</option>
          <option v-if="m.workshop && !productionFactories.some((v) => v === m.workshop)">{{ m.workshop }}</option>
          <option v-for="w in productionFactories" :key="w">{{ w }}</option>
        </select>
      </label>
    </fieldset>
    <IndoTableShell label="零件清单" class="sheet-table">
      <template #toolbar>
        <div class="editor-heading">
          <b>零件清单 · {{ m.parts?.length || 0 }}</b>
          <IndoButton size="xs" variant="soft" :disabled="disabled" @click="addPart(m)">添加零件</IndoButton>
        </div>
      </template>
      <template #head>
        <tr>
          <th>#</th>
          <th>图片</th>
          <th>类别</th>
          <th v-for="[k, l] in [...partText, ...partNum]" :key="k">{{ l }}</th>
          <th>操作</th>
        </tr>
      </template>
      <tr v-for="(p, j) in m.parts" :key="j">
        <td>{{ j + 1 }}</td>
        <td><ProductImageCell v-model="p.image" :disabled="disabled" @pending="$emit('pending', $event)" /></td>
        <td>
          <select
            name="molding-part-category"
            :disabled="disabled"
            :value="p.category || (/搪胶/.test(m.materialName || '') ? '搪胶' : '塑胶')"
            aria-label="零件类别"
            @change="p.category = ($event.target as HTMLSelectElement).value"
          >
            <option value="塑胶">塑胶件</option>
            <option value="搪胶">搪胶件</option>
          </select>
        </td>
        <td v-for="[k, l] in partText" :key="k">
          <input :name="'molding-part-' + k" v-model="p[k]" :aria-label="l" :disabled="disabled" />
        </td>
        <td v-for="[k, l] in partNum" :key="k"><IndoNumber v-model="p[k]" :label="l" :disabled="disabled" /></td>
        <td><button class="data-link danger" :disabled="disabled" @click="remove(m, p)">删除零件</button></td>
      </tr>
    </IndoTableShell>
  </section>
</template>
