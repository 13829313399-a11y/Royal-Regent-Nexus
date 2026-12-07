<script setup lang="ts">
import { computed } from 'vue'
import { Download } from '@lucide/vue'
import { publicAsset } from '../deployment'
const templates = {
  engineering: ['产品转移工程表', '下载工程表模板'],
  tools: ['工具及非生产物料', '下载物料模板'],
  quotes: ['供应商报价', '下载报价模板'],
  shipments: ['走货明细', '下载走货模板'],
} as const
const props = defineProps<{ kind: keyof typeof templates; size?: 'small' }>()
const template = computed(() => templates[props.kind])
const href = computed(() => publicAsset(import.meta.env.BASE_URL, 'import-templates/' + props.kind + '.xlsx'))
</script>
<template>
  <a
    class="indo-btn"
    data-variant="outline"
    :data-size="size === 'small' ? 'sm' : 'md'"
    :href="href"
    :download="template[0] + '导入模板.xlsx'"
  >
    <Download :size="15" />
    {{ template[1] }}
  </a>
</template>
