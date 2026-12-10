import dayjs from 'dayjs'
import { nexusFactory } from '../../deployment'
import { Action, ChoiceField, node, OrderGrid, Panel, Stack, StatusTag } from '../orders/controls'
import type { SchedulesWorkspace } from './SchedulesView'
export function WeekDirectory({ workspace }: { workspace: SchedulesWorkspace }) {
  const {
    visibleRows,
    activeFilter,
    customerOptions,
    setCustomerFilter,
    load,
    loadCustomers,
    openUpload,
    loading,
    openDetail,
  } = workspace
  return node(
    Panel,
    {
      title: `排期管理 — 共 ${visibleRows.length} 个周次`,
      extra: node(
        Stack,
        null,
        node(ChoiceField, {
          'aria-label': '周次快选',
          placeholder: '选择周次',
          value: '',
          options: visibleRows.map((r) => ({ value: r.id, label: (r.customer || 'TOMY') + ' · ' + r.week_label })),
          onChange: (id) => openDetail(Number(id)),
        }),
        node(ChoiceField, {
          allowClear: true,
          showSearch: true,
          placeholder: '全部客户',
          style: { width: 180 },
          value: activeFilter,
          options: customerOptions,
          onChange: setCustomerFilter,
        }),
        node(
          Action,
          {
            onClick: () => {
              load()
              loadCustomers()
            },
          },
          ' 刷新',
        ),
        nexusFactory() &&
          node(
            Action,
            {
              href: `/modules/sales-business/po-schedule-intake?factory=${encodeURIComponent(nexusFactory())}`,
              target: '_top',
            },
            '从客户订单中心导入印尼订单',
          ),
        node(Action, { type: 'primary', onClick: openUpload }, ' 上传新周次'),
      ),
    },
    node(OrderGrid, {
      rowKey: 'id',
      size: 'small',
      loading: loading,
      dataSource: visibleRows,
      scroll: { x: 780 },
      pagination: { defaultPageSize: 50, showSizeChanger: true },
      columns: [
        { title: '#', dataIndex: 'id', width: 70 },
        { title: '客户', dataIndex: 'customer', width: 140, render: (v) => v || 'TOMY' },
        {
          title: '周次',
          dataIndex: 'week_label',
          width: 200,
          render: (v) => node(StatusTag, { color: 'blue' }, v),
        },
        {
          title: '上传日期',
          dataIndex: 'upload_date',
          width: 130,
          render: (v) => (v ? dayjs(v).format('YYYY-MM-DD HH:mm') : ''),
        },
        { title: '行数', dataIndex: 'row_count', width: 90, align: 'right' },
        {
          title: '操作',
          width: 150,
          render: (_v, r) =>
            node(
              Stack,
              null,
              node(
                'button',
                { onClick: () => openDetail(r.id), type: 'button', class: 'data-link' },
                ' 查看明细 + 差异',
              ),
            ),
        },
      ],
    }),
  )
}
