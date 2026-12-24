// Both the Casdon form and its mail preview follow this order, including keyboard navigation.
export const loadingHeaderSections = [
  {
    title: '订单与客户',
    wideColumns: 5,
    slots: ['number', 'contract', 'customer', 'shipper', 'route', 'containerType'],
  },
  {
    title: '订舱与船期',
    wideColumns: 5,
    slots: ['booking', 'so', 'carrier', 'sailing', 'shipDate', 'deadlines'],
  },
  {
    title: '装柜与交接',
    wideColumns: 4,
    slots: ['consolidation', 'container', 'seal', 'boxRange', 'plate', 'manager', 'clerk'],
  },
] as const

export type LoadingHeaderSlot = typeof loadingHeaderSections[number]['slots'][number]
