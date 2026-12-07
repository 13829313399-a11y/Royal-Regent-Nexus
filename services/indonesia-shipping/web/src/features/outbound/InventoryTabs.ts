import { ArrowUp, Pencil, RefreshCw, Search } from '@lucide/vue'
import dayjs from 'dayjs'
import {
  Action,
  ConfirmAction,
  node,
  OrderGrid,
  Panel,
  Stack,
  StatusTag,
  Text,
  TextField,
  ViewTabs,
} from '../orders/controls'
import type { OutboundWorkspace } from './OutboundView'
export function InventoryTabs({ workspace }: { workspace: OutboundWorkspace }) {
  const {
    stockGroups,
    filter,
    setFilter,
    load,
    loading,
    openBulkOutbound,
    filtered,
    poFilter,
    setPoFilter,
    openCreate,
    openEdit,
    del,
    summaryByPo,
    ledgerRows,
    auditRows,
  } = workspace
  return node(ViewTabs, {
    class: 'outbound-tabs',
    items: [
      {
        key: 'order',
        label: '按订单统一出库',
        children: node(
          Panel,
          {
            class: 'outbound-list-card',
            title: node(
              Stack,
              { size: 10 },
              node('span', null, '可出库订单'),
              node(StatusTag, { bordered: false, color: 'blue' }, stockGroups.length, ' 张'),
            ),
          },
          node(
            'div',
            { class: 'outbound-toolbar' },
            node(
              'div',
              { class: 'outbound-toolbar-searches' },
              node(TextField, {
                allowClear: true,
                prefix: node(Search, null),
                placeholder: '搜索 PO、供应商、货号或物料',
                class: 'order-list-search',
                value: filter,
                onChange: (e) => setFilter(e.target.value),
              }),
            ),
            node(Action, { icon: node(RefreshCw, null), onClick: load }, '刷新'),
          ),
          node(OrderGrid, {
            class: 'outbound-table',
            rowKey: 'po_id',
            size: 'small',
            loading: loading,
            dataSource: stockGroups,
            scroll: { x: 1100 },
            pagination: { defaultPageSize: 20, showSizeChanger: true, hideOnSinglePage: true },
            expandable: {
              expandedRowRender: (group) =>
                node(OrderGrid, {
                  rowKey: 'po_item_id',
                  size: 'small',
                  pagination: false,
                  dataSource: group.items,
                  scroll: { x: 900 },
                  columns: [
                    { title: '货号', dataIndex: 'product_code', width: 130 },
                    { title: '物料', dataIndex: 'material_name', ellipsis: true },
                    {
                      title: '规格',
                      dataIndex: 'spec',
                      width: 160,
                      ellipsis: true,
                      render: (v) => v || node(Text, { type: 'secondary' }, '—'),
                    },
                    {
                      title: '累计入库',
                      dataIndex: 'received_qty',
                      width: 120,
                      align: 'right',
                      render: (v) => Number(v ?? 0).toLocaleString(),
                    },
                    {
                      title: '累计出库',
                      dataIndex: 'total_out',
                      width: 120,
                      align: 'right',
                      render: (v) => Number(v ?? 0).toLocaleString(),
                    },
                    {
                      title: '可出库存',
                      dataIndex: 'available_qty',
                      width: 120,
                      align: 'right',
                      render: (v) =>
                        node(Text, { strong: true, type: 'success' }, Number(v ?? 0).toLocaleString()),
                    },
                  ],
                }),
              columnTitle: '物料',
            },
            columns: [
              {
                title: 'PO 号',
                dataIndex: 'po_no',
                width: 190,
                render: (v) => node(Text, { strong: true }, v || '-'),
              },
              { title: '供应商', dataIndex: 'supplier', ellipsis: true },
              {
                title: '可出物料',
                width: 110,
                align: 'center',
                render: (_v, r) => node(StatusTag, { color: 'blue' }, r.items.length, ' 项'),
              },
              {
                title: '累计入库',
                dataIndex: 'received',
                width: 130,
                align: 'right',
                render: (v) => Number(v ?? 0).toLocaleString(),
              },
              {
                title: '累计出库',
                dataIndex: 'out',
                width: 130,
                align: 'right',
                render: (v) => Number(v ?? 0).toLocaleString(),
              },
              {
                title: '当前可出',
                dataIndex: 'available',
                width: 130,
                align: 'right',
                render: (v) => node('span', { class: 'stock-pill' }, Number(v ?? 0).toLocaleString()),
              },
              {
                title: '操作',
                width: 130,
                fixed: 'right',
                render: (_v, r) =>
                  node(Action, { type: 'primary', ghost: true, onClick: () => openBulkOutbound(r) }, '统一出库'),
              },
            ],
          }),
        ),
      },
      {
        key: 'list',
        label: '出库明细记录',
        children: node(
          Panel,
          {
            class: 'outbound-list-card',
            title: node(
              Stack,
              { size: 10 },
              node('span', null, '出库记录'),
              node(StatusTag, { bordered: false, color: 'blue' }, filtered.length, ' 条'),
            ),
          },
          node(
            'div',
            { class: 'outbound-toolbar' },
            node(
              'div',
              { class: 'outbound-toolbar-searches' },
              node(TextField, {
                allowClear: true,
                prefix: node(Search, null),
                placeholder: '按 PO 号过滤',
                value: poFilter,
                onChange: (e) => setPoFilter(e.target.value),
              }),
              node(TextField, {
                allowClear: true,
                prefix: node(Search, null),
                placeholder: '搜索货号、物料或备注',
                value: filter,
                onChange: (e) => setFilter(e.target.value),
              }),
            ),
            node(
              Stack,
              null,
              node(Action, { icon: node(RefreshCw, null), onClick: load }, '刷新'),
              node(Action, { type: 'primary', icon: node(ArrowUp, null), onClick: openCreate }, '新增出库'),
            ),
          ),
          node(OrderGrid, {
            class: 'outbound-table',
            rowKey: 'id',
            size: 'small',
            loading: loading,
            dataSource: filtered,
            scroll: { x: 1460 },
            pagination: {
              defaultPageSize: 20,
              showSizeChanger: true,
              hideOnSinglePage: true,
              showTotal: (total) => `共 ${total} 条`,
            },
            columns: [
              {
                title: '#',
                width: 58,
                fixed: 'left',
                render: (_v, _r, index) => node(Text, { type: 'secondary' }, index + 1),
              },
              {
                title: '出库日期',
                width: 116,
                dataIndex: 'out_date',
                fixed: 'left',
                render: (v) => (v ? dayjs(v).format('YYYY-MM-DD') : '-'),
              },
              {
                title: 'PO 号',
                width: 155,
                dataIndex: 'po_no',
                fixed: 'left',
                render: (v) => node(Text, { strong: true }, v || '-'),
              },
              { title: '货号', width: 110, dataIndex: 'product_code' },
              { title: '物料名', width: 200, dataIndex: 'material_name', ellipsis: true },
              {
                title: '规格',
                width: 160,
                dataIndex: 'spec',
                ellipsis: true,
                render: (v) => v || node(Text, { type: 'secondary' }, '—'),
              },
              {
                title: '累计入库',
                width: 105,
                dataIndex: 'received_qty',
                align: 'right',
                render: (v) => node('span', { class: 'number-muted' }, Number(v ?? 0).toLocaleString()),
              },
              {
                title: '本次出库',
                width: 105,
                dataIndex: 'qty',
                align: 'right',
                render: (v) => node('span', { class: 'number-out' }, Number(v ?? 0).toLocaleString()),
              },
              {
                title: '剩余库存',
                width: 110,
                dataIndex: 'available_qty',
                align: 'right',
                render: (v) =>
                  Number(v ?? 0) > 0
                    ? node('span', { class: 'stock-pill' }, Number(v).toLocaleString())
                    : node(StatusTag, { bordered: false }, '已出完'),
              },
              {
                title: '累计出库',
                width: 105,
                dataIndex: 'total_out',
                align: 'right',
                render: (v) => node('span', { class: 'number-muted' }, Number(v ?? 0).toLocaleString()),
              },
              {
                title: '装柜分配',
                width: 135,
                render: (_v, r) => {
                  const allocated = Number(r.allocated_qty ?? 0)
                  const remaining = Number(r.unallocated_qty ?? r.qty ?? 0)
                  if (allocated <= 0) return node(StatusTag, { bordered: false }, '未分配')
                  if (remaining > 0)
                    return node(
                      StatusTag,
                      { bordered: false, color: 'processing' },
                      '部分',
                      allocated.toLocaleString(),
                    )
                  return node(StatusTag, { bordered: false, color: 'success' }, '已分配完')
                },
              },
              {
                title: '备注',
                width: 220,
                dataIndex: 'notes',
                ellipsis: true,
                render: (v) => v || node(Text, { type: 'secondary' }, '—'),
              },
              {
                title: '操作',
                width: 128,
                fixed: 'right',
                render: (_v, r) =>
                  node(
                    Stack,
                    { size: 4 },
                    node(
                      Action,
                      { type: 'link', size: 'small', icon: node(Pencil, null), onClick: () => openEdit(r) },
                      '编辑',
                    ),
                    node(
                      ConfirmAction,
                      { title: '删除该出库记录?', onConfirm: () => del(r.id) },
                      node(Action, { type: 'link', size: 'small', danger: true }, '删除'),
                    ),
                  ),
              },
            ],
          }),
        ),
      },
      {
        key: 'sum',
        label: '按 PO 汇总',
        children: node(
          Panel,
          { class: 'outbound-list-card', title: `按 PO 汇总 · ${summaryByPo.length} 个采购单` },
          node(OrderGrid, {
            class: 'outbound-table',
            rowKey: (_, i) => String(i),
            size: 'small',
            dataSource: summaryByPo.map(([po, total]) => ({ po, total })),
            pagination: { pageSize: 20, hideOnSinglePage: true },
            columns: [
              { title: 'PO 号', dataIndex: 'po', render: (v) => node(Text, { strong: true }, v) },
              {
                title: '总出库量',
                dataIndex: 'total',
                align: 'right',
                render: (v) => node('span', { class: 'number-out' }, Number(v ?? 0).toLocaleString()),
              },
              {
                title: '操作',
                width: 100,
                render: (_v, r) =>
                  node(
                    'button',
                    { onClick: () => setPoFilter(r.po), type: 'button', class: 'data-link' },
                    '查看明细',
                  ),
              },
            ],
          }),
        ),
      },
      {
        key: 'ledger',
        label: '库存流水',
        children: node(
          Panel,
          { class: 'outbound-list-card', title: `库存流水 · ${ledgerRows.length} 条` },
          node(OrderGrid, {
            class: 'outbound-table',
            rowKey: 'movement_id',
            size: 'small',
            dataSource: ledgerRows,
            pagination: { defaultPageSize: 30, showSizeChanger: true, hideOnSinglePage: true },
            scroll: { x: 1180 },
            columns: [
              {
                title: '日期',
                dataIndex: 'movement_date',
                width: 115,
                render: (v) => (v ? dayjs(v).format('YYYY-MM-DD') : '-'),
              },
              {
                title: '类型',
                dataIndex: 'movement_type',
                width: 85,
                render: (v) =>
                  v === 'receipt'
                    ? node(StatusTag, { color: 'success' }, '入库')
                    : node(StatusTag, { color: 'orange' }, '出库'),
              },
              { title: '单据', dataIndex: 'reference_no', width: 120, render: (v, r) => v || r.movement_id },
              { title: 'PO 号', dataIndex: 'po_no', width: 160 },
              { title: '货号', dataIndex: 'product_code', width: 110 },
              { title: '物料', dataIndex: 'material_name', width: 220, ellipsis: true },
              {
                title: '规格',
                dataIndex: 'spec',
                width: 160,
                ellipsis: true,
                render: (v) => v || node(Text, { type: 'secondary' }, '—'),
              },
              {
                title: '入库',
                dataIndex: 'in_qty',
                width: 100,
                align: 'right',
                render: (v) =>
                  Number(v || 0) ? node(Text, { type: 'success' }, Number(v).toLocaleString()) : '-',
              },
              {
                title: '出库',
                dataIndex: 'out_qty',
                width: 100,
                align: 'right',
                render: (v) =>
                  Number(v || 0) ? node('span', { class: 'number-out' }, Number(v).toLocaleString()) : '-',
              },
              {
                title: '结余',
                dataIndex: 'balance',
                width: 100,
                align: 'right',
                render: (v) => node(Text, { strong: true }, Number(v ?? 0).toLocaleString()),
              },
              { title: '备注', dataIndex: 'notes', width: 220, ellipsis: true },
            ],
          }),
        ),
      },
      {
        key: 'audit',
        label: '操作审计',
        children: node(
          Panel,
          { class: 'outbound-list-card', title: `关键操作记录 · ${auditRows.length} 条` },
          node(OrderGrid, {
            class: 'outbound-table',
            rowKey: 'id',
            size: 'small',
            dataSource: auditRows,
            scroll: { x: 1150 },
            pagination: { defaultPageSize: 30, showSizeChanger: true, hideOnSinglePage: true },
            columns: [
              {
                title: '操作时间',
                dataIndex: 'occurred_at',
                width: 170,
                render: (v) => (v ? dayjs(v).format('YYYY-MM-DD HH:mm:ss') : '-'),
              },
              { title: '操作人', dataIndex: 'username', width: 120, render: (v) => v || '系统' },
              { title: '模块', dataIndex: 'module', width: 100 },
              { title: '动作', dataIndex: 'action', width: 110 },
              { title: '对象', width: 150, render: (_v, r) => `${r.entity_type || '-'} #${r.entity_id || '-'}` },
              { title: '内容', dataIndex: 'summary', ellipsis: true },
              { title: 'IP', dataIndex: 'ip_address', width: 140 },
            ],
          }),
        ),
      },
    ],
  })
}
