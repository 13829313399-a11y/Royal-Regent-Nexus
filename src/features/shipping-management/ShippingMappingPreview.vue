<script setup lang="ts">
import { computed, onMounted, ref, shallowRef } from 'vue'
import { FocusScope } from 'reka-ui'
import { previewGeneratedDoc, type WorkbookPreviewSheet } from '@/api/shippingMail'
import type { CodeRow } from './shippingCodeMappings'
import ShippingWorkbookPreviewModal from './ShippingWorkbookPreviewModal.vue'

const props = defineProps<{ row: CodeRow; factoryId: string }>()
const emit = defineEmits<{ close: [] }>()
const title = ref(`货号映射 · ${props.row.code}`)
const loading = ref(Boolean(props.row.sourceDocId))
const message = ref('')
const sourceSheets = shallowRef<WorkbookPreviewSheet[]>([])

const recordSheet = computed<WorkbookPreviewSheet>(() => {
  const row = props.row
  return {
    name: '映射记录',
    rows: [
      ['字段', '内容', '字段', '内容'],
      ['货号', row.code, '货名', row.name],
      ['日期', row.date, '合同号', row.contractNo],
      ['客户', row.customer, '箱唛 / PO', row.po],
      ['数量', row.quantity, '箱数', row.cartons],
      ['每箱个数', row.perCarton, '玩具类别', row.category],
      ['每箱毛重（kg）', row.gross, '每箱净重（kg）', row.net],
      ['体积', row.volume, '国家', row.country],
      ['运输公司', row.transport, '车牌号', row.plate],
      ['车次', row.trip, '柜型/T车', row.mode || row.containerMode],
      ['柜型', row.containerType, '柜号', row.containerNo],
      ['封条号', row.sealNo, '港口', row.port],
      ['来源', row.source, '状态', row.status],
      ['备注', row.note],
    ].map(cells => cells.map(value => value || '—')),
  }
})

const displayedSheets = computed(() => {
  if (loading.value) return []
  return sourceSheets.value.length ? sourceSheets.value : [recordSheet.value]
})

onMounted(async () => {
  if (!props.row.sourceDocId) return
  try {
    const result = await previewGeneratedDoc(props.factoryId, props.row.sourceDocId)
    if (result.sheets?.some(sheet => sheet.cells?.length || sheet.rows.length)) {
      sourceSheets.value = result.sheets
      if (result.filename) title.value = result.filename
    } else {
      message.value = '来源表格为空，以下为货号映射记录。'
    }
  } catch {
    message.value = '无法读取来源表格，以下为货号映射记录。可关闭后重试。'
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <Teleport to="body">
    <FocusScope as-child loop trapped>
      <ShippingWorkbookPreviewModal
        :filename="title"
        :sheets="displayedSheets"
        :status-message="loading ? '正在读取来源表格…' : message"
        @close="emit('close')"
        @keydown.esc.stop.prevent="emit('close')"
      />
    </FocusScope>
  </Teleport>
</template>
