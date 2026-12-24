<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { internalQuoteApi, type ApiInternalQuote, type ApiInternalQuoteSeriesRow as SeriesRow, type QuoteBatchPricing, type QuoteCopyOptions } from '@/api/internalQuote'
import { confirmHighMarkup, pendingIndonesiaFreight, quoteRegionLabel } from '@/features/internal-quote/priceInputs'
import { getApiErrorMessage } from '@/lib/http'
import type { InternalQuoteBatchProduct } from '@/types/internalQuoteDesk'

const props = defineProps<{
  products: InternalQuoteBatchProduct[]
  currentId: string
  overview?: { rows: SeriesRow[]; refresh: () => Promise<void> }
  canCheckSeries?: boolean
  readOnly?: boolean
  mode: 'check' | 'compare' | 'pricing' | 'copy'
  justPlay: boolean
  canEditHeader?: boolean
  canEditSales?: boolean
  save: (action: { kind: 'pricing'; patch: QuoteBatchPricing } | { kind: 'copy'; patch: QuoteCopyOptions }) => Promise<void>
}>()
const emit = defineEmits<{ close: []; locate: [id: string, section: string] }>()
const dialog = ref<HTMLDialogElement>()
const title = { check: '输出前检查', compare: '大陆价与印尼价对比', pricing: '批量调整业务参数', copy: '选择基准款复制内容' }
const details = ref<Record<string, ApiInternalQuote>>({})
const failures = ref<Record<string, string>>({})
const selected = ref<string[]>([])
const busy = ref(false)
const error = ref('')
const copy = reactive<QuoteCopyOptions>({
  copy_costs: true, copy_engineering_assembly: true, copy_sales: true,
  copy_quantity: false, copy_departments: false, copy_target_price: false, copy_additional_tax: false, copy_images: false,
})
const allGroups = computed(() => copy.copy_costs && copy.copy_engineering_assembly && copy.copy_sales)
watch(() => copy.copy_sales, value => { if (!value) copy.copy_additional_tax = false })
watch(allGroups, value => { if (!value) copy.copy_quantity = copy.copy_departments = false })
const fields = reactive({ markup: '', misc: '', qty: '', packaging: '', rmb: '', usd: '' })
const current = props.products.find(item => item.quoteId === props.currentId)
const baseline = props.products.find(item => item.isBaseline)
const taxChange = computed(() => current?.additionalTaxHkd != null && baseline?.additionalTaxHkd != null
  ? `附加税 HKD ${current.additionalTaxHkd} → ${baseline.additionalTaxHkd}` : '')
function label(p: InternalQuoteBatchProduct) {
  return [p.productName, quoteRegionLabel(p.regionCode), p.scenarioName, p.versionLabel].filter(Boolean).join(' · ')
}
const mainland = props.products.filter(p => p.regionCode === 'mainland')
const indonesia = props.products.filter(p => p.regionCode === 'indonesia')
const identity = (p?: InternalQuoteBatchProduct) => p?.productName.replace(/[—-](大陆|国内|印尼)价?$/, '').trim()
function initial(rows: InternalQuoteBatchProduct[]) {
  const matches = rows.filter(p => identity(p) === identity(current))
  return rows.find(p => p.quoteId === props.currentId)?.quoteId ?? (matches.length === 1 ? matches[0]!.quoteId : '')
}
const left = ref(initial(mainland))
const right = ref(initial(indonesia))
const comparison = ref<Array<{ name: string; a: number; b: number }>>([])
let comparisonRows: SeriesRow[] | undefined
function savedRow(rows: SeriesRow[], id: string) {
  const product = props.products.find(p => p.quoteId === id)
  return rows.find(row => row.quote_id === id && row.header_revision === product?.headerRevision)
}
let generation = 0
onBeforeUnmount(() => { generation++ })
async function compare() {
  const job = ++generation
  error.value = ''
  comparison.value = []
  busy.value = false
  if (!left.value || !right.value) return
  busy.value = true
  try {
    const rows = props.overview?.rows ?? comparisonRows ?? await internalQuoteApi.seriesOverview(props.currentId)
    if (job !== generation) return
    comparisonRows = rows
    const a = savedRow(rows, left.value)
    const b = savedRow(rows, right.value)
    if (!a || !b) {
      error.value = '所选产品的版本已变更，请重新读取报价。'
      return
    }
    if ([a, b].some(row => row.archived || row.blockers.length || row.cost_hkd == null || row.quote_hkd == null)) {
      error.value = '所选产品有未完成的核价，请先通过输出前检查。'
      return
    }
    const fields = [
      ['出厂成本', 'cost_hkd'], ['其中印尼运费', 'indonesia_freight_hkd'],
      ['附加税', 'additional_tax_hkd'], ['出厂报价', 'quote_hkd'],
    ] as const
    comparison.value = fields.filter(([, key]) => a[key] != null && b[key] != null)
      .map(([name, key]) => ({ name, a: Number(a[key]), b: Number(b[key]) }))
      .filter(row => Number.isFinite(row.a) && Number.isFinite(row.b))
  } catch (cause) {
    if (job === generation) error.value = getApiErrorMessage(cause)
  } finally {
    if (job === generation) busy.value = false
  }
}
watch([left, right], compare)

