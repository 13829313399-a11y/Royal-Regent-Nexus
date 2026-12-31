<script setup lang="ts">
import { computed } from 'vue'
import { ChevronLeft, ChevronRight } from '@lucide/vue'
import {
  QA_FACTORY_LABEL,
  QA_VERDICT_LABEL,
  displayStatusMeta,
  dueDateLabel,
  formatMonthDay,
  testTypeDefinition,
} from './catalog'
import type {
  QaEngineeringTest,
  QaEngineeringTestInlineDraft,
} from './types'
import TestTypeGlyph from './TestTypeGlyph.vue'

const props = defineProps<{
  records: QaEngineeringTest[]
  total: number
  page: number
  pageSize: number
  loading: boolean
  workbookBusy: boolean
  editingId: string
  draft: QaEngineeringTestInlineDraft | null
  selectedId: string
  selectedIds: string[]
  today: string
  filtersActive: boolean
}>()

const emit = defineEmits<{
  open: [id: string]
  view: [record: QaEngineeringTest]
  edit: [id: string]
  'cancel-edit': []
  'save-edit': []
  disable: [id: string]
  enable: [id: string]
  delete: [id: string]
  'toggle-row': [id: string, checked: boolean]
  'toggle-all': [checked: boolean]
  'patch-draft': [patch: Partial<QaEngineeringTestInlineDraft>]
  'update:page': [page: number]
  'clear-filters': []
}>()

const pageCount = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))
const rangeStart = computed(() => (props.total ? (props.page - 1) * props.pageSize + 1 : 0))
const rangeEnd = computed(() => Math.min(props.page * props.pageSize, props.total))
const allPageSelected = computed(() => (
  props.records.length > 0 && props.records.every(record => props.selectedIds.includes(record.id))
))

function onToggleAll(event: Event) {
  emit('toggle-all', (event.target as HTMLInputElement).checked)
}

function onToggleRow(id: string, event: Event) {
  emit('toggle-row', id, (event.target as HTMLInputElement).checked)
}

function goTo(page: number) {
  const next = Math.min(Math.max(1, page), pageCount.value)
  if (next !== props.page) emit('update:page', next)
}

function dueCell(record: QaEngineeringTest) {
  if (record.status === 'archived' || record.disabled) {
    return { text: formatMonthDay(record.dueDate), overdue: false }
  }
  return dueDateLabel(record.dueDate, props.today)
}

function onOwnerInput(event: Event) {
  emit('patch-draft', { owner: (event.target as HTMLInputElement).value })
}

function onPriorityInput(event: Event) {
  emit('patch-draft', { priority: (event.target as HTMLSelectElement).value as 'normal' | 'urgent' })
}

function onDueInput(event: Event) {
  emit('patch-draft', { dueDate: (event.target as HTMLInputElement).value })
}
</script>

