import { computed } from 'vue'
import { type CartonScheduleOrder, type CartonImportPreviewRow, type CartonCustomerResponse, type CartonScheduleOrderMark } from '@/api/cartonProcurement'
import { scheduleLinkedPoMatches, scheduleQuantityCandidates, scheduleQuantityMatchBasis, effectiveSchedulePo } from '@/features/carton-procurement/scheduleDemand'
import { type ProductionFactoryContextId } from '@/data/enterpriseMock'
import type { Ref } from 'vue'

export function scheduleIdentifier(value: string | undefined) {
  return (value ?? '').normalize('NFKC').trim().toLocaleLowerCase()
}

export function businessIdentity(value: string | undefined) {
  return (value ?? '').trim().toLowerCase().replace(/[\s\-_/\\.]/g, '')
}

export function useCartonScheduleOrderEvidence(
  scheduleMatchingOrders: Readonly<Ref<CartonScheduleOrder[]>>,
  selectedFactoryId: Readonly<Ref<ProductionFactoryContextId>>,
  activeCustomers: Readonly<Ref<CartonCustomerResponse[]>>,
  scheduleMarkRecords: Readonly<Ref<Record<string, CartonScheduleOrderMark>>>,
) {
  const scheduleOrderIndex = computed(() => {
    const index = new Map<string, CartonScheduleOrder[]>()
    for (const order of scheduleMatchingOrders.value) {
      if (order.factory_id !== selectedFactoryId.value || order.status === 'CANCELLED') continue
      const key = JSON.stringify([order.customer_code, scheduleIdentifier(order.contract_no), scheduleIdentifier(order.item_no)])
      index.set(key, [...(index.get(key) ?? []), order])
    }
    return index
  })

  const scheduleOrdersById = computed(() => new Map(scheduleMatchingOrders.value.map(order => [order.id, order])))

  const scheduleQuantityIndex = computed(() => {
    const index = new Map<string, CartonScheduleOrder[]>()
    for (const order of scheduleMatchingOrders.value as CartonScheduleOrder[]) {
      for (const proof of order.schedule_quantity_matches ?? []) {
        const orders = index.get(proof.schedule_identity) ?? []
        if (!orders.some(candidate => candidate.id === order.id)) orders.push(order)
        index.set(proof.schedule_identity, orders)
      }
    }
    return index
  })

  const scheduleSplitIndex = computed(() => {
    const pairs = scheduleMatchingOrders.value.filter(order => order.factory_id === selectedFactoryId.value)
      .flatMap(order => (order.split_records ?? []).filter(plan => plan.status !== 'CANCELLED')
        .flatMap(plan => plan.targets.map(target => ({ order, plan, target }))))
    const index = new Map<string, typeof pairs>()
    for (const pair of pairs) {
      const key = JSON.stringify([pair.order.customer_code, scheduleIdentifier(pair.plan.item_no), scheduleIdentifier(pair.target.contract_no)])
      const matches = index.get(key) ?? []
      matches.push(pair); index.set(key, matches)
    }
    return index
  })

  function scheduleCustomerForSource(source: CartonImportPreviewRow) {
    const code = source.schedule_customer_code || source.customer_code
    const matches = activeCustomers.value.filter(customer => customer.factory_id === selectedFactoryId.value && (code
      ? customer.customer_code === code
      : scheduleIdentifier(customer.customer_name) === scheduleIdentifier(source.customer_name || source.source_customer_name)))
    return matches.length === 1 ? matches[0] : undefined
  }

  function scheduleSplitsForSource(source: CartonImportPreviewRow) {
    const linkedIds = source.schedule_identity_duplicate
      ? new Set(scheduleMarkRecords.value[source.schedule_identity ?? '']?.order_ids ?? []) : null
    const key = JSON.stringify([source.schedule_customer_code, scheduleIdentifier(source.item_no), scheduleIdentifier(source.contract_no)])
    return (scheduleSplitIndex.value.get(key) ?? []).filter(({ order, target }) => (!linkedIds || linkedIds.has(order.id))
      && (!(source.source_reference || source.customer_po)
        || scheduleIdentifier(target.customer_po) === scheduleIdentifier(source.source_reference || source.customer_po)))
  }

  function scheduleOrdersForSource(source: CartonImportPreviewRow) {
    const current = scheduleMarkRecords.value[source.schedule_identity ?? '']
    if (current?.matching_order_ids !== undefined) {
      const exact = current.matching_order_ids.map(id => scheduleOrdersById.value.get(id))
        .filter((order): order is CartonScheduleOrder => Boolean(order && order.factory_id === selectedFactoryId.value
          && order.status !== 'CANCELLED' && (!source.schedule_customer_code || order.customer_code === source.schedule_customer_code)
          && scheduleIdentifier(order.contract_no) === scheduleIdentifier(source.contract_no)
          && scheduleIdentifier(order.item_no) === scheduleIdentifier(source.item_no)
          && scheduleLinkedPoMatches(source, order.customer_po)))
      if (exact.length || current.ambiguous_order_ids?.length) return exact
      const splits = [...new Map(scheduleSplitsForSource(source).map(match => [match.order.id, match.order])).values()]
      return splits.length ? splits : scheduleQuantityCandidates(source, scheduleQuantityIndex.value.get(source.schedule_identity || '') ?? [], selectedFactoryId.value)
    }
    const linkedIds = new Set([...(scheduleMarkRecords.value[source.schedule_identity ?? '']?.order_ids ?? []),
      ...(source.order_id && source.match_basis !== scheduleQuantityMatchBasis ? [source.order_id] : [])])
    const linked = [...linkedIds].map(id => scheduleOrdersById.value.get(id)).filter((order): order is CartonScheduleOrder => Boolean(order))
      .filter(order => order.factory_id === selectedFactoryId.value
      && (!source.schedule_customer_code || order.customer_code === source.schedule_customer_code)
      && order.status !== 'CANCELLED' && scheduleIdentifier(order.contract_no) === scheduleIdentifier(source.contract_no || source.reference)
      && scheduleIdentifier(order.item_no) === scheduleIdentifier(source.item_no)
      && scheduleLinkedPoMatches(source, order.customer_po))
    if (linked.length) return linked
    if (source.schedule_identity_duplicate) return []
    const splitLinked = [...new Map(scheduleSplitsForSource(source).map(match => [match.order.id, match.order])).values()]
    if (splitLinked.length) return splitLinked
    const customer = scheduleCustomerForSource(source)
    if (!customer) return []
    const key = JSON.stringify([customer.customer_code, scheduleIdentifier(source.contract_no || source.reference), scheduleIdentifier(source.item_no)])
    const po = source.source_reference || source.customer_po
    const exact = (scheduleOrderIndex.value.get(key) ?? []).filter(order => !po
      || scheduleIdentifier(order.customer_po) === scheduleIdentifier(po))
    return exact.length ? exact : scheduleQuantityCandidates(source, scheduleQuantityIndex.value.get(source.schedule_identity || '') ?? [], selectedFactoryId.value)
  }

  function scheduleQuantityReview(source: CartonImportPreviewRow) {
    const ids = scheduleMarkRecords.value[source.schedule_identity ?? '']?.ambiguous_order_ids
    if (ids?.length) return ids.map(id => scheduleOrdersById.value.get(id)).filter((order): order is CartonScheduleOrder => Boolean(order))
    return scheduleQuantityCandidates(source, scheduleQuantityIndex.value.get(source.schedule_identity || '') ?? [], selectedFactoryId.value, true)
  }

  function scheduleDuplicateCandidates(source: CartonImportPreviewRow) {
    if (!source.schedule_identity_duplicate) return []
    return scheduleMatchingOrders.value.filter(order => order.factory_id === selectedFactoryId.value
      && order.status !== 'CANCELLED' && order.customer_code === source.schedule_customer_code
      && scheduleIdentifier(order.contract_no) === scheduleIdentifier(source.contract_no)
      && scheduleIdentifier(order.item_no) === scheduleIdentifier(source.item_no)
      && scheduleLinkedPoMatches(source, order.customer_po))
  }

  function scheduleOtherPoCandidates(source: CartonImportPreviewRow) {
    if (!effectiveSchedulePo(source)) return []
    const shown = new Set([...scheduleOrdersForSource(source), ...scheduleQuantityReview(source)].map(order => order.id))
    return scheduleMatchingOrders.value.filter(order => order.factory_id === selectedFactoryId.value
      && order.status !== 'CANCELLED' && order.customer_code === source.schedule_customer_code
      && scheduleIdentifier(order.contract_no) === scheduleIdentifier(source.contract_no)
      && scheduleIdentifier(order.item_no) === scheduleIdentifier(source.item_no)
      && !shown.has(order.id) && scheduleIdentifier(order.customer_po) !== effectiveSchedulePo(source))
  }

  return { scheduleCustomerForSource, scheduleDuplicateCandidates, scheduleOtherPoCandidates }
}