const checkedRows = ref<SeriesRow[]>()
async function check() {
  const job = ++generation
  busy.value = true
  details.value = {}
  failures.value = {}
  checkedRows.value = undefined
  error.value = ''
  const overview = props.overview
  if (overview || props.canCheckSeries) {
    try {
      if (overview) await overview.refresh()
      const rows = overview?.rows ?? await internalQuoteApi.seriesOverview(props.currentId)
      if (job !== generation) return
      if (!rows.length || rows.length !== props.products.length || props.products.some(p => !savedRow(rows, p.quoteId))) {
        error.value = '未读取到本组的全部当前版本，请重新读取报价后检查。'
        return
      }
      checkedRows.value = rows
    } catch (cause) {
      if (job === generation) error.value = getApiErrorMessage(cause)
    } finally {
      if (job === generation) busy.value = false
    }
    return
  }
  // A single product or a department-only reader does not require summary privileges.
  await Promise.all(props.products.map(async p => {
    try {
      const q = await internalQuoteApi.get(p.quoteId)
      if (job === generation) details.value[p.quoteId] = q
    } catch (cause) {
      if (job === generation) failures.value[p.quoteId] = getApiErrorMessage(cause)
    }
  }))
  if (job === generation) busy.value = false
}
function frozen(p: InternalQuoteBatchProduct) {
  return checkedRows.value ? savedRow(checkedRows.value, p.quoteId)?.frozen : details.value[p.quoteId]?.final_release_status === 'issued'
}

function issues(p: InternalQuoteBatchProduct) {
  if (checkedRows.value) return savedRow(checkedRows.value, p.quoteId)?.blockers.map(i => ({
    section_code: i.section_code, reason: i.section_name + ' · ' + i.reason,
  })) ?? []
  const q = details.value[p.quoteId]
  if (!q) return []
  if (q.document_archive || q.version_archived || q.status === 'archived') return [{section_code: '', reason: '已归档，请先恢复'}]
  if (q.final_release_status === 'issued') return []
  const items = (q.readiness?.blockers ?? []).map(i => ({ section_code: i.section_code, reason: i.section_name + ' · ' + i.reason }))
  if (!q.readiness) items.push({section_code: '', reason: '未获得完整状态，请重新读取'})
  if (q.formula_recalculation_required) items.push({section_code: 'formula', reason: '报价公式待更新'})
  const sales = q.sections.find(s => s.department === 'sales')?.payload
  if (pendingIndonesiaFreight(q.region_code, sales)) {
    items.push({section_code: 'sales', reason: '印尼运费待确认，免运费请填写 0'})
  }
  return items
}

