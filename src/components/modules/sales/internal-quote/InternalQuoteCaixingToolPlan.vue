<script setup lang="ts">
import { computed } from 'vue'
import { moldingMaterialReferences, selectedMoldingMaterial } from '@/lib/internalQuoteMoldingReferences'
import type { MoldingPayload } from '@/lib/internalQuoteSectionPayload'
import { caixingPlanRows, caixingTemplateMaterials, selectCaixingMaterial, type CaixingTemplate } from '@/lib/caixingToolPlan'

const props = defineProps<{ molding: MoldingPayload; referenceSnapshot?: Record<string, unknown>; sku: string; template: CaixingTemplate; disabled?: boolean }>()
const plan = computed(() => {
  const references = moldingMaterialReferences(props.referenceSnapshot)
  const rows = [...props.molding.injection_lines, ...props.molding.blow_lines]
  const prices = rows.map(row => selectedMoldingMaterial(row, references)?.priceHkdLb)
  return caixingPlanRows({ ...props.molding }, props.template, props.sku, prices)
})
const emit = defineEmits<{ manual: [] }>()
function choose(row: (typeof plan.value)[number], event: Event) {
  if (!props.disabled) selectCaixingMaterial(row.source, props.template, row.match, Number((event.target as HTMLSelectElement).value))
}
</script>

<template>
  <section class="payload-block">
    <header><div><strong>彩星 Tool Plan</strong><span>{{ template === 'plush' ? '毛绒' : '塑胶' }}客表 · 注塑周期＝86400 ÷ 目标数，吹气按 22 小时成品件数换算</span></div></header>
    <div class="payload-table-scroll">
      <table class="wide">
        <thead><tr><th>Ref</th><th>工艺</th><th>模号</th><th>零件</th><th>SKU</th><th>Cav. 胶件数</th><th>Up 套数</th><th>净重 g</th><th>材料</th><th>客户材料编号</th><th>机型</th><th>周期 s</th></tr></thead>
        <tbody><tr v-for="({ source, fields, match }, index) in plan" :key="fields.ref_no">
          <td>{{ fields.ref_no }}</td><td>{{ fields.process_type }}</td><td>{{ fields.tool_no || '—' }}</td><td>{{ fields.description }}</td>
          <td>{{ fields.sku_no || '待填业务货号' }}</td><td>{{ fields.cavities || '待填出模数' }}</td><td>{{ fields.up || '待填出数' }}</td>
          <td>{{ fields.net_weight_g || '待填净重' }}</td><td>{{ source.material }}</td>
          <td><span v-if="match.automatic || disabled">{{ fields.material_code || '待选编号' }}</span>
            <select v-else :value="fields.material_code" :aria-label="`第 ${fields.ref_no} 行客户材料编号`" @change="choose(plan[index]!, $event)">
              <option :value="0">{{ match.alternate ? '同料不同价，请选本单备用编号' : '请选择编号' }}</option>
              <option v-for="code in match.options" :key="code" :value="code">{{ code }} · {{ caixingTemplateMaterials[template][code - 1] || '空位' }}{{ match.alternate ? ` → ${match.label}` : '' }}</option>
            </select>
          </td>
          <td>{{ fields.machine_size || '待选机型' }}</td><td>{{ fields.cycle_time_seconds ? Number(fields.cycle_time_seconds.toFixed(4)) : '待补目标数或出数' }}</td>
        </tr><tr v-if="!plan.length"><td colspan="12" class="empty">填写注塑或吹气报价后，Tool Plan 会自动列出。</td></tr></tbody>
      </table>
    </div>
    <details v-if="!disabled" class="manual"><summary>手工工艺方案</summary><p>整份 Tool Plan 需手工编排（如含 CP、DC 或 RC）时使用。</p><button type="button" @click="emit('manual')">使用手工 Tool Plan</button></details>
  </section>
</template>

<style scoped>
.payload-block { overflow: hidden; border: 1px solid #dbe5ea; border-radius: 11px; background: white; }
header { padding: 10px 12px; border-bottom: 1px solid #e2e8f0; background: #f8fafc; }
header div { display: grid; gap: 2px; }
header strong { font-size: 13px; color: #334155; }
header span, .empty { color: #64748b; font-size: 12px; }
.payload-table-scroll { overflow-x: auto; }
table { min-width: 890px; width: 100%; border-collapse: collapse; font-size: 12px; }
th, td { padding: 6px 8px; text-align: left; border-bottom: 1px solid #e2e8f0; }
th { background: #eef2f6; white-space: nowrap; }
select { border: 1px solid #94a3b8; border-radius: 6px; padding: 4px; }
.manual { margin: 8px 12px; color: var(--muted-foreground, #475569); font-size: 12px; }
.manual summary { cursor: pointer; }
.manual p { margin: 6px 0; }
</style>
