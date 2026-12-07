import { Pencil, Plus } from '@lucide/vue'
import dayjs from 'dayjs'
import { Fragment } from 'vue'
import {
  Action,
  DetailsPopover,
  EditDialog,
  GridCell,
  GridRow,
  Hint,
  node,
  NumberField,
  OrderGrid,
  Panel,
  Paragraph,
  RecordField,
  RecordFields,
  RecordList,
  SearchField,
  Stack,
  StatusTag,
  Text,
  TextField,
  ToggleField,
} from '../orders/controls'
import { numberFmt, PROFILE_CATEGORIES, type LeadProfile, type ProfileMatrixRow } from './MaterialAlertsDomain'
import type { MaterialAlertsWorkspace } from './MaterialAlertsView'
export function LeadMatrix({ workspace }: { workspace: MaterialAlertsWorkspace }) {
  const { profileRows, profileSearch, setProfileSearch, openNewProfile, openEditProfile } = workspace
  return node(
    Panel,
    {
      title: node(
        Stack,
        null,
        node('span', null, '产品物料周期主档'),
        node(StatusTag, { color: 'blue' }, profileRows.length, ' 个货号'),
      ),
      size: 'small',
      style: { marginTop: 16 },
      extra: node(
        Stack,
        null,
        node(SearchField, {
          allowClear: true,
          value: profileSearch,
          onChange: (e) => setProfileSearch(e.target.value),
          placeholder: '搜索货号或品名',
          style: { width: 250 },
        }),
        node(Action, { type: 'primary', icon: node(Plus, null), onClick: openNewProfile }, '新增货号'),
      ),
    },
    node(
      Paragraph,
      { type: 'secondary', style: { marginBottom: 12 } },
      '每个货号横向显示各物料类别；搪胶、喷油为“接单后 15 天 + 日产能”，日产能生产天数跳过周日，周六正常计算。',
    ),
    node(OrderGrid, {
      rowKey: 'product_code',
      size: 'small',
      dataSource: profileRows,
      pagination: { defaultPageSize: 20, showSizeChanger: true, showTotal: (total) => `共 ${total} 个货号` },
      scroll: { x: 1700 },
      columns: [
        {
          title: '货号',
          dataIndex: 'product_code',
          width: 135,
          fixed: 'left',
          render: (v) => node(Text, { strong: true }, v),
        },
        { title: '品名', dataIndex: 'product_name', width: 190, fixed: 'left', ellipsis: true },
        ...PROFILE_CATEGORIES.map((category) => ({
          title: category,
          width: category === '搪胶' || category === '喷油' ? 145 : 100,
          align: 'center' as const,
          render: (_v: any, row: ProfileMatrixRow) => {
            const categoryProfiles = row.categories[category] || []
            if (!categoryProfiles.length) return node(Text, { type: 'secondary' }, '-')
            if (categoryProfiles.length === 1 && !categoryProfiles[0].component_name) {
              const profile = categoryProfiles[0]
              return profile.capacity_per_day
                ? node(
                    StatusTag,
                    { color: 'purple' },
                    profile.lead_days ? `${profile.lead_days}天 + ` : '',
                    numberFmt.format(profile.capacity_per_day),
                    '/天',
                  )
                : node(StatusTag, { color: 'blue' }, profile.lead_days, '天')
            }
            const capacities = categoryProfiles.map((x) => Number(x.capacity_per_day || 0)).filter(Boolean)
            const min = Math.min(...capacities)
            const max = Math.max(...capacities)
            const detail = node(
              'div',
              { style: { minWidth: 300 } },
              node(Text, { strong: true }, row.product_code, ' ·', category, '部件'),
              categoryProfiles.map((profile) =>
                node(
                  'div',
                  {
                    key: `${profile.component_name}-${profile.capacity_per_day}`,
                    style: { display: 'flex', justifyContent: 'space-between', gap: 24, marginTop: 8 },
                  },
                  node('span', null, profile.component_name || '通用'),
                  node(
                    Text,
                    { strong: true },
                    profile.lead_days || 15,
                    '天 +',
                    numberFmt.format(profile.capacity_per_day || 0),
                    '/天',
                  ),
                ),
              ),
            )
            return node(
              DetailsPopover,
              { content: detail, title: '部件产能明细', trigger: 'click' },
              node(
                Action,
                { type: 'link', size: 'small', style: { height: 'auto', padding: 0 } },
                node(
                  Stack,
                  { direction: 'vertical', size: 0 },
                  node('span', null, categoryProfiles.length, '个部件'),
                  node(
                    Text,
                    { type: 'secondary', style: { fontSize: 12 } },
                    numberFmt.format(min),
                    min !== max ? `~${numberFmt.format(max)}` : '',
                    '/天',
                  ),
                ),
              ),
            )
          },
        })),
        {
          title: '资料',
          width: 150,
          render: (_v: any, row: ProfileMatrixRow) =>
            node(
              Hint,
              {
                title: `${row.source_name || '-'}·${row.updated_at ? dayjs(row.updated_at).format('YYYY-MM-DD HH:mm') : '-'}`,
              },
              node(
                Stack,
                { direction: 'vertical', size: 0 },
                node(StatusTag, { color: row.active ? 'green' : 'default' }, row.active ? '启用' : '停用'),
                node(
                  Text,
                  { type: 'secondary', style: { fontSize: 12 } },
                  row.updated_at ? dayjs(row.updated_at).format('YYYY-MM-DD') : '-',
                ),
              ),
            ),
        },
        {
          title: '操作',
          width: 90,
          fixed: 'right',
          render: (_v: any, row: ProfileMatrixRow) =>
            node(Action, { type: 'link', icon: node(Pencil, null), onClick: () => openEditProfile(row) }, '编辑'),
        },
      ],
    }),
  )
}
export function LeadEditor({ workspace }: { workspace: MaterialAlertsWorkspace }) {
  const { profileEditorOpen, editingCode, profileSaving, saveProductProfile, setProfileEditorOpen, profileForm } =
    workspace
  return node(
    EditDialog,
    {
      open: profileEditorOpen,
      title: editingCode ? `编辑货号 ${editingCode}` : '新增货号物料周期',
      width: 1040,
      okText: '保存',
      cancelText: '取消',
      confirmLoading: profileSaving,
      onOk: saveProductProfile,
      onCancel: () => setProfileEditorOpen(false),
      destroyOnHidden: true,
    },
    node(
      RecordFields,
      { form: profileForm, layout: 'vertical', preserve: false },
      node(
        GridRow,
        { gutter: 16 },
        node(
          GridCell,
          { span: 7 },
          node(
            RecordField,
            { name: 'product_code', label: '货号', rules: [{ required: true, message: '请输入货号' }] },
            node(TextField, { disabled: Boolean(editingCode), placeholder: '例如 46720J' }),
          ),
        ),
        node(
          GridCell,
          { span: 13 },
          node(
            RecordField,
            { name: 'product_name', label: '品名', rules: [{ required: true, message: '请输入品名' }] },
            node(TextField, { placeholder: '输入产品名称' }),
          ),
        ),
        node(
          GridCell,
          { span: 4 },
          node(
            RecordField,
            { name: 'active', label: '状态', valuePropName: 'checked' },
            node(ToggleField, { checkedChildren: '启用', unCheckedChildren: '停用' }),
          ),
        ),
      ),
      node(
        Paragraph,
        { type: 'secondary' },
        '交货天数和日产能可同时使用。搪胶、喷油默认先准备 15 天，再按“订单数量 ÷ 日产能”推算；生产天数不计周日，周六正常计算。',
      ),
      node(
        'div',
        { style: { display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 12 } },
        PROFILE_CATEGORIES.map((category) =>
          node(
            Panel,
            { key: category, size: 'small', title: category, styles: { body: { paddingBottom: 4 } } },
            category === '搪胶' || category === '喷油'
              ? node(
                  RecordList,
                  { name: `components_${category}` },
                  (
                    fields: { name: number; key: number }[],
                    {
                      add,
                      remove,
                    }: { add: (row: Record<string, unknown>) => void; remove: (index: number) => void },
                  ) =>
                    node(
                      Fragment,
                      null,
                      fields.map((field) =>
                        node(
                          GridRow,
                          { gutter: 8, key: field.key, align: 'middle' },
                          node(
                            GridCell,
                            { span: 11 },
                            node(
                              RecordField,
                              {
                                name: [field.name, 'component_name'],
                                label: field.name === 0 ? '部件/玩具名称' : undefined,
                                rules: [{ required: true, message: '请输入名称' }],
                              },
                              node(TextField, { placeholder: '例如 马里奥' }),
                            ),
                          ),
                          node(
                            GridCell,
                            { span: 9 },
                            node(
                              RecordField,
                              {
                                name: [field.name, 'capacity_per_day'],
                                label: field.name === 0 ? '日产能' : undefined,
                                rules: [{ required: true, message: '请输入产能' }],
                              },
                              node(NumberField, {
                                min: 1,
                                precision: 2,
                                style: { width: '100%' },
                                addonAfter: '/天',
                              }),
                            ),
                          ),
                          node(
                            GridCell,
                            { span: 4 },
                            node(
                              RecordField,
                              { label: field.name === 0 ? ' ' : undefined },
                              node(
                                Action,
                                { danger: true, type: 'link', onClick: () => remove(field.name) },
                                '删除',
                              ),
                            ),
                          ),
                          node(
                            RecordField,
                            { name: [field.name, 'lead_days'], hidden: true, initialValue: 15 },
                            node(NumberField, null),
                          ),
                        ),
                      ),
                      node(
                        Action,
                        {
                          type: 'dashed',
                          block: true,
                          icon: node(Plus, null),
                          onClick: () => add({ lead_days: 15 }),
                        },
                        '添加',
                        category,
                        '部件',
                      ),
                    ),
                )
              : node(
                  GridRow,
                  { gutter: 12 },
                  node(
                    GridCell,
                    { span: 12 },
                    node(
                      RecordField,
                      { name: `days_${category}`, label: '交货天数' },
                      node(NumberField, {
                        min: 0,
                        precision: 0,
                        style: { width: '100%' },
                        addonAfter: '天',
                        placeholder: '例如 20',
                      }),
                    ),
                  ),
                  node(
                    GridCell,
                    { span: 12 },
                    node(
                      RecordField,
                      { name: `capacity_${category}`, label: '日产能' },
                      node(NumberField, {
                        min: 0,
                        precision: 2,
                        style: { width: '100%' },
                        addonAfter: '/天',
                        placeholder: '例如 4800',
                      }),
                    ),
                  ),
                ),
          ),
        ),
      ),
    ),
  )
}
export function LeadImport({ workspace }: { workspace: MaterialAlertsWorkspace }) {
  const { previewOpen, saving, saveImport, setPreviewOpen, preview } = workspace
  return node(
    EditDialog,
    {
      open: previewOpen,
      title: '确认导入产品物料交货周期',
      width: 900,
      okText: '确认更新',
      confirmLoading: saving,
      onOk: saveImport,
      onCancel: () => setPreviewOpen(false),
    },
    node(
      Paragraph,
      { type: 'secondary' },
      '本次文件内出现的货号将以新版总表为准替换原类别；文件未出现的其他货号资料会保留。',
    ),
    node(OrderGrid, {
      rowKey: (r) => `${r.product_code}-${r.category}-${r.component_name || ''}`,
      size: 'small',
      dataSource: preview.slice(0, 200),
      pagination: false,
      scroll: { y: 480 },
      columns: [
        { title: '货号', dataIndex: 'product_code', width: 150 },
        { title: '品名', dataIndex: 'product_name' },
        { title: '物料类别', dataIndex: 'category', width: 110 },
        { title: '部件/玩具名称', dataIndex: 'component_name', width: 150, render: (v) => v || '-' },
        {
          title: '交货周期/日产能',
          width: 180,
          align: 'right',
          render: (_v, r: LeadProfile) =>
            r.capacity_per_day
              ? `${r.lead_days ? `${r.lead_days} 天 + ` : ''}${numberFmt.format(r.capacity_per_day)} / 天`
              : `${r.lead_days} 天`,
        },
      ],
    }),
    preview.length > 200 && node(Text, { type: 'secondary' }, '仅预览前200条，共', preview.length, '条。'),
  )
}