function canSelect(p: InternalQuoteBatchProduct) {
  if (p.status !== 'drafting' || p.workingVersionWarning) return false
  if (!props.overview) return true
  const row = savedRow(props.overview.rows, p.quoteId)
  return row && !row.archived && !row.frozen
}

function patchValues(): QuoteBatchPricing {
  const chosen = props.products.filter(p => selected.value.includes(p.quoteId))
  if (chosen.length !== selected.value.length || chosen.some(p => !canSelect(p))) throw new Error('所选产品已变更，请重新核对版本。')
  const targets = chosen.map(p => ({quote_id: p.quoteId, revision: p.headerRevision}))
  if (!targets.length) throw new Error('请选择要修改的款式。')
  const patch: QuoteBatchPricing = { targets }
  const amount = (text: string, name: string, max: number, min = .01) => {
    if (!/^\d+(?:\.\d{1,2})?$/.test(text) || Number(text) < min || Number(text) > max) {
      throw new Error(name + '须在 ' + min + ' 至 ' + max + ' 之间，最多两位小数。')
    }
    return Number(text)
  }
  if (fields.markup) patch.markup = amount(fields.markup, '倍率', 9.99)
  if (fields.packaging) patch.packaging_markup = amount(fields.packaging, '包装倍率', 9.99)
  if (fields.misc) patch.misc_ratio = Number((amount(fields.misc, '杂项率', 99.99, 0) / 100).toFixed(4))
  if (fields.qty) {
    if (!/^[1-9]\d*$/.test(fields.qty) || !Number.isSafeInteger(Number(fields.qty))) throw new Error('每箱数量应为正整数。')
    patch.qty_per_carton = Number(fields.qty)
  }
  if (fields.rmb || fields.usd) {
    amount(fields.rmb, 'RMB/HKD', 1000)
    amount(fields.usd, 'HKD/USD', 1000)
    patch.fx = { rmb_hkd: fields.rmb, hkd_usd: fields.usd }
  }
  if (Object.keys(patch).length < 2) throw new Error('请至少填写一项需要修改的参数。')
  return patch
}

async function submit() {
  if (busy.value) return
  error.value = ''
  try {
    if (props.mode === 'copy') {
      if (!baseline || !current) throw new Error('请重新读取基准款。')
      if (!copy.copy_sales && !copy.copy_engineering_assembly && !copy.copy_costs) throw new Error('请至少选择一组部门资料。')
      const tax = copy.copy_additional_tax ? taxChange.value : '保留目标款附加税'
      if (!window.confirm('确认覆盖“' + label(current) + '”的选中资料？' + tax + '。复制后各款独立修改。')) return
      busy.value = true
      await props.save({ kind: 'copy', patch: { ...copy, baseline_quote_id: baseline.quoteId, baseline_revision: baseline.headerRevision } })
    } else {
      const patch = patchValues()
      if (!confirmHighMarkup([patch.markup ?? 0, patch.packaging_markup ?? 0])) return
      const names = props.products.filter(p => selected.value.includes(p.quoteId)).map(label)
      if (!window.confirm('确认批量调整以下 ' + names.length + ' 款并重新核算？\n' + names.join('\n'))) return
      busy.value = true
      await props.save({ kind: 'pricing', patch })
    }
    emit('close')
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : getApiErrorMessage(cause)
  } finally { busy.value = false }
}

