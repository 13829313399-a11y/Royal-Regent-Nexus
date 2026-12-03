<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import type { PlanningApi } from '@/api/injectionPlanning'
const props = defineProps<{
  api: PlanningApi
  kind: string
  modelValue: string
  readonly?: boolean
}>()
const emit = defineEmits<{ 'update:modelValue': [string] }>()
type RecordFields = {
  [key: string]: unknown
  references?: Record<string, string>
  quantities?: Record<string, { value?: string; unit: string; state: string; evidence?: string }>
  outputs?: { code: string; per_shot: number; per_set: number }[]
  shift_windows?: { label: string; start: string; end: string }[]
}
const obj = computed<RecordFields>(() => {
  try {
    return JSON.parse(props.modelValue)
  } catch {
    return {}
  }
})
const relations: Record<string, Record<string, string>> = {
  machine: {
    workshop: '车间',
    installed_instance: '起始装机实体模',
    installed_process: '起始工程版本',
  },
  mold_instance: { definition: '工模定义' },
  process: { definition: '适用工模定义', instance: '限定实体模' },
  demand: { process: '工程工艺', warehouse: '客户仓版本' },
  settings: { calendar: '日历', shift: '班次' },
}
const resources: Record<string, string> = {
  workshop: 'workshop',
  installed_instance: 'mold_instance',
  installed_process: 'process',
  definition: 'mold_definition',
  instance: 'mold_instance',
  process: 'process',
  warehouse: 'customer_warehouse',
  calendar: 'calendar',
  shift: 'shift',
}
const options = ref<Record<string, { code: string; version_id: string; version: number }[]>>({}),
  lookupError = ref('')
