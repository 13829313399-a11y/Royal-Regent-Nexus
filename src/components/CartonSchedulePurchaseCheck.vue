<script setup lang="ts">
import CartonOrderActionDialog from './CartonOrderActionDialog.vue'
import type { CartonImportPreviewRow } from '@/api/cartonProcurement'
import { hasMotherClue, hasPauseClue, scheduleAmount } from '@/features/carton-procurement/schedulePurchaseCheck'

defineProps<{ sources: CartonImportPreviewRow[] }>()
const emit = defineEmits<{ confirm: []; close: [] }>()
</script>

<template>
  <CartonOrderActionDialog teleport title="下单前风险核对"
    description="请核对以下排期的暂停或母单线索，确认本次仍需采购后再创建。"
    close-label="关闭下单前风险核对" back-label="返回核对" submit-label="核对后仍然创建"
    @close="emit('close')" @submit="emit('confirm')">
    <ul aria-label="本次采购风险排期" class="divide-y divide-slate-200 text-sm">
      <li v-for="(source, index) in sources" :key="index" class="py-2">
        <p class="font-semibold text-slate-900">
          排期 {{ source.contract_no || source.reference }}
          <span v-if="source.source_sheet && source.source_row != null" class="font-normal text-slate-600">
            · {{ source.source_sheet }} 第 {{ source.source_row }} 行
          </span>
        </p>
        <p v-if="hasPauseClue(source)" class="whitespace-pre-wrap break-words text-amber-900">
          <strong>暂停</strong> · {{ source.note }}
        </p>
        <template v-if="source.mother_hint">
          <p class="text-slate-700">母单 {{ source.mother_hint.contract_no }} · 原采购单 {{ source.mother_hint.order_no }}</p>
          <p v-for="stock in source.mother_hint.stock" :key="stock.packaging_type + stock.unit" class="text-slate-600">
            {{ stock.packaging_type }}（{{ stock.unit }}）净结存 {{ scheduleAmount(stock.balance) }}
          </p>
        </template>
        <p v-else-if="hasMotherClue(source)" class="text-slate-700">请按原表的拆单来源或备注核查母单。</p>
      </li>
    </ul>
  </CartonOrderActionDialog>
</template>
