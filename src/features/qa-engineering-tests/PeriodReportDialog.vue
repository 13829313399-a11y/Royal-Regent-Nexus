<script setup lang="ts">
import { computed } from 'vue'
import { FileText, X } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { QA_VERDICT_LABEL, displayStatusMeta, testTypeDefinition } from './catalog'
import type { QaEngineeringTest } from './types'

interface PeriodSummary {
  label: string
  range: string
  total: number
  inProgress: number
  review: number
  archived: number
  passRate: string
  overdue: number
}

const props = defineProps<{
  open: boolean
  kind: 'week' | 'month' | null
  factoryLabel: string
  summary: PeriodSummary | null
  records: QaEngineeringTest[]
}>()

const emit = defineEmits<{
  'update:open': [open: boolean]
  export: [kind: 'week' | 'month']
}>()

const title = computed(() => `QA 工程测试 · ${props.summary?.label ?? ''}`)
const metrics = computed(() => [
  { label: '测试单', value: props.summary?.total ?? 0 },
  { label: '在测', value: props.summary?.inProgress ?? 0 },
  { label: '待审核', value: props.summary?.review ?? 0 },
  { label: '已归档', value: props.summary?.archived ?? 0 },
  { label: '合格率', value: props.summary?.passRate ?? '—' },
  { label: '逾期', value: props.summary?.overdue ?? 0 },
])
</script>

<template>
  <Dialog :open="open" @update:open="(value: boolean) => emit('update:open', value)">
    <DialogContent class="qae-period-dialog" :show-close-button="false">
      <DialogHeader class="qae-period-dialog__head">
        <div>
          <p class="qae-eyebrow">PERIOD REPORT</p>
          <DialogTitle class="qae-period-dialog__title">{{ title }}</DialogTitle>
          <DialogDescription class="qae-period-dialog__desc">
            {{ factoryLabel }} · {{ summary?.range }} · 按测试单创建日期统计
          </DialogDescription>
        </div>
        <button type="button" class="qae-icon-close" aria-label="关闭周期报告" @click="emit('update:open', false)">
          <X :size="17" aria-hidden="true" />
        </button>
      </DialogHeader>

      <div class="qae-period-dialog__body">
        <dl class="qae-period-dialog__metrics">
          <div v-for="metric in metrics" :key="metric.label">
            <dt>{{ metric.label }}</dt>
            <dd>{{ metric.value }}</dd>
          </div>
        </dl>

        <div class="qae-period-dialog__table-wrap">
          <table class="qae-period-dialog__table">
            <caption class="sr-only">周期内测试单明细</caption>
            <thead>
              <tr>
                <th scope="col">测试单号</th>
                <th scope="col">阶段</th>
                <th scope="col">类型</th>
                <th scope="col">样品</th>
                <th scope="col">客户</th>
                <th scope="col">负责人</th>
                <th scope="col">状态</th>
                <th scope="col">判定</th>
                <th scope="col">要求完成</th>
              </tr>
            </thead>
            <tbody v-if="records.length">
              <tr v-for="record in records" :key="record.id">
                <td class="qae-mono">{{ record.id }}</td>
                <td>{{ record.stage }}</td>
                <td>{{ testTypeDefinition(record.type).shortName }}</td>
                <td>{{ record.sample.name }}</td>
                <td>{{ record.sample.customer }}</td>
                <td>{{ record.owner }}</td>
                <td>{{ displayStatusMeta(record).label }}</td>
                <td :data-verdict="record.verdict ?? ''">
                  {{ record.verdict ? QA_VERDICT_LABEL[record.verdict] : '未判定' }}
                </td>
                <td>{{ record.dueDate }}</td>
              </tr>
            </tbody>
            <tbody v-else>
              <tr>
                <td colspan="9" class="qae-period-dialog__empty">该周期内没有测试单。</td>
              </tr>
            </tbody>
          </table>
        </div>

        <p class="qae-period-dialog__note">
          <FileText :size="14" aria-hidden="true" />
          原型报告只读取当前页面演示数据；正式周报/月报需接入后端快照和导出权限。
        </p>
      </div>

      <DialogFooter class="qae-period-dialog__foot">
        <Button variant="outline" size="sm" @click="emit('update:open', false)">关闭</Button>
        <Button v-if="kind" size="sm" @click="emit('export', kind)">
          导出 CSV
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