const search = ref('')
let generation = 0
async function lookup() {
  const n = ++generation,
    group: typeof options.value = {}
  lookupError.value = ''
  try {
    await Promise.all(
      Object.keys(relations[props.kind] ?? {}).map(async (key) => {
        const result = await props.api.get<{
          data: { code: string; version_id: string; version: number }[]
        }>('/master/' + resources[key], {
          as_of: new Date().toISOString(),
          q: search.value,
          limit: 100,
        })
        group[key] = result.data
      }),
    )
    if (n === generation) options.value = group
  } catch {
    if (n === generation) lookupError.value = '关联档案载入失败，可重新查找。'
  }
}
watch(
  () => props.kind,
  () => {
    options.value = {}
    search.value = ''
    void lookup()
  },
  { immediate: true },
)
function patch(values: RecordFields) {
  emit('update:modelValue', JSON.stringify({ ...obj.value, ...values }, null, 2))
}
function input(e: Event) {
  return (e.target as HTMLInputElement).value
}
function setRef(key: string, v: string) {
  const all = { ...obj.value.references }
  if (v) all[key] = v
  else delete all[key]
  patch({ references: all })
}
const measures: Record<string, [string, string, string][]> = {
  machine: [
    ['machine_a', '机安', 'A'],
    ['tonnage', '吨位', 't'],
    ['target', '标准日目标', '啤/24h'],
    ['effective_injection', '设备有效胶量', 'g'],
    ['max_width', '最大模宽', 'mm'],
  ],
  mold_definition: [
    ['minimum_a', '最低机安', 'A'],
    ['mold_change_hours', '转模基础小时（未乘系数）', '小时'],
    ['color_change_hours', '转色基础小时（未乘系数）', '小时'],
    ['width', '模宽', 'mm'],
    ['length', '模长', 'mm'],
    ['height', '模高', 'mm'],
    ['weight', '模重', 'kg'],
  ],
  process: [
    ['required_injection', '实际所需胶量', 'g'],
    ['net_weight', '整啤净重', 'g'],
    ['cavities', '型腔数', '腔'],
    ['changeover', '工艺切换时长', '分钟'],
    ['color_rank', '已核颜色深浅顺序（浅至深）', '级'],
    ['target', '已批准工艺特殊日目标', '啤/24h'],
    ['target_machine_a', '特殊目标适用机安', 'A'],
  ],
  demand: [
    ['required_sets', '需求套数', '套'],
    ['required_shots', '确认需求', '啤'],
  ],
  settings: [
    ['reserve_days', '加工预留', '天'],
    ['lead_days', '交期提前', '天'],
    ['loss', '损耗比例', '%'],
  ],
}
const labels: Record<string, string> = {
  shift_teams: '已核班组（以顿号分隔）',
  material: '材料',
  order_no: '原单号',
  order_date: '下单日期',
  final_due: '最终交期',
  pigment: '色粉标识',
  runner_ratio: '计划水口比例（0 至 1）',
  runner_limit: '已核水口比例上限',
  special_capabilities: '已核设备特殊能力',
  special_requirements: '已核工艺特殊要求',
  require_dual_arm: '必须双臂取件',
  single_arm_approved: '此工艺允许单臂取件',
  requires_spray: '须后续喷油',
  part_family: '已确认同款胶件组',
  sample_required: '必须签板',
  trial_required: '必须试装',
  setup_origin: '起始装模状态',
  setup_spec: '工模切换规格（含后缀）',
  injection_material: '有效胶量对应的料型',
  dispatch_note: '调度备注',
  materials: '适用材料',
  machine_type: '机型',
  automation: '自动化方式',
  robot_arm: '机械手',
  machine_state: '设备可用状态',
  process_mode: '工程模式',
  color: '颜色',
  mix: '配色及水口比例',
  product: '货号',
  due: '内部交期',
  source_identity: '已核实的业务身份',
  asset_id: '实物唯一标识',
  customer: '客户',
  warehouse: '仓库',
  quality_release: '质量放行依据',
  timezone: '业务时区',
  closed_days: '停工日期',
  identity_evidence: '核实依据',
  notes: '备注',
}
const byKind: Record<string, string[]> = {
  machine: [
    'machine_type',
    'machine_state',
    'robot_arm',
    'automation',
    'materials',
    'injection_material',
    'setup_origin',
    'special_capabilities',
  ],
  mold_definition: ['material', 'materials', 'robot_arm', 'require_dual_arm', 'setup_spec'],
  mold_instance: ['asset_id', 'machine_state'],
  process: [
    'process_mode',
    'material',
    'color',
    'mix',
    'pigment',
    'runner_ratio',
    'runner_limit',
    'special_requirements',
    'single_arm_approved',
  ],
  demand: [
    'source_identity',
    'product',
    'due',
    'order_no',
    'order_date',
    'final_due',
    'sample_required',
    'trial_required',
    'dispatch_note',
    'requires_spray',
    'part_family',
  ],
  customer_warehouse: ['customer', 'warehouse'],
  settings: ['quality_release', 'timezone'],
  shift: ['timezone', 'shift_teams'],
  calendar: ['timezone', 'closed_days'],
}
const enumText: Record<string, string> = {
  unknown: '待核实',
  empty: '已核实空机',
  installed: '已核实装模',
  true: '是',
  false: '否',
  available: '可用',
  unavailable: '不可用',
  standard: '标准',
  blocked_cavity: '堵啤',
  runner_transfer: '转水口',
  confirmed: '已核实',
  review_required: '待核实',
  not_applicable: '不适用',
  'Asia/Shanghai': '上海时间',
}
const standards = computed(
  () =>
    (obj.value.capacity_standards ?? []) as {
      machine_a: string
      shots_per_day: number
      evidence: string
    }[],
)
function standard(i: number, k: string, v: string) {
  const all = standards.value.map((r) => ({ ...r }))
  all[i] = { ...all[i]!, [k]: k === 'shots_per_day' ? Number(v) : v }
  patch({ capacity_standards: all })
}
const textFields = computed(() => byKind[props.kind] ?? [])
function fieldValue(key: string) {
  const raw = obj.value[key]
  if (typeof raw === 'boolean' || typeof raw === 'number') return String(raw)
  if (Array.isArray(raw)) return raw.join('、')
  return typeof raw === 'string' ? raw : ''
}
function displayedField(key: string) {
  const value = fieldValue(key)
  if (
    ['special_requirements', 'special_capabilities'].includes(key) &&
    Array.isArray(obj.value[key]) &&
    !value
  )
    return '已核实无特殊项'
  return enumText[value] ?? (value || (key === 'notes' || key === 'closed_days' ? '无记录' : '待核实'))
}
const customInputs = new Set([
  'source_identity',
  'asset_id',
  'customer',
  'warehouse',
  'process_mode',
  'quality_release',
])
function setField(key: string, value: string) {
  if (['sample_required', 'trial_required', 'require_dual_arm', 'single_arm_approved', 'requires_spray'].includes(key)) {
    patch({ [key]: value === '' ? undefined : value === 'true' })
    return
  }
  if (['special_requirements', 'special_capabilities'].includes(key)) {
    patch({
      [key]: value.trim()
        ? value
            .split(/[,，、]+/)
            .map((v) => v.trim())
            .filter(Boolean)
        : undefined,
    })
    return
  }
  patch({
    [key]: ['materials', 'closed_days', 'shift_teams'].includes(key)
      ? value
          .split(/[,，、\n]/)
          .map((v) => v.trim())
          .filter(Boolean)
      : value || undefined,
  })
}
function refLabel(key: string, id?: string) {
  if (!id) return '待核实'
  const item = options.value[key]?.find((v) => v.version_id === id)
  return item ? item.code + ' · v' + item.version : '版本引用 ' + id
}
function setMeasure(k: string, u: string, field: string, v: string) {
  const m = { ...obj.value.quantities },
    old = m[k] ?? { unit: u, state: 'review_required' }
  m[k] = { ...old, [field]: v === '' ? undefined : v }
  patch({ quantities: m })
}
function output(i: number, key: string, v: string) {
  const all = [...(obj.value.outputs ?? [])]
  all[i] = { ...all[i]!, [key]: key === 'code' ? v : Number(v) }
  patch({ outputs: all })
}
function shift(label: string, key: 'start' | 'end', v: string) {
  const all = [...(obj.value.shift_windows ?? [])]
  const previous = all.find((w) => w.label === label) ?? {
    label,
    start: '',
    end: '',
  }
  patch({
    shift_windows: [...all.filter((w) => w.label !== label), { ...previous, [key]: v }],
  })
}
</script>
<template>
  <div v-if="readonly" class="space-y-4 text-sm">
    <div v-if="kind === 'process'">
      <h3 class="font-medium">胶件输出</h3>
      <ul v-if="obj.outputs?.length" class="divide-y">
        <li v-for="o in obj.outputs" :key="o.code" class="flex flex-wrap gap-x-3 py-1">
          <strong class="break-all">胶件 {{ o.code }}</strong
          ><span>每啤 {{ o.per_shot }} 件</span><span>每套 {{ o.per_set }} 件</span>
        </li>
      </ul>
      <p v-else class="text-muted-foreground">待核实</p>
    </div>
    <div v-if="kind === 'settings'">
      <h3>机安标准产能</h3>
      <p v-if="!standards.length">未配置厂区标准表</p>
      <p v-for="s in standards" :key="s.machine_a">
        {{ s.machine_a }} A · {{ s.shots_per_day }} 啤/24h · {{ s.evidence }}
      </p>
    </div>
    <dl class="grid gap-x-4 gap-y-2 sm:grid-cols-2">
      <div v-for="key in textFields" :key="key" class="min-w-0">
        <dt class="text-xs text-muted-foreground">{{ labels[key] }}</dt>
        <dd class="break-words">{{ displayedField(key) }}</dd>
      </div>
      <div v-for="[key, label, unit] in measures[kind]" :key="key" class="min-w-0">
        <dt class="text-xs text-muted-foreground">{{ label }}（{{ unit }}）</dt>
        <dd>
          {{ obj.quantities?.[key]?.value != null ? obj.quantities[key]?.value + ' · ' : ''
          }}{{ enumText[obj.quantities?.[key]?.state ?? 'review_required'] }}
        </dd>
        <dd v-if="obj.quantities?.[key]?.evidence" class="break-words text-muted-foreground">
          {{ obj.quantities[key]?.evidence }}
        </dd>
      </div>
      <div v-for="(label, key) in relations[kind]" :key="key" class="min-w-0">
        <dt class="text-xs text-muted-foreground">{{ label }}</dt>
        <dd class="break-all">
          {{ refLabel(String(key), obj.references?.[key]) }}
        </dd>
      </div>
      <template v-if="kind === 'shift'">
        <div v-for="label in ['白班', '夜班']" :key="label">
          <dt class="text-xs text-muted-foreground">{{ label }}</dt>
          <dd v-if="obj.shift_windows?.some((w) => w.label === label)">
            {{ obj.shift_windows.find((w) => w.label === label)?.start.slice(0, 5) }}
            至
            {{ obj.shift_windows.find((w) => w.label === label)?.end.slice(0, 5) }}
          </dd>
          <dd v-else>待核实</dd>
        </div>
      </template>
      <div v-for="key in ['identity_evidence', 'notes']" :key="key">
        <dt class="text-xs text-muted-foreground">{{ labels[key] }}</dt>
        <dd class="break-words">{{ displayedField(key) }}</dd>
      </div>
    </dl>
  </div>
  <div v-else class="space-y-3">
    <fieldset v-if="kind === 'settings'" class="space-y-2">
      <legend>机安标准产能</legend>
      <div v-for="(s, i) in standards" :key="i" class="grid gap-1 sm:grid-cols-3">
        <label
          >机安 A<input
            :value="s.machine_a"
            type="number"
            @change="standard(i, 'machine_a', input($event))" /></label
        ><label
          >啤/24h<input
            :value="s.shots_per_day"
            type="number"
            @change="standard(i, 'shots_per_day', input($event))" /></label
        ><label>核定依据<input :value="s.evidence" @change="standard(i, 'evidence', input($event))" /></label
        ><button type="button" @click="patch({ capacity_standards: standards.filter((_, n) => n !== i) })">
          移除本行
        </button>
      </div>
      <button
        type="button"
        @click="
          patch({
            capacity_standards: [...standards, { machine_a: '', shots_per_day: null, evidence: '' }],
          })
        "
      >
        加入机安标准
      </button>
    </fieldset>
    <template v-if="Object.keys(relations[kind] ?? {}).length">
      <div class="flex gap-2">
        <input
          v-model="search"
          aria-label="关联档案编号"
          placeholder="按关联档案编号查找"
          class="min-w-0 flex-1 rounded-md border p-2"
        /><button type="button" class="rounded-md border px-3" @click="lookup">查找</button>
      </div>
      <label v-for="(label, key) in relations[kind]" :key="key" class="block"
        >{{ label }}
        <select
          class="block w-full rounded-md border p-2"
          :value="obj.references?.[key] ?? ''"
          @change="setRef(String(key), input($event))"
        >
          <option value="">待核实</option>
          <option
            v-if="obj.references?.[key] && !options[key]?.some((v) => v.version_id === obj.references?.[key])"
            :value="obj.references[key]"
          >
            {{ refLabel(String(key), obj.references[key]) }}
          </option>
          <option v-for="r in options[key]" :key="r.version_id" :value="r.version_id">
            {{ r.code }} · v{{ r.version }}
          </option>
        </select>
      </label>
      <p v-if="lookupError" role="alert">{{ lookupError }}</p>
    </template>
    <label v-if="kind === 'mold_instance'" class="block"
      >实物唯一标识<input
        class="block w-full rounded-md border p-2"
        :value="obj.asset_id"
        @input="patch({ asset_id: input($event) })"
    /></label>
    <label
      v-for="key in [...textFields.filter((k) => !customInputs.has(k)), 'notes']"
      :key="key"
      class="block"
    >
      {{ labels[key] }}
      <select
        v-if="['sample_required', 'trial_required', 'require_dual_arm', 'single_arm_approved', 'requires_spray'].includes(key)"
        :value="fieldValue(key)"
        class="block w-full rounded-md border p-2"
        @change="setField(key, input($event))"
      >
        <option value="">待核实</option>
        <option value="true">是</option>
        <option value="false">否</option>
      </select>
      <select
        v-else-if="key === 'setup_origin'"
        :value="fieldValue(key)"
        class="block w-full rounded-md border p-2"
        @change="setField(key, input($event))"
      >
        <option value="">待核实</option>
        <option value="empty">已核实空机</option>
        <option value="installed">已核实装模</option>
      </select>
      <select
        v-else-if="key === 'machine_state'"
        :value="fieldValue(key) || 'unknown'"
        class="block w-full rounded-md border p-2"
        @change="setField(key, input($event))"
      >
        <option value="unknown">待核实</option>
        <option value="available">可用</option>
        <option value="unavailable">不可用</option>
      </select>
      <select
        v-else-if="key === 'timezone'"
        :value="fieldValue(key)"
        class="block w-full rounded-md border p-2"
        @change="setField(key, input($event))"
      >
        <option value="">待核实</option>
        <option value="Asia/Shanghai">上海时间</option>
      </select>
      <input
        v-else
        :type="['due', 'order_date', 'final_due'].includes(key) ? 'date' : 'text'"
        :value="fieldValue(key)"
        class="block w-full rounded-md border p-2"
        :placeholder="
          key === 'materials'
            ? '多项用顿号分隔'
            : key === 'closed_days'
              ? 'YYYY-MM-DD，多日用顿号分隔'
              : undefined
        "
        @change="setField(key, input($event))"
      />
      <span
        v-if="['special_requirements', 'special_capabilities'].includes(key)"
        class="flex items-center gap-2"
        ><input
          type="checkbox"
          :checked="Array.isArray(obj[key]) && (obj[key] as unknown[]).length === 0"
          @change="
            patch({
              [key]: ($event.target as HTMLInputElement).checked ? [] : undefined,
            })
          "
        />
        已核实无特殊项</span
      >
    </label>
    <label v-if="kind === 'demand'" class="block"
      >已核实的业务身份<input
        class="block w-full rounded-md border p-2"
        :value="obj.source_identity"
        @input="patch({ source_identity: input($event) })"
    /></label>
    <template v-if="kind === 'customer_warehouse'"
      ><label class="block"
        >客户<input
          :value="obj.customer"
          class="block w-full rounded-md border p-2"
          @input="patch({ customer: input($event) })" /></label
      ><label class="block"
        >仓库<input
          :value="obj.warehouse"
          class="block w-full rounded-md border p-2"
          @input="patch({ warehouse: input($event) })" /></label
    ></template>
    <template v-if="kind === 'process'"
      ><label
        >工程模式<select
          :value="obj.process_mode ?? ''"
          class="block w-full rounded-md border p-2"
          @change="patch({ process_mode: input($event) || undefined })"
        >
          <option value="">待核实</option>
          <option value="standard">标准</option>
          <option value="blocked_cavity">堵啤</option>
          <option value="runner_transfer">转水口</option>
        </select></label
      >
      <fieldset class="space-y-2">
        <legend>胶件输出</legend>
        <div v-for="(o, i) in obj.outputs" :key="i" class="grid grid-cols-3 gap-2">
          <label
            >胶件编号<input
              :value="o.code"
              class="w-full rounded-md border p-2"
              @input="output(i, 'code', input($event))" /></label
          ><label
            >每啤件数<input
              type="number"
              min="1"
              :value="o.per_shot"
              class="w-full rounded-md border p-2"
              @input="output(i, 'per_shot', input($event))" /></label
          ><label
            >每套用量<input
              type="number"
              min="1"
              :value="o.per_set"
              class="w-full rounded-md border p-2"
              @input="output(i, 'per_set', input($event))"
          /></label>
        </div>
        <button
          type="button"
          class="rounded-md border px-3 py-1"
          @click="
            patch({
              outputs: [...(obj.outputs ?? []), { code: '', per_shot: 0, per_set: 0 }],
            })
          "
        >
          增加胶件
        </button>
      </fieldset></template
    >
    <fieldset
      v-for="[key, label, unit] in measures[kind]"
      :key="key"
      class="grid grid-cols-2 gap-2 rounded-md border p-2"
    >
      <legend>{{ label }}（{{ unit }}）</legend>
      <input
        type="number"
        min="0"
        step="any"
        :aria-label="label"
        placeholder="待核实"
        :value="obj.quantities?.[key]?.value"
        class="w-full border-b"
        @input="setMeasure(key, unit, 'value', input($event))"
      />
      <select
        :aria-label="label + '状态'"
        :value="obj.quantities?.[key]?.state ?? 'review_required'"
        @change="setMeasure(key, unit, 'state', input($event))"
      >
        <option value="review_required">待核实</option>
        <option value="confirmed">已核实</option>
        <option value="not_applicable">不适用</option>
      </select>
      <input
        class="col-span-2 border-b"
        :aria-label="label + '依据'"
        placeholder="来源或现场依据"
        :value="obj.quantities?.[key]?.evidence"
        @input="setMeasure(key, unit, 'evidence', input($event))"
      />
    </fieldset>
    <template v-if="kind === 'shift'"
      ><fieldset v-for="label in ['白班', '夜班']" :key="label" class="flex flex-wrap gap-2">
        <legend>{{ label }} · 上海时间</legend>
        <label v-for="key in ['start', 'end'] as const" :key="key"
          >{{ key === 'start' ? '开始' : '结束' }}
          <input
            type="time"
            class="rounded-md border p-1"
            :value="obj.shift_windows?.find((w) => w.label === label)?.[key]?.slice(0, 5)"
            @input="shift(label, key, input($event))"
        /></label></fieldset
    ></template>
    <label v-if="kind === 'settings'" class="block"
      >质量放行依据<input
        class="block w-full rounded-md border p-2"
        :value="obj.quality_release"
        @input="patch({ quality_release: input($event) })"
    /></label>
  </div>
</template>