onMounted(() => {
  if (dialog.value?.showModal) dialog.value.showModal()
  else dialog.value?.setAttribute('open', '')
  if (props.mode === 'check') void check()
  if (props.mode === 'compare') void compare()
})
const saving = computed(() => busy.value && ['pricing','copy'].includes(props.mode))
</script>
<template>
  <dialog ref="dialog" aria-labelledby="product-tool-title" class="product-tools" @cancel.prevent="!saving && emit('close')">
    <header><h2 id="product-tool-title">{{ title[mode] }}</h2><button :disabled="saving" type="button" @click="emit('close')">关闭</button></header>
    <main>
      <template v-if="mode === 'copy' && current && baseline">
        <p>从 {{ label(baseline) }} 复制到 <strong>{{ label(current) }}</strong></p>
        <fieldset :disabled="busy"><legend>覆盖资料与对应附件</legend>
          <label><input v-model="copy.copy_engineering_assembly" type="checkbox">工程、啤机和装配</label>
          <label><input v-model="copy.copy_costs" type="checkbox">其他生产部门成本明细</label>
          <label><input v-model="copy.copy_sales" type="checkbox">业务部包装、报价与倍率</label>
        </fieldset>
        <fieldset :disabled="busy"><legend>按需覆盖目标款资料</legend>
          <label><input v-model="copy.copy_quantity" type="checkbox" :disabled="!canEditHeader || !allGroups">出货数量（{{ current.quantity }} → {{ baseline.quantity }}）</label>
          <label><input v-model="copy.copy_departments" type="checkbox" :disabled="!allGroups">参与部门及其内容</label>
          <label><input v-model="copy.copy_target_price" type="checkbox" :disabled="!canEditHeader">客人目标价</label>
          <label v-if="taxChange"><input v-model="copy.copy_additional_tax" type="checkbox" :disabled="!copy.copy_sales || !canEditSales">{{ taxChange }}</label>
          <label><input v-model="copy.copy_images" type="checkbox">产品主图和配件图</label>
        </fieldset>
        <p v-if="!canEditHeader">当前没有修改报价资料的权限，出货数量和客人目标价将保留。</p>
        <p>默认只覆盖两款共同参与的部门。复制数量或部门名单需选齐三组资料。地区及印尼运费沿用目标款。附加税默认保留，覆盖时需同时选择业务部资料。</p>
        <p v-if="justPlay && copy.copy_sales">业务部资料含分项名称。名称不同的原配件图会移除，请先核对分项。</p>
      </template>
      <template v-if="mode === 'pricing'">
        <p>只修改已填写的参数。主倍率作用于本单采用档及 JustPlay 主体，保留其余档位与独立配件倍率。</p>
        <fieldset class="fields" :disabled="busy"><legend>业务参数</legend>
          <label>主倍率<input v-model.trim="fields.markup" inputmode="decimal" placeholder="0.01 – 9.99"></label>
          <label>杂项率 %<input v-model.trim="fields.misc" inputmode="decimal" placeholder="例如 3"></label>
          <label>主纸箱每箱数量<input v-model.trim="fields.qty" inputmode="numeric" placeholder="件"></label>
          <label v-if="justPlay">包装倍率<input v-model.trim="fields.packaging" inputmode="decimal" placeholder="0.01 – 9.99"></label>
          <label>RMB / HKD<input v-model.trim="fields.rmb" inputmode="decimal" placeholder="汇率需成对填写"></label>
          <label>HKD / USD<input v-model.trim="fields.usd" inputmode="decimal" placeholder="汇率需成对填写"></label>
        </fieldset>
        <fieldset :disabled="busy"><legend>已选 {{ selected.length }} / {{ products.length }} 款</legend>
          <label v-for="p in products" :key="p.quoteId"><input v-model="selected" type="checkbox" :value="p.quoteId" :disabled="!canSelect(p)">{{ label(p) }}{{ !canSelect(p) ? '（不可选）' : '' }}</label>
        </fieldset>
        <p>保存后整批重新核算。若有一款版本冲突或无法保存，本次全部修改都会取消。</p>
      </template>
      <template v-if="mode === 'compare'">
        <p>按当前保存的版本比较每件金额（HKD）。可手动选择不同名称的两款。</p>
        <fieldset class="fields"><legend>选择产品</legend>
          <label>大陆价<select v-model="left"><option value="">请选择</option><option v-for="p in mainland" :key="p.quoteId" :value="p.quoteId">{{ label(p) }}</option></select></label>
          <label>印尼价<select v-model="right"><option value="">请选择</option><option v-for="p in indonesia" :key="p.quoteId" :value="p.quoteId">{{ label(p) }}</option></select></label>
        </fieldset>
        <table v-if="comparison.length"><thead><tr><th>项目</th><th>大陆价</th><th>印尼价</th><th>印尼减大陆</th></tr></thead>
          <tbody><tr v-for="row in comparison" :key="row.name"><th>{{ row.name }}</th><td>{{ row.a.toFixed(4) }}</td><td>{{ row.b.toFixed(4) }}</td><td>{{ row.b > row.a ? '+' : '' }}{{ (row.b - row.a).toFixed(4) }}</td></tr></tbody>
        </table>
      </template>
      <template v-if="mode === 'check'">
        <p>检查各款当前工作版本的已保存资料。选择其他版本输出时会重新检查。</p>
        <section v-for="p in products" :key="p.quoteId">
          <strong>{{ p.position }} · {{ label(p) }}</strong>
          <p v-if="failures[p.quoteId]" role="alert">{{ failures[p.quoteId] }}</p>
          <template v-else-if="details[p.quoteId] || checkedRows">
            <div v-for="(issue,i) in issues(p)" :key="i" class="issue"><span>{{ issue.reason }}</span>
              <button type="button" @click="emit('locate', p.quoteId, issue.section_code)">{{ readOnly || frozen(p) ? '查看详情' : '前往处理' }}</button>
            </div>
            <b v-if="!issues(p).length">{{ frozen(p) ? '使用冻结文件' : '已就绪' }}</b>
          </template>
        </section>
      </template>
      <p v-if="busy" role="status">{{ saving ? '正在保存…' : '正在核对…' }}</p>
      <p v-if="error" role="alert">{{ error }}</p>
    </main>
    <footer v-if="mode !== 'compare'">
      <button v-if="mode === 'check'" type="button" :disabled="busy" @click="check">重新检查</button>
      <button v-else type="button" class="primary" :disabled="busy" @click="submit">{{ mode === 'copy' ? '确认复制' : '保存选中款' }}</button>
    </footer>
  </dialog>
