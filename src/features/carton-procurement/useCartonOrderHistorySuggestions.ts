import { watch, type Ref } from 'vue'
import { packagingScoped } from './packagingMatch'
import { cartonProcurementApi, type CartonOrderHistorySuggestionResponse, type CartonOrderResponse } from '@/api/cartonProcurement'
import type { ProductionFactoryContextId } from '@/data/enterpriseMock'
import { getApiErrorMessage } from '@/lib/http'
import type { CartonOrderFormState } from './useCartonOrderFormState'

interface HistorySuggestionOptions {
  selectedFactoryId: Readonly<Ref<ProductionFactoryContextId>>
  orderRecords: Readonly<Ref<CartonOrderResponse[]>>
  apiConnected: Readonly<Ref<boolean>>
  actionMessage: Ref<string>
  scheduleIdentifier: (value: string | undefined) => string
}

export function useCartonOrderHistorySuggestions(
  state: CartonOrderFormState,
  { selectedFactoryId, orderRecords, apiConnected, actionMessage, scheduleIdentifier }: HistorySuggestionOptions,
) {
  const {
    showOrderModal, editingOrderNo, scheduleOrderSource, autoFilledProductName,
    historyItemSuggestions, historyItemSuggestionsLoading, historyItemSuggestionsError,
    showHistoryItemSuggestions, selectedHistoryItemSource, orderForm,
  } = state

  let historyItemSearchTimer: ReturnType<typeof setTimeout> | null = null
  let historyItemSearchGeneration = 0
  let skipHistoryItemSearchFor = ''

  function cancelHistoryItemSearch() {
    historyItemSearchGeneration += 1
    if (historyItemSearchTimer) {
      clearTimeout(historyItemSearchTimer)
      historyItemSearchTimer = null
    }
  }

  function watchOrderItemHistory() {
    watch(
      [() => orderForm.itemNo, () => orderForm.customerCode, showOrderModal, apiConnected],
      ([itemNo, customerCode, orderModalOpen]) => {
      if (historyItemSearchTimer) {
        clearTimeout(historyItemSearchTimer)
        historyItemSearchTimer = null
      }
      const generation = ++historyItemSearchGeneration
      historyItemSuggestionsError.value = ''
      const rawItemNo = itemNo.trim()
      const normalized = rawItemNo.toLowerCase()
      if (selectedHistoryItemSource.value && selectedHistoryItemSource.value.item_no.toLowerCase() !== normalized) {
        selectedHistoryItemSource.value = null
      }
      if (editingOrderNo.value || !orderModalOpen || packagingScoped(selectedFactoryId.value)) {
        historyItemSuggestions.value = []
        historyItemSuggestionsLoading.value = false
        showHistoryItemSuggestions.value = false
        return
      }
      if (skipHistoryItemSearchFor === rawItemNo) {
        skipHistoryItemSearchFor = ''
        historyItemSuggestionsLoading.value = false
        showHistoryItemSuggestions.value = false
        return
      }
      const historical = normalized
        ? orderRecords.value.find((order) => order.item_no.trim().toLowerCase() === normalized && order.product_name.trim())
        : null
      const hasScheduleProduct = scheduleOrderSource.value
        && scheduleIdentifier(scheduleOrderSource.value.row.item_no) === scheduleIdentifier(rawItemNo)
        && Boolean(orderForm.productName.trim())
      if (historical && !hasScheduleProduct) {
        if (!orderForm.productName.trim() || orderForm.productName === autoFilledProductName.value) {
          orderForm.productName = historical.product_name
          autoFilledProductName.value = historical.product_name
        }
      } else if (!hasScheduleProduct && orderForm.productName === autoFilledProductName.value) {
        orderForm.productName = ''
        autoFilledProductName.value = ''
      }
      if (!apiConnected.value || rawItemNo.length < 2) {
        historyItemSuggestions.value = []
        historyItemSuggestionsLoading.value = false
        showHistoryItemSuggestions.value = false
        return
      }
      historyItemSuggestionsLoading.value = true
      showHistoryItemSuggestions.value = true
      historyItemSearchTimer = setTimeout(async () => {
        try {
          const suggestions = await cartonProcurementApi.searchOrderHistoryItems(
            selectedFactoryId.value,
            rawItemNo,
            customerCode,
          )
          if (generation !== historyItemSearchGeneration || orderForm.itemNo.trim() !== rawItemNo) return
          historyItemSuggestions.value = suggestions
          showHistoryItemSuggestions.value = true
        } catch (error) {
          if (generation !== historyItemSearchGeneration) return
          historyItemSuggestions.value = []
          showHistoryItemSuggestions.value = false
          historyItemSuggestionsError.value = `历史货号查询失败：${getApiErrorMessage(error)}。可重试查询或补齐资料后手工填写。`
        } finally {
          if (generation === historyItemSearchGeneration) historyItemSuggestionsLoading.value = false
        }
      }, 220)
    })
  }

  function historyItemMatchLabel(matchType: CartonOrderHistorySuggestionResponse['match_type']) {
    return ({
      EXACT: '完全一致',
      PREFIX: '前缀匹配',
      CONTAINS: '包含匹配',
      SIMILAR: '相似货号',
    } as const)[matchType]
  }

  function applyHistoryItemSuggestion(suggestion: CartonOrderHistorySuggestionResponse) {
    if (editingOrderNo.value) return
    cancelHistoryItemSearch()
    skipHistoryItemSearchFor = suggestion.item_no
    orderForm.itemNo = suggestion.item_no
    orderForm.customerCode = suggestion.customer_code
    orderForm.productName = suggestion.product_name
    autoFilledProductName.value = suggestion.product_name
    orderForm.materials.splice(0, orderForm.materials.length, ...suggestion.lines.map((line, index) => ({
      id: `FORM-HISTORY-${index + 1}-${Date.now()}`,
      packagingType: line.packaging_type,
      paperQuality: line.paper_quality,
      specification: line.specification,
      quantityRule: line.quantity_rule ? { ...line.quantity_rule } : null,
      unitsPerCarton: line.usage_quantity == null ? '' as const : Number(line.usage_quantity),
      netWeight: line.net_weight_kg == null ? '' as const : Number(line.net_weight_kg),
      grossWeight: line.gross_weight_kg == null ? '' as const : Number(line.gross_weight_kg),
      unit: line.unit,
      dimensionUnit: line.dimension_unit,
      unitPrice: Number(line.unit_price),
      currency: line.currency,
      priceSource: line.price_source,
      note: line.note,
      processNote: line.process_note,
    })))
    selectedHistoryItemSource.value = suggestion
    historyItemSuggestions.value = []
    historyItemSuggestionsLoading.value = false
    showHistoryItemSuggestions.value = false
    actionMessage.value = `已复用历史货号 ${suggestion.item_no} 最近订单 ${suggestion.latest_order_no} 的客户、产品名称和 ${suggestion.lines.length} 条纸品资料；本次合同、数量和日期未覆盖。`
  }

  function skipHistoryLookupFor(itemNo: string) {
    skipHistoryItemSearchFor = itemNo
  }

  function invalidateHistoryGeneration() {
    historyItemSearchGeneration++
  }

  return {
    cancelHistoryItemSearch, invalidateHistoryGeneration, skipHistoryLookupFor,
    watchOrderItemHistory, historyItemMatchLabel, applyHistoryItemSuggestion,
  }
}
