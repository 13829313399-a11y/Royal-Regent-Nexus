import dayjs from 'dayjs'
import { purchaseLineDeliveryDate } from '../../utils/purchaseOrderMerge'
import {
  Action,
  ChoiceField,
  ConfirmAction,
  DateField,
  EditDialog,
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
  Text,
  TextField,
} from '../orders/controls'
import { foreignPrice, CURR, shipQuantity, shipQuantityDigits, STATUS } from './PurchaseDomain'
import type { PurchaseWorkspace } from './PurchaseView'
export function PurchaseEditor({ workspace }: { workspace: PurchaseWorkspace }) {
  const {
    editing,
    drawerFull,
    creating,
    requestClosePurchase,
    saving,
    opening,
    hsyOrder,
    setSchedPickerOpen,
    setMaterialSelection,
    checkMaterialSync,
    correctHsyNumber,
    mergeSameName,
    undoMerge,
    mergeUndo,
    applyQuotes,
    backfillNetWeight,
    exportSingle,
    printContract,
    save,
    form,
    changeWholeDeliveryDate,
    deliveryDate,
    items,
    totalItems,
    addItem,
    fillable,
    patchItem,
    openLineScheduleLink,
    delItem,
  } = workspace
  const content = [
    node(
      RecordFields,
      { form: form, layout: 'vertical' },
      node(
        GridRow,
        { gutter: 12 },
        node(
          GridCell,
          { span: 8 },
          node(
            RecordField,
            { name: 'po_no', label: 'PO 号', rules: [{ required: true, message: '必填' }] },
            node(TextField, { placeholder: '例如 PO-20260608-01' }),
          ),
        ),
        node(
          GridCell,
          { span: 10 },
          node(RecordField, { name: 'supplier', label: '供应商' }, node(TextField, null)),
        ),
        node(
          GridCell,
          { span: 6 },
          node(
            RecordField,
            { name: 'status', label: '状态' },
            node(ChoiceField, { options: STATUS.map((s) => ({ value: s.value, label: s.label })) }),
          ),
        ),
        node(
          GridCell,
          { span: 8 },
          node(
            RecordField,
            {
              name: 'order_date',
              label: '下单日期',
              getValueProps: (val) => ({ value: val ? dayjs(val) : null }),
              normalize: (val: any) => (val ? dayjs(val).format('YYYY-MM-DD') : ''),
            },
            node(DateField, { style: { width: '100%' }, format: 'YYYY-MM-DD' }),
          ),
        ),
        node(
          GridCell,
          { span: 8 },
          node(
            RecordField,
            {
              name: 'delivery_date',
              label: '交货日期（整单统一修改）',
              extra: node(
                Action,
                {
                  type: 'link',
                  size: 'small',
                  onClick: () => changeWholeDeliveryDate(deliveryDate ? dayjs(deliveryDate) : null),
                },
                '将此日期应用到整单（保存后生效）',
              ),
              getValueProps: (val) => ({ value: val ? dayjs(val) : null }),
              normalize: (val: any) => (val ? dayjs(val).format('YYYY-MM-DD') : ''),
            },
            node(DateField, {
              style: { width: '100%' },
              format: 'YYYY-MM-DD',
              onChange: changeWholeDeliveryDate,
            }),
          ),
        ),
        node(GridCell, { span: 8 }, node(RecordField, { name: 'notes', label: '备注' }, node(TextField, null))),
      ),
    ),
    node(
      Panel,
      {
        size: 'small',
        title: `明细 (${items.length}) · 金额合计 ${totalItems.toFixed(2)}`,
        extra: node(Action, { size: 'small', onClick: addItem }, ' 加一行'),
        styles: {
          header: { position: 'sticky', top: 0, zIndex: 5, background: '#fff' },
          body: { paddingTop: 0 },
        },
      },
      node(OrderGrid, {
        rowKey: (_, i) => String(i),
        size: 'small',
        pagination: false,
        dataSource: items,
        sticky: { offsetHeader: 47 },
        scroll: { x: 2700, y: 'calc(100vh - 330px)' },
        columns: [
          { title: '#', width: 40, fixed: 'left', render: (_v, _r, i) => i + 1 },
          {
            title: '货号',
            width: 120,
            fixed: 'left',
            render: (_v, r, i) =>
              fillable(
                i,
                'product_code',
                node(TextField, {
                  size: 'small',
                  value: r.product_code,
                  onChange: (e) => patchItem(i, 'product_code', e.target.value),
                }),
              ),
          },
          {
            title: '物料名称',
            width: 200,
            fixed: 'left',
            render: (_v, r, i) =>
              fillable(
                i,
                'material_name',
                node(TextField, {
                  size: 'small',
                  value: r.material_name,
                  onChange: (e) => patchItem(i, 'material_name', e.target.value),
                }),
              ),
          },
          {
            title: '类别',
            width: 100,
            render: (_v, r, i) =>
              fillable(
                i,
                'category',
                node(TextField, {
                  size: 'small',
                  value: r.category,
                  onChange: (e) => patchItem(i, 'category', e.target.value),
                }),
              ),
          },
          {
            title: '规格',
            width: 160,
            render: (_v, r, i) =>
              fillable(
                i,
                'spec',
                node(TextField, {
                  size: 'small',
                  value: r.spec,
                  onChange: (e) => patchItem(i, 'spec', e.target.value),
                }),
              ),
          },
          {
            title: '用量',
            width: 100,
            render: (_v, r, i) =>
              fillable(
                i,
                'usage_qty',
                node(NumberField, {
                  size: 'small',
                  min: 0,
                  step: 0.001,
                  value: r.usage_qty,
                  onChange: (v) => patchItem(i, 'usage_qty', v ?? 0),
                  style: { width: '100%' },
                }),
              ),
          },
          {
            title: '订单量',
            width: 120,
            render: (_v, r, i) =>
              fillable(
                i,
                'ordered_qty',
                node(NumberField, {
                  size: 'small',
                  min: 0,
                  value: r.ordered_qty,
                  onChange: (v) => patchItem(i, 'ordered_qty', v ?? 0),
                  style: { width: '100%' },
                }),
              ),
          },
          {
            title: '物料量',
            width: 100,
            align: 'right',
            render: (_v, r) => Number(r.material_qty ?? 0).toFixed(0),
          },
          {
            title: '损耗量',
            width: 110,
            render: (_v, r, i) =>
              fillable(
                i,
                'spoilage_qty',
                node(NumberField, {
                  size: 'small',
                  min: 0,
                  value: r.spoilage_qty,
                  onChange: (v) => patchItem(i, 'spoilage_qty', v ?? 0),
                  style: { width: '100%' },
                }),
              ),
          },
          {
            title: '采购量',
            width: 100,
            align: 'right',
            render: (_v, r) =>
              node('b', { style: { color: '#1e668b' } }, Number(r.purchase_qty ?? r.qty ?? 0).toString()),
          },
          {
            title: '单价',
            width: 150,
            render: (_v, r, i) =>
              fillable(
                i,
                'price',
                node(NumberField, {
                  size: 'small',
                  min: 0,
                  precision: 8,
                  step: 0.00000001,
                  value: r.price,
                  onChange: (v) => patchItem(i, 'price', v ?? 0),
                  style: { width: '100%' },
                }),
              ),
          },
          {
            title: '金额',
            width: 100,
            align: 'right',
            render: (_v, r) =>
              node(
                'b',
                { style: { color: '#c0392b' } },
                ((r.purchase_qty ?? r.qty ?? 0) * (r.price ?? 0)).toFixed(2),
              ),
          },
          {
            title: '采购单位',
            width: 110,
            render: (_v, r, i) =>
              fillable(
                i,
                'purchase_unit',
                node(ChoiceField, {
                  size: 'small',
                  value: r.purchase_unit || '个',
                  style: { width: '100%' },
                  options: ['个', '只', '米', '卷', '套'].map((x) => ({ value: x, label: x })),
                  onChange: (v) => patchItem(i, 'purchase_unit', v),
                }),
              ),
          },
          {
            title: '走货单位（货号库）',
            width: 150,
            render: (_v, r, i) =>
              r.material_id
                ? node(ChoiceField, {
                    size: 'small',
                    value: r.ship_unit || 'PCE',
                    style: { width: '100%' },
                    disabled: true,
                    options: ['PCE', 'KGM', 'MTR', 'SET', 'PAR', 'ROLL', 'TNE'].map((x) => ({
                      value: x,
                      label: x,
                    })),
                  })
                : fillable(
                    i,
                    'ship_unit',
                    node(
                      'div',
                      {
                        title: r.material_id
                          ? '已关联货号库物料，单位跟随货号库'
                          : '手工明细未关联物料库，可自行选择',
                      },
                      node(ChoiceField, {
                        size: 'small',
                        value: r.ship_unit || 'PCE',
                        style: { width: '100%' },
                        options: ['PCE', 'KGM', 'MTR', 'SET', 'PAR', 'ROLL', 'TNE'].map((x) => ({
                          value: x,
                          label: x,
                        })),
                        onChange: (v) => patchItem(i, 'ship_unit', v),
                      }),
                    ),
                  ),
          },
          {
            title: '走货数量',
            width: 100,
            align: 'right',
            render: (_v, r) =>
              node('b', { style: { color: '#28a06a' } }, shipQuantity(r).toFixed(shipQuantityDigits(r.ship_unit))),
          },
          {
            title: '走货单价',
            width: 100,
            align: 'right',
            render: (_v, r) => {
              const shipQty = shipQuantity(r)
              const amount = Number(r.purchase_qty ?? r.qty ?? 0) * Number(r.price ?? 0)
              return node(
                'b',
                { style: { color: '#2878c8' } },
                shipQty > 0 ? Number((amount / shipQty).toFixed(8)).toString() : '0',
              )
            },
          },
          { title: '来源采购单', dataIndex: 'source_po_no', width: 150, render: (v) => v || '—' },
          {
            title: '原下单日期',
            dataIndex: 'source_order_date',
            width: 110,
            render: (v) => (v ? dayjs(v).format('YYYY-MM-DD') : '—'),
          },
          {
            title: '交货时间',
            width: 110,
            render: (_v, r) => purchaseLineDeliveryDate(r, deliveryDate) || '待确认',
          },
          {
            title: '关联排期订单',
            width: 190,
            render: (_v, r, i) =>
              node(
                Stack,
                { direction: 'vertical', size: 0 },
                node(Text, { style: { whiteSpace: 'normal' } }, r.tomy_po || '未关联'),
                node(Action, { type: 'link', size: 'small', onClick: () => openLineScheduleLink(i) }, '关联排期'),
              ),
          },
          {
            title: '走货期',
            width: 130,
            render: (_v, r, i) =>
              fillable(
                i,
                'eta',
                node(TextField, {
                  size: 'small',
                  value: r.eta,
                  onChange: (e) => patchItem(i, 'eta', e.target.value),
                }),
              ),
          },
          {
            title: '币种',
            width: 120,
            render: (_v, r, i) =>
              hsyOrder
                ? foreignPrice(r)
                  ? node('span', { style: { color: '#ae3341' } }, `${r.currency} 待核对`)
                  : '¥ 人民币'
                : fillable(
                    i,
                    'currency',
                    node(ChoiceField, {
                      size: 'small',
                      value: r.currency || '¥',
                      options: CURR,
                      onChange: (v) => patchItem(i, 'currency', v),
                      style: { width: '100%' },
                    }),
                  ),
          },
          {
            title: '备注',
            width: 200,
            render: (_v, r, i) =>
              fillable(
                i,
                'notes',
                node(TextField, {
                  size: 'small',
                  value: r.notes,
                  onChange: (e) => patchItem(i, 'notes', e.target.value),
                }),
              ),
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
  ]
  return node(
    EditDrawer,
    {
      rootClassName: 'purchase-editor-drawer purchase-editor',
      open: editing !== null,
      width: drawerFull ? '100vw' : '60vw',
      title: creating ? '新建采购订单' : `编辑 PO — ${editing?.po_no || editing?.id}`,
      onClose: requestClosePurchase,
      closable: !saving,
      destroyOnClose: true,
      extra: opening
        ? null
        : saving
          ? node(Action, { loading: true }, '保存中')
          : node(
              Stack,
              { wrap: true },
              node(Action, { onClick: () => setSchedPickerOpen(true) }, ' 从排期选'),
              node(Action, { onClick: () => setMaterialSelection({ mode: 'append' }) }, ' 从物料库选择'),
              !creating && node(Action, { onClick: checkMaterialSync }, ' 检查货号库更新'),
              !creating && node(Action, { onClick: correctHsyNumber }, '修正华胜益编号及币种'),
              node(Action, { onClick: mergeSameName }, ' 合并同名'),
              node(Action, { onClick: undoMerge, disabled: !mergeUndo }, ' 取消合并'),
              node(Action, { onClick: applyQuotes }, ' 套用报价'),
              node(Action, { onClick: backfillNetWeight }, ' 回填净重'),
              node(Action, { onClick: exportSingle }, ' 导出本张'),
              node(Action, { disabled: !editing?.id, onClick: printContract }, '打印采购合同'),

              node(Action, { type: 'primary', onClick: save }, ' 保存'),
            ),
    },
    opening ? node('div', { role: 'status' }, '正在加载采购单…') : node('div', { inert: saving }, ...content),
  )
}
export function MaterialMerge({ workspace }: { workspace: PurchaseWorkspace }) {
  const { mergeOpen, setMergeOpen, doMergeSelected, items, mergeSel, setMergeSel } = workspace
  return node(
    EditDialog,
    {
      open: mergeOpen,
      title: ' 合并同名 — 勾选要合并的行（默认全选；按 物料名+规格 分组合并，取消勾选即不参与）',
      width: '70vw',
      onCancel: () => setMergeOpen(false),
      onOk: doMergeSelected,
      okText: '合并勾选',
      destroyOnClose: true,
    },
    node(OrderGrid, {
      rowKey: (_, i) => String(i),
      size: 'small',
      pagination: false,
      scroll: { y: '55vh' },
      dataSource: items,
      rowSelection: { selectedRowKeys: mergeSel, onChange: (k) => setMergeSel(k) },
      columns: [
        { title: '货号', dataIndex: 'product_code', width: 140 },
        { title: '物料名称', dataIndex: 'material_name', ellipsis: true },
        { title: '规格', dataIndex: 'spec', width: 160, ellipsis: true },
        { title: '用量', dataIndex: 'usage_qty', width: 70, align: 'right' },
        { title: '订单量', dataIndex: 'ordered_qty', width: 90, align: 'right' },
        { title: '物料量', dataIndex: 'material_qty', width: 90, align: 'right' },
        { title: 'TOMY PO', dataIndex: 'tomy_po', width: 130, ellipsis: true },
      ],
    }),
  )
}
