<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  ArrowRight,
  CalendarClock,
  Check,
  ClipboardCheck,
  FileText,
  Paperclip,
  RotateCcw,
  ShieldCheck,
  X,
} from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import StatusPill from '@/components/common/StatusPill.vue'
import {
  QA_FACTORY_LABEL,
  QA_VERDICT_LABEL,
  displayStatusMeta,
  dueDateLabel,
  isTestComplete,
  judgedItemCount,
  itemLimitLabel,
  recordVerdict,
  testTypeDefinition,
} from './catalog'
import type { QaEngineeringTest, QaEngineeringVerdict, QaItemResult } from './types'
import TestItemEntry from './TestItemEntry.vue'
import TestTypeGlyph from './TestTypeGlyph.vue'

const props = withDefaults(defineProps<{
  record: QaEngineeringTest | null
  today: string
  disabled?: boolean
  epBusy?: boolean
  epPreviewOnly?: boolean
  epMessage?: string
  fileError?: string
}>(), {
  disabled: false,
})

const emit = defineEmits<{
  'update-item': [itemId: string, payload: { value?: number | null; result?: QaItemResult | null }]
  save: []
  submit: []
  approve: []
  return: [reason: string]
  'preview-report': []
  'open-ep': []
}>()

const returnOpen = ref(false)
const returnReason = ref('')
const returnError = ref('')
const approveOpen = ref(false)
watch(() => props.record?.id, () => {
  returnOpen.value = false
  returnReason.value = ''
  returnError.value = ''
  approveOpen.value = false
})

const definition = computed(() => (props.record ? testTypeDefinition(props.record.type, props.record.epReport?.kind === 'paper' ? 'paper-01' : props.record.epReport?.kind === 'salt-spray' ? 'salt-01' : undefined) : null))
const wpsReport = computed(() => props.record?.type === 'ep' || Boolean(props.record?.epReport?.kind))
const locked = computed(() => props.disabled
  || props.record?.status === 'review'
  || props.record?.status === 'archived')
const judged = computed(() => (props.record ? judgedItemCount(props.record) : 0))
const total = computed(() => props.record?.items.length ?? 0)
const progress = computed(() => (total.value ? Math.round((judged.value / total.value) * 100) : 0))
const liveVerdict = computed<QaEngineeringVerdict | null>(() => {
  if (!props.record) return null
  if (props.record.status === 'review' || props.record.status === 'archived') return props.record.verdict
  return recordVerdict(props.record)
})
const canSubmit = computed(() => Boolean(
  props.record
  && !props.disabled
  && (props.record.status === 'pending' || props.record.status === 'testing')
  && isTestComplete(props.record),
))
const due = computed(() => (props.record ? dueDateLabel(props.record.dueDate, props.today) : null))
const numericItems = computed(() => props.record?.items.filter(item => item.kind === 'numeric' && item.limit !== undefined) ?? [])

function submitReturn() {
  const reason = returnReason.value.trim()
  if (reason.length < 4) {
    returnError.value = '请填写至少 4 个字的退回原因，说明需要补充的测试或证据。'
    return
  }
  returnError.value = ''
  emit('return', reason)
  returnOpen.value = false
  returnReason.value = ''
}

function confirmApprove() {
  approveOpen.value = false
  emit('approve')
}
</script>

