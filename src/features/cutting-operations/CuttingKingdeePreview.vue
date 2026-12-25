<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Plus, Pencil, Trash2, Undo2 } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type { Department } from './bomImportApi'
import { adjustment, totals, uncovered, type EditableLine, type EditableStyle } from './kingdeeEditor'
import CuttingKingdeeLine from './CuttingKingdeeLine.vue'

const props = defineProps<{ styles: EditableStyle[]; locked: boolean }>()
const emit = defineEmits<{ editing: [open: boolean] }>()
const active = ref('')
const current = computed(() => props.styles.find(s => s.source.code === active.value) ?? props.styles.find(s => !s.source.exists) ?? props.styles[0]!)
const available = computed(() => props.styles.filter(s => !s.source.exists))
const chosen = computed(() => available.value.filter(s => s.chosen))
const filter = ref('')
const checked = ref<number[]>([])
const editing = ref<EditableLine>()
const department = ref<Department>('车缝')
const message = ref('')
const scroll = ref<HTMLElement>()
let trigger: HTMLElement | null = null
const visible = computed(() => current.value.rows.filter(r =>
  [r.name, r.code, r.department, r.part, partName(r)].join(' ').toLowerCase().includes(filter.value.trim().toLowerCase())))
const live = computed(() => visible.value.filter(r => !r.deleted))
const marked = computed(() => live.value.filter(r => checked.value.includes(r.key)))
const disabled = computed(() => props.locked || !!editing.value)
const missing = computed(() => uncovered(current.value))
const operations = computed(() => current.value.source.excluded.filter(r => !current.value.source.lines.some(l => l.row === r.row)))
function partName(r: EditableLine) {
  return current.value.source.parts.find(p => p.code === r.part)?.name
}
function reset() {
  checked.value = []
  message.value = ''
}
watch(current, () => {
  reset()
  filter.value = ''
  if (scroll.value) scroll.value.scrollTop = 0
})
watch(filter, reset)
function chooseAll(value: boolean) {
  for (const style of available.value) style.chosen = value
}
function edit(event: Event, row?: EditableLine) {
  trigger = event.currentTarget as HTMLElement
  editing.value = row ?? { ...blank(), key: Math.min(0, ...current.value.rows.map(r => r.key)) - 1 }
  emit('editing', true)
}
function blank(): EditableLine {
  return { key: 0, row: 0, code: '', name: '', quantity: '', unit: '', fabric: true, attribute: '物料库',
    department: '裁床', part: null, deleted: false }
}
async function done(line?: EditableLine) {
  if (line) {
    const rows = current.value.rows
    const index = rows.findIndex(r => r.key === line.key)
    if (index < 0) rows.push(line)
    else rows[index] = line
    filter.value = ''
    checked.value = []
    await nextTick()
    message.value = index < 0 ? '已新增物料' : '已更新物料'
    if (index < 0 && scroll.value) scroll.value.scrollTop = scroll.value.scrollHeight
  }
  editing.value = undefined
  emit('editing', false)
  await nextTick()
  trigger?.focus()
}
function remove(rows: EditableLine[]) {
  for (const row of rows) row.deleted = true
  checked.value = []
  message.value = '已删除 ' + rows.length + ' 行，可逐行撤销'
}
function assign() {
  if (department.value === '裁床' && marked.value.some(r => !r.fabric || !r.part || (!r.material_id &&
    r.unit !== current.value.source.lines.find(l => l.row === (r.source_row || r.row))?.unit))) {
    message.value = '未调整。转入裁床前，请逐行核对布料、单位并关联裁片。'
    return
  }
  message.value = '已调整 ' + marked.value.length + ' 行的领料部门'
  for (const r of marked.value) r.department = department.value
  checked.value = []
}
function restore(row: EditableLine) {
  if (row.deleted) row.deleted = false
  else if (row.original) {
    const index = current.value.rows.indexOf(row)
    current.value.rows[index] = { ...row.original, key: row.key, original: row.original, deleted: false }
  }
  reset()
}
</script>

