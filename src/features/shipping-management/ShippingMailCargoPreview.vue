<script setup lang="ts">
import { cartonRateLabel, shipmentLineCbm } from './shipmentNumbers'
import type { CargoPreview, MailCargoLine } from './contractMailCargo'

defineProps<{ preview: CargoPreview; multiple: boolean }>()
function size(line: MailCargoLine) {
  const dims = line.cartonDimensions
  const cm = [dims?.cartonLength, dims?.cartonWidth, dims?.cartonHeight]
  return cm.some(Boolean) ? cm.map(value => value ?? '—').join(' × ') : '—'
}
</script>

<template>
  <div class="flex flex-wrap items-center gap-x-5 gap-y-1 rounded-lg bg-emerald-50 px-3 py-2 text-emerald-950">
    <span v-if="multiple">共 <strong>{{ preview.contracts.size }}</strong> 个合同</span>
    <template v-else>
      <span>合同号 <strong>{{ preview.lines[0]?.contract }}</strong></span>
      <span>SO <strong>{{ preview.lines[0]?.so }}</strong></span>
    </template>
    <span>共 <strong>{{ preview.lines.length }}</strong> 行</span>
    <span class="ml-auto text-[11px] text-emerald-800">向右滚动查看外箱尺寸、单箱数据和品牌 →</span>
  </div>
  <div v-if="preview.warnings.length" class="space-y-1 text-amber-800">
    <p v-for="warning in preview.warnings" :key="warning">{{ warning }}</p>
  </div>
  <div class="min-h-0 overflow-auto rounded-lg border border-emerald-100" tabindex="0">
    <table aria-label="待导入的邮件明细" class="w-full whitespace-nowrap text-left text-xs tabular-nums text-slate-800">
      <thead class="sticky top-0 z-10 bg-emerald-50 text-emerald-950">
        <tr>
          <th v-if="multiple" scope="col" class="sticky left-0 bg-emerald-50">合同号</th>
          <th v-if="multiple" scope="col">SO 号码</th>
          <th scope="col" :class="{ 'sticky left-0 bg-emerald-50': !multiple }">备案号</th>
          <th scope="col">洋行</th><th scope="col">客户 PO</th><th scope="col">出货申报货号</th>
          <th scope="col">货物名称</th><th scope="col">数量</th><th scope="col">装箱数</th><th scope="col">箱数</th>
          <th scope="col">总毛重 (kg)</th><th scope="col">总净重 (kg)</th><th scope="col">总体积 (m³)</th>
          <th scope="col">目的国</th><th scope="col">外箱尺寸 (cm)</th><th scope="col">单箱毛重 (kg)</th>
          <th scope="col">单箱净重 (kg)</th><th scope="col">单箱体积 (ft³)</th><th scope="col">品牌</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(line, index) in preview.lines" :key="index" class="border-t border-slate-100 hover:bg-emerald-50/50">
          <th v-if="multiple" scope="row" class="sticky left-0 bg-white font-medium text-emerald-800">{{ line.contract }}</th>
          <td v-if="multiple">{{ line.so }}</td>
          <td class="font-medium text-emerald-800" :class="{ 'sticky left-0 bg-white': !multiple }">
            <span v-if="line.headerOnly" class="rounded bg-amber-50 px-2 py-1 text-amber-800">待补明细</span>
            <template v-else>{{ line.filingCode || '—' }}</template>
          </td>
          <td>{{ line.tradingHouse || '—' }}</td><td>{{ line.po || '—' }}</td><td>{{ line.declareCode || '—' }}</td>
          <td class="min-w-40 max-w-64 break-words whitespace-normal">{{ line.name || '—' }}</td>
          <td>{{ line.quantity ?? '—' }}</td><td>{{ line.coefficient ?? '—' }}</td><td>{{ line.cartons ?? '—' }}</td>
          <td>{{ line.grossWeight ?? '—' }}</td><td>{{ line.netWeight ?? '—' }}</td><td>{{ shipmentLineCbm(line)?.toFixed(2) ?? '—' }}</td>
          <td>{{ line.country || '—' }}</td><td>{{ size(line) }}</td><td>{{ line.grossPerCarton ?? '—' }}</td>
          <td>{{ line.netPerCarton ?? '—' }}</td><td>{{ cartonRateLabel(line) }}</td><td>{{ line.brand || '—' }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
th, td { padding: 0.6rem 0.75rem; }
</style>
