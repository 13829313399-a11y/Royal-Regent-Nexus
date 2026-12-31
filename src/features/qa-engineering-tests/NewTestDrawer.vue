<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { AlertTriangle, ChevronDown, FlaskConical, Tag, X } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
} from '@/components/ui/drawer'
import {
  QA_CUSTOMERS,
  QA_SOURCES,
  QA_TEST_TYPES,
  SILVERLIT_REPORTS,
  addDays,
  buildTestItems,
  shanghaiToday,
  testTypeDefinition,
} from './catalog'
import type { QaEngineeringTestDraft, QaEngineeringTestPreset, QaEngineeringTestType } from './types'
import TestTypeGlyph from './TestTypeGlyph.vue'
import { epWorkbookName, epWorkbookNameError } from './ep/workbookName'

const props = defineProps<{
  open: boolean
  epBusy?: boolean
  preset?: QaEngineeringTestPreset
}>()

const emit = defineEmits<{
  'update:open': [open: boolean]
  create: [draft: QaEngineeringTestDraft]
  'fill-ep': [draft: QaEngineeringTestDraft]
}>()

const today = shanghaiToday()

function blankDraft(): QaEngineeringTestDraft {
  return {
    brand: '',
    protocol: props.preset?.protocol,
    type: props.preset?.type ?? 'drop',
    stage: props.preset?.stage ?? 'EP',
    sku: '',
    documentName: '',
    epFormat: '01',
    name: props.preset?.name ?? '',
    customer: props.preset?.customer ?? '',
    batch: '',
    quantity: 5,
    source: QA_SOURCES[0],
    dueDate: addDays(today, 3),
    priority: 'normal',
    note: '',
  }
}

const form = reactive<QaEngineeringTestDraft>(blankDraft())
const paper = computed(() => form.protocol === 'paper-01')
const hasWorkbook = computed(() => paper.value || form.type === 'ep' || form.type === 'salt-spray')
const canNameTest = computed(() => !paper.value && (form.type === 'drop' || form.type === 'aging'))
const errors = reactive<Record<'name' | 'sku' | 'dueDate' | 'quantity' | 'documentName', string>>({
  documentName: '',
  name: '',
  sku: '',
  dueDate: '',
  quantity: '',
})
const confirmClose = ref(false)
const brandPickerOpen = ref(false)
const submitAttempted = ref(false)
let returnFocus: HTMLElement | null = null

const protocol = computed(() => paper.value ? 'paper-01' as const : form.type === 'salt-spray' ? 'salt-01' as const : undefined)
const brandReports = computed(() => props.preset?.protocol === 'paper-01'
  ? SILVERLIT_REPORTS.filter(report => report.id === 'paper-01') : SILVERLIT_REPORTS)
const selectedBrandReport = computed(() => brandReports.value.find(report => report.type === form.type
  && (report.type === 'ep' ? report.format === form.epFormat : report.id === protocol.value)))
const definition = computed(() => testTypeDefinition(form.type, protocol.value))
const itemPreview = computed(() => buildTestItems(form.type, 'preview', protocol.value))
const isDirty = computed(() => (
  form.name.trim() !== (props.preset?.name ?? '')
  || form.customer.trim() !== (props.preset?.customer ?? '')
  || form.sku.trim() !== ''
  || Boolean(form.documentName?.trim())
  || Boolean(form.brand)
  || (form.type === 'ep' && form.epFormat !== '01')
  || form.batch.trim() !== ''
  || form.note.trim() !== ''
  || form.type !== (props.preset?.type ?? 'drop')
))

watch(() => props.open, (open) => {
  if (open) {
    returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    Object.assign(form, blankDraft())
    Object.keys(errors).forEach(key => { errors[key as keyof typeof errors] = '' })
    confirmClose.value = false
    brandPickerOpen.value = false
    submitAttempted.value = false
    return
  }
  void nextTick(() => returnFocus?.focus?.())
})

watch(() => [form.name, form.sku, form.dueDate, form.quantity, form.type, form.documentName], () => {
  if (!submitAttempted.value) return
  validate()
})

function validate(): boolean {
  errors.documentName = hasWorkbook.value ? epWorkbookNameError(form.documentName) : ''
  errors.name = form.name.trim() ? '' : '填写样品名称'
  errors.sku = form.sku.trim() ? '' : '填写货号'
  errors.dueDate = form.dueDate ? '' : '选择要求完成日期'
  errors.quantity = Number.isFinite(form.quantity) && form.quantity >= 1 ? '' : '送测数量至少 1 件'
  return !Object.values(errors).some(Boolean)
}

function requestClose() {
  if (isDirty.value && !confirmClose.value) {
    confirmClose.value = true
    return
  }
  closeNow()
}

function closeNow() {
  confirmClose.value = false
  emit('update:open', false)
}

function discardAndClose() {
  confirmClose.value = false
  closeNow()
}

function submit() {
  submitAttempted.value = true
  if (form.brand && !selectedBrandReport.value) {
    brandPickerOpen.value = true
    return
  }
  if (!validate()) return
  if (hasWorkbook.value) {
    if (!props.epBusy) emit('fill-ep', { ...form, protocol: protocol.value, documentName: epWorkbookName(form.documentName) })
    return
  }
  emit('create', { ...form })
  closeNow()
}