<template>
  <section class="kingdee" aria-label="金蝶原表分款核对">
    <header class="bar">
      <strong>已选 {{ chosen.length }} / {{ styles.length }} 款</strong>
      <Button size="sm" variant="outline" :disabled="disabled || !available.length" @click="chooseAll(chosen.length !== available.length)">{{ chosen.length === available.length ? '清空选款' : '全选可用款' }}</Button>
      <span>勾选决定导入范围，点击款名查看物料。未保存的调整仅保留在当前页面。</span>
    </header>
    <div class="layout">
      <aside aria-label="款式清单">
        <div v-for="style in styles" :key="style.source.code" :class="{ active: current === style }">
          <input type="checkbox" v-model="style.chosen" :aria-label="'导入 ' + style.source.name" :disabled="disabled || style.source.exists" />
          <button type="button" :disabled="disabled" :aria-current="current === style" @click="active = style.source.code">
            <b>{{ style.source.name }}</b>
            <small>{{ style.source.code }}</small>
            <span v-if="style.source.exists">已存在 · 只读</span>
            <span v-else-if="uncovered(style).length" class="danger">缺少用料</span>
            <span v-else-if="style.rows.some(adjustment)">已调整</span>
          </button>
        </div>
      </aside>
      <div class="work">
        <div class="heading">
          <div><strong>{{ current.source.name }}</strong>
            <small>{{ current.source.item_no }} · 第 {{ current.source.row }} 行 · {{ current.source.pieces }} 片／套 {{ current.source.version }}</small>
          </div>
          <b>{{ totals(current) }}</b>
        </div>
        <p v-if="!current.chosen" class="hint">{{ current.source.exists ? '该款已有 BOM，不能重复导入。' : '当前款未勾选，本次不会保存。' }}</p>
        <p v-if="missing.length" class="danger hint" role="alert">裁片缺少裁床用料　{{ missing.map(p => p.name).join('、') }}</p>
        <CuttingKingdeeLine v-if="editing" :line="editing" :source="current.source" @done="done" />
        <fieldset :disabled="disabled || current.source.exists">
          <div class="tools">
            <input v-model="filter" aria-label="筛选本款物料" placeholder="查物料、裁片或部门" type="search" />
            <Button size="sm" variant="soft" @click="edit($event)"><Plus />新增物料</Button>
            <span v-if="marked.length">选中 {{ marked.length }} 行</span>
            <select v-model="department" aria-label="批量领料部门">
              <option>裁床</option><option>车缝</option><option>手工</option><option>手工／车缝</option><option>委外</option><option>其他</option>
            </select>
            <Button size="sm" variant="outline" :disabled="!marked.length" @click="assign">批量改部门</Button>
            <Button size="sm" variant="destructive" :disabled="!marked.length" @click="remove(marked)">批量删除</Button>
          </div>
          <p v-if="message" class="hint" role="status">{{ message }}</p>
          <div ref="scroll" class="grid-scroll" tabindex="0" role="region" aria-label="本款物料明细">
            <table>
              <thead><tr>
                <th><input type="checkbox" aria-label="全选筛选出的物料" :disabled="!live.length" :checked="!!live.length && live.length === marked.length" :indeterminate="marked.length > 0 && marked.length < live.length" @change="checked = live.length === marked.length ? [] : live.map(r => r.key)" /></th>
                <th>原行</th><th>物料名称 / 编码</th><th>所属裁片</th><th class="num">每套净用量</th><th>领料部门</th><th>操作</th>
              </tr></thead>
              <tbody>
                <tr v-for="r in visible" :key="r.key" :class="{ removed: r.deleted, marked: checked.includes(r.key) }">
                  <td><input type="checkbox" v-model="checked" :value="r.key" :disabled="r.deleted" :aria-label="'选择' + (r.row || '新增') + '行 ' + r.name" /></td>
                  <td>{{ r.row || '新增' }}<small v-if="r.deleted" class="danger">已删</small><small v-else-if="r.row && adjustment(r)" class="changed">已改</small></td>
                  <td><span>{{ r.name }}</span><small>{{ r.code }} · {{ r.attribute }} {{ r.version ? 'V' + r.version : '' }}</small></td>
                  <td>{{ partName(r) || '—' }}<small>{{ r.part }}</small></td>
                  <td class="num"><b>{{ r.quantity }}</b> {{ r.unit }}
                    <small v-if="r.original && (r.original.quantity !== r.quantity || r.original.unit !== r.unit)">原 {{ r.original.quantity }} {{ r.original.unit }}</small>
                  </td>
                  <td><span :class="{ cutting: r.department === '裁床' }">{{ r.department }}</span></td>
                  <td>
                    <div class="actions">
                      <template v-if="!r.deleted">
                        <Button size="xs" variant="ghost" :aria-label="'编辑' + (r.row || '新增') + '行'" @click="edit($event, r)"><Pencil />编辑</Button>
                        <Button size="icon-xs" variant="ghost" :aria-label="'删除' + (r.row || '新增') + '行'" title="删除" @click="remove([r])"><Trash2 /></Button>
                      </template>
                      <Button v-if="r.deleted || (r.original && adjustment(r))" size="xs" variant="ghost" @click="restore(r)"><Undo2 />{{ r.deleted ? '撤销删除' : '恢复原值' }}</Button>
                    </div>
                  </td>
                </tr>
                <tr v-if="!visible.length"><td colspan="7">没有匹配的物料，请修改筛选条件。</td></tr>
              </tbody>
            </table>
          </div>
        </fieldset>
        <details>
          <summary>原表裁片及工序 · {{ current.source.parts.length }} 种裁片</summary>
          <ul><li v-for="p in current.source.parts" :key="p.code">第 {{ p.part_row }} 行 · {{ p.code }} {{ p.name }} × {{ p.pieces }} 片，原配第 {{ p.row }} 行 {{ p.material }} 布料 {{ p.quantity }} 码</li>
            <li v-for="r in operations" :key="r.row">第 {{ r.row }} 行 · {{ r.code }} {{ r.name }} · {{ r.quantity }} {{ r.unit }}</li></ul>
        </details>
      </div>
    </div>
    <p class="foot">只将裁床用料写入 BOM。手工、车缝和委外等行随导入记录保存，不生成领料单。贴合料按成品核算，每套用量不再乘片数。</p>
  </section>
