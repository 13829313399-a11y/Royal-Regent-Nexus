import dayjs from 'dayjs'
import { Fragment } from 'vue'
import {
  Action,
  ChoiceField,
  EditDialog,
  GridCell,
  GridRow,
  Hint,
  LongText,
  node,
  NumberField,
  OrderGrid,
  orderPrompt,
  Paragraph,
  RecordField,
  RecordFields,
  Stack,
  StatusTag,
  Text,
} from '../orders/controls'
import { numberFmt, trackingQuantityLabels } from './MaterialAlertsDomain'
import type { MaterialAlertsWorkspace } from './MaterialAlertsView'
export function TrackingOrders({ workspace }: { workspace: MaterialAlertsWorkspace }) {
  const { orderDetailItem, setOrderDetailItem, canAdjust, openAdjustment, loadAdjustmentHistory } = workspace
  return node(
    EditDialog,
    {
      open: Boolean(orderDetailItem),
      title: orderDetailItem
        ? `${orderDetailItem.product_code} · ${orderDetailItem.material_name || orderDetailItem.item_no} · 对应排期订单`
        : '对应排期订单',
      width: 1450,
      footer: null,
      onCancel: () => setOrderDetailItem(null),
    },
    node(
      Paragraph,
      { type: 'secondary' },
      '入库、出库数量按最早接单日期 FIFO 自动分配到订单。手动确认量按订单、货号及物料保留；与实际记录不重复相加，追加需求继续追踪。已交完订单保留在明细中，不参与最早接单日、应交日及逾期预警计算。',
    ),
    node(
      Paragraph,
      { type: 'secondary' },
      '手调数量按差额保留，后续实际分配增减会继续计入；实际库存不变。“调整记录”可核对修改前后数量、差额、原因和操作人。普通状态是流程标记，“已送完”确认当前需求；新增需求仍需继续完成。',
    ),
    node(OrderGrid, {
      rowKey: 'key',
      size: 'small',
      dataSource: orderDetailItem?.order_details || [],
      scroll: { x: 1150 },
      pagination: { defaultPageSize: 20, showTotal: (total) => `共 ${total} 张订单` },
      summary: (rows) =>
        node(
          'tr',
          null,
          node('td', { index: 0, colSpan: 2 }, node(Text, { strong: true }, '合计')),
          node(
            'td',
            { index: 2, align: 'right' },
            node(
              Text,
              { strong: true },
              numberFmt.format(rows.reduce((sum, row) => sum + Number(row.required_qty || 0), 0)),
            ),
          ),
          node(
            'td',
            { index: 3, align: 'right' },
            node(
              Text,
              { strong: true },
              numberFmt.format(rows.reduce((sum, row) => sum + Number(row.received_qty || 0), 0)),
            ),
          ),
          node(
            'td',
            { index: 4, align: 'right' },
            node(
              Text,
              { strong: true },
              numberFmt.format(rows.reduce((sum, row) => sum + Number(row.outbound_qty || 0), 0)),
            ),
          ),
          node(
            'td',
            { index: 5, align: 'right' },
            node(
              Text,
              { strong: true },
              numberFmt.format(rows.reduce((sum, row) => sum + Number(row.manual_qty || 0), 0)),
            ),
          ),
          node('td', { index: 6 }),
          node('td', { index: 7 }),
          node('td', { index: 8 }),
        ),
      columns: [
        {
          title: '订单 / 货号 / 排期',
          dataIndex: 'order_no',
          render: (v, row) =>
            node(
              Stack,
              { direction: 'vertical', size: 0 },
              node(StatusTag, { color: 'blue' }, v || '未填写订单号'),
              node('span', null, row.customer, ' ·', row.product_code),
              node(Text, { type: 'secondary' }, '来源排期：', row.schedule_label),
            ),
        },
        {
          title: '接单 / 交货安排',
          width: 190,
          render: (_v, row) =>
            node(
              Stack,
              { direction: 'vertical', size: 0 },
              node('span', null, '接单', row.accepted_date),
              row.estimated_date && node('span', null, '预计', row.estimated_date),
              row.supplier_reply_date &&
                node(
                  'span',
                  null,
                  '供应商复期',
                  row.supplier_reply_date,
                  row.reply_delay_days != null && row.reply_delay_days > 0 && `（晚 ${row.reply_delay_days} 天）`,
                ),
            ),
        },
        {
          title: '需求数量',
          dataIndex: 'required_qty',
          width: 92,
          align: 'right',
          render: (v) => numberFmt.format(v),
        },
        {
          title: '分配入库',
          dataIndex: 'received_qty',
          width: 92,
          align: 'right',
          render: (v) => numberFmt.format(v),
        },
        {
          title: '分配出库',
          dataIndex: 'outbound_qty',
          width: 92,
          align: 'right',
          render: (v) => numberFmt.format(v),
        },
        {
          title: '手动确认量',
          dataIndex: 'manual_qty',
          width: 96,
          align: 'right',
          render: (v) => numberFmt.format(v || 0),
        },
        {
          title: '采购/排产量（分配）',
          dataIndex: 'ordered_qty',
          width: 140,
          align: 'right',
          render: (v) => numberFmt.format(v || 0),
        },
        {
          title: '订单状态',
          dataIndex: 'status',
          width: 108,
          render: (v, row) =>
            node(
              Fragment,
              null,
              node(
                StatusTag,
                {
                  color:
                    v.startsWith('已完成') || v === '已送完(手动)'
                      ? 'green'
                      : v.includes('部分')
                        ? 'orange'
                        : 'blue',
                },
                v,
              ),
              row.adjustment &&
                node(
                  Hint,
                  {
                    title: `原始分配：需求 ${row.source_required_qty} / 采购排产 ${row.source_ordered_qty} / 入库 ${row.source_received_qty} / 出库 ${row.source_outbound_qty} / 送完确认 ${row.source_manual_qty}。${row.adjustment.updated_by} ${dayjs(row.adjustment.updated_at).format('YYYY-MM-DD HH:mm')}：${row.adjustment.note}`,
                  },
                  node(StatusTag, { color: 'purple' }, '手动'),
                ),
            ),
        },
        {
          title: '操作',
          width: 166,
          fixed: 'right',
          render: (_v, row) =>
            node(
              Stack,
              { size: 0 },
              node(
                Action,
                {
                  type: 'link',
                  size: 'small',
                  disabled: !canAdjust || !row.order_no,
                  onClick: () => openAdjustment(row),
                },
                '调整追踪',
              ),
              node(Action, { type: 'link', size: 'small', onClick: () => loadAdjustmentHistory(row) }, '调整记录'),
            ),
        },
      ],
    }),
  )
}
export function TrackingAdjustment({ workspace }: { workspace: MaterialAlertsWorkspace }) {
  const { adjustingOrder, orderDetailItem, adjustmentSaving, setAdjustingOrder, saveAdjustment, adjustmentForm } =
    workspace
  return node(
    EditDialog,
    {
      open: Boolean(adjustingOrder),
      title: `调整追踪 · ${adjustingOrder?.order_no || ''} · ${orderDetailItem?.material_name || ''}`,
      width: 680,
      confirmLoading: adjustmentSaving,
      onCancel: () => !adjustmentSaving && setAdjustingOrder(null),
      footer: node(
        Stack,
        null,
        node(
          Action,
          {
            disabled: adjustmentSaving || !adjustingOrder?.adjustment,
            onClick: () =>
              orderPrompt.confirm({
                title: '恢复这张订单的自动追踪？',
                content: '移除本次手调，重新使用排期、采购、入出库和原有送完确认记录；不会删除实际业务数据。',
                onOk: () => saveAdjustment(true),
                okText: '恢复自动',
                cancelText: '取消',
              }),
          },
          '恢复自动计算',
        ),
        node(Action, { disabled: adjustmentSaving, onClick: () => setAdjustingOrder(null) }, '取消'),
        node(
          Action,
          { type: 'primary', loading: adjustmentSaving, onClick: () => saveAdjustment() },
          '保存追踪调整',
        ),
      ),
    },
    node(
      Paragraph,
      { type: 'secondary' },
      '填写当前调整后的总数量（不是新增量），系统保存相对自动统计的差额。比如自动入库 0、改为 100，后续实际分配新增 50，追踪变为 150。留空使用自动统计；改为 0 后也会继续计入后续增减。仅影响当前订单这项物料的追踪，不改实际库存。',
    ),
    node(
      RecordFields,
      { form: adjustmentForm, layout: 'vertical' },
      node(
        RecordField,
        { name: 'status', label: '流程状态（留空自动计算）' },
        node(ChoiceField, {
          allowClear: true,
          placeholder: '自动计算',
          options: [
            ...(orderDetailItem?.tracking_type === 'purchase'
              ? ['未下单', '已下单', '欠采购']
              : ['未排产', '已排产', '欠排产']),
            '待入库',
            '部分入库',
            '已入库',
            '待出库',
            '部分出库',
            '已出库',
            '部分已送完',
            '已送完',
          ].map((value) => ({ value, label: value })),
        }),
      ),
      node(
        Paragraph,
        { type: 'warning' },
        '选择“已送完”会按当前调整后需求确认送完，并计入完成率、停止该订单提醒；其他状态仅作流程标记，不自动改变数量。',
      ),
      node(
        GridRow,
        { gutter: 16 },
        (
          [
            ['required_qty', '需求数量', adjustingOrder?.source_required_qty],
            ['ordered_qty', '已采购/已排产数量', adjustingOrder?.source_ordered_qty],
            ['received_qty', '入库追踪数量', adjustingOrder?.source_received_qty],
            ['outbound_qty', '出库追踪数量', adjustingOrder?.source_outbound_qty],
            ['manual_qty', '确认送完数量', adjustingOrder?.source_manual_qty],
          ] as const
        ).map(([field, label, original]) =>
          node(
            GridCell,
            { span: 12, key: field },
            node(
              RecordField,
              { name: field, label: `${label}（原值 ${numberFmt.format(original || 0)}）` },
              node(NumberField, { min: 0, max: 1e12, style: { width: '100%' }, placeholder: '留空自动' }),
            ),
          ),
        ),
      ),
      node(
        RecordField,
        {
          name: 'note',
          label: '调整原因',
          rules: [{ required: true, whitespace: true, message: '请填写调整原因' }],
        },
        node(LongText, { maxLength: 500, showCount: true, rows: 2 }),
      ),
    ),
  )
}
export function TrackingAudit({ workspace }: { workspace: MaterialAlertsWorkspace }) {
  const {
    historyOrder,
    setHistoryOrder,
    historySequence,
    historyLoading,
    adjustmentHistory,
    historyPage,
    loadAdjustmentHistory,
  } = workspace
  return node(
    EditDialog,
    {
      open: Boolean(historyOrder),
      title: `追踪调整记录 · ${historyOrder?.order_no || ''}`,
      width: 1000,
      footer: null,
      onCancel: () => {
        setHistoryOrder(null)
        ++historySequence.value
      },
    },
    node(
      Paragraph,
      { type: 'secondary' },
      '记录手动调整及恢复自动的操作，保留当时的自动分配原值。后续业务变化按差额继续计算，不会改写这里的历史快照。',
    ),
    node(OrderGrid, {
      rowKey: 'id',
      size: 'small',
      loading: historyLoading,
      dataSource: adjustmentHistory.items,
      pagination: {
        current: historyPage,
        pageSize: 20,
        total: adjustmentHistory.total,
        showSizeChanger: false,
        onChange: (page) => historyOrder && loadAdjustmentHistory(historyOrder, page),
        showTotal: (total) => `共 ${total} 条记录`,
      },
      columns: [
        {
          title: '时间 / 操作人',
          width: 170,
          render: (_v, row) =>
            node(
              Fragment,
              null,
              dayjs(row.occurred_at).format('YYYY-MM-DD HH:mm:ss'),
              node('br', null),
              row.username || '未记录用户名',
            ),
        },
        {
          title: '操作 / 原因',
          width: 200,
          render: (_v, row) =>
            node(
              Fragment,
              null,
              node(
                StatusTag,
                { color: row.action === 'reset-adjustment' ? 'default' : 'purple' },
                row.action === 'reset-adjustment' ? '恢复自动' : '手动调整',
              ),
              node('div', null, row.details.after.note),
            ),
        },
        {
          title: '修改前 → 修改后（相对自动值的差额）',
          render: (_v, row) => {
            const { previous, current, source } = row.details
            if (!previous || !current || !source) return '旧记录未保存数量快照'
            return node(
              Stack,
              { direction: 'vertical', size: 0 },
              node(Text, null, '状态：', previous.status, ' →', current.status),
              (Object.keys(trackingQuantityLabels) as Array<keyof typeof trackingQuantityLabels>).map((field) => {
                const delta = current[field] - source[field]
                return node(
                  Text,
                  { key: field },
                  trackingQuantityLabels[field],
                  '：',
                  previous[field],
                  ' →',
                  current[field],
                  '（自动',
                  source[field],
                  '，差额',
                  delta >= 0 ? '+' : '',
                  Number(delta.toPrecision(12)),
                  '）',
                )
              }),
            )
          },
        },
      ],
    }),
  )
}
