export const shipmentSources = {
  loading: { label: '柜货单', kind: 'loading', category: 'so', action: '柜单' },
  truck_export: { label: '车单/散货单', kind: 'generated', category: 'truck', action: '车单' },
  so_dk: { label: 'DK 生成单', kind: 'generated', category: 'so', action: '柜单' },
  so_zuru: { label: 'ZURU 柜单', kind: 'generated', category: 'so', action: '柜单' },
  so_w217: { label: 'W 柜单', kind: 'w217', category: 'w217', action: '柜单' },
  truck_bulk: { label: '散货车单', kind: 'generated', category: 'truck', action: '车单' },
  truck_buzzbee: { label: '客上车单', kind: 'generated', category: 'truck', action: '车单' },
  supplement: { label: '补料单', kind: 'generated', category: 'supplement', action: '补料单' },
} as const
