import { Bell, RefreshCw, Upload } from '@lucide/vue'
import dayjs from 'dayjs'
import IndoSegmented from '../../components/ui/IndoSegmented.vue'
import {
  Action,
  ChoiceField,
  node,
  OrderGrid,
  Panel,
  SearchField,
  Stack,
  StatusTag,
  Text,
} from '../orders/controls'
import type { MaterialAlertsWorkspace } from './MaterialAlertsView'
export function TrackingActions({ workspace }: { workspace: MaterialAlertsWorkspace }) {
  const { enableDesktopNotifications, fileRef, parseLeadTimeFile, loading, load } = workspace
  return node(
    'div',
    { class: 'order-actions' },
    node(
      Stack,
      { wrap: true },
      node(Action, { icon: node(Bell, null), onClick: enableDesktopNotifications }, '开启桌面提醒'),
      node(Action, { icon: node(Upload, null), onClick: () => fileRef.value?.click() }, '导入产品交货周期'),
      node('input', {
        ref: fileRef,
        name: 'material-lead-time-import',
        type: 'file',
        accept: '.xlsx,.xls',
        hidden: true,
        onChange: (e) => {
          const file = e.target.files?.[0]
          if (file) parseLeadTimeFile(file)
          e.target.value = ''
        },
      }),
      node(Action, { icon: node(RefreshCw, null), loading: loading, onClick: load }, '刷新'),
    ),
  )
}
export function TrackingList({ workspace }: { workspace: MaterialAlertsWorkspace }) {
  const {
    revisionId,
    setRevisionId,
    revisions,
    data,
    typeScope,
    setTypeScope,
    stats,
    scope,
    setScope,
    q,
    setQ,
    loading,
    filtered,
    clearTrackingFilters,
    columns,
    setOrderDetailItem,
  } = workspace
  return node(
    Panel,
    { styles: { body: { padding: 0 } } },
    node(
      'div',
      { style: { padding: 16, borderBottom: '1px solid #f0f0f0' } },
      node(
        Stack,
        { direction: 'vertical', size: 12, style: { width: '100%' } },
        node(
          'div',
          { class: 'tracking-context-strip' },
          node(ChoiceField, {
            'aria-label': '追踪排期范围',
            id: 'tracking-schedule-range',
            name: 'tracking-schedule-range',
            showSearch: true,
            optionFilterProp: 'label',
            value: revisionId ?? 'all',
            onChange: (value) => setRevisionId(value === 'all' ? undefined : Number(value)),
            options: [
              { value: 'all', label: '累计追踪（保留历史订单，按最新需求更新）' },
              ...revisions.map((r) => ({
                value: r.id,
                label: `${r.week_label || '未命名排期'} · ${r.upload_date ? dayjs(r.upload_date).format('YYYY-MM-DD') : '日期未填'} · 版本 #${r.id}`,
              })),
            ],
          }),
          node(
            'div',
            { class: 'tracking-rules' },
            node(
              StatusTag,
              { color: 'blue' },
              revisionId ? '历史排期' : '最新排期',
              '：',
              data.schedule_label || '暂无',
            ),
            node(StatusTag, { color: 'green' }, '完成 = 入出库达标或手动确认送完'),
            node(StatusTag, { color: 'purple' }, '日产能生产天数不计周日'),
          ),
        ),
        node(
          Text,
          { type: 'secondary' },
          '预计应交日按接单日和物料周期计算；供应商复期按采购明细跟进，每项物料只计一次提醒。',
        ),
        node(
          Text,
          { type: 'secondary' },
          revisionId
            ? '按该版本的订单和物料资料查看；入出库数量仍为当前实际记录。'
            : '新排期未出现的历史订单继续保留；相同订单、货号、物料不重复累计。缺少订单号的行只计入最新排期，可在历史版本查看。',
          !revisionId &&
            ' 点击对应订单可手动调整追踪状态和数量；手调不写入采购单或实际库存，历史版本不应用当前手调。',
        ),
        node(
          'div',
          { class: 'tracking-filters' },
          node(
            Stack,
            { wrap: true, size: 8 },
            node(IndoSegmented, {
              value: typeScope,
              onChange: (v) => setTypeScope(String(v)),
              options: [
                { label: `全部类型 ${data.items.length}`, value: '全部类型' },
                { label: `外购物料 ${stats.purchase}`, value: '外购物料' },
                { label: `塑胶件 ${stats.plastic}`, value: '塑胶件' },
                { label: `搪胶件 ${stats.vinyl}`, value: '搪胶件' },
              ],
            }),
            node(IndoSegmented, {
              value: scope,
              onChange: (v) => setScope(String(v)),
              options: [
                {
                  label: `待处理 ${data.items.filter((x) => x.status !== 'covered').length}`,
                  value: '待处理',
                },
                { label: `已完成 ${stats.covered}`, value: '已完成' },
                { label: `未配置 ${stats.unconfigured}`, value: '未配置' },
                { label: `全部 ${data.items.length}`, value: '全部' },
              ],
            }),
          ),
          node(SearchField, {
            allowClear: true,
            value: q,
            onChange: (e) => setQ(e.target.value),
            placeholder: '搜索货号、物料、模具、车间或订单',
            id: 'tracking-search',
            name: 'tracking-search',
            class: 'tracking-search',
          }),
        ),
        node(
          'div',
          { class: 'tracking-filters' },
          node(Text, { type: 'secondary' }, '点击列表头筛选，蓝色漏斗表示该列已有条件。'),
          node(Action, { onClick: clearTrackingFilters }, '重置全部筛选'),
          node(
            Text,
            { type: 'secondary' },
            `当前显示 ${filtered.length} / ${data.items.length} 项。上方为当前版本全部物料统计。`,
          ),
        ),
      ),
    ),
    node(OrderGrid, {
      rowKey: 'key',
      size: 'small',
      loading: loading,
      dataSource: filtered,
      columns: columns,
      sticky: { offsetHeader: 47 },
      pagination: {
        resetOnDataChange: true,
        defaultPageSize: 30,
        showSizeChanger: true,
        showTotal: (total) => `共 ${total} 项物料`,
      },
      scroll: { x: 1600 },
      locale: { emptyText: '当前筛选条件下没有物料' },
      expandable: {
        expandedRowRender: (r) =>
          node(
            Stack,
            { wrap: true, style: { padding: '4px 20px' } },
            node(Text, { type: 'secondary' }, '对应排期订单：'),
            (r.order_nos || []).map((x) => node(StatusTag, { color: 'blue', key: x }, x)),
            r.order_count > r.order_nos.length &&
              node(
                Action,
                { type: 'link', size: 'small', onClick: () => setOrderDetailItem(r) },
                '另有 ',
                r.order_count - r.order_nos.length,
                ' 张，查看全部',
              ),
            r.order_count <= r.order_nos.length &&
              r.order_count > 0 &&
              node(
                Action,
                { type: 'link', size: 'small', onClick: () => setOrderDetailItem(r) },
                '查看订单数量明细',
              ),
          ),
      },
    }),
  )
}
