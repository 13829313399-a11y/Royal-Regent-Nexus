import dayjs from 'dayjs'
import { receiptQuantityError } from '../../utils/purchaseReceipt'
import {
  Action,
  ConfirmAction,
  DateField,
  EditDialog,
  GridCell,
  GridRow,
  Heading,
  node,
  NumberField,
  OrderGrid,
  Panel,
  Paragraph,
  RecordField,
  RecordFields,
  Stack,
  Text,
  TextField,
} from '../orders/controls'
import { Field } from './PurchaseDetails'
import type { PurchaseWorkspace } from './PurchaseView'
export function BulkReceipts({ workspace }: { workspace: PurchaseWorkspace }) {
  const {
    bulkReceiptPo,
    setBulkReceiptPo,
    saveBulkReceipt,
    bulkReceiptDate,
    setBulkReceiptDate,
    bulkReceiptBatch,
    setBulkReceiptBatch,
    bulkReceiptNotes,
    setBulkReceiptNotes,
    setBulkReceiptQty,
    itemsByPo,
    setBulkReceiptSpareQty,
    bulkReceiptQty,
    bulkReceiptSpareQty,
  } = workspace
  return node(
    EditDialog,
    {
      open: bulkReceiptPo !== null,
      title: `整单统一入库 · ${bulkReceiptPo?.po_no || ''}`,
      width: 1180,
      onCancel: () => setBulkReceiptPo(null),
      onOk: saveBulkReceipt,
      okText: '确认本批统一入库',
      destroyOnClose: true,
    },
    node(
      Paragraph,
      { type: 'secondary' },
      '同一张采购单只登记一次日期、批次和备注；未到货的物料保持 0。已收齐物料仍可补录备品，本批入库填 0，备品单独累计、不抵扣欠数。',
    ),
    node(
      GridRow,
      { gutter: 12, style: { marginBottom: 12 } },
      node(
        GridCell,
        { span: 7 },
        node(
          Field,
          { label: '入库日期' },
          node(DateField, {
            value: bulkReceiptDate,
            onChange: (v) => v && setBulkReceiptDate(v),
            style: { width: '100%' },
          }),
        ),
      ),
      node(
        GridCell,
        { span: 7 },
        node(
          Field,
          { label: '统一批次号' },
          node(TextField, {
            value: bulkReceiptBatch,
            onChange: (e) => setBulkReceiptBatch(e.target.value),
            placeholder: '可选',
          }),
        ),
      ),
      node(
        GridCell,
        { span: 10 },
        node(
          Field,
          { label: '统一备注' },
          node(TextField, {
            value: bulkReceiptNotes,
            onChange: (e) => setBulkReceiptNotes(e.target.value),
            placeholder: '送货单号、异常说明等',
          }),
        ),
      ),
    ),
    node(
      Stack,
      { style: { marginBottom: 8 } },
      node(
        Action,
        {
          onClick: () =>
            setBulkReceiptQty(
              Object.fromEntries(
                (itemsByPo.get(bulkReceiptPo?.id || 0) || []).map((x) => [x.id, Number(x.shortage_qty ?? 0)]),
              ),
            ),
        },
        '填入全部欠数',
      ),
      node(
        Action,
        {
          onClick: () => {
            setBulkReceiptQty({})
            setBulkReceiptSpareQty({})
          },
        },
        '全部清零',
      ),
      node(Text, { type: 'secondary' }, '仅提交本批入库或备品入数大于 0 的物料'),
    ),
    node(OrderGrid, {
      rowKey: 'id',
      size: 'small',
      pagination: false,
      scroll: { x: 1080, y: 420 },
      dataSource: itemsByPo.get(bulkReceiptPo?.id || 0) || [],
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
          title: '采购数',
          width: 105,
          align: 'right',
          render: (_v, r) => Number(r.purchase_qty ?? r.qty ?? 0).toLocaleString(),
        },
        {
          title: '已入库',
          dataIndex: 'received_qty',
          width: 100,
          align: 'right',
          render: (v) => Number(v ?? 0).toLocaleString(),
        },
        {
          title: '欠数',
          dataIndex: 'shortage_qty',
          width: 100,
          align: 'right',
          render: (v) => node(Text, { type: 'danger' }, Number(v ?? 0).toLocaleString()),
        },
        {
          title: '本批入库',
          width: 150,
          fixed: 'right',
          render: (_v, r) =>
            node(NumberField, {
              min: 0,
              max: Number(r.shortage_qty ?? 0),
              value: bulkReceiptQty[r.id] || 0,
              onChange: (v) => setBulkReceiptQty((q) => ({ ...q, [r.id]: Number(v ?? 0) })),
              style: { width: '100%' },
            }),
        },
        {
          title: '备品入数',
          width: 140,
          fixed: 'right',
          render: (_v, r) =>
            node(NumberField, {
              min: 0,
              value: bulkReceiptSpareQty[r.id] || 0,
              onChange: (v) => setBulkReceiptSpareQty((q) => ({ ...q, [r.id]: Number(v ?? 0) })),
              style: { width: '100%' },
            }),
        },
      ],
    }),
  )
}
export function ReceiptHistory({ workspace }: { workspace: PurchaseWorkspace }) {
  const {
    receiptItem,
    closeReceipt,
    saveReceipt,
    receiptForm,
    receiptLoading,
    receiptRows,
    editReceipt,
    deleteReceipt,
  } = workspace
  return node(
    EditDialog,
    {
      open: receiptItem !== null,
      title: `分批入库 · ${receiptItem?.po_no || ''} · ${receiptItem?.material_name || receiptItem?.product_code || ''}${receiptItem?.spec ? ` · ${receiptItem.spec}` : ''}`,
      width: 760,
      onCancel: closeReceipt,
      onOk: saveReceipt,
      okText: Number(receiptItem?.shortage_qty ?? 0) > 0 ? '确认本批入库' : '确认补录备品',
      destroyOnClose: true,
    },
    node(
      GridRow,
      { gutter: 12, style: { marginBottom: 12 } },
      node(
        GridCell,
        { span: 8 },
        node(
          Panel,
          { size: 'small' },
          '采购数量',
          node('br', null),
          node(
            Text,
            { strong: true, style: { fontSize: 20 } },
            Number(receiptItem?.purchase_qty ?? receiptItem?.qty ?? 0).toLocaleString(),
          ),
        ),
      ),
      node(
        GridCell,
        { span: 8 },
        node(
          Panel,
          { size: 'small' },
          '累计入库',
          node('br', null),
          node(
            Text,
            { strong: true, style: { fontSize: 20, color: '#1e668b' } },
            Number(receiptItem?.received_qty ?? 0).toLocaleString(),
          ),
          Number(receiptItem?.spare_qty ?? 0) > 0 &&
            node(Text, { type: 'secondary' }, ' + 备品', Number(receiptItem?.spare_qty ?? 0).toLocaleString()),
        ),
      ),
      node(
        GridCell,
        { span: 8 },
        node(
          Panel,
          { size: 'small' },
          '当前欠数',
          node('br', null),
          node(
            Text,
            {
              strong: true,
              type: Number(receiptItem?.shortage_qty ?? 0) > 0 ? 'danger' : 'success',
              style: { fontSize: 20 },
            },
            Number(receiptItem?.shortage_qty ?? 0).toLocaleString(),
          ),
        ),
      ),
    ),
    receiptItem &&
      node(
        RecordFields,
        { form: receiptForm, layout: 'vertical' },
        node(
          GridRow,
          { gutter: 12 },
          node(
            GridCell,
            { span: 6 },
            node(
              RecordField,
              { name: 'receipt_date', label: '入库日期', rules: [{ required: true, message: '请选择入库日期' }] },
              node(DateField, { style: { width: '100%' } }),
            ),
          ),
          node(
            GridCell,
            { span: 6 },
            node(
              RecordField,
              {
                name: 'qty',
                label: '本批入库数量',
                dependencies: ['spare_qty'],
                rules: [
                  { required: true, message: '请输入数量' },
                  {
                    validator: async (_rule, value) => {
                      const qty = Number(value ?? 0)
                      const shortage = Number(receiptItem?.shortage_qty ?? 0)
                      const error = receiptQuantityError(
                        qty,
                        Number(receiptForm.getFieldValue('spare_qty') ?? 0),
                        shortage,
                      )
                      if (error) throw new Error(error)
                    },
                  },
                ],
              },
              node(NumberField, {
                min: 0,
                max: Math.max(Number(receiptItem?.shortage_qty ?? 0), 0),
                style: { width: '100%' },
              }),
            ),
          ),
          node(
            GridCell,
            { span: 6 },
            node(
              RecordField,
              { name: 'spare_qty', label: '备品入数', initialValue: 0 },
              node(NumberField, { min: 0, style: { width: '100%' } }),
            ),
          ),
          node(
            GridCell,
            { span: 6 },
            node(
              RecordField,
              { name: 'batch_no', label: '批次号' },
              node(TextField, { placeholder: '可选，例如 2026-07-A' }),
            ),
          ),
          node(
            GridCell,
            { span: 24 },
            node(
              RecordField,
              { name: 'notes', label: '备注' },
              node(TextField, { placeholder: '送货单号、异常说明等' }),
            ),
          ),
        ),
      ),
    node(Heading, { level: 5 }, '历史入库批次'),
    node(OrderGrid, {
      rowKey: 'id',
      size: 'small',
      loading: receiptLoading,
      pagination: false,
      dataSource: receiptRows,
      locale: { emptyText: '尚无入库记录' },
      columns: [
        { title: '入库日期', dataIndex: 'receipt_date', width: 110, render: (v) => dayjs(v).format('YYYY-MM-DD') },
        { title: '数量', dataIndex: 'qty', width: 110, align: 'right', render: (v) => Number(v).toLocaleString() },
        {
          title: '备品入数',
          dataIndex: 'spare_qty',
          width: 110,
          align: 'right',
          render: (v) => Number(v ?? 0).toLocaleString(),
        },
        { title: '批次号', dataIndex: 'batch_no', width: 140, render: (v) => v || '-' },
        { title: '备注', dataIndex: 'notes', ellipsis: true, render: (v) => v || '-' },
        {
          title: '操作',
          width: 115,
          render: (_v, r) =>
            node(
              Stack,
              null,
              node('button', { onClick: () => editReceipt(r), type: 'button', class: 'data-link' }, '编辑'),
              node(
                ConfirmAction,
                { title: '删除这条入库记录？欠数会自动恢复。', onConfirm: () => deleteReceipt(r.id) },
                node('a', { style: { color: '#ae3341' } }, '删除'),
              ),
            ),
        },
      ],
    }),
  )
}
export function ReceiptEdit({ workspace }: { workspace: PurchaseWorkspace }) {
  const {
    editingReceipt,
    receiptEditSaving,
    setEditingReceipt,
    saveReceiptEdit,
    receiptItem,
    receiptEditMax,
    receiptEditForm,
  } = workspace
  return node(
    EditDialog,
    {
      open: editingReceipt !== null,
      title: '编辑入库数量',
      onCancel: () => {
        if (!receiptEditSaving) setEditingReceipt(null)
      },
      onOk: saveReceiptEdit,
      confirmLoading: receiptEditSaving,
      okText: '保存修改',
      cancelText: '取消',
      destroyOnClose: true,
    },
    node(
      Paragraph,
      null,
      receiptItem?.material_name,
      ' · 批次',
      editingReceipt?.batch_no || '—',
      node('br', null),
      '仅修改该批次数量，日期、批次号和备注保持不变。正常入库最多',
      receiptEditMax.toLocaleString(),
      '，备品不抵扣欠数。',
    ),
    node(
      RecordFields,
      { form: receiptEditForm, layout: 'vertical' },
      node(
        RecordField,
        {
          name: 'qty',
          label: '本批入库数量',
          dependencies: ['spare_qty'],
          rules: [
            { required: true, message: '请输入数量' },
            {
              validator: async (_rule, value) => {
                const error = receiptQuantityError(
                  Number(value ?? 0),
                  Number(receiptEditForm.getFieldValue('spare_qty') ?? 0),
                  receiptEditMax,
                )
                if (error) throw new Error(error)
              },
            },
          ],
        },
        node(NumberField, { min: 0, max: receiptEditMax, precision: 4, style: { width: '100%' } }),
      ),
      node(
        RecordField,
        {
          name: 'spare_qty',
          label: '备品入数',
          rules: [{ required: true, message: '请输入备品入数，无备品填 0' }],
        },
        node(NumberField, { min: 0, precision: 4, style: { width: '100%' } }),
      ),
    ),
    node(Text, { type: 'secondary' }, '保存时会校验已出库数量，并记录修改前后数量。'),
  )
}
