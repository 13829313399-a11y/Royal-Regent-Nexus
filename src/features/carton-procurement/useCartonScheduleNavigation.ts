import { computed, ref, shallowRef } from 'vue'
import type { NavigationFailure } from 'vue-router'
import type { ScheduleSummaryLocation, ScheduleSourcePoint } from './scheduleSummary'

type WeeklyCheckMode = 'ORDER_GAP' | 'INSPECTION_REMINDER' | 'HISTORY'
export type ScheduleHistorySource = Pick<ScheduleSourcePoint, 'batch_id'> & Partial<ScheduleSourcePoint> & { candidateSearch?: string }
interface Options {
  factory: () => string
  viewer: () => string
  active: () => boolean
  canLeave: () => boolean
  navigate: () => Promise<NavigationFailure | void>
  closeOrderDetails: () => void
  dashboardCustomer: () => string
  clearLegacyLink: () => Promise<NavigationFailure | void>
  clearSearch: () => void
}

export function useCartonScheduleNavigation(options: Options) {
  const scheduleRulesOpen = ref(false)
  const weeklyCheckMode = ref<WeeklyCheckMode>('ORDER_GAP')
  const showScheduleSummary = computed(() => weeklyCheckMode.value === 'ORDER_GAP')
  const summaryRevision = ref(0)
  const summaryInitialCustomer = ref('')
  const summarySearchSubmit = ref(0)
  const previewScheduleSource = ref<ScheduleHistorySource | null>(null)
  const scheduleSummaryLocation = shallowRef<ScheduleSummaryLocation | null>(null)
  function showCurrentSchedule() {
    scheduleSummaryLocation.value = null
    weeklyCheckMode.value = 'ORDER_GAP'
  }
  function openWeeklyPage(mode: WeeklyCheckMode = 'ORDER_GAP') {
    if (!options.canLeave()) return
    if (mode === 'ORDER_GAP') showCurrentSchedule()
    else weeklyCheckMode.value = mode
    void options.navigate()
  }
  function leaveLegacyScheduleLink(mode: 'HISTORY' | 'ORDER_GAP') {
    if (!options.canLeave()) return
    if (mode === 'ORDER_GAP') showCurrentSchedule()
    else weeklyCheckMode.value = mode
    void options.clearLegacyLink()
  }
  function openDashboardSchedule() {
    summaryInitialCustomer.value = options.dashboardCustomer()
    showCurrentSchedule()
    options.navigate()
  }
  async function locateScheduleSummary(location: ScheduleSummaryLocation) {
    const viewer = options.viewer()
    if (location.factory_id !== options.factory() || !options.canLeave()) return
    if (!options.active()) {
      const failure = await options.navigate()
      if (failure || viewer !== options.viewer() || location.factory_id !== options.factory()) return
    }
    options.closeOrderDetails()
    previewScheduleSource.value = null
    options.clearSearch()
    summaryInitialCustomer.value = ''
    showCurrentSchedule()
    scheduleSummaryLocation.value = location
  }
  function openScheduleSource(point: ScheduleSourcePoint) {
    previewScheduleSource.value = point
  }

  return {
    scheduleRulesOpen, weeklyCheckMode, showScheduleSummary, summaryRevision, summaryInitialCustomer,
    summarySearchSubmit, previewScheduleSource, scheduleSummaryLocation, showCurrentSchedule,
    openWeeklyPage, leaveLegacyScheduleLink, openDashboardSchedule, locateScheduleSummary,
    openScheduleSource,
  }
}
