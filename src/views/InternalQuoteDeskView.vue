<script setup lang="ts">
import { BookOpen, Calculator, MessageSquarePlus, MessagesSquare } from '@lucide/vue'
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { RouterView, useRoute, useRouter } from 'vue-router'
import SalesModuleWorkbench from '@/components/modules/sales/SalesModuleWorkbench.vue'
import { useAppStore } from '@/stores/app'
import { factoryContexts } from '@/data/enterpriseMock'
import { useAuthStore } from '@/stores/auth'
import { useInternalQuoteDeskStore } from '@/stores/internalQuoteDesk'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { rememberWorkingVersion } from '@/lib/internalQuoteWorkingVersions'
import { clearQuoteNavigationGuards, registerQuoteNavigationGuard } from '@/features/internal-quote/navigationGuard'
import { quoteDepartments } from '@/features/internal-quote/assistantContext'
import QuoteRecordReadOnly from '@/features/internal-quote/QuoteRecordReadOnly.vue'
import ModuleFeedbackHub from '@/features/module-feedback/ModuleFeedbackHub.vue'
import InternalQuoteTemplateDownloads from '@/components/InternalQuoteTemplateDownloads.vue'

const appStore = useAppStore()
const route = useRoute()
const router = useRouter(), auth = useAuthStore(), quoteStore = useInternalQuoteDeskStore()
const boundary = ref(0), resetting = ref(false), navigationError = ref('')
const feedbackHub = ref<InstanceType<typeof ModuleFeedbackHub> | null>(null)
const showFeedback = ref(false), feedbackUnread = ref(0)
function reportProblem() {
  feedbackHub.value?.openComposer({ page: '内部报价台', section: route.params.quoteId ? '报价协作与输出' : '报价首页',
    quote_id: allowed.value ? String(route.params.quoteId ?? '') : '' })
}
const actorKey = computed(() => JSON.stringify([auth.currentUser?.id,auth.currentUser?.identity?.employment_epoch,
  auth.authorizationVersion,auth.authzMode,getAuthenticationGeneration(),boundary.value]))
const factory = computed(() => typeof route.query.factory === 'string' && route.query.factory !== 'group'
  ? route.query.factory : appStore.activeProductionFactory.id)
const allowed = computed(() => quoteDepartments.some(dept => auth.can('internal_quote:read',factory.value,dept)))
const financial = computed(() => quoteDepartments.some(dept => auth.can('internal_quote:summary_read',factory.value,dept)))
const readOnlyRecord = computed(() => Boolean(route.params.quoteId) && !financial.value)
watch(() => [quoteStore.quoteDetailVerifiedId, route.params.quoteId, auth.currentUser?.id], () => {
  const id = String(route.params.quoteId || '')
  if (!allowed.value || quoteStore.quoteDetailVerifiedId !== id) return
  const quote = quoteStore.getQuoteById(id)
  if (quote && quote.factoryId === factory.value) rememberWorkingVersion(auth.currentUser?.id || '', quote)
})
let resetSequence = 0
function pendingWriteGuard() {
  if (quoteStore.submitting || quoteStore.fileBusy || quoteStore.customerSaving || quoteStore.baselineSaving) {
    navigationError.value = '报价操作尚未完成，请等待结果后再切换页面或厂区。'
    return false
  }
  navigationError.value = ''
  return true
}
onBeforeUnmount(registerQuoteNavigationGuard(pendingWriteGuard))
quoteStore.resetPrivateContext()
quoteStore.activateFactoryContext(factory.value)
appStore.setActiveDepartment('sales-business')

