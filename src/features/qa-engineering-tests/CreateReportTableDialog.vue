<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { FileSpreadsheet } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { shanghaiToday } from './catalog'
import { reportDownloadSeries, reportName, type ReportKind, type ReportSample } from './ep/reportName'
import {
  CUSTOMER_TABLE_TEMPLATES,
  customerTableCell,
  customerTemplate,
} from './customerTableTemplates'
import type { QaEngineeringTest } from './types'

const props = defineProps<{
  open: boolean
  busy: boolean
  moduleLabel: string
  factory: string
  reportKind?: ReportKind
  records: QaEngineeringTest[]
  initialCustomerId?: string
}>()

const emit = defineEmits<{
  'update:open': [open: boolean]
  create: [payload: {
    customerName: string
    fileName: string
    sample?: ReportSample
    rows: string[][]
    rowCount: number
  }]
}>()

const customerId = ref(props.initialCustomerId ?? 'zuru')
const today = ref(shanghaiToday())
const blankSample = () => ({ customer: '', sku: '', name: '' })
const custom = ref<ReportSample>(blankSample())
const sample = computed<ReportSample>(() => props.records.length === 1 ? props.records[0]!.sample : custom.value)
const suggestedName = computed(() => props.reportKind && reportName(props.reportKind, sample.value, today.value))
const previewName = computed(() => {
  if (!props.open || !suggestedName.value) return ''
  const filename = suggestedName.value + '.xlsx'
  return reportDownloadSeries(filename, props.factory)?.next().filename ?? filename
})

watch(() => props.open, (open) => {
  if (open) {
    customerId.value = props.initialCustomerId ?? 'zuru'
    custom.value = blankSample()
    today.value = shanghaiToday()
  }
})

const template = computed(() => customerTemplate(customerId.value))
const previewRecords = computed(() => props.records.slice(0, 4))

const previewRows = computed(() => previewRecords.value.map((record, index) => (
  template.value.columns.map(column => customerTableCell(record, column.key, index))
)))

const exportRows = computed<string[][]>(() => [
  [`${template.value.name} · ${props.moduleLabel} 测试表格`],
  [`模板：${template.value.name} · ${template.value.description}`],
  [`生成日期：${today.value}`],
  [],
  template.value.columns.map(column => column.label),
  ...props.records.map((record, index) => (
    template.value.columns.map(column => customerTableCell(record, column.key, index))
  )),
])

function generate() {
  today.value = shanghaiToday()
  const safeModule = props.moduleLabel.replace(/[/\\]/g, '_')
  emit('create', {
    customerName: template.value.name,
    fileName: suggestedName.value ? suggestedName.value + '.xlsx'
      : `QA工程测试_${safeModule}_${template.value.name}_${today.value.replaceAll('-', '')}.xlsx`,
    sample: props.reportKind && props.records.length !== 1 ? { ...custom.value } : undefined,
    rows: exportRows.value,
    rowCount: props.records.length,
  })
}
</script>

<template>
  <Dialog :open="open" @update:open="(value: boolean) => emit('update:open', value)">
    <DialogContent class="qae-create-table-dialog">
      <DialogHeader class="qae-create-table-dialog__head">
        <p class="qae-eyebrow">CUSTOMER REPORT TABLE</p>
        <DialogTitle class="qae-create-table-dialog__title">创建客户表格</DialogTitle>
        <DialogDescription class="qae-create-table-dialog__desc">
          Excel 首页为 QA 测试申请单，第二张工作表按所选客户模板列出当前筛选的测试明细。
        </DialogDescription>
      </DialogHeader>

      <div class="qae-create-table-dialog__body">
        <div class="qae-create-table-dialog__controls">
          <label class="qae-field qae-create-table-dialog__field">
            <span>客户模板</span>
            <select v-model="customerId" :disabled="busy">
              <option v-for="candidate in CUSTOMER_TABLE_TEMPLATES" :key="candidate.id" :value="candidate.id">
                {{ candidate.name }}
              </option>
            </select>
          </label>

          <div class="qae-create-table-dialog__summary">
            <span>当前模块</span>
            <strong>{{ moduleLabel }}</strong>
            <span>表格数据</span>
            <strong>{{ records.length }} 条</strong>
          </div>
        </div>

        <div class="qae-create-table-dialog__template">
          <div>
            <span class="qae-eyebrow">TEMPLATE</span>
            <strong>{{ template.name }}</strong>
            <p>{{ template.description }}</p>
          </div>
          <FileSpreadsheet :size="22" aria-hidden="true" />
        </div>

        <div class="qae-create-table-dialog__preview">
          <table>
            <caption class="sr-only">{{ template.name }} 表格预览</caption>
            <thead>
              <tr>
                <th v-for="column in template.columns" :key="column.key" scope="col">{{ column.label }}</th>
              </tr>
            </thead>
            <tbody v-if="previewRows.length">
              <tr v-for="(row, rowIndex) in previewRows" :key="previewRecords[rowIndex]!.id">
                <td v-for="(cell, columnIndex) in row" :key="`${rowIndex}-${columnIndex}`">{{ cell }}</td>
              </tr>
            </tbody>
            <tbody v-else-if="!reportKind">
              <tr>
                <td :colspan="template.columns.length" class="qae-create-table-dialog__empty">
                  当前模块没有记录，仍可生成只有表头的模板表格。
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="reportKind && records.length !== 1" class="cover-fields">
          <label>首页客户<input v-model="custom.customer" :disabled="busy" placeholder="填写客户名称" maxlength="32767"></label>
          <label>货号<input v-model="custom.sku" :disabled="busy" placeholder="填写货号" maxlength="32767"></label>
          <label>产品名称<input v-model="custom.name" :disabled="busy" placeholder="填写产品名称" maxlength="32767"></label>
        </div>
        <div v-if="suggestedName" class="filename">
          <p>文件名预览</p>
          <strong>{{ previewName }}</strong>
          <p>{{ records.length === 1 ? '使用当前样品资料。' : records.length ? '可选填首页资料，明细保持不变。' : '可选填首页资料，明细页只含表头。' }}同名文件的序号自动递增。</p>
        </div>
        <p v-else class="qae-create-table-dialog__note">
          只有一条记录时，首页会带入该样品资料。多条记录共用一张留空的申请单，方便在 WPS 中填写。
        </p>
      </div>

      <DialogFooter class="qae-create-table-dialog__foot">
        <Button variant="outline" size="sm" @click="emit('update:open', false)">取消</Button>
        <Button size="sm" :disabled="busy" @click="generate">
          <FileSpreadsheet class="size-4" aria-hidden="true" />
          {{ busy ? '正在生成…' : '新建表格' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
.cover-fields { display: flex; flex-wrap: wrap; gap: 10px; }
.cover-fields label { display: grid; gap: 4px; flex: 1 1 165px; min-width: 0; font-size: 12px; }
.cover-fields input { width: 100%; min-width: 0; padding: 7px 10px; border: 1px solid #cbd9df; border-radius: 6px; }
.filename { min-width: 0; overflow-wrap: anywhere; font-size: 12px; }
.filename p { margin: 3px 0; color: #536a78; font-size: 11px; }
.filename strong { color: #006557; }
@media (max-width: 560px) {
  .cover-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
  .cover-fields label:last-child { grid-column: 1 / -1; }
  .qae-create-table-dialog__body { gap: 8px; padding: 6px 0; }
  .qae-create-table-dialog__template .qae-eyebrow { display: none; }
  .qae-create-table-dialog__template { padding: 8px 12px; }
}
</style>