</template>

<style scoped>
.kingdee { font-size:14px; line-height:1.55; font-variant-numeric:tabular-nums; min-width:0; container-type:inline-size; }
.bar, .heading, .tools, .actions { display:flex; align-items:center; flex-wrap:wrap; gap:8px; }
.bar { background:var(--accent); border-radius:var(--radius) var(--radius) 0 0; padding:12px 16px; gap:12px; }
.bar span, .foot, .hint, summary { font-size:13px; }
.bar strong, .heading strong { font-size:16px; }
.layout { border:1px solid var(--border); display:grid; grid-template-columns:minmax(194px,21%) minmax(0,1fr); border-radius:0 0 var(--radius) var(--radius); }
aside { max-height:650px; overflow:auto; background:var(--muted); border-right:1px solid var(--border); }
aside div { display:flex; align-items:center; gap:10px; padding:0 12px; border-bottom:1px solid var(--border); }
aside button { text-align:left; flex:1; padding:12px 0; cursor:pointer; }
aside button span, .heading b, .bar strong, .changed, .active b { color:var(--primary); }
aside .active { background:var(--card); box-shadow:inset 3px 0 var(--primary); }
aside div:hover, tr.marked { background:var(--accent); }
.heading, .tools { justify-content:space-between; padding:12px 16px; }
.tools { padding-top:0; align-items:center; }
.tools input { flex:1 1 165px; }
.tools select { width:auto; }
.tools :is(select,input) { min-height:32px; font-size:13px; }
.work, fieldset { min-width:0; }
.grid-scroll { max-height:clamp(290px,48vh,535px); overflow:auto; scrollbar-width:thin; }
table { width:100%; min-width:730px; border-spacing:0; font-size:13px; }
th, td { text-align:left; padding:9px 7px; border-bottom:1px solid var(--border); }
th { position:sticky; top:0; z-index:1; background:var(--muted); color:var(--muted-foreground); white-space:nowrap; }
td:first-child,th:first-child { padding-left:16px; }
td:nth-child(3) { width:29%; }
td:nth-child(4) { width:20%; }
td:last-child { width:108px; }
.actions { gap:0; }
.num { text-align:right; white-space:nowrap; }
small, .foot { color:var(--muted-foreground); display:block; font-size:12px; }
.cutting { display:inline-block; background:var(--accent); color:var(--primary); font-weight:600; padding:2px 8px; border-radius:6px; }
.removed td:nth-child(n+3):nth-child(-n+6) { text-decoration:line-through; color:var(--muted-foreground); }
.danger { color:var(--destructive); }
tbody tr:hover { background:var(--muted); }
details { padding:12px 16px; }
summary { cursor:pointer; font-weight:600; }
ul { max-height:205px; overflow:auto; }
li { padding:4px; }
.foot { padding-top:8px; }
.hint { padding:0 16px 10px; }
@container(max-width:980px) {
  .layout { grid-template-columns:minmax(0,1fr); }
  aside { max-height:160px; display:grid; grid-template-columns:repeat(auto-fit,minmax(min(198px,100%),1fr)); border-right:0; }
  .bar, .tools, .heading { padding:10px; }
}
</style>