<template>
  <section v-if="record" :key="record.id" class="qae-panel qae-detail" aria-labelledby="qae-detail-title">
    <div class="qae-detail__grid">
      <div class="qae-detail__main">
        <header class="qae-detail__head">
          <div class="qae-detail__identity">
            <span
              class="qae-plate"
              :style="{ '--qae-type-accent': definition?.accent }"
              aria-hidden="true"
            >
              <TestTypeGlyph :type="record.type" :size="30" />
            </span>
            <div class="min-w-0">
              <div class="qae-detail__code-line">
                <span class="qae-code">{{ record.id }}</span>
                <span class="qae-dot" aria-hidden="true">·</span>
                <span>{{ definition?.name }}</span>
                <span v-if="record.priority === 'urgent'" class="qae-urgent-tag">加急</span>
              </div>
              <h2 id="qae-detail-title" class="qae-detail__sample">{{ record.sample.name }}</h2>
              <p class="qae-detail__sub">
                {{ record.sample.customer }} · {{ record.sample.sku }} · 批次 {{ record.sample.batch }}
              </p>
            </div>
          </div>

          <div class="qae-detail__status">
            <StatusPill
              :label="displayStatusMeta(record).label"
              :tone="displayStatusMeta(record).tone"
            />
            <span class="qae-due" :class="{ 'is-overdue': due?.overdue }">
              <CalendarClock :size="14" aria-hidden="true" />
              {{ due?.text }}
            </span>
            <Button v-if="wpsReport && (record.type === 'ep' || record.epWorkbookId) && (locked || epPreviewOnly)" variant="outline" size="sm" @click="emit('open-ep')">
              <FileText class="size-4" aria-hidden="true" />{{ record.epReviewVersion && !record.epReviewDigest ? '预览当前工作表' : record.epReport?.kind === 'paper' ? '预览老化/跌落报告' : record.type === 'salt-spray' ? '预览盐雾报告' : '预览 ' + record.stage + ' 报告' }}
            </Button>
            <Button
              v-else-if="record.status === 'archived'"
              variant="outline"
              size="sm"
              @click="emit('preview-report')"
            >
              <FileText class="size-4" aria-hidden="true" />
              报告预览
            </Button>
          </div>
        </header>

        <div v-if="disabled" class="qae-disabled-banner" role="status">
          <ShieldCheck :size="16" aria-hidden="true" />
          <div>
            <strong>该测试单已停用</strong>
            <p>停用记录保留历史与报告，不进入在测、待审核和逾期统计；可在列表中重新启用。</p>
          </div>
        </div>

        <div v-if="record.returnReason && record.status === 'testing'" class="qae-return-banner" role="alert">
          <RotateCcw :size="16" aria-hidden="true" />
          <div>
            <strong>审核已退回</strong>
            <p>{{ record.returnReason }}</p>
          </div>
        </div>

        <section class="qae-section" aria-labelledby="qae-sample-title">
          <div class="qae-section__head">
            <h3 id="qae-sample-title">样品与来源</h3>
            <span class="qae-section__hint">送测单 {{ record.requestNo }}</span>
          </div>
          <dl class="qae-facts">
            <div v-if="record.brand"><dt>品牌</dt><dd>{{ record.brand }}</dd></div>
            <div v-if="record.documentName"><dt>文档名称</dt><dd class="qae-document-name">{{ record.documentName }}</dd></div>
            <div><dt>客户</dt><dd>{{ record.sample.customer }}</dd></div>
            <div><dt>货号</dt><dd class="qae-mono">{{ record.sample.sku }}</dd></div>
            <div><dt>批次</dt><dd class="qae-mono">{{ record.sample.batch }}</dd></div>
            <div><dt>送测数量</dt><dd>{{ record.sample.quantity }} 件</dd></div>
            <div><dt>来源</dt><dd>{{ record.sample.source }}</dd></div>
            <div><dt>厂区</dt><dd>{{ QA_FACTORY_LABEL[record.sample.factoryId] }}</dd></div>
          </dl>
        </section>

        <p v-if="fileError" role="status">{{ fileError }}</p>

        <section class="qae-section" aria-labelledby="qae-protocol-title">
          <div class="qae-section__head">
            <h3 id="qae-protocol-title">测试规程</h3>
            <span class="qae-section__hint">{{ record.standard }}</span>
          </div>
          <dl class="qae-protocol">
            <div class="qae-protocol__method">
              <dt>方法 / 条件</dt>
              <dd>{{ record.method }}</dd>
            </div>
            <div><dt>测试员</dt><dd>{{ record.owner }}</dd></div>
            <div><dt>复核人</dt><dd>{{ record.reviewer }}</dd></div>
          </dl>
        </section>

        <section class="qae-section" aria-labelledby="qae-items-title">
          <div class="qae-section__head">
            <h3 id="qae-items-title">测试项与实测</h3>
            <span class="qae-section__hint" aria-live="polite">{{ judged }}/{{ total }} 项已判定</span>
          </div>

          <div
            class="qae-progress"
            role="progressbar"
            :aria-valuenow="progress"
            aria-valuemin="0"
            aria-valuemax="100"
            :aria-label="`测试项完成度 ${progress}%`"
          >
            <span :style="{ width: `${progress}%` }" />
          </div>

          <fieldset class="qae-items-fieldset">
            <legend class="sr-only">测试项实测值及判定</legend>
            <ul class="qae-items">
              <TestItemEntry
                v-for="item in record.items"
                :key="item.id"
                :item="item"
                :readonly="locked"
                @value="emit('update-item', item.id, { value: $event })"
                @result="emit('update-item', item.id, { result: $event })"
              />
            </ul>
          </fieldset>

          <p v-if="locked" class="qae-lock-note">
            <ShieldCheck :size="15" aria-hidden="true" />
            {{ disabled
              ? '已停用，实测值与判定只读。'
              : record.status === 'review'
                ? '已提交审核，实测值锁定；退回后可继续修改。'
                : '已归档，实测值与判定只读。' }}
          </p>
        </section>

        <footer class="qae-detail__footer">
          <div class="qae-verdict-summary" role="status" aria-live="polite">
            <span class="qae-verdict-summary__label">当前判定</span>
            <span
              v-if="liveVerdict"
              class="qae-verdict-summary__value"
              :data-verdict="liveVerdict"
            >
              {{ QA_VERDICT_LABEL[liveVerdict] }}
            </span>
            <span v-else class="qae-verdict-summary__value" data-verdict="pending">待完成</span>
            <span class="qae-verdict-summary__hint">
              {{ liveVerdict === 'fail' ? '存在不合格项，提交后由 QA 主管复核处置。' : '全部项目有结果后即可提交审核。' }}
            </span>
          </div>

          <div v-if="!disabled && (record.status === 'pending' || record.status === 'testing')" class="qae-detail__actions">
            <Button v-if="wpsReport && !epPreviewOnly" size="sm" :disabled="epBusy" @click="emit('open-ep')">
              <FileText class="size-4" aria-hidden="true" />{{ epBusy ? '正在打开 WPS…' : '用 WPS 填写' }}
            </Button>
            <Button variant="outline" size="sm" @click="emit('save')">保存草稿</Button>
            <Button size="sm" :disabled="!canSubmit" @click="emit('submit')">
              <ClipboardCheck class="size-4" aria-hidden="true" />
              提交审核
              <ArrowRight class="size-4" aria-hidden="true" />
            </Button>
          </div>
        </footer>
        <p v-if="wpsReport && epMessage" class="qae-ep-file-message" role="status">{{ epMessage }}</p>

        <p v-if="!disabled && (record.status === 'testing' || record.status === 'pending')" class="qae-submit-hint">
          {{ canSubmit ? '提交后实测锁定，等待 QA 主管复核。' : '还有项目未判定，完成全部实测后才能提交。' }}
        </p>

        <section v-if="!disabled && record.status === 'review'" class="qae-review" aria-labelledby="qae-review-title">
          <div class="qae-review__head">
            <div>
              <p class="qae-eyebrow">SUPERVISOR REVIEW</p>
              <h3 id="qae-review-title">QA 主管复核</h3>
              <p class="qae-review__hint">演示：以 QA 主管身份操作。通过后归档并生成报告号；退回需填写原因。</p>
            </div>
            <ClipboardCheck :size="22" aria-hidden="true" />
          </div>

          <div v-if="!returnOpen && !approveOpen" class="qae-review__actions">
            <Button variant="outline" size="sm" @click="returnOpen = true">
              <X class="size-4" aria-hidden="true" />
              退回修改
            </Button>
            <Button size="sm" @click="approveOpen = true">
              <Check class="size-4" aria-hidden="true" />
              通过并归档
            </Button>
          </div>

          <div v-else-if="approveOpen" class="qae-confirm" role="group" aria-label="确认通过并归档">
            <p>确认通过本测试单？归档后实测只读，并生成正式报告号。</p>
            <div>
              <Button variant="ghost" size="sm" @click="approveOpen = false">取消</Button>
              <Button size="sm" @click="confirmApprove">
                <Check class="size-4" aria-hidden="true" />
                确认通过
              </Button>
            </div>
          </div>

          <div v-else class="qae-return-form">
            <label for="qae-return-reason">退回原因</label>
            <textarea
              id="qae-return-reason"
              v-model="returnReason"
              rows="3"
              :aria-invalid="Boolean(returnError)"
              :aria-describedby="returnError ? 'qae-return-error' : undefined"
              placeholder="说明需要补充的测试、照片或复判意见"
            />
            <p v-if="returnError" id="qae-return-error" class="qae-field-error" role="alert">{{ returnError }}</p>
            <div class="qae-return-form__actions">
              <Button variant="ghost" size="sm" @click="returnOpen = false; returnError = ''">取消</Button>
              <Button variant="destructive" size="sm" @click="submitReturn">
                <RotateCcw class="size-4" aria-hidden="true" />
                确认退回
              </Button>
            </div>
          </div>
        </section>

        <section v-if="record.status === 'archived'" class="qae-archive" aria-labelledby="qae-archive-title">
          <div class="qae-archive__stamp" :data-verdict="record.verdict ?? 'pass'">
            <span>{{ record.verdict ? QA_VERDICT_LABEL[record.verdict] : '已归档' }}</span>
            <small>QA ARCHIVED</small>
          </div>
          <div class="qae-archive__body">
            <p class="qae-eyebrow">TEST REPORT</p>
            <h3 id="qae-archive-title">报告 {{ record.reportNo }}</h3>
            <p>归档日期 {{ record.archivedAt }} · 复核人 {{ record.reviewer }}</p>
          </div>
          <Button variant="outline" size="sm" @click="wpsReport && (record.type === 'ep' || record.epWorkbookId) ? emit('open-ep') : emit('preview-report')">
            <FileText class="size-4" aria-hidden="true" />
            查看报告
          </Button>
        </section>
      </div>

      <aside class="qae-detail__aside" aria-label="方法示意、附件与流转">
        <section class="qae-aside-block qae-method-plate">
          <div class="qae-method-plate__art" :style="{ '--qae-type-accent': definition?.accent }">
            <TestTypeGlyph :type="record.type" :size="58" />
          </div>
          <p class="qae-eyebrow">METHOD</p>
          <h3>{{ definition?.name }}</h3>
          <p class="qae-method-plate__summary">{{ definition?.summary }}</p>
          <dl class="qae-method-plate__facts">
            <div><dt>标准</dt><dd>{{ record.standard }}</dd></div>
            <div><dt>条件</dt><dd>{{ record.method }}</dd></div>
          </dl>
          <ul v-if="numericItems.length" class="qae-limits">
            <li v-for="item in numericItems" :key="item.id">
              <span>{{ item.name }}</span>
              <strong>{{ itemLimitLabel(item) }}</strong>
            </li>
          </ul>
          <p class="qae-plate-note">方法线稿为界面示意，不是正式工艺图。</p>
        </section>

        <section class="qae-aside-block" aria-labelledby="qae-attachment-title">
          <div class="qae-aside-title">
            <h3 id="qae-attachment-title"><Paperclip :size="15" aria-hidden="true" />证据附件</h3>
            <span>{{ record.attachments.length }}</span>
          </div>
          <ul v-if="record.attachments.length" class="qae-attachments">
            <li v-for="attachment in record.attachments" :key="attachment.name">
              <FileText :size="16" aria-hidden="true" />
              <span class="min-w-0">
                <strong :title="attachment.name">{{ attachment.name }}</strong>
                <small>{{ attachment.meta }}</small>
              </span>
            </li>
          </ul>
          <p v-else class="qae-aside-empty">暂无附件。原型阶段不保存照片和文件。</p>
        </section>

        <section class="qae-aside-block" aria-labelledby="qae-timeline-title">
          <div class="qae-aside-title">
            <h3 id="qae-timeline-title">流转记录</h3>
            <span>{{ record.timeline.length }}</span>
          </div>
          <ol class="qae-timeline">
            <li v-for="event in [...record.timeline].reverse()" :key="event.id">
              <span class="qae-timeline__dot" aria-hidden="true" />
              <div>
                <p class="qae-timeline__action">{{ event.action }}</p>
                <p class="qae-timeline__meta">{{ event.at }} · {{ event.actor }}</p>
                <p v-if="event.note" class="qae-timeline__note">{{ event.note }}</p>
              </div>
            </li>
          </ol>
        </section>
      </aside>
    </div>
  </section>

  <section v-else class="qae-panel qae-empty qae-empty--detail" aria-live="polite">
    <p class="qae-empty__title">选择一张测试单</p>
    <p>从左侧队列选择测试单，查看规程、录入实测并完成判定。</p>
  </section>
</template>

<style scoped>
</style>
