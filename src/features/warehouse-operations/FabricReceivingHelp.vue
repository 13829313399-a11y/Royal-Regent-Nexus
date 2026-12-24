<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { Info } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type { WarehousePreviewKind } from './documentPreviews'

defineProps<{ compact?: boolean; actions: { kind: WarehousePreviewKind; label: string }[] }>()
const emit = defineEmits<{ preview: [kind: WarehousePreviewKind] }>()
const help = ref<HTMLDetailsElement>()
function outside(event: Event) {
  if (help.value && !help.value.contains(event.target as Node)) help.value.open = false
}
function toggle() {
  if (help.value?.open) document.addEventListener('pointerdown', outside)
  else document.removeEventListener('pointerdown', outside)
}
function close() {
  if (!help.value?.open) return
  help.value.open = false
  help.value.querySelector('summary')?.focus()
}
onBeforeUnmount(() => document.removeEventListener('pointerdown', outside))
</script>

<template>
  <details ref="help" class="fabric-receiving-help" :class="{ compact }" @toggle="toggle" @keydown.esc="close">
    <summary aria-label="收料说明" title="收料说明"><Info :size="compact ? 17 : 15" aria-hidden="true" /><span v-if="!compact">收料说明</span></summary>
    <div class="fabric-receiving-help-content">
      <strong>按本次实物登记入库</strong>
      <p v-if="compact">按供应商和物料查看待收与复期，从对应采购明细登记本次实收。</p>
      <p>在「待收料」打开「查看采购明细」，或切换到「按采购明细」，从对应行点「登记入库」。也可勾选多条采购明细后批量登记。</p>
      <p>送货单可从「送货单入库」列表打开，也可扫码定位。采购归属暂不明确或尚未导入采购单时，可直接点「无单手动入库」或在送货单收料时选「采购待核对」，之后到「入库记录」补关联。同一批货只登记一次。</p>
      <p>入库录错，到「入库记录」冲销。出库和调仓在「库存台账」办理；车间退料、退给供应商、补回或出库冲销到「收发记录」找原单办理。数量在月结对账汇总，质检由 QC 负责。</p>
      <div class="fabric-receiving-preview"><span>单据样式预览 · 不保存业务</span><Button v-for="action in actions" :key="action.kind" variant="outline" size="sm" @click="emit('preview', action.kind)">{{ action.label }}</Button></div>
    </div>
  </details>
</template>
