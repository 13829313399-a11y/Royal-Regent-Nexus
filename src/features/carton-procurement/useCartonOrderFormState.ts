import { computed, reactive, ref } from 'vue'
import type { MasterRecord } from '@/api/cartonMaster'
import type { CartonImportPreviewRow, CartonOrderHistorySuggestionResponse } from '@/api/cartonProcurement'
import type { OrderDraftForm, OrderDraftMaterial } from './orderDraft'
import type { SupplierOrderSource } from './supplierOrderSource'

export function useCartonOrderFormState(businessTodayIso: () => string) {
  const savingOrder = ref(false)

  const showOrderModal = ref(false)
  const supplierOrderSource = ref<SupplierOrderSource | null>(null)
  const supplierReceiptReturnSource = ref<SupplierOrderSource | null>(null)
  const orderFeedbackMessage = ref('')
  const orderFeedbackElement = ref<HTMLElement | null>(null)
  const editingOrderNo = ref('')
  const copiedOrderNo = ref('')
  const scheduleOrderSource = ref<{ batchId: string; filename: string; row: CartonImportPreviewRow } | null>(null)
  const purchaseCheckGeneration = ref<number | null>(null)

  const orderChangeReason = ref('')

  const chosenMaster = ref<Pick<MasterRecord, 'id' | 'revision' | 'code'> | null>(null)

  const autoFilledProductName = ref('')
  const historyItemSuggestions = ref<CartonOrderHistorySuggestionResponse[]>([])
  const historyItemSuggestionsLoading = ref(false)
  const historyItemSuggestionsError = ref('')
  const showHistoryItemSuggestions = ref(false)
  const selectedHistoryItemSource = ref<Pick<CartonOrderHistorySuggestionResponse, 'item_no' | 'latest_order_no'> | null>(null)

  const orderForm = reactive<OrderDraftForm>({
    requesterName: '',
    workshopId: '',
    customerPo: '',
    quantityBasis: 'CALCULATED' as 'CALCULATED' | 'EXPLICIT',
    customerCode: '',
    supplierId: '',
    contractNo: '',
    itemNo: '',
    productName: '',
    orderQuantity: 0 as number | '',
    orderDate: businessTodayIso(),
    customerDueDate: '',
    dueDate: '2026-08-12',
    planDateManual: false,
    rush: false,
    rushReason: '',
    note: '',
    materials: [
      {
        id: 'FORM-MAT-1',
        packagingType: '',
        paperQuality: '',
        specification: '',
        unitsPerCarton: 120,
        unit: '个',
        dimensionUnit: 'cm',
        unitPrice: 0,
        currency: 'CNY',
        priceSource: 'manual',
        note: '',
      },
    ] as OrderDraftMaterial[],
  })

  const editorKind = ref<'REGULAR' | 'SAMPLE' | 'WORKSHOP_MISC'>('REGULAR')
  const specialEditor = computed(() => editorKind.value !== 'REGULAR')

  return {
    savingOrder, showOrderModal, supplierOrderSource, supplierReceiptReturnSource,
    orderFeedbackMessage, orderFeedbackElement, editingOrderNo, copiedOrderNo, scheduleOrderSource,
    purchaseCheckGeneration, orderChangeReason, chosenMaster, autoFilledProductName,
    historyItemSuggestions, historyItemSuggestionsLoading, historyItemSuggestionsError,
    showHistoryItemSuggestions, selectedHistoryItemSource, orderForm, editorKind, specialEditor,
  }
}

export type CartonOrderFormState = ReturnType<typeof useCartonOrderFormState>
