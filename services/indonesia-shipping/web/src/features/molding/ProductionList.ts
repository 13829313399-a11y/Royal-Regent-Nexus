import {
  Action,
  ChoiceField,
  ConfirmAction,
  node,
  OrderGrid,
  Panel,
  SearchField,
  Stack,
  StatusTag,
} from '../orders/controls'
import { missingUnitPrice, STATUS } from './MoldingPosDomain'
import type { MoldingPosWorkspace } from './MoldingPosView'
import { productionUnavailable } from './production'
export function ProductionList({ workspace }: { workspace: MoldingPosWorkspace }) {
  const {
    rows,
    dirty,
    setFilter,
    statusFilter,
    setStatusFilter,
    statsByStatus,
    load,
    loading,
    listReady,
    setPickerOpen,
    openCreate,
    saveAll,
    customerStats,
    customerFilter,
    setCustomerFilter,
    filtered,
    openEdit,
    message,
    delMpo,
  } = workspace
  return node(
    Panel,
    {
      title: node(
        'span',
        null,
        '生产单 — 共 ',
        node('b', null, rows.length),
        ' 张',
        dirty && node('span', { style: { color: '#9b590e' } }, ' · 未保存'),
      ),
      extra: node(
        Stack,
        { wrap: true },
        node(SearchField, {
          allowClear: true,
          placeholder: '搜索单号、客户、类别、厂区或备注',
          class: 'order-list-search',
          onSearch: setFilter,
          onChange: (e) => !e.target.value && setFilter(''),
        }),
        node(ChoiceField, {
          value: statusFilter,
          onChange: setStatusFilter,
          style: { width: 140 },
          options: [
            { value: '', label: `全部状态 (${rows.length})` },
            ...STATUS.map((s) => ({ value: s.value, label: `${s.label} (${statsByStatus.get(s.value) ?? 0})` })),
          ],
        }),
        node(Action, { onClick: load, disabled: loading }, ' 重新加载'),
        node(
          Action,
          {
            type: 'primary',
            disabled: productionUnavailable(loading, listReady),
            onClick: () => setPickerOpen(true),
          },
          ' 从排期生成生产单',
        ),
        node(Action, { disabled: productionUnavailable(loading, listReady), onClick: openCreate }, ' 手动新增'),
        node(
          Action,
          { type: 'primary', onClick: saveAll, loading: loading, disabled: !dirty || !listReady },
          ' 保存全部',
        ),
      ),
      tabList: [
        { key: '', tab: `全部 (${rows.length})` },
        ...customerStats.map(([name, count]) => ({ key: name, tab: `${name} (${count})` })),
      ],
      activeTabKey: customerFilter,
      onTabChange: setCustomerFilter,
    },
    node(OrderGrid, {
      rowKey: (_, i) => String(i),
      size: 'small',
      loading: loading,
      dataSource: filtered,
      scroll: { x: 1320 },
      pagination: { defaultPageSize: 50, showSizeChanger: true },
      columns: [
        { title: '单号', dataIndex: ['m', 'no'], width: 180 },
        { title: '客户', dataIndex: ['m', 'customer'], width: 160 },
        {
          title: '类别',
          dataIndex: ['m', 'category'],
          width: 80,
          render: (v) =>
            node(StatusTag, { color: v === '搪胶' ? 'orange' : v === '车缝' ? 'green' : 'blue' }, v || '塑胶'),
        },
        {
          title: '生产厂区',
          dataIndex: ['m', 'workshop'],
          width: 110,
          render: (v) => node(StatusTag, null, v || '未填写'),
        },
        {
          title: '状态',
          dataIndex: ['m', 'status'],
          width: 100,
          render: (v) => {
            const s = STATUS.find((x) => x.value === v) ?? STATUS[0]
            return node(StatusTag, { color: s.color }, s.label)
          },
        },
        { title: '下单日期', dataIndex: ['m', 'orderDate'], width: 110 },
        { title: '交货日期', dataIndex: ['m', 'deliveryDate'], width: 110 },
        {
          title: '行数',
          width: 70,
          align: 'right',
          render: (_v, r) => r.m.items?.length ?? 0,
        },
        {
          title: '总数量',
          width: 90,
          align: 'right',
          render: (_v, r) => (r.m.items ?? []).reduce((s, it) => s + (it.qty ?? 0), 0),
        },
        {
          title: '金额',
          width: 130,
          align: 'right',
          render: (_v, r) => {
            if ((r.m.items ?? []).some(missingUnitPrice)) return node(StatusTag, { color: 'warning' }, '待录单价')
            const tot = (r.m.items ?? []).reduce((s, it) => s + (it.qty ?? 0) * (it.unitPrice ?? 0), 0)
            return `${r.m.currency || 'HK$'} ${tot.toFixed(2)}`
          },
        },
        {
          title: '操作',
          width: 180,
          fixed: 'right',
          render: (_v, r) =>
            node(
              Stack,
              { size: 4 },
              node(
                Action,
                {
                  type: 'link',
                  size: 'small',
                  disabled: productionUnavailable(loading, listReady),
                  onClick: () => openEdit(r.sourceIndex, r.m),
                },
                '编辑',
              ),
              node(
                Action,
                {
                  type: 'link',
                  size: 'small',
                  onClick: async () => {
                    const { exportMpo } = await import('../../utils/moldingPoExport')
                    await exportMpo(r.m as any)
                    message.success(`已导出 ${r.m.no}`)
                  },
                },
                ' 导出',
              ),
              node(
                ConfirmAction,
                { title: `删除 ${r.m.no}?`, onConfirm: () => delMpo(r.sourceIndex) },
                node(
                  Action,
                  {
                    type: 'link',
                    danger: true,
                    size: 'small',
                    disabled: productionUnavailable(loading, listReady),
                  },
                  '删除',
                ),
              ),
            ),
        },
      ],
    }),
  )
}
