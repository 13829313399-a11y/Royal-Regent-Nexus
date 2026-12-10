import dayjs from 'dayjs'
import {
  Action,
  ChoiceField,
  DateField,
  EditDialog,
  GridCell,
  GridRow,
  LongText,
  node,
  NumberField,
  OrderGrid,
  Panel,
  Paragraph,
  Stack,
  Text,
  TextField,
} from '../orders/controls'
import { Field } from './OutboundDetails'
import type { OutboundWorkspace } from './OutboundView'
export function BulkOutbound({ workspace }: { workspace: OutboundWorkspace }) {
  const {
    bulkPo,
    setBulkPo,
    saveBulkOutbound,
    bulkOutDate,
    setBulkOutDate,
    bulkNotes,
    setBulkNotes,
    setBulkQty,
    bulkQty,
  } = workspace
  return node(
    EditDialog,
    {
      open: bulkPo !== null,
      rootClassName: 'outbound-dialog',
      title: `整单统一出库 · ${bulkPo?.po_no || ''}`,
      width: 1080,
      onCancel: () => setBulkPo(null),
      onOk: saveBulkOutbound,
      okText: '确认本次统一出库',
      destroyOnClose: true,
    },
    node(
      Paragraph,
      { type: 'secondary' },
      '同一张订单只登记一次出库日期和备注；下方逐项填写实际出库数量，库存流水仍按物料精确记录。',
    ),
    node(
      GridRow,
      { gutter: 12, style: { marginBottom: 12 } },
      node(
        GridCell,
        { span: 8 },
        node(
          Field,
          { label: '出库日期' },
          node(DateField, {
            value: bulkOutDate,
            onChange: (v) => v && setBulkOutDate(v),
            style: { width: '100%' },
          }),
        ),
      ),
      node(
        GridCell,
        { span: 16 },
        node(
          Field,
          { label: '统一备注' },
          node(TextField, {
            value: bulkNotes,
            onChange: (e) => setBulkNotes(e.target.value),
            placeholder: '领料单号、用途或异常说明',
          }),
        ),
      ),
    ),
    node(
      Stack,
      { wrap: true, style: { marginBottom: 8 } },
      node(
        Action,
        {
          onClick: () =>
            setBulkQty(
              Object.fromEntries((bulkPo?.items || []).map((x) => [x.po_item_id, Number(x.available_qty ?? 0)])),
            ),
        },
        '填入全部可出库存',
      ),
      node(Action, { onClick: () => setBulkQty({}) }, '全部清零'),
      node(Text, { type: 'secondary' }, '只会提交数量大于 0 的物料'),
    ),
    node(OrderGrid, {
      rowKey: 'po_item_id',
      size: 'small',
      pagination: false,
      scroll: { x: 1080, y: 420 },
      dataSource: bulkPo?.items || [],
      columns: [
        { title: '货号', dataIndex: 'product_code', width: 120 },
        { title: '物料名称', dataIndex: 'material_name', width: 240, ellipsis: true },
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
          width: 110,
          align: 'right',
          render: (v) => Number(v ?? 0).toLocaleString(),
        },
        {
          title: '已出库',
          dataIndex: 'total_out',
          width: 100,
          align: 'right',
          render: (v) => Number(v ?? 0).toLocaleString(),
        },
        {
          title: '可出库存',
          dataIndex: 'available_qty',
          width: 110,
          align: 'right',
          render: (v) => node(Text, { type: 'success' }, Number(v ?? 0).toLocaleString()),
        },
        {
          title: '本次出库',
          width: 150,
          fixed: 'right',
          render: (_v, r) =>
            node(NumberField, {
              min: 0,
              max: Number(r.available_qty ?? 0),
              value: bulkQty[r.po_item_id] || 0,
              onChange: (v) => setBulkQty((q) => ({ ...q, [r.po_item_id]: Number(v ?? 0) })),
              style: { width: '100%' },
            }),
        },
      ],
    }),
  )
}
export function OutboundEditor({ workspace }: { workspace: OutboundWorkspace }) {
  const { editing, creating, setEditing, setCreating, save, stockRows, selectedStock } = workspace
  return node(
    EditDialog,
    {
      open: editing !== null,
      title: creating ? '新增出库记录' : `编辑出库 #${editing?.id}`,
      onCancel: () => {
        setEditing(null)
        setCreating(false)
      },
      onOk: save,
      destroyOnClose: true,
      width: 620,
    },
    editing &&
      node(
        'div',
        { style: { display: 'flex', flexDirection: 'column', gap: 12 } },
        node(
          Field,
          { label: '选择已入库物料 *' },
          node(ChoiceField, {
            value: editing.po_item_id,
            onChange: (v) => {
              const stock = stockRows.find((x) => x.po_item_id === v)
              setEditing({
                ...editing,
                po_item_id: v,
                po_no: stock?.po_no,
                material_id: stock?.material_id,
                material_name: stock?.material_name,
                spec: stock?.spec,
                product_code: stock?.product_code,
                qty: Math.min(Number(editing.qty ?? 0), Number(stock?.available_qty ?? 0)),
              })
            },
            options: [
              ...stockRows.map((o) => ({
                value: o.po_item_id,
                label: `${o.po_no || '-'} · ${o.product_code || '-'} / ${o.material_name || '-'}${o.spec ? ` / 规格：${o.spec}` : ''} · 可出 ${Number(o.available_qty ?? 0).toLocaleString()}`,
              })),
              ...(!creating && selectedStock && !stockRows.some((x) => x.po_item_id === selectedStock.po_item_id)
                ? [
                    {
                      value: selectedStock.po_item_id,
                      label: `${selectedStock.po_no || '-'} · ${selectedStock.product_code || '-'} / ${selectedStock.material_name || '-'}${selectedStock.spec ? ` / 规格：${selectedStock.spec}` : ''} · 可编辑 ${Number(selectedStock.available_qty ?? 0).toLocaleString()}`,
                    },
                  ]
                : []),
            ],
            showSearch: true,
            filterOption: (input, opt) =>
              (opt?.label?.toString() ?? '').toLowerCase().includes(input.toLowerCase()),
            style: { width: '100%' },
            placeholder: '搜索采购单、货号或物料',
          }),
        ),
        selectedStock &&
          node(
            Panel,
            { size: 'small' },
            node(
              Stack,
              { size: 'large', wrap: true },
              node('span', null, '采购单：', node('b', null, selectedStock.po_no)),
              node('span', null, '规格：', node('b', null, selectedStock.spec || '—')),
              node(
                'span',
                null,
                '累计入库：',
                node('b', null, Number(selectedStock.received_qty ?? 0).toLocaleString()),
              ),
              node(
                'span',
                null,
                '已出库：',
                node('b', null, Number(selectedStock.total_out ?? 0).toLocaleString()),
              ),
              node(
                'span',
                null,
                '本记录可用：',
                node(
                  'b',
                  { style: { color: '#1e668b' } },
                  Number(selectedStock.available_qty ?? 0).toLocaleString(),
                ),
              ),
            ),
          ),
        node(
          Field,
          { label: '数量 *' },
          node(NumberField, {
            value: editing.qty,
            min: 0,
            max: Number(selectedStock?.available_qty ?? 0),
            step: 0.0001,
            onChange: (v) => setEditing({ ...editing, qty: v ?? 0 }),
            style: { width: '100%' },
          }),
        ),
        node(
          Field,
          { label: '出库日期' },
          node(DateField, {
            value: editing.out_date ? dayjs(editing.out_date) : null,
            onChange: (v) => setEditing({ ...editing, out_date: v ? v.format('YYYY-MM-DD') : '' }),
            style: { width: '100%' },
          }),
        ),
        node(
          Field,
          { label: '备注' },
          node(LongText, {
            value: editing.notes,
            rows: 2,
            onChange: (e) => setEditing({ ...editing, notes: e.target.value }),
          }),
        ),
      ),
  )
}
