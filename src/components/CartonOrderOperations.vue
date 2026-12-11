<script setup lang="ts">
import { CalendarClock, Copy, FileText, GitBranch, Pencil, Plus, Trash2, Truck, X, Zap } from '@lucide/vue'
import CartonOrderMoreMenu from './CartonOrderMoreMenu.vue'
import CartonOrderMenuItem from './CartonOrderMenuItem.vue'
type ActionKey = 'purchase-order' | 'correction' | 'edit' | 'merge' | 'copy' | 'split' | 'rush' | 'date' | 'replenish' | 'quantity' | 'return-stock' | 'undo-replenish' | 'cancel' | 'delete'
defineProps<{ orderNo: string; disabled?: boolean; actions: { key: ActionKey; visible?: boolean; disabled?: boolean; label?: string; aria?: string; hint?: string; run: () => void }[] }>()
const opened = defineModel<boolean>('open', { default: false })
const config = {
  'purchase-order': ['采购单', '查看或管理采购单', FileText],
  edit: ['修改订单', '发单前补齐或修改订单资料', Pencil],
  correction: ['更正纸品规格', '发单后修正纸质、规格或尺寸', Pencil],
  copy: ['复制订单信息', '带入资料创建一张新单', Copy],
  merge: ['合单 · 新建合同', '把所选正单合并到新合同', GitBranch],
  split: ['拆单 / 拆分记录', '按合同拆分并查看办理记录', GitBranch],
  quantity: ['加减数量', '追加需求，或减少尚未入库的纸品', Plus],
  date: ['调整交期', '更新订单的计划交期', CalendarClock],
  rush: ['催货（急单）', '提醒东康优先办理', Zap],
  replenish: ['补单（原数量不变）', '登记已入库纸品的坏损换补', Plus],
  'undo-replenish': ['撤销补单并回补库存', '撤销未发货补单，冲回原坏损扣库', X],
  'return-stock': ['订单退货', '退回已入库的纸品', Truck],
  cancel: ['取消订单', '停止执行当前订单', X],
  delete: ['删除订单', '移出可删除订单，保留操作记录', Trash2],
} as const
const groups: {label: string; keys: (keyof typeof config)[]}[] = [
  { label: '订单资料', keys: ['purchase-order', 'edit', 'correction', 'copy', 'merge', 'split'] },
  { label: '数量与交期', keys: ['quantity', 'date', 'rush'] },
  { label: '库存与终止', keys: ['replenish', 'undo-replenish', 'return-stock', 'cancel', 'delete'] },
]
</script>
<template>
  <CartonOrderMoreMenu v-if="actions.some(item => item.visible !== false)" :order-no="orderNo" :disabled="disabled" v-model:open="opened">
    <template v-for="group in groups" :key="group.label">
      <div v-if="group.keys.some(key => actions.some(item => item.key === key && item.visible !== false))" role="group" :aria-label="group.label" class="border-b border-slate-100 py-1 last:border-0">
        <p class="px-3 py-1 text-[13px] font-semibold text-slate-500">{{ group.label }}</p>
        <template v-for="key in group.keys" :key="key">
          <CartonOrderMenuItem v-for="action in actions.filter(item => item.key === key && item.visible !== false)" :key="action.key"
            :disabled="disabled || action.disabled" :aria-label="action.aria" :title="action.hint" @select="action.run()">
            <component :is="config[key][2]" class="size-4 shrink-0" />
            <span>{{ action.label || config[key][0] }}<span class="block text-[13px] font-normal text-slate-500">{{ config[key][1] }}</span></span>
          </CartonOrderMenuItem>
        </template>
      </div>
    </template>
  </CartonOrderMoreMenu>
</template>
