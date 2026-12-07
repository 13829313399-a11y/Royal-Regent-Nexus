import dayjs from 'dayjs'
import { getStoredSession, hasBits } from '../../auth/permissions'
import { purchaseLineDeliveryDate } from '../../utils/purchaseOrderMerge'
import {
  Action,
  ChoiceField,
  ConfirmAction,
  DateField,
  DateRange,
  EditDialog,
  node,
  OrderGrid,
  Panel,
  SearchField,
  Stack,
  StatusTag,
  Text,
} from '../orders/controls'
import { StatsView } from './PurchaseDetails'
import { STATUS } from './PurchaseDomain'
import type { PurchaseWorkspace } from './PurchaseView'
export function PurchaseList({ workspace }: { workspace: PurchaseWorkspace }) {
  const {
    visiblePurchaseOrders,
    setFilter,
    statusFilter,
    setStatusFilter,
    rows,
    statsByStatus,
    dateRange,
    setDateRange,
    setStatsOpen,
    exportFiltered,
    exportingContracts,
    exportContractsByEntity,
    poSelKeys,
    openOrderMerge,
    delSelected,
    renumberAll,
    wipeAll,
    openCreate,
    load,
    loading,
    setPoSelKeys,
    itemsByPo,
    supplierReplySavingIds,
    setSupplierReply,
    openReceipt,
    openEdit,
    openBulkReceipt,
  } = workspace
  return node(
    Panel,
    {
      title: `采购管理 — 共 ${visiblePurchaseOrders.length} 张采购单（物料默认收起）`,
      extra: node(
        'div',
        { class: 'order-command-bar' },
        node(
          'div',
          { class: 'order-filter-strip' },
          node(SearchField, {
            allowClear: true,
            placeholder: '搜索采购单 / 货号 / 物料 / 供应商',
            class: 'order-list-search',
            onSearch: setFilter,
            onChange: (e) => !e.target.value && setFilter(''),
          }),
          node(ChoiceField, {
            value: statusFilter,
            onChange: setStatusFilter,
            style: { width: 130 },
            options: [
              { value: '', label: `全部 (${rows.length})` },
              ...STATUS.map((s) => ({ value: s.value, label: `${s.label} (${statsByStatus.get(s.value) ?? 0})` })),
            ],
          }),
          node(DateRange, {
            value: [dateRange[0] ? dayjs(dateRange[0]) : null, dateRange[1] ? dayjs(dateRange[1]) : null],
            onChange: (v) =>
              setDateRange([v?.[0] ? v[0].format('YYYY-MM-DD') : '', v?.[1] ? v[1].format('YYYY-MM-DD') : '']),
            allowClear: true,
            placeholder: ['下单起', '下单止'],
            style: { width: 240 },
          }),
        ),
        node(
          'div',
          { class: 'order-task-strip' },
          node(
            Action,
            { disabled: poSelKeys.length < 2, onClick: openOrderMerge },
            '合并采购单 (',
            poSelKeys.length,
            ')',
          ),
          node(Action, { type: 'primary', onClick: openCreate }, ' 新建 PO'),
          node(Action, { onClick: load }, ' 刷新'),
          node(Action, { onClick: () => setStatsOpen(true) }, ' PO 数据'),
          node(Action, { onClick: exportFiltered }, ' 导出 Excel (按筛选)'),
          node(
            Action,
            { loading: exportingContracts, onClick: exportContractsByEntity },
            '按主体导出合同（当前筛选）',
          ),
          node(
            'details',
            { class: 'order-maintenance' },
            node('summary', null, '其他管理操作'),
            node(
              'div',
              { class: 'order-more-actions' },
              node(
                ConfirmAction,
                {
                  title: `删除选中的 ${poSelKeys.length} 张 PO？不可恢复`,
                  onConfirm: delSelected,
                  disabled: !poSelKeys.length,
                },
                node(Action, { danger: true, disabled: !poSelKeys.length }, ' 批量删除 (', poSelKeys.length, ')'),
              ),
              node(
                ConfirmAction,
                {
                  title: `给全部 ${rows.length} 张 PO 重编号（会先问一次车间代号 HS/HD/HB/HK，整批共用）`,
                  onConfirm: renumberAll,
                  disabled: !rows.length,
                },
                node(Action, { disabled: !rows.length }, ' 一键重编号'),
              ),
              node(
                ConfirmAction,
                { title: `清空全部 ${rows.length} 张 PO？不可恢复！`, onConfirm: wipeAll, disabled: !rows.length },
                node(Action, { danger: true, disabled: !rows.length }, ' 全部清空'),
              ),
            ),
          ),
        ),
      ),
    },
    node(OrderGrid, {
      rowKey: 'id',
      size: 'small',
      loading: loading,
      dataSource: visiblePurchaseOrders,
      rowSelection: {
        selectedRowKeys: poSelKeys,
        onChange: setPoSelKeys,
      },
      pagination: { defaultPageSize: 30, showSizeChanger: true },
      scroll: { x: 1200 },
      rowClassName: (r) => (Number(r.shortage_qty ?? 0) <= 0 ? 'purchase-row-complete' : ''),
      expandable: {
        expandedRowRender: (po) => {
          const details = itemsByPo.get(po.id) || []
          return node(OrderGrid, {
            rowKey: 'id',
            size: 'small',
            pagination: false,
            dataSource: details,
            scroll: { x: 1250 },
            columns: [
              { title: '货号', dataIndex: 'product_code', width: 120 },
              { title: '来源采购单', dataIndex: 'source_po_no', width: 150, render: (v) => v || '—' },
              {
                title: '原下单日期',
                dataIndex: 'source_order_date',
                width: 110,
                render: (v) => (v ? dayjs(v).format('YYYY-MM-DD') : '—'),
              },
              {
                title: '交货日期',
                width: 110,
                render: (_v, r) => purchaseLineDeliveryDate(r, po.delivery_date) || '待确认',
              },
              {
                title: '供应商复期',
                width: 155,
                render: (_v, r) =>
                  node(DateField, {
                    size: 'small',
                    'aria-label': `供应商复期 ${r.material_name || r.product_code}`,
                    disabled:
                      supplierReplySavingIds.has(r.id) ||
                      po.status === 'cancelled' ||
                      !hasBits(getStoredSession()?.usereditpower, [4]),
                    value: r.supplier_reply_date ? dayjs(r.supplier_reply_date) : null,
                    placeholder: '待供应商回复',
                    onChange: (d) => {
                      void setSupplierReply(r, d ? d.format('YYYY-MM-DD') : null).catch(() => {})
                    },
                  }),
              },
              { title: '物料', dataIndex: 'material_name', width: 220, ellipsis: true },
              {
                title: '规格',
                dataIndex: 'spec',
                width: 160,
                ellipsis: true,
                render: (v) => v || node(Text, { type: 'secondary' }, '—'),
              },
              {
                title: '采购数量',
                width: 110,
                align: 'right',
                render: (_v, r) => Number(r.purchase_qty ?? r.qty ?? 0).toLocaleString(),
              },
              { title: '单位', dataIndex: 'purchase_unit', width: 70, render: (v) => v || '个' },
              {
                title: '累计入库',
                dataIndex: 'received_qty',
                width: 110,
                align: 'right',
                render: (v) => Number(v ?? 0).toLocaleString(),
              },
              {
                title: '累计备品',
                dataIndex: 'spare_qty',
                width: 110,
                align: 'right',
                render: (v) => Number(v ?? 0).toLocaleString(),
              },
              {
                title: '欠数',
                dataIndex: 'shortage_qty',
                width: 100,
                align: 'right',
                render: (v) =>
                  Number(v ?? 0) > 0
                    ? node(Text, { type: 'danger' }, Number(v).toLocaleString())
                    : node(StatusTag, { color: 'success' }, '完成'),
              },
              {
                title: '入库批次',
                dataIndex: 'receipt_summary',
                width: 330,
                render: (v) => v || node(Text, { type: 'secondary' }, '尚未入库'),
              },
              {
                title: '操作',
                width: 90,
                render: (_v, r) => node(Action, { size: 'small', onClick: () => openReceipt(r) }, '单项入库'),
              },
            ],
          })
        },
        rowExpandable: (po) => (itemsByPo.get(po.id)?.length || 0) > 0,
        columnTitle: '物料',
      },
      columns: [
        {
          title: '下单日期',
          dataIndex: 'order_date',
          width: 110,
          render: (v) => (v ? dayjs(v).format('YYYY-MM-DD') : ''),
        },
        {
          title: '采购单号',
          dataIndex: 'po_no',
          width: 180,
          fixed: 'left',
          render: (v, po) =>
            node('button', { onClick: () => openEdit(po), type: 'button', class: 'data-link' }, v || `#${po.id}`),
        },
        { title: '供应商', dataIndex: 'supplier', width: 170, ellipsis: true },
        {
          title: '物料项',
          dataIndex: 'item_count',
          width: 90,
          align: 'center',
          render: (v) => node(StatusTag, { bordered: false, color: 'blue' }, Number(v ?? 0), ' 项'),
        },
        {
          title: '交货期',
          dataIndex: 'delivery_date',
          width: 110,
          render: (v, po) => {
            const dates = [...new Set((itemsByPo.get(po.id) || []).map((it) => purchaseLineDeliveryDate(it, v)))]
            return dates.length > 1
              ? '按明细交期'
              : dates.length
                ? dates[0] || '-'
                : v
                  ? dayjs(v).format('YYYY-MM-DD')
                  : '-'
          },
        },
        {
          title: '累计入库',
          dataIndex: 'received_qty',
          width: 120,
          align: 'right',
          render: (v) => Number(v ?? 0).toLocaleString(),
        },
        {
          title: '累计备品',
          dataIndex: 'spare_qty',
          width: 110,
          align: 'right',
          render: (v) => Number(v ?? 0).toLocaleString(),
        },
        {
          title: '总欠数',
          dataIndex: 'shortage_qty',
          width: 120,
          align: 'right',
          render: (v) =>
            Number(v ?? 0) > 0
              ? node(Text, { strong: true, type: 'danger' }, Number(v).toLocaleString())
              : node(StatusTag, { color: 'success' }, '全部入库'),
        },
        {
          title: '状态',
          dataIndex: 'status',
          width: 100,
          render: (v) => {
            const status = STATUS.find((x) => x.value === v) || STATUS[0]
            return node(StatusTag, { color: status.color }, status.label)
          },
        },
        {
          title: '操作',
          width: 190,
          fixed: 'right',
          render: (_v, po) =>
            node(
              Stack,
              { size: 4 },
              node(
                Action,
                {
                  size: 'small',
                  type: 'primary',
                  ghost: true,
                  disabled: !itemsByPo.get(po.id)?.length,
                  onClick: () => openBulkReceipt(po),
                },
                Number(po.shortage_qty ?? 0) <= 0 ? '补录备品' : '统一入库',
              ),
              node(Action, { size: 'small', onClick: () => openEdit(po) }, '编辑订单'),
            ),
        },
      ],
    }),
    node(
      'style',
      null,
      `
          .purchase-row-complete td { background: #f6ffed !important; }
          .purchase-row-complete:hover td { background: #eaffdc !important; }
        `,
    ),
  )
}
export function PurchaseStatistics({ workspace }: { workspace: PurchaseWorkspace }) {
  const { statsOpen, setStatsOpen, rows, filtered, statsByStatus } = workspace
  return node(
    EditDialog,
    { open: statsOpen, title: ' PO 数据统计', footer: null, onCancel: () => setStatsOpen(false), width: 560 },
    node(StatsView, { rows: rows, filtered: filtered, statsByStatus: statsByStatus }),
  )
}