function chooseType(type: QaEngineeringTestType) {
  form.type = type
  form.protocol = undefined
  if (form.brand && !selectedBrandReport.value) brandPickerOpen.value = true
}

function chooseBrandReport(id: string) {
  const report = brandReports.value.find(candidate => candidate.id === id)
  if (!report) return
  form.type = report.type
  form.protocol = report.id === 'paper-01' ? 'paper-01' : undefined
  form.epFormat = report.format
}

function chooseBrand(brand: string) {
  form.brand = brand
  if (!brand) form.protocol = props.preset?.protocol
}
</script>

<template>
  <Drawer :open="open" @update:open="(value: boolean) => { if (!value) requestClose() }">
    <DrawerContent
      class="qae-drawer"
      :show-close-button="false"
      :aria-describedby="'qae-new-test-desc'"
    >
      <DrawerHeader class="qae-drawer__head">
        <div>
          <p class="qae-eyebrow">NEW TEST REQUEST</p>
          <DrawerTitle class="qae-drawer__title">新建工程测试单</DrawerTitle>
          <DrawerDescription id="qae-new-test-desc" class="qae-drawer__desc">
            按送测样品开单，选择测试类型后自动带出标准、条件与测试项。
          </DrawerDescription>
        </div>
        <button
          type="button"
          class="qae-icon-close"
          aria-label="关闭新建测试单"
          @click="requestClose"
        >
          <X :size="18" aria-hidden="true" />
        </button>
      </DrawerHeader>

      <div class="qae-drawer__body" :inert="epBusy">
        <p v-if="confirmClose" class="qae-discard-warning" role="alert">
          <AlertTriangle :size="16" aria-hidden="true" />
          <span>有未提交内容。继续填写，或丢弃后关闭。</span>
          <button type="button" class="qae-link-button" @click="confirmClose = false">继续填写</button>
          <button type="button" class="qae-link-button qae-link-button--danger" @click="discardAndClose">丢弃并关闭</button>
        </p>

        <fieldset class="qae-fieldset">
          <legend>测试类型</legend>
          <div class="qae-type-picker">
            <strong v-if="preset?.protocol === 'paper-01'">水溶模胶纸老化/跌落</strong>
            <div v-else class="qae-type-tiles" role="group" aria-label="测试类型">
              <button
                v-for="candidate in QA_TEST_TYPES"
                :key="candidate.id"
                type="button"
                class="qae-type-tile"
                :class="{ 'is-active': form.type === candidate.id }"
                :aria-pressed="form.type === candidate.id"
                :style="{ '--qae-type-accent': candidate.accent }"
                @click="chooseType(candidate.id)"
              >
                <TestTypeGlyph :type="candidate.id" :size="22" />
                <span>{{ candidate.shortName }}</span>
              </button>
            </div>
            <button type="button" class="qae-type-tile qae-brand-toggle" :aria-expanded="brandPickerOpen"
              aria-controls="qae-brand-templates" @click="brandPickerOpen = !brandPickerOpen">
              <Tag :size="20" aria-hidden="true" />
              <span>{{ form.brand ? '品牌 · ' + form.brand : '品牌' }}</span>
            </button>
          </div>
          <div v-show="brandPickerOpen" id="qae-brand-templates" class="qae-brand-templates qae-form-grid">
            <label class="qae-field">
              <span>品牌</span>
              <select :value="form.brand" @change="chooseBrand(($event.target as HTMLSelectElement).value)">
                <option value="">按测试类型开单</option>
                <option value="银辉">银辉</option>
              </select>
            </label>
            <label v-if="form.brand" class="qae-field">
              <span>品牌 WPS 样表</span>
              <select :value="selectedBrandReport?.id || ''" @change="chooseBrandReport(($event.target as HTMLSelectElement).value)">
                <option value="" disabled>请选择银辉样表</option>
                <option v-for="report in brandReports" :key="report.id" :value="report.id">{{ report.label }}</option>
              </select>
            </label>
          </div>
          <p class="qae-type-summary">
            <FlaskConical :size="14" aria-hidden="true" />
            {{ definition.standard }} · {{ definition.method }}
          </p>
        </fieldset>

        <div v-if="canNameTest || hasWorkbook" class="qae-form-grid">
          <label v-if="form.type === 'ep' && !form.brand" class="qae-field">
            <span>EP 表格格式</span>
            <select v-model="form.epFormat">
              <option value="01">01</option>
              <option value="02">02</option>
            </select>
          </label>
          <label class="qae-field">
            <span>文档名称</span>
            <input v-if="canNameTest" v-model="form.documentName" type="text" placeholder="请输入文档名称（选填）" autocomplete="off">
            <span v-else class="qae-input-suffix">
              <input
                v-model="form.documentName"
                type="text"
                autocomplete="off"
                placeholder="留空自动命名"
                :aria-invalid="Boolean(errors.documentName)"
                :aria-describedby="errors.documentName ? 'qae-error-document-name' : undefined"
              >
              <span aria-hidden="true">.xlsx</span>
            </span>
            <small v-if="errors.documentName" id="qae-error-document-name" class="qae-field-error">{{ errors.documentName }}</small>
          </label>
        </div>

        <div class="qae-form-grid">
          <label class="qae-field">
            <span>样品名称 <em>*</em></span>
            <input
              v-model="form.name"
              type="text"
              autocomplete="off"
              placeholder="例如：1:16 遥控越野车"
              :aria-invalid="Boolean(errors.name)"
              :aria-describedby="errors.name ? 'qae-error-name' : undefined"
            >
            <small v-if="errors.name" id="qae-error-name" class="qae-field-error">{{ errors.name }}</small>
          </label>

          <label class="qae-field">
            <span>货号 <em>*</em></span>
            <input
              v-model="form.sku"
              type="text"
              autocomplete="off"
              placeholder="例如：RC-1168"
              :aria-invalid="Boolean(errors.sku)"
              :aria-describedby="errors.sku ? 'qae-error-sku' : undefined"
            >
            <small v-if="errors.sku" id="qae-error-sku" class="qae-field-error">{{ errors.sku }}</small>
          </label>

          <div class="qae-field">
            <label for="qae-customer">客户</label>
            <div class="qae-customer-picker">
              <input id="qae-customer" v-model="form.customer" type="text" autocomplete="off" placeholder="选择或输入客户名称">
              <span class="qae-customer-picker__trigger">
                <ChevronDown :size="16" aria-hidden="true" />
                <select
                  v-model="form.customer"
                  aria-label="选择预设客户"
                  title="选择预设客户"
                >
                  <option v-for="customer in QA_CUSTOMERS" :key="customer" :value="customer">{{ customer }}</option>
                </select>
              </span>
            </div>
          </div>

          <label class="qae-field">
            <span>批次</span>
            <input v-model="form.batch" type="text" autocomplete="off" placeholder="例如：B2611-12">
          </label>

          <label class="qae-field">
            <span>送测数量</span>
            <span class="qae-input-suffix">
              <input v-model.number="form.quantity" type="number" min="1" step="1" inputmode="numeric">
              <span>件</span>
            </span>
            <small v-if="errors.quantity" class="qae-field-error">{{ errors.quantity }}</small>
          </label>

          <label class="qae-field">
            <span>送测来源</span>
            <select v-model="form.source">
              <option v-for="source in QA_SOURCES" :key="source" :value="source">{{ source }}</option>
            </select>
          </label>

          <label class="qae-field">
            <span>要求完成日期 <em>*</em></span>
            <input
              v-model="form.dueDate"
              type="date"
              :min="today"
              :aria-invalid="Boolean(errors.dueDate)"
              :aria-describedby="errors.dueDate ? 'qae-error-due' : undefined"
            >
            <small v-if="errors.dueDate" id="qae-error-due" class="qae-field-error">{{ errors.dueDate }}</small>
          </label>

          <div class="qae-field">
            <span>优先级</span>
            <div class="qae-priority" role="group" aria-label="优先级">
              <button
                type="button"
                :class="{ 'is-active': form.priority === 'normal' }"
                :aria-pressed="form.priority === 'normal'"
                @click="form.priority = 'normal'"
              >
                普通
              </button>
              <button
                type="button"
                :class="{ 'is-active': form.priority === 'urgent' }"
                :aria-pressed="form.priority === 'urgent'"
                @click="form.priority = 'urgent'"
              >
                加急
              </button>
            </div>
          </div>
        </div>

        <label class="qae-field">
          <span>备注</span>
          <textarea
            v-model="form.note"
            rows="3"
            placeholder="送测背景、客户要求、需要重点确认的风险"
          />
        </label>

        <section class="qae-protocol-preview" aria-labelledby="qae-protocol-preview-title">
          <div class="qae-protocol-preview__head">
            <h3 id="qae-protocol-preview-title">规程预览</h3>
            <span>{{ itemPreview.length }} 个测试项</span>
          </div>
          <ul>
            <li v-for="item in itemPreview" :key="item.name">
              <span>{{ item.name }}</span>
              <small>{{ item.kind === 'numeric' ? `${item.comparator === 'lte' ? '≤' : '≥'} ${item.limit} ${item.unit ?? ''}` : '外观/功能判定' }}</small>
            </li>
          </ul>
        </section>

        <p class="qae-drawer__note">
          原型阶段：创建后只保存在当前页面，刷新即恢复演示数据；正式开单字段待现有 Excel/纸质测试单校准。
        </p>
      </div>

      <DrawerFooter class="qae-drawer__footer">
        <Button variant="outline" size="sm" @click="requestClose">取消</Button>
        <Button size="sm" :disabled="epBusy || Boolean(form.brand && !selectedBrandReport)" @click="submit">
          <FlaskConical class="size-4" aria-hidden="true" />
          {{ form.brand && !selectedBrandReport ? '请选择品牌样表' : hasWorkbook ? (epBusy ? '正在打开 WPS…' : '创建并用 WPS 填写') : '创建测试单' }}
        </Button>
      </DrawerFooter>
    </DrawerContent>
  </Drawer>
</template>
