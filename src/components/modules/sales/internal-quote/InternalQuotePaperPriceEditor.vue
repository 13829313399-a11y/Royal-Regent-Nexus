<script setup lang="ts">
import { computed, ref } from 'vue'
import { createRandomUuidHex } from '@/lib/randomUuid'
import { Plus, Trash2 } from '@lucide/vue'
import InternalQuotePaperNameSelect from './InternalQuotePaperNameSelect.vue'
import type { QuotePaperPrice } from '@/lib/internalQuotePaper'
const rows = defineModel<QuotePaperPrice[]>({ required: true })
const props = withDefaults(defineProps<{ disabled?: boolean; showActions?: boolean }>(), { showActions: true })
const canAdd = computed(() => props.showActions && !props.disabled && rows.value.length < 100)
const addError = ref('')
function add() {
  if (!canAdd.value) return
  addError.value = ''
  try {
    rows.value.push({ key: `paper_${createRandomUuidHex()}`, name: '', price_factor_hkd: '', remark: '' })
  } catch (error) {
    addError.value = error instanceof Error ? error.message : '未能生成纸材编号，请升级浏览器后重试。'
  }
}
</script>
<template>
  <div :class="$slots.header ? 'paper-catalog' : 'paper-editor'">
    <slot name="header" :add="add" :can-add="canAdd" />
    <p v-if="addError" role="alert">{{ addError }}</p>
    <p v-if="!$slots.header">填写经确认的纸材系数；用于现有英寸展开面积 ÷ 1000 的 HKD 箱价计算。税项仍按本单原规则处理。</p>
    <div class="paper-scroll">
      <table>
        <thead>
          <tr>
            <th>纸材名称</th><th>系数 HKD</th><th>来源／适用说明</th>
            <th v-if="showActions" class="paper-actions"><span :class="{ 'sr-only': $slots.header }">操作</span></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, i) in rows" :key="row.key">
            <td><InternalQuotePaperNameSelect v-model="row.name" :disabled="disabled" /></td>
            <td><input :value="row.price_factor_hkd" @input="row.price_factor_hkd = ($event.target as HTMLInputElement).value" :disabled="disabled" type="number" min="0.0001" step="0.0001" aria-label="纸材系数 HKD"></td>
            <td><input v-model="row.remark" :disabled="disabled" maxlength="500" placeholder="供应商、日期或适用产品" aria-label="纸材来源说明"></td>
            <td v-if="showActions" class="paper-actions">
              <button type="button" class="paper-remove" :disabled="disabled" aria-label="删除纸材" @click="rows.splice(i, 1)"><Trash2 aria-hidden="true" :size="$slots.header ? undefined : 16" /></button>
            </td>
          </tr>
          <tr v-if="!rows.length"><td class="paper-empty" :colspan="showActions ? 4 : 3">尚未配置纸材目录，现有报价继续沿用原系数。</td></tr>
        </tbody>
      </table>
    </div>
    <button v-if="!$slots.header && showActions" type="button" :disabled="!canAdd" @click="add"><Plus :size="16" />新增纸材</button>
    <small class="paper-notes">
      <span v-if="$slots.header">箱价（HKD）按英寸展开面积 ÷ 1000 × 已确认的纸材系数计算，税项沿用本单规则。</span>
      <span>删除已选纸材会要求相关纸箱或平卡重新选择。未确认的价格不会自动填入。</span>
    </small>
  </div>
</template>
<style scoped>
.paper-editor { display:grid; gap:12px; }
.paper-editor p, .paper-editor small { color:var(--muted-foreground); }
.paper-editor .paper-scroll { overflow-x:auto; }
.paper-editor table { width:100%; border-collapse:collapse; }
.paper-editor th, .paper-editor td { padding:8px; border-bottom:1px solid var(--border); text-align:left; }
.paper-editor input { min-width:100px; width:100%; padding:8px; border:1px solid var(--input); border-radius:6px; background:var(--background); }
.paper-editor button { display:inline-flex; align-items:center; gap:6px; justify-self:start; padding:8px; border:1px solid var(--border); border-radius:6px; }
.paper-editor button:disabled { opacity:.5; }
</style>
