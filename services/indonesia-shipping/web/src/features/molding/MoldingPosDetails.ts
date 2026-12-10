import { scheduleActualProduction } from '../../utils/scheduleLineStatus'
import {
  Action,
  CheckField,
  ChoiceField,
  ConfirmAction,
  EditDialog,
  node,
  OrderGrid,
  SearchField,
  Stack,
} from '../orders/controls'
import { factoryOptions, type SchedRow } from './MoldingPosDomain'
export function SchedPickerModal(props: {
  open: boolean
  onCancel: () => void
  schedRows: SchedRow[]
  filter: string
  setFilter: (v: string) => void
  selected: (string | number)[]
  setSelected: (k: (string | number)[]) => void
  placedOrderNos: Set<string>
  hidePlaced: boolean
  setHidePlaced: (v: boolean) => void
  fallbackFactory: string
  setFallbackFactory: (factory: string) => void
  onGenerate: () => void
}) {
  const filtered = props.schedRows
    .map((r, i) => ({ ...r, _i: i }))
    .filter((r) => {
      if (props.hidePlaced && scheduleActualProduction(r, props.placedOrderNos)) return false
      if (!props.filter) return true
      const s = props.filter.toLowerCase()
      return ((r.code || '') + (r.productName || '') + (r.orderNo || '') + (r.endCustomer || ''))
        .toLowerCase()
        .includes(s)
    })
  return node(
    EditDialog,
    {
      open: props.open,
      title: `从排期生成生产单（排期 ${props.schedRows.length} 行 · 已选 ${props.selected.length}）`,
      width: '80vw',
      onCancel: props.onCancel,
      footer: null,
      destroyOnClose: true,
    },
    node(
      Stack,
      { style: { marginBottom: 8 }, wrap: true },
      node(SearchField, {
        allowClear: true,
        placeholder: '搜索 货号/品名/TOMY PO/第三客户',
        style: { width: 320 },
        onSearch: props.setFilter,
        onChange: (e) => !e.target.value && props.setFilter(''),
      }),
      node(
        CheckField,
        { checked: props.hidePlaced, onChange: (e) => props.setHidePlaced(e.target.checked) },
        '隐藏已下单',
      ),
      node(
        ConfirmAction,
        {
          title: `按客户、类别和生产厂区生成生产单 — 已选 ${props.selected.length} 行`,
          onConfirm: props.onGenerate,
          disabled: !props.selected.length,
        },
        node(Action, { type: 'primary', disabled: !props.selected.length }, ' 生成生产单'),
      ),
      node(
        'label',
        null,
        '排模厂区缺失或为旧车间时使用',
        node(ChoiceField, {
          'aria-label': '默认生产厂区',
          value: props.fallbackFactory || undefined,
          options: factoryOptions,
          onChange: props.setFallbackFactory,
          placeholder: '选择厂区',
          style: { width: 110 },
        }),
      ),
    ),
    node(OrderGrid, {
      rowKey: (r: any) => String(r._i),
      size: 'small',
      rowSelection: { selectedRowKeys: props.selected, onChange: (k) => props.setSelected(k) },
      dataSource: filtered,
      pagination: { pageSize: 30 },
      scroll: { x: 1200, y: 480 },
      columns: [
        { title: '来源', dataIndex: 'source', width: 70 },
        { title: '国家', dataIndex: 'country', width: 80 },
        { title: '货号', dataIndex: 'code', width: 100 },
        { title: '品名', dataIndex: 'productName', width: 200, ellipsis: true },
        { title: 'TOMY PO', dataIndex: 'orderNo', width: 130 },
        { title: '数量', dataIndex: 'qty', width: 90, align: 'right' },
        { title: '交期', dataIndex: 'eta', width: 110 },
      ],
    }),
  )
}
