<script setup lang="ts">
import { computed, nextTick, watch } from 'vue'
import { FileText, Printer } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  QA_FACTORY_LABEL,
  QA_VERDICT_LABEL,
  itemLimitLabel,
  itemValueLabel,
  testTypeDefinition,
} from './catalog'
import type { QaEngineeringTest } from './types'

const props = defineProps<{
  open: boolean
  record: QaEngineeringTest | null
}>()

const emit = defineEmits<{
  'update:open': [open: boolean]
}>()

const definition = computed(() => (props.record ? testTypeDefinition(props.record.type) : null))
let returnFocus: HTMLElement | null = null

watch(() => props.open, (open) => {
  if (open) {
    returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    return
  }
  void nextTick(() => returnFocus?.focus?.())
})
</script>

<template>
  <Dialog :open="open" @update:open="(value: boolean) => emit('update:open', value)">
    <DialogContent v-if="record" class="qae-report-dialog">
      <DialogHeader class="qae-report-dialog__head">
        <div>
          <p class="qae-eyebrow">TEST REPORT PREVIEW</p>
          <DialogTitle class="qae-report-dialog__title">工程测试报告 · {{ record.reportNo }}</DialogTitle>
          <DialogDescription class="qae-report-dialog__desc">
            只读预览。正式报告编号、签核与 PDF 导出待接入后端后启用。
          </DialogDescription>
        </div>
      </DialogHeader>

      <div class="qae-report-scroll">
        <article class="qae-certificate">
          <span class="qae-certificate__watermark" aria-hidden="true">演示</span>

          <header class="qae-certificate__head">
            <div>
              <p class="qae-certificate__brand">华登集团 · ROYAL REGENT</p>
              <h2>{{ record.documentName || 'QA 工程测试报告' }}</h2>
              <p>Engineering Reliability Test Report</p>
            </div>
            <div class="qae-certificate__number">
              <span>报告编号</span>
              <strong>{{ record.reportNo }}</strong>
              <span>厂区</span>
              <strong>{{ QA_FACTORY_LABEL[record.sample.factoryId] }}</strong>
            </div>
          </header>

          <dl class="qae-certificate__meta">
            <div><dt>送测单号</dt><dd>{{ record.requestNo }}</dd></div>
            <div><dt>测试单号</dt><dd>{{ record.id }}</dd></div>
            <div><dt>客户</dt><dd>{{ record.sample.customer }}</dd></div>
            <div><dt>货号</dt><dd>{{ record.sample.sku }}</dd></div>
            <div><dt>样品</dt><dd>{{ record.sample.name }}</dd></div>
            <div><dt>批次</dt><dd>{{ record.sample.batch }}</dd></div>
            <div><dt>送测数量</dt><dd>{{ record.sample.quantity }} 件</dd></div>
            <div><dt>测试类型</dt><dd>{{ definition?.name }}</dd></div>
            <div class="qae-certificate__wide"><dt>测试标准</dt><dd>{{ record.standard }}</dd></div>
            <div class="qae-certificate__wide"><dt>方法 / 条件</dt><dd>{{ record.method }}</dd></div>
          </dl>

          <table class="qae-certificate__table">
            <caption class="sr-only">测试项目、判定依据、实测值与判定结果</caption>
            <thead>
              <tr>
                <th scope="col">测试项目</th>
                <th scope="col">条款</th>
                <th scope="col">判定依据</th>
                <th scope="col">实测值</th>
                <th scope="col">判定</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in record.items" :key="item.id">
                <td>{{ item.name }}</td>
                <td>{{ item.clause }}</td>
                <td>{{ itemLimitLabel(item) }}</td>
                <td>{{ item.kind === 'numeric' ? itemValueLabel(item) : '外观/功能' }}</td>
                <td :data-result="item.result">{{ item.result === 'pass' ? '合格' : item.result === 'fail' ? '不合格' : '未判定' }}</td>
              </tr>
            </tbody>
          </table>

          <div class="qae-certificate__conclusion">
            <div>
              <span>综合判定</span>
              <strong :data-verdict="record.verdict ?? 'pass'">
                {{ record.verdict ? QA_VERDICT_LABEL[record.verdict] : '未判定' }}
              </strong>
              <small>
                依据 {{ record.standard }} 对 {{ record.sample.quantity }} 件样品完成 {{ record.items.length }} 项测试。
              </small>
            </div>
            <div class="qae-certificate__signatures">
              <p><span>测试员</span><strong>{{ record.owner }}</strong></p>
              <p><span>复核人</span><strong>{{ record.reviewer }}</strong></p>
              <p><span>归档日期</span><strong>{{ record.archivedAt ?? '—' }}</strong></p>
            </div>
          </div>

          <footer class="qae-certificate__foot">
            <FileText :size="14" aria-hidden="true" />
            原型版式，仅用于确认报告结构与字段；不作为正式质量证明。
          </footer>
        </article>
      </div>

      <DialogFooter class="qae-report-dialog__foot">
        <p class="qae-report-dialog__hint">
          <Printer :size="14" aria-hidden="true" />
          正式 PDF / 打印在接入后端与权限后提供。
        </p>
        <Button variant="outline" size="sm" @click="emit('update:open', false)">关闭预览</Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