const showUsageGuide = ref(false)
const usageGuideTrigger = ref<HTMLButtonElement | null>(null)
const usageGuideError = ref('')
async function resetWorkspace(clearRecord: boolean) {
  const token = ++resetSequence
  const resettingPath = route.fullPath
  resetting.value = true
  showUsageGuide.value = false
  showFeedback.value = false
  feedbackUnread.value = 0
  navigationError.value = ''
  clearQuoteNavigationGuards()
  registerQuoteNavigationGuard(pendingWriteGuard)
  quoteStore.resetPrivateContext()
  quoteStore.activateFactoryContext(factory.value)
  try {
    await nextTick()
    if (token === resetSequence && clearRecord && route.fullPath === resettingPath && route.params.quoteId) {
      await router.replace({name:'internal-quote-desk-home',query:{factory:factory.value}})
    }
  } finally { if (token === resetSequence) resetting.value = false }
}
const sessionBoundary = () => { boundary.value++ }
window.addEventListener('auth-session-boundary-changed',sessionBoundary)
watch([actorKey, factory, () => String(route.params.quoteId ?? '')], ([actor, nextFactory, id], [oldActor, oldFactory, oldId]) => {
  if (actor !== oldActor || nextFactory !== oldFactory) {
    // A new explicit record link may change factories; a factory-only switch must drop the old record.
    void resetWorkspace(actor !== oldActor || id === oldId)
  }
}, {flush:'sync'})
onBeforeUnmount(() => {
  ++resetSequence
  window.removeEventListener('auth-session-boundary-changed',sessionBoundary)
  clearQuoteNavigationGuards()
  quoteStore.resetPrivateContext()
})
const InternalQuoteUsageGuide = defineAsyncComponent({
  loader: () => import('@/components/InternalQuoteUsageGuide.vue'),
  onError(_error, _retry, fail) {
    usageGuideError.value = '使用教程加载失败，请刷新页面后重试；刷新前请先保存报价内容。'
    void closeUsageGuide()
    fail()
  },
})

function openUsageGuide() {
  usageGuideError.value = ''
  showUsageGuide.value = true
}

async function closeUsageGuide() {
  showUsageGuide.value = false
  await nextTick()
  usageGuideTrigger.value?.focus()
}

const backNavigation = computed(() => {
  const quoteId = String(route.params.quoteId ?? '')
  if (route.name === 'internal-quote-export-summary' && quoteId) {
    return { to: `/modules/sales-business/internal-quote-desk/${quoteId}/summary`, label: '返回汇总与放行' }
  }
  if (route.name === 'internal-quote-summary' && quoteId) {
    return { to: `/modules/sales-business/internal-quote-desk/${quoteId}/collaboration`, label: '返回协作页' }
  }
  if (route.name === 'internal-quote-collaboration') {
    return { to: '/modules/sales-business/internal-quote-desk', label: '返回报价首页' }
  }
  return { to: '/modules/sales-business', label: '业务部模块' }
})

watch(() => route.fullPath, async () => {
  await nextTick()
  window.scrollTo({ top: 0, left: 0, behavior: 'auto' })
}, { immediate: true })
</script>

<template>
  <SalesModuleWorkbench
    title="内部报价台"
    description="业务部与工程部建单，按项目启用责任分段协作核价，主管审核后由业务部最终放行并受控导出。"
    badge="内部成本协作"
    :show-page-header="false"
    factory-context="all"
    :back-to="backNavigation.to"
    :back-label="backNavigation.label"
    wide-layout
  >
    <template #icon><Calculator aria-hidden="true" /></template>
    <div class="internal-quote-desk" data-yl-help="internal-quote.overview">
      <div class="quote-guide-entry">
        <span>建单 · 部门核价 · 汇总与输出</span>
        <div class="quote-guide-actions">
          <button type="button" @click="reportProblem"><MessageSquarePlus aria-hidden="true" />反馈问题</button>
          <button type="button" :aria-pressed="showFeedback" @click="showFeedback = !showFeedback"><MessagesSquare aria-hidden="true" />{{ showFeedback ? '返回报价' : '反馈与答复' }}<b v-if="feedbackUnread">{{ feedbackUnread > 99 ? '99+' : feedbackUnread }}</b></button>
          <InternalQuoteTemplateDownloads v-if="allowed && !resetting" :key="`${actorKey}:${factory}`" :factory-id="factory"
            :factory-name="factoryContexts.find(item => item.id === factory)?.shortName ?? factory" />
          <button ref="usageGuideTrigger" type="button" aria-label="打开内部报价使用教程" @click="openUsageGuide"><BookOpen aria-hidden="true" />使用教程</button>
        </div>
      </div>
      <p v-if="usageGuideError" role="alert" class="quote-guide-error">{{ usageGuideError }}</p>
      <p v-if="navigationError" role="alert" class="quote-guide-error">{{ navigationError }}</p>
      <div v-show="!showFeedback">
      <p v-if="!allowed || resetting" role="status" class="p-5">{{ resetting ? '正在更新当前账号与厂区的报价工作区…' : '当前账号无此厂区的报价读取权限。' }}</p>
      <RouterView v-else v-slot="{ Component, route: childRoute }">
        <Transition name="quote-route" mode="out-in" appear>
          <div :key="`${actorKey}:${factory}:${String(childRoute.name ?? childRoute.path)}:${String(childRoute.params.quoteId ?? '')}`" class="quote-route-page">
            <QuoteRecordReadOnly v-if="readOnlyRecord" :quote-id="String(childRoute.params.quoteId)" :factory-id="factory" />
            <component :is="Component" v-else />
          </div>
        </Transition>
      </RouterView>
      </div>
      <ModuleFeedbackHub :key="`quote-feedback:${actorKey}:${factory}`" ref="feedbackHub" module="internal-quote"
        :factory-id="factory" :factory-name="factoryContexts.find(item => item.id === factory)?.shortName ?? factory" :active="showFeedback"
        @navigate="showFeedback = true" @unread="feedbackUnread = $event" />
    </div>
    <InternalQuoteUsageGuide v-if="showUsageGuide" :factory-name="appStore.activeFactory.shortName" @close="closeUsageGuide" />
  </SalesModuleWorkbench>
