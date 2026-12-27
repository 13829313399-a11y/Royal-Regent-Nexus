import dayjs from 'dayjs'
import PurchaseMaterialPicker from '../../components/PurchaseMaterialPicker.vue'
import { matchingLineSchedules } from '../../utils/purchaseScheduleLink'
import {
  Action,
  CheckField,
  ChoiceField,
  EditDialog,
  node,
  OrderGrid,
  Paragraph,
  SearchField,
  Stack,
  StatusTag,
  Text,
} from '../orders/controls'
import type { PurchaseWorkspace } from './PurchaseView'
export function PurchaseMerge({ workspace }: { workspace: PurchaseWorkspace }) {
  const {
    mergeOrdersOpen,
    mergingOrders,
    mergeOrders,
    setMergeOrdersOpen,
    mergeTarget,
    setMergeTarget,
    selectedOrders,
  } = workspace
  return node(
    EditDialog,
    {
      title: '合并采购单',
      open: mergeOrdersOpen,
      confirmLoading: mergingOrders,
      okText: '确认合并',
      cancelText: '取消',
      onOk: mergeOrders,
      onCancel: () => {
        if (!mergingOrders) setMergeOrdersOpen(false)
      },
    },
    node(
      'p',
      null,
      '支持不同下单日期；仅合并同客户、同供应商、同币种、同采购主体的草稿。客户无法确认，或已有入库、出库、走货关联的单据不可合并。',
    ),
    node(
      'p',
      null,
      '保留所选单号及其下单日期，其余采购单归档。明细数量、价格、排期关联、原下单日期及各自交货日期保留。',
    ),
    node(ChoiceField, {
      style: { width: '100%' },
      value: mergeTarget,
      onChange: setMergeTarget,
      disabled: mergingOrders,
      options: selectedOrders.map((po) => ({ value: po.id, label: `保留单号：${po.po_no}` })),
    }),
    node(OrderGrid, {
      size: 'small',
      rowKey: 'id',
      pagination: false,
      dataSource: selectedOrders,
      columns: [
        { title: '单号', dataIndex: 'po_no' },
        {
          title: '下单日期',
          dataIndex: 'order_date',
          render: (v) => (v ? dayjs(v).format('YYYY-MM-DD') : '未填写'),
        },
        { title: '明细', dataIndex: 'item_count' },
        { title: '金额', dataIndex: 'total_amount', render: (v) => Number(v || 0).toFixed(2) },
        {
          title: '交货日期',
          dataIndex: 'delivery_date',
          render: (v) => (v ? dayjs(v).format('YYYY-MM-DD') : '待确认'),
        },
      ],
    }),
    node(Text, { type: 'secondary' }, '合并记录包含操作人及原单据内容；合并后的采购单可继续编辑和导出。'),
  )
}
export function MaterialSelection({ workspace }: { workspace: PurchaseWorkspace }) {
  const {
    materialSelection,
    productCodes,
    materialGroups,
    resolveProductCode,
    setMaterialSelection,
    confirmMaterials,
    generateBySupplier,
  } = workspace
  return (
    materialSelection &&
    node(PurchaseMaterialPicker, {
      codes: productCodes,
      groups: materialGroups,
      resolveCode: resolveProductCode,
      generate: materialSelection.mode !== 'append',
      onCancel: () => setMaterialSelection(null),
      onConfirm: confirmMaterials,
      onBatchConfirm: generateBySupplier,
    })
  )
}
export function ScheduleSelection({ workspace }: { workspace: PurchaseWorkspace }) {
  const {
    schedPickerOpen,
    pickerSelKeys,
    setSchedPickerOpen,
    setPickerSelKeys,
    schedCustomer,
    schedRows,
    setSchedCustomer,
    setSchedPickerFilter,
    hidePlaced,
    setHidePlaced,
    setMaterialSelection,
    selectedSchedRows,
    mergeIntoCurrentPo,
    createSeparatePos,
    isSchedulePlaced,
    schedPickerFilter,
    pickFromSchedule,
  } = workspace
  return node(
    EditDialog,
    {
      open: schedPickerOpen,
      title: `从排期选订单下单（已选 ${pickerSelKeys.length} 行）`,
      width: '80vw',
      onCancel: () => {
        setSchedPickerOpen(false)
        setPickerSelKeys([])
      },
      footer: null,
      destroyOnClose: true,
    },
    node(
      Stack,
      { style: { marginBottom: 8 }, wrap: true },
      node(ChoiceField, {
        allowClear: true,
        placeholder: '全部客户',
        style: { width: 170 },
        value: schedCustomer,
        options: [...new Set(schedRows.map((r) => r.customer || 'TOMY'))].map((value) => ({
          label: value,
          value,
        })),
        onChange: (value) => {
          setSchedCustomer(value)
          setPickerSelKeys([])
        },
      }),
      node(SearchField, {
        allowClear: true,
        placeholder: '搜索 货号/品名/订单 PO/第三客户',
        style: { width: 320 },
        onSearch: setSchedPickerFilter,
        onChange: (e) => !e.target.value && setSchedPickerFilter(''),
      }),
      node(
        CheckField,
        { checked: hidePlaced, onChange: (e) => setHidePlaced(e.target.checked) },
        '隐藏已有采购记录的排期（含部分下单）',
      ),
      node(
        Action,
        {
          type: 'primary',
          disabled: !pickerSelKeys.length,
          onClick: () => setMaterialSelection({ mode: 'generate', schedules: selectedSchedRows() }),
        },
        ' 选物料后按供应商生成 PO (',
        pickerSelKeys.length,
        ')',
      ),
      node(
        Action,
        { onClick: mergeIntoCurrentPo, disabled: !pickerSelKeys.length },
        ' 选物料加入当前 PO (',
        pickerSelKeys.length,
        ')',
      ),
      node(Action, { onClick: createSeparatePos, disabled: !pickerSelKeys.length }, ' 选物料后按排期分单'),
      node(
        Text,
        { type: 'secondary', style: { fontSize: 12 } },
        '同客户、同来源、同货号的排期合计数量后选料。按排期分单时逐行选择，不同供应商仍分开下单。',
      ),
    ),
    node(OrderGrid, {
      rowKey: (r: any) => String(r._origIdx),
      size: 'small',
      rowSelection: {
        selectedRowKeys: pickerSelKeys,
        onChange: (keys) => setPickerSelKeys(keys),
        preserveSelectedRowKeys: true, // 跨搜索/翻页保留勾选，可一次选多个货号的行
      },
      dataSource: schedRows
        .map((r, i) => ({ ...r, _origIdx: i }))
        .filter((r) => {
          if (schedCustomer && (r.customer || 'TOMY') !== schedCustomer) return false
          if (hidePlaced && isSchedulePlaced(r)) return false // 隐藏已下单
          if (!schedPickerFilter) return true
          const s = schedPickerFilter.toLowerCase()
          return (
            (r.customer || '') +
            (r.code || '') +
            (r.productName || '') +
            (r.orderNo || '') +
            (r.endCustomer || '')
          )
            .toLowerCase()
            .includes(s)
        }),
      pagination: { pageSize: 30 },
      scroll: { x: 1300, y: 480 },
      rowClassName: (r) => (isSchedulePlaced(r) ? 'po-row-done' : ''),
      columns: [
        {
          title: '操作',
          width: 60,
          fixed: 'left',
          render: (_v, r) =>
            node(
              Action,
              { size: 'small', type: 'link', onClick: () => pickFromSchedule(r, r._origIdx) },
              '选物料',
            ),
        },
        { title: '客户', dataIndex: 'customer', width: 110 },
        { title: '来源', dataIndex: 'source', width: 70 },
        { title: '国家', dataIndex: 'country', width: 80 },
        { title: '第三客户', dataIndex: 'endCustomer', width: 140, ellipsis: true },
        { title: '货号', dataIndex: 'code', width: 100 },
        { title: '品名', dataIndex: 'productName', width: 200, ellipsis: true },
        {
          title: '订单 PO',
          dataIndex: 'orderNo',
          width: 130,
          render: (v, r) =>
            v
              ? isSchedulePlaced(r)
                ? node(StatusTag, { color: 'default' }, v, ' · 已下')
                : node(StatusTag, { color: 'blue' }, v)
              : '',
        },
        { title: 'CUST PO', dataIndex: 'customerPO', width: 130 },
        { title: '数量', dataIndex: 'qty', width: 80, align: 'right' },
        {
          title: '单价USD',
          dataIndex: 'unitPrice',
          width: 90,
          align: 'right',
          render: (v) => (v ? Number(v).toFixed(3) : ''),
        },
        { title: 'PO走货期', dataIndex: 'eta', width: 110 },
      ],
    }),
    node('style', null, `.po-row-done td { background: #fafafa !important; color: #999 !important; }`),
  )
}
export function ScheduleLink({ workspace }: { workspace: PurchaseWorkspace }) {
  const {
    lineScheduleLink,
    lineLinkLoading,
    setLineScheduleLink,
    applyLineScheduleLink,
    lineLinkSelection,
    lineLinkRevision,
    lineLinkSearch,
    setLineLinkSearch,
    setLineLinkSelection,
    lineLinkRows,
  } = workspace
  return node(
    EditDialog,
    {
      open: Boolean(lineScheduleLink),
      title: `关联排期 · 第 ${(lineScheduleLink?.index ?? 0) + 1} 行 · ${lineScheduleLink?.original.product_code || ''}`,
      width: 1000,
      onCancel: () => {
        if (!lineLinkLoading) setLineScheduleLink(null)
      },
      onOk: applyLineScheduleLink,
      okText: '确认关联',
      cancelText: '取消',
      okButtonProps: { disabled: lineLinkLoading || lineLinkSelection == null },
    },
    node(
      Paragraph,
      null,
      '最新排期：',
      lineLinkRevision || '—',
      '。只显示与该行货号一致的订单，已下单订单也可选择。',
    ),
    node(
      Paragraph,
      { type: 'warning' },
      '确认后替换本行当前关联（',
      lineScheduleLink?.original.tomy_po || '未关联',
      '），并带入所选走货期；排期未填走货期则保留原值。采购数量、单价和交货日期不变，最后仍需保存采购单。',
    ),
    node(SearchField, {
      placeholder: '搜索订单号、客户、走货期',
      value: lineLinkSearch,
      onChange: (e) => setLineLinkSearch(e.target.value),
      allowClear: true,
      style: { marginBottom: 12 },
    }),
    node(OrderGrid, {
      size: 'small',
      rowKey: '_linkIndex',
      loading: lineLinkLoading,
      scroll: { x: 800 },
      pagination: { pageSize: 10, showSizeChanger: false },
      rowSelection: {
        type: 'radio',
        selectedRowKeys: lineLinkSelection == null ? [] : [lineLinkSelection],
        onChange: (keys) => setLineLinkSelection(keys.length ? Number(keys[0]) : null),
        preserveSelectedRowKeys: true,
      },
      dataSource: lineLinkRows
        .map((row, index) => ({ ...row, _linkIndex: index }))
        .filter(
          (row) =>
            lineScheduleLink &&
            matchingLineSchedules(lineScheduleLink.original, [row]).length > 0 &&
            `${row.orderNo || ''} ${row.customer || ''} ${row.eta || ''}`
              .toLowerCase()
              .includes(lineLinkSearch.trim().toLowerCase()),
        ),
      columns: [
        { title: '来源', dataIndex: 'source', width: 70 },
        { title: '客户', dataIndex: 'customer', width: 100 },
        { title: '货号', dataIndex: 'code', width: 120 },
        { title: '排期订单号', dataIndex: 'orderNo', width: 150 },
        { title: '品名', dataIndex: 'productName' },
        { title: '排期数量（参考）', dataIndex: 'qty', width: 140 },
        { title: '走货期', dataIndex: 'eta', width: 120 },
      ],
    }),
  )
}
