import { computed, ref, watch, type ComputedRef } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { WarehouseDocument, WarehouseDomain } from '@/api/warehouseOperations'
import { resolveSemiLane, semiBusinessRoute, semiLanes } from './semiWorkspaceHelpers'

type WorkspaceView = { warehouse: WarehouseDomain; section: string; view: string }

export function useSemiWorkspaceDesks(
  props: WorkspaceView,
  documentsById: ComputedRef<Map<string, WarehouseDocument>>,
) {
  const route = useRoute()
  const router = useRouter()
  const isView = (section: string, view?: string) =>
    props.warehouse === 'semi' && props.section === section && (!view || props.view === view)
  const semiActivity = computed(() => isView('activity'))
  const semiMovements = computed(() => isView('inventory', 'movements'))
  const semiDifferences = computed(() => isView('exceptions', 'differences'))
  const semiHolds = computed(() => isView('exceptions', 'holds'))
  const holdsHistory = computed(() => semiHolds.value && (route.query.holds_lane === 'history' || !!route.query.record))
  const readOnlyDesk = computed(() => semiActivity.value || semiDifferences.value)
  const processingDesk = computed(() => isView('receipts', 'processing'))
  const packagingDesk = computed(() => isView('inventory', 'packaging'))
  const reworkDesk = computed(() => isView('exceptions', 'rework'))
  const desk = computed(() =>
    processingDesk.value ? 'processing' : packagingDesk.value ? 'packaging' : reworkDesk.value ? 'rework' : undefined,
  )
  const handoffLanes = computed(() => (desk.value ? semiLanes[desk.value] : []))
  const handoffLane = computed(() =>
    desk.value ? resolveSemiLane(desk.value, route.query, documentsById.value) : undefined,
  )
  const handoffAxis = computed(() => handoffLane.value?.id === 'sends')
  const defectLane = computed(() => reworkDesk.value && handoffLane.value?.id === 'batches')
  const pendingHandoffs = ref(false)
  watch(
    [handoffAxis, () => route.query.followup],
    () => {
      pendingHandoffs.value = handoffAxis.value && route.query.followup === 'pending'
    },
    { immediate: true },
  )

  function selectHandoffLane(lane: string, pending = false) {
    if (!desk.value || (lane === handoffLane.value?.id && !pending)) return
    void router.replace({
      path: route.path,
      query: {
        ...route.query,
        [desk.value + '_lane']: lane === handoffLanes.value[0]?.id ? undefined : lane,
        batch: undefined,
        record: undefined,
        task_focus: undefined,
        task_pending: undefined,
        fee_task: undefined,
        followup: pending ? 'pending' : undefined,
      },
    })
  }

  function destination(row: WarehouseDocument) {
    const source =
      semiDifferences.value && row.kind === 'CORRECTION' ? documentsById.value.get(row.data.original_id) : row
    return source && semiBusinessRoute(source, documentsById.value)
  }

  return {
    semiActivity,
    semiMovements,
    semiDifferences,
    semiHolds,
    holdsHistory,
    readOnlyDesk,
    processingDesk,
    packagingDesk,
    reworkDesk,
    desk,
    handoffLanes,
    handoffLane,
    handoffAxis,
    defectLane,
    pendingHandoffs,
    selectHandoffLane,
    destination,
  }
}