</template>

<style scoped>
.quote-guide-entry { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
.quote-guide-entry > span { font-size: 11px; color: #64748b; }
.quote-guide-entry { flex-wrap: wrap; }
.quote-guide-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.quote-guide-actions button { display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0; border: 1px solid #99f6e4; border-radius: 8px; padding: 7px 11px; background: #f0fdfa; color: #115e59; font-weight: 700; }
.quote-guide-actions button:hover { background: #ccfbf1; }
.quote-guide-actions button:focus-visible { outline: 2px solid #0d9488; outline-offset: 3px; }
.quote-guide-actions b { border-radius: 8px; padding: 0 5px; background: #b45309; color: white; }
.quote-guide-entry svg { width: 16px; height: 16px; }
.quote-guide-error { margin: 0 0 12px; padding: 10px; border-radius: 8px; background: #fff7ed; color: #9a3412; font-size: 12px; }
.internal-quote-desk {
  min-width: 0;
  font-size: 13px;
}

.quote-route-page {
  min-width: 0;
  transform-origin: top center;
}

.quote-route-enter-active,
.quote-route-leave-active {
  transition: opacity 220ms ease, transform 240ms ease, filter 220ms ease;
}

.quote-route-enter-from {
  opacity: 0;
  filter: blur(2px);
  transform: translateY(10px) scale(.995);
}

.quote-route-leave-to {
  opacity: 0;
  filter: blur(1px);
  transform: translateY(-6px) scale(.997);
}

.internal-quote-desk :deep(button),
.internal-quote-desk :deep(a) {
  transition: color 180ms ease, background-color 180ms ease, border-color 180ms ease, box-shadow 180ms ease, opacity 180ms ease, transform 180ms ease;
}

.internal-quote-desk :deep(button:not(:disabled):hover),
.internal-quote-desk :deep(a:hover) {
  transform: translateY(-1px);
}

.internal-quote-desk :deep(button:not(:disabled):active),
.internal-quote-desk :deep(a:active) {
  transform: translateY(0) scale(.98);
}

.internal-quote-desk :deep(button svg),
.internal-quote-desk :deep(a svg) {
  transition: transform 180ms ease;
}

.internal-quote-desk :deep(button:not(:disabled):hover svg),
.internal-quote-desk :deep(a:hover svg) {
  transform: scale(1.08);
}

.internal-quote-desk :deep(input),
.internal-quote-desk :deep(select),
.internal-quote-desk :deep(textarea) {
  font-size: 13px !important;
  transition: color 180ms ease, background-color 180ms ease, border-color 180ms ease, box-shadow 180ms ease;
}

.internal-quote-desk :deep(button) {
  font-size: 13px !important;
}

.internal-quote-desk :deep(a),
.internal-quote-desk :deep(label),
.internal-quote-desk :deep(dt),
.internal-quote-desk :deep(dd) {
  font-size: 12px !important;
}

.internal-quote-desk :deep(small),
.internal-quote-desk :deep(code) {
  font-size: 11px !important;
}

.internal-quote-desk :deep(th) {
  font-size: 11px !important;
}

.internal-quote-desk :deep(td),
.internal-quote-desk :deep(td strong),
.internal-quote-desk :deep(td span),
.internal-quote-desk :deep(td em),
.internal-quote-desk :deep(td b) {
  font-size: 12px !important;
}

.internal-quote-desk :deep(.quote-breadcrumb),
.internal-quote-desk :deep(.quote-stage-notice),
.internal-quote-desk :deep(.quote-page-message),
.internal-quote-desk :deep(.quote-lock-banner),
.internal-quote-desk :deep(.quote-dependency-strip),
.internal-quote-desk :deep(.quote-local-message),
.internal-quote-desk :deep(.quote-backend-note) {
  font-size: 12px !important;
}

.internal-quote-desk :deep(.quote-kpi-grid article > div),
.internal-quote-desk :deep(.quote-kpi-grid article > p),
.internal-quote-desk :deep(.quote-initiator),
.internal-quote-desk :deep(.quote-version),
.internal-quote-desk :deep(.quote-status),
.internal-quote-desk :deep(.quote-progress-cell strong),
.internal-quote-desk :deep(.quote-date),
.internal-quote-desk :deep(.quote-table-footer) {
  font-size: 12px !important;
}

.internal-quote-desk :deep(.quote-collaboration-page span),
.internal-quote-desk :deep(.quote-collaboration-page p),
.internal-quote-desk :deep(.quote-collaboration-page strong),
.internal-quote-desk :deep(.quote-collaboration-page em),
.internal-quote-desk :deep(.quote-collaboration-page b),
.internal-quote-desk :deep(.quote-collaboration-page h3) {
  font-size: 12px !important;
}

.internal-quote-desk :deep(.quote-title-row h1) {
  font-size: 26px !important;
}

.internal-quote-desk :deep(.quote-head-progress strong) {
  font-size: 20px !important;
}

.internal-quote-desk :deep(.quote-editor-title-row h2) {
  font-size: 19px !important;
}

.internal-quote-desk :deep(.quote-section-rail > header strong) {
  font-size: 14px !important;
}

.internal-quote-desk :deep(.quote-live-cost > strong) {
  font-size: 24px !important;
}

.internal-quote-desk :deep(.quote-summary-page span),
.internal-quote-desk :deep(.quote-summary-page p),
.internal-quote-desk :deep(.quote-summary-page small),
.internal-quote-desk :deep(.quote-summary-page em),
.internal-quote-desk :deep(.quote-summary-page dt),
.internal-quote-desk :deep(.quote-summary-page dd),
.internal-quote-desk :deep(.quote-summary-page header strong),
.internal-quote-desk :deep(.quote-export-page span),
.internal-quote-desk :deep(.quote-export-page p),
.internal-quote-desk :deep(.quote-export-page small),
.internal-quote-desk :deep(.quote-export-page em),
.internal-quote-desk :deep(.quote-export-page code),
.internal-quote-desk :deep(.quote-export-page h2) {
  font-size: 12px !important;
}

.internal-quote-desk :deep(.quote-total-card strong) {
  font-size: 22px !important;
}

.internal-quote-desk :deep(.quote-final-release h2) {
  font-size: 18px !important;
}

.internal-quote-desk :deep(.quote-export-kpis strong),
.internal-quote-desk :deep(.quote-integrity-card strong) {
  font-size: 14px !important;
}

.internal-quote-desk :deep(.quote-kpi-grid article),
.internal-quote-desk :deep(.quote-release-grid article),
.internal-quote-desk :deep(.quote-export-kpis article),
.internal-quote-desk :deep(.quote-sheet-list > span),
.internal-quote-desk :deep(.quote-revision-matrix article),
.internal-quote-desk :deep(.quote-view-records article) {
  transition: border-color 200ms ease, box-shadow 200ms ease, transform 200ms ease;
}

.internal-quote-desk :deep(.quote-kpi-grid article:hover),
.internal-quote-desk :deep(.quote-release-grid article:hover),
.internal-quote-desk :deep(.quote-export-kpis article:hover),
.internal-quote-desk :deep(.quote-sheet-list > span:hover),
.internal-quote-desk :deep(.quote-revision-matrix article:hover),
.internal-quote-desk :deep(.quote-view-records article:hover) {
  border-color: #99f6e4;
  box-shadow: 0 12px 24px rgb(15 118 110 / 10%);
  transform: translateY(-2px);
}

@media (prefers-reduced-motion: reduce) {
  .quote-route-enter-active,
  .quote-route-leave-active,
  .internal-quote-desk :deep(button),
  .internal-quote-desk :deep(a),
  .internal-quote-desk :deep(button svg),
  .internal-quote-desk :deep(a svg),
  .internal-quote-desk :deep(.quote-kpi-grid article),
  .internal-quote-desk :deep(.quote-release-grid article),
  .internal-quote-desk :deep(.quote-export-kpis article),
  .internal-quote-desk :deep(.quote-sheet-list > span),
  .internal-quote-desk :deep(.quote-revision-matrix article),
  .internal-quote-desk :deep(.quote-view-records article) {
    transition: none;
  }
}
</style>
