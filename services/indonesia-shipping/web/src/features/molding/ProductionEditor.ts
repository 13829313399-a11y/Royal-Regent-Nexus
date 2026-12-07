import dayjs from 'dayjs'
import {
  Action,
  ChoiceField,
  ConfirmAction,
  DateField,
  EditDrawer,
  GridCell,
  GridRow,
  node,
  NumberField,
  OrderGrid,
  Panel,
  RecordField,
  RecordFields,
  Stack,
  StatusTag,
  SuggestField,
  TextField,
} from '../orders/controls'
import { SchedPickerModal } from './MoldingPosDetails'
import { CATEGORIES, CURR, factoryOptions, missingUnitPrice, STATUS } from './MoldingPosDomain'
import type { MoldingPosWorkspace } from './MoldingPosView'
export function ProductionEditor({ workspace }: { workspace: MoldingPosWorkspace }) {
  const {
    editingIdx,
    drawerFull,
    rows,
    closeEdit,
    applyEdit,
    editingForm,
    setItems,
    customers,
    items,
    itemsMissingPrice,
    itemsTotal,
    addItem,
    patchItem,
    delItem,
  } = workspace
  return node(
    EditDrawer,
    {
      open: editingIdx !== null,
      width: drawerFull ? '100vw' : '70vw',
      title: editingIdx !== null && rows[editingIdx]?.no ? `编辑生产单 — ${rows[editingIdx]?.no}` : '编辑生产单',
      onClose: closeEdit,
      destroyOnClose: true,
      extra: node(
        Stack,
        null,

        node(Action, { type: 'primary', onClick: applyEdit }, '✓ 应用到列表（仍需点  保存全部）'),
      ),
    },
    node(
      RecordFields,
      {
        form: editingForm,
        layout: 'vertical',
        onValuesChange: (changed) => {
          if (changed.currency) setItems((its) => its.map((it) => ({ ...it, currency: changed.currency })))
        },
      },
      node(
        GridRow,
        { gutter: 12 },
        node(GridCell, { span: 6 }, node(RecordField, { name: 'no', label: '单号' }, node(TextField, null))),
        node(
          GridCell,
          { span: 6 },
          node(
            RecordField,
            { name: 'customer', label: '客户' },
            node(SuggestField, {
              style: { width: '100%' },
              options: customers.map((c) => ({ value: c, label: c })),
              filterOption: (input, opt) =>
                (opt?.label?.toString() ?? '').toLowerCase().includes(input.toLowerCase()),
            }),
          ),
        ),
        node(
          GridCell,
          { span: 4 },
          node(
            RecordField,
            { name: 'category', label: '类别' },
            node(ChoiceField, { options: CATEGORIES.map((c) => ({ value: c, label: c })) }),
          ),
        ),
        node(
          GridCell,
          { span: 4 },
          node(
            RecordField,
            { name: 'workshop', label: '生产厂区' },
            node(ChoiceField, { placeholder: '选择厂区', options: factoryOptions }),
          ),
        ),
        node(
          GridCell,
          { span: 4 },
          node(
            RecordField,
            { name: 'status', label: '状态' },
            node(ChoiceField, { options: STATUS.map((s) => ({ value: s.value, label: s.label })) }),
          ),
        ),
        node(
          GridCell,
          { span: 6 },
          node(
            RecordField,
            {
              name: 'orderDate',
              label: '下单日期',
              getValueProps: (v) => ({ value: v ? dayjs(v) : null }),
              normalize: (v: any) => (v ? dayjs(v).format('YYYY-MM-DD') : ''),
            },
            node(DateField, { style: { width: '100%' }, format: 'YYYY-MM-DD' }),
          ),
        ),
        node(
          GridCell,
          { span: 6 },
          node(
            RecordField,
            {
              name: 'deliveryDate',
              label: '交货日期',
              getValueProps: (v) => ({ value: v ? dayjs(v) : null }),
              normalize: (v: any) => (v ? dayjs(v).format('YYYY-MM-DD') : ''),
            },
            node(DateField, { style: { width: '100%' }, format: 'YYYY-MM-DD' }),
          ),
        ),
        node(
          GridCell,
          { span: 4 },
          node(RecordField, { name: 'currency', label: '币种' }, node(ChoiceField, { options: CURR })),
        ),
        node(GridCell, { span: 8 }, node(RecordField, { name: 'notes', label: '备注' }, node(TextField, null))),
      ),
    ),
    node(
      Panel,
      {
        size: 'small',
        title: `明细 (${items.length}) · ${itemsMissingPrice ? '存在待录单价' : `金额合计 ${itemsTotal.toFixed(2)}`}`,
        extra: node(Action, { size: 'small', onClick: addItem }, ' 加一行'),
      },
      node(OrderGrid, {
        rowKey: (_, i) => String(i),
        size: 'small',
        pagination: false,
        scroll: { x: 1400 },
        dataSource: items,
        columns: [
          { title: '#', width: 40, render: (_v, _r, i) => i + 1 },
          {
            title: '件号',
            width: 120,
            render: (_v, r, i) =>
              node(TextField, {
                size: 'small',
                value: r.partCode,
                onChange: (e) => patchItem(i, 'partCode', e.target.value),
              }),
          },
          {
            title: '名称',
            width: 200,
            render: (_v, r, i) =>
              node(TextField, {
                size: 'small',
                value: r.partName,
                onChange: (e) => patchItem(i, 'partName', e.target.value),
              }),
          },
          {
            title: '用料',
            width: 160,
            render: (_v, r, i) =>
              node(TextField, {
                size: 'small',
                value: r.materialName,
                onChange: (e) => patchItem(i, 'materialName', e.target.value),
              }),
          },
          {
            title: '颜色',
            width: 100,
            render: (_v, r, i) =>
              node(TextField, {
                size: 'small',
                value: r.colorName,
                onChange: (e) => patchItem(i, 'colorName', e.target.value),
              }),
          },
          {
            title: '色粉号',
            width: 90,
            render: (_v, r, i) =>
              node(TextField, {
                size: 'small',
                value: r.pigmentCode,
                onChange: (e) => patchItem(i, 'pigmentCode', e.target.value),
              }),
          },
          {
            title: '数量',
            width: 100,
            render: (_v, r, i) =>
              node(NumberField, {
                size: 'small',
                min: 0,
                value: r.qty,
                onChange: (v) => patchItem(i, 'qty', v ?? 0),
                style: { width: '100%' },
              }),
          },
          {
            title: '单价',
            width: 110,
            render: (_v, r, i) =>
              node(NumberField, {
                size: 'small',
                min: 0,
                step: 0.0001,
                value: r.unitPrice,
                onChange: (v) => patchItem(i, 'unitPrice', v ?? 0),
                style: { width: '100%' },
              }),
          },
          {
            title: '币种',
            width: 100,
            render: (_v, r, i) =>
              node(ChoiceField, {
                size: 'small',
                value: r.currency || 'HK$',
                options: CURR,
                onChange: (v) => patchItem(i, 'currency', v),
                style: { width: '100%' },
              }),
          },
          {
            title: '小计',
            width: 100,
            align: 'right',
            render: (_v, r) =>
              missingUnitPrice(r)
                ? node(StatusTag, { color: 'warning' }, '待录价')
                : ((r.qty ?? 0) * (r.unitPrice ?? 0)).toFixed(2),
          },
          {
            title: '交货',
            width: 130,
            render: (_v, r, i) =>
              node(DateField, {
                size: 'small',
                style: { width: '100%' },
                format: 'YYYY-MM-DD',
                value: r.deliveryDate ? dayjs(r.deliveryDate) : null,
                onChange: (v) => patchItem(i, 'deliveryDate', v ? v.format('YYYY-MM-DD') : ''),
              }),
          },
          {
            title: '备注',
            render: (_v, r, i) =>
              node(TextField, {
                size: 'small',
                value: r.notes,
                onChange: (e) => patchItem(i, 'notes', e.target.value),
              }),
          },
          {
            title: '',
            width: 50,
            fixed: 'right',
            render: (_v, _r, i) =>
              node(
                ConfirmAction,
                { title: '删除该行?', onConfirm: () => delItem(i) },
                node('a', { style: { color: '#ae3341' } }, '×'),
              ),
          },
        ],
      }),
    ),
  )
}
export function ProductionSchedules({ workspace }: { workspace: MoldingPosWorkspace }) {
  const {
    pickerOpen,
    setPickerOpen,
    setPickerSel,
    schedRows,
    pickerFilter,
    setPickerFilter,
    pickerSel,
    placedOrderNos,
    hidePlaced,
    setHidePlaced,
    fallbackFactory,
    setFallbackFactory,
    generateFromPicked,
  } = workspace
  return node(SchedPickerModal, {
    open: pickerOpen,
    onCancel: () => {
      setPickerOpen(false)
      setPickerSel([])
    },
    schedRows: schedRows,
    filter: pickerFilter,
    setFilter: setPickerFilter,
    selected: pickerSel,
    setSelected: setPickerSel,
    placedOrderNos: placedOrderNos,
    hidePlaced: hidePlaced,
    setHidePlaced: setHidePlaced,
    fallbackFactory: fallbackFactory,
    setFallbackFactory: setFallbackFactory,
    onGenerate: generateFromPicked,
  })
}
