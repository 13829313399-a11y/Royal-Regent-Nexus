<script setup lang="ts">
import { Button } from '@/components/ui/button'
import type { SubPackage } from '@/api/fabricSubcontract'
const rows = defineModel<SubPackage[]>({ required: true })
</script>

<template>
  <details class="sub-packaging">
    <summary>交接包装明细（选填）</summary>
    <div v-for="(row,index) in rows" :key="index" class="sub-package-row">
      <label>包装单位<select v-model="row.kind" :aria-label="`第 ${index+1} 行包装单位`"><option>饼</option><option>捆</option></select></label>
      <label>件数<input v-model.number="row.count" :aria-label="`第 ${index+1} 行包装件数`" type="number" min="1" max="100000" step="1" required /></label>
      <label>每{{ row.kind }}码数<input v-model.trim="row.quantity_per_package" :aria-label="`第 ${index+1} 行每件码数`" inputmode="decimal" pattern="[0-9]+([.][0-9]{1,6})?" required /></label>
      <Button type="button" variant="ghost" @click="rows.splice(index,1)">移除</Button>
    </div>
    <Button type="button" variant="outline" size="sm" :disabled="rows.length >= 30" @click="rows.push({kind:'饼', count:1, quantity_per_package:''})">添加包装</Button>
  </details>
</template>

<style scoped>
.sub-packaging{border:1px solid var(--border);border-radius:8px;padding:10px 12px}
.sub-packaging summary{cursor:pointer}.sub-packaging[open] summary{margin-bottom:10px}
.sub-package-row{display:grid;grid-template-columns:1fr 1fr 1fr auto;gap:8px;align-items:end;margin-bottom:8px}
@media (max-width:640px){.sub-package-row{grid-template-columns:1fr 1fr}.sub-packaging :is(input,select,button){min-height:44px}}
</style>