</template>
<style scoped>
.product-tools{margin:auto;width:min(660px,94vw);max-height:88dvh;padding:0;border:0;border-radius:16px;box-shadow:0 22px 72px #0f172a40;color:#0f172a;font-size:14px}
.product-tools[open]{display:flex;flex-direction:column}
.product-tools::backdrop{background:#0f172a75}
header,footer,.issue{display:flex;align-items:center;justify-content:space-between;gap:12px}
header,footer{padding:14px 20px;border-bottom:1px solid #e2e8f0}
h2{margin:0;font-size:18px;font-weight:800}
footer{justify-content:flex-end;border-top:1px solid #e2e8f0;border-bottom:none}
main{overflow:auto;padding:16px 20px;display:grid;gap:14px}
p{margin:0;color:#475569;line-height:1.65}
fieldset,section{margin:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;padding:14px;min-width:0;border:1px solid #dbe4ef;border-radius:10px}
legend,strong{font-weight:700;overflow-wrap:anywhere}
label{display:flex;align-items:center;gap:7px;overflow-wrap:anywhere}
.fields label,section{display:grid;grid-template-columns:minmax(0,1fr)}
input,select,button{font:inherit;border-radius:7px;border:1px solid #cbd5e1;padding:8px 10px;min-width:0;background:white}
input[type=checkbox]{width:16px;height:16px;flex:none;accent-color:#0f766e}
button,b{color:#0f766e;font-weight:700;white-space:nowrap}
button:disabled{opacity:.5}
button.primary{background:#0f766e;color:white;border-color:#0f766e}
[role=alert],.issue{color:#9a3412;overflow-wrap:anywhere}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
td,th{padding:10px 6px;text-align:right;border-bottom:1px solid #e2e8f0}
th:first-child{text-align:left}
thead{background:#f1f5f9}
@media(max-width:570px){fieldset{grid-template-columns:minmax(0,1fr)}main{padding:12px}td,th{font-size:12px;padding:9px 3px}.issue{flex-wrap:wrap}}
</style>