<template>
  <section class="qae-table-panel" aria-labelledby="qae-table-title">
    <h2 id="qae-table-title" class="sr-only">QA 工程测试主数据列表</h2>
    <div class="qae-table-scroll" :aria-busy="loading">
      <table class="qae-table">
        <thead>
          <tr>
            <th scope="col" class="qae-col-select">
              <input
                type="checkbox"
                aria-label="选择当前页测试单"
                :checked="allPageSelected"
                @change="onToggleAll"
              >
            </th>
            <th scope="col" class="qae-col-id">测试单号</th>
            <th scope="col" class="qae-col-type">测试类型</th>
            <th scope="col" class="qae-col-sample">样品名称</th>
            <th scope="col" class="qae-col-sku">货号</th>
            <th scope="col" class="qae-col-customer">客户</th>
            <th scope="col" class="qae-col-factory">厂区</th>
            <th scope="col" class="qae-col-standard">测试标准</th>
            <th scope="col" class="qae-col-owner">负责人</th>
            <th scope="col" class="qae-col-priority">优先级</th>
            <th scope="col" class="qae-col-status">状态</th>
            <th scope="col" class="qae-col-verdict">判定</th>
            <th scope="col" class="qae-col-due">要求完成</th>
            <th scope="col" class="qae-col-actions">操作</th>
          </tr>
        </thead>
        <tbody>
          <template v-if="loading">
            <tr v-for="row in 10" :key="`skeleton-${row}`" class="qae-skeleton-row">
              <td v-for="column in 14" :key="`skeleton-${row}-${column}`">
                <span class="qae-skeleton" :style="{ width: `${[4, 58, 42, 68, 48, 40, 36, 62, 42, 32, 36, 30, 44, 56][column - 1]}%` }" />
              </td>
            </tr>
          </template>

          <template v-else-if="records.length">
            <tr
              v-for="record in records"
              :key="record.id"
              :data-row="record.id"
              class="qae-row"
              :class="{
                'is-disabled': record.disabled,
                'is-selected': record.id === selectedId,
                'is-checked': selectedIds.includes(record.id),
                'is-editing': record.id === editingId,
              }"
              @click="emit('open', record.id)"
            >
              <td class="qae-col-select" @click.stop>
                <input
                  type="checkbox"
                  :aria-label="`选择 ${record.id}`"
                  :checked="selectedIds.includes(record.id)"
                  @change="onToggleRow(record.id, $event)"
                >
              </td>
              <td class="qae-col-id">
                <button
                  type="button"
                  class="qae-id-link"
                  :aria-label="`查看测试单 ${record.id}`"
                  @click.stop="emit('open', record.id)"
                >
                  {{ record.id }}
                </button>
                <small>{{ record.requestNo }}</small>
              </td>
              <td class="qae-col-type">
                <span class="qae-type-cell">
                  <TestTypeGlyph :type="record.type" :size="16" />
                  {{ testTypeDefinition(record.type).shortName }}
                  <span class="qae-stage-chip">{{ record.stage }}</span>
                </span>
              </td>
              <td class="qae-col-sample">
                <span class="qae-cell-strong" :title="record.sample.name">{{ record.sample.name }}</span>
                <small v-if="record.epReport?.documentName" :title="record.epReport.documentName">{{ record.epReport.documentName }}.xlsx</small>
                <small v-else-if="record.documentName" :title="record.documentName">{{ record.documentName }}</small>
                <small>{{ record.sample.batch }}</small>
              </td>
              <td class="qae-col-sku"><span class="qae-mono">{{ record.sample.sku }}</span></td>
              <td class="qae-col-customer">{{ record.sample.customer }}</td>
              <td class="qae-col-factory">{{ QA_FACTORY_LABEL[record.sample.factoryId] }}</td>
              <td class="qae-col-standard">
                <span :title="record.standard">{{ record.standard }}</span>
              </td>
              <td class="qae-col-owner">
                <input
                  v-if="editingId === record.id"
                  class="qae-inline-input"
                  type="text"
                  :value="draft?.owner ?? ''"
                  aria-label="负责人"
                  @click.stop
                  @input="onOwnerInput"
                  @keydown.esc.stop.prevent="emit('cancel-edit')"
                  @keydown.enter.prevent="emit('save-edit')"
                >
                <span v-else>{{ record.owner }}</span>
              </td>
              <td class="qae-col-priority">
                <select
                  v-if="editingId === record.id"
                  class="qae-inline-select"
                  :value="draft?.priority ?? record.priority"
                  aria-label="优先级"
                  @click.stop
                  @change="onPriorityInput"
                >
                  <option value="normal">普通</option>
                  <option value="urgent">加急</option>
                </select>
                <span v-else class="qae-priority-tag" :data-priority="record.priority">
                  {{ record.priority === 'urgent' ? '加急' : '普通' }}
                </span>
              </td>
              <td class="qae-col-status">
                <span class="qae-status-text" :data-tone="displayStatusMeta(record).tone">
                  <span class="qae-status-dot" aria-hidden="true" />
                  {{ displayStatusMeta(record).label }}
                </span>
              </td>
              <td class="qae-col-verdict">
                <span
                  v-if="record.verdict"
                  class="qae-verdict-chip"
                  :data-verdict="record.verdict"
                >
                  {{ QA_VERDICT_LABEL[record.verdict] }}
                </span>
                <span v-else class="qae-muted-cell">—</span>
              </td>
              <td class="qae-col-due">
                <input
                  v-if="editingId === record.id"
                  class="qae-inline-date"
                  type="date"
                  :value="draft?.dueDate ?? record.dueDate"
                  aria-label="要求完成日期"
                  @click.stop
                  @input="onDueInput"
                  @keydown.esc.stop.prevent="emit('cancel-edit')"
                  @keydown.enter.prevent="emit('save-edit')"
                >
                <span v-else class="qae-due-cell" :class="{ 'is-overdue': dueCell(record).overdue }">
                  {{ dueCell(record).text }}
                </span>
              </td>
              <td class="qae-col-actions" @click.stop>
                <template v-if="editingId === record.id">
                  <button type="button" class="qae-text-action is-primary" @click="emit('save-edit')">保存</button>
                  <button type="button" class="qae-text-action" @click="emit('cancel-edit')">取消</button>
                </template>
                <template v-else>
                  <button
                    type="button"
                    class="qae-row-link"
                    :aria-label="`查看 ${record.id}`"
                    :title="record.epWorkbookId ? '用 WPS 打开工作表' : '查看测试单详情'"
                    :disabled="Boolean(record.epWorkbookId) && workbookBusy"
                    @click="emit('view', record)"
                  >
                    查看
                  </button>
                  <span class="qae-row-sep" aria-hidden="true">|</span>
                  <button
                    v-if="!record.disabled"
                    type="button"
                    class="qae-row-link"
                    :aria-label="`编辑 ${record.id}`"
                    @click="emit('edit', record.id)"
                  >
                    编辑
                  </button>
                  <span v-if="!record.disabled" class="qae-row-sep" aria-hidden="true">|</span>
                  <button
                    v-if="record.disabled"
                    type="button"
                    class="qae-row-link is-enable"
                    :aria-label="`启用 ${record.id}`"
                    @click="emit('enable', record.id)"
                  >
                    启用
                  </button>
                  <button
                    v-else
                    type="button"
                    class="qae-row-link is-danger"
                    :aria-label="`停用 ${record.id}`"
                    @click="emit('disable', record.id)"
                  >
                    停用
                  </button>
                  <button
                    type="button"
                    class="qae-row-link is-delete"
                    :aria-label="`删除 ${record.id}`"
                    @click="emit('delete', record.id)"
                  >
                    删除
                  </button>
                </template>
              </td>
            </tr>
          </template>

          <tr v-else>
            <td colspan="14">
              <div class="qae-table-empty" role="status">
                <p class="qae-empty__title">没有匹配的测试单</p>
                <p>调整搜索、类别或状态筛选，或者新增一张测试单。</p>
                <button v-if="filtersActive" type="button" class="qae-link-button" @click="emit('clear-filters')">
                  清除筛选
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <footer class="qae-table-foot">
      <p>
        共 <strong>{{ total }}</strong> 条 · 显示 {{ rangeStart }}-{{ rangeEnd }} 条
      </p>
      <nav class="qae-pagination" aria-label="测试单分页">
        <button
          type="button"
          class="qae-page-button"
          :disabled="page <= 1"
          aria-label="上一页"
          @click="goTo(page - 1)"
        >
          <ChevronLeft :size="15" aria-hidden="true" />
        </button>
        <span class="qae-page-indicator" aria-current="page">{{ page }} / {{ pageCount }}</span>
        <button
          type="button"
          class="qae-page-button"
          :disabled="page >= pageCount"
          aria-label="下一页"
          @click="goTo(page + 1)"
        >
          <ChevronRight :size="15" aria-hidden="true" />
        </button>
      </nav>
    </footer>
  </section>
</template>
