import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { cloneVNode, defineComponent, Fragment, h, ref, type VNode, type VNodeChild } from 'vue'
import IndoBadge from '../../components/ui/IndoBadge.vue'
import IndoButton from '../../components/ui/IndoButton.vue'
import IndoDrawer from '../../components/ui/IndoDrawer.vue'
import IndoEmptyState from '../../components/ui/IndoEmptyState.vue'
import IndoModal from '../../components/ui/IndoModal.vue'
import IndoSegmented from '../../components/ui/IndoSegmented.vue'
import IndoTabs from '../../components/ui/IndoTabs.vue'
import { askConfirm } from '../../components/ui/confirm'
import { RecordList } from './fields'
export { OrderGrid } from './OrderGrid'
export * from './fields'
export { orderPrompt } from './prompts'
type Attrs = Record<string, any>
type Children = () => VNode[]
function block(name: string, render: (p: Attrs, children: Children) => VNodeChild) {
  return defineComponent({
    name,
    inheritAttrs: false,
    setup(_, { attrs, slots }) {
      return () => render(attrs, () => slots.default?.() || [])
    },
  })
}
// Static table-column definitions can supply formatted values, Vue components or nested row renderers.
type Column<R> = {
  title?: VNodeChild
  dataIndex?: string | string[]
  render?: (value: any, row: R, index: number) => VNodeChild
  onCell?: (row: R, index: number) => any
  [k: string]: any
}
type RenderProps<R> = Attrs & {
  dataSource?: readonly R[]
  columns?: Column<NoInfer<R>>[]
  rowKey?: string | ((row: NoInfer<R>, index: number) => string | number)
  rowClassName?: (row: NoInfer<R>, index: number) => string
  summary?: (rows: NoInfer<R>[]) => VNodeChild
  pagination?:
    | false
    | { onChange?: (page: number, size: number) => void; showTotal?: (total: number) => string; [k: string]: any }
  expandable?: {
    expandedRowRender: (row: NoInfer<R>, index: number) => VNodeChild
    rowExpandable?: (row: NoInfer<R>) => boolean
    [k: string]: any
  }
  rowSelection?: {
    onChange?: (keys: any[]) => void
    getCheckboxProps?: (row: NoInfer<R>) => Record<string, unknown>
    [k: string]: any
  }
  onChange?: (value: any) => unknown
  onClick?: (event: any) => unknown
  onDragover?: (event: DragEvent & { dataTransfer: DataTransfer }) => void
  onDrop?: (event: DragEvent & { dataTransfer: DataTransfer }) => void
  onDragstart?: (event: DragEvent & { dataTransfer: DataTransfer }) => void
  onValuesChange?: (value: any) => unknown
  getValueProps?: (value: any) => { value: any }
  filterOption?: (input: string, option: any) => boolean
  rules?: { validator?: (rule: unknown, value: any) => Promise<void>; [k: string]: any }[]
}
export function node<R = any>(tag: any, props: RenderProps<R> | null, ...children: any[]): VNode {
  if (typeof tag === 'string' || tag === Fragment) return h(tag as any, props, children)
  if (tag === RecordList) return h(tag, { ...props, renderList: children[0] })
  if (typeof tag === 'function' && children.length) return h(tag, { ...props, children })
  return h(tag, props, children.length ? { default: () => children } : undefined)
}
export const Stack = block('ActionGroup', (p, k) =>
  h('div', { class: ['work-stack', p.direction === 'vertical' && 'vertical'], style: p.style }, k()),
)
export const GridRow = block('FieldRow', (p, k) =>
  h('div', { class: ['field-row', p.class], style: p.style }, k()),
)
export const GridCell = block('FieldColumn', (p, k) =>
  h('div', { class: 'field-column', style: { '--field-span': p.span ?? p.md ?? 6, ...p.style } }, k()),
)
export const Text = block('RecordText', (p, k) =>
  h(p.strong ? 'strong' : 'span', { class: ['order-text', p.type], style: p.style, title: p.title }, k()),
)
export const Paragraph = block('RecordNote', (p, k) =>
  h('p', { class: ['order-note', p.type], style: p.style }, k()),
)
export const Heading = block('RecordHeading', (p, k) => h('h' + (p.level || 3), { class: 'order-heading' }, k()))
export const Blank = block('NoRecords', (p) => h(IndoEmptyState, { title: p.description || '暂无资料' }))
export const StatusTag = block('StatusTag', (p, k) =>
  h(
    IndoBadge,
    {
      tone:
        (
          {
            success: 'emerald',
            green: 'emerald',
            warning: 'amber',
            orange: 'amber',
            gold: 'amber',
            error: 'red',
            red: 'red',
            processing: 'blue',
            blue: 'blue',
            purple: 'teal',
            cyan: 'teal',
          } as Record<string, 'emerald' | 'amber' | 'red' | 'blue' | 'teal'>
        )[p.color] || 'slate',
    },
    k,
  ),
)
export const Hint = block('FieldHint', (p, k) =>
  h('span', { title: typeof p.title === 'string' ? p.title : undefined }, k()),
)
export const QuantityProgress = block('QuantityProgress', (p) =>
  h('span', { class: 'quantity-meter' }, [
    h('progress', { max: 100, value: p.percent || 0, 'aria-label': '数量进度' }),
    p.showInfo === false ? null : Math.round(p.percent || 0) + '%',
  ]),
)
export const DotBadge = block('SignalBadge', (p, k) =>
  h('span', { class: ['dot-badge', p.status] }, [...k(), p.count != null ? String(p.count) : p.text]),
)
export const Metric = block('OrderMetric', (p) =>
  h('div', { class: 'order-metric' }, [
    h('small', p.title),
    h('strong', Number(p.value || 0).toLocaleString()),
    p.suffix,
  ]),
)
export const InlineNotice = block('OrderNotice', (p) =>
  h('aside', { class: 'order-notice', role: p.type === 'error' ? 'alert' : 'status' }, [
    h('strong', p.message),
    h('p', p.description),
    p.action,
  ]),
)
export const Action = block('OrderAction', (p, k) =>
  p.href
    ? h(
        'a',
        { class: 'indo-btn', href: p.href, target: p.target, 'data-variant': 'outline', 'data-size': 'sm' },
        k(),
      )
    : h(
        IndoButton,
        {
          variant: p.danger
            ? 'danger'
            : p.type === 'primary'
              ? 'primary'
              : p.type === 'link' || p.type === 'text'
                ? 'ghost'
                : 'outline',
          size: p.size === 'small' ? 'xs' : 'sm',
          disabled: p.disabled,
          loading: p.loading,
          'aria-label': p['aria-label'],
          title: p.title,
          onClick: p.onClick,
          style: p.style,
        },
        () => [p.icon, ...k()],
      ),
)
export const ConfirmAction = block('ConfirmAction', (p, k) => {
  const trigger = k()[0]
  if (!trigger) return null
  const onClick = async () => {
    if (p.disabled) return
    if (
      await askConfirm({
        title: String(p.title || '确认操作'),
        description: p.description || '请核对选中的记录。',
        confirmLabel: p.okText || '确认',
        cancelLabel: p.cancelText || '取消',
      })
    )
      await p.onConfirm?.()
  }
  return trigger.type === 'a'
    ? h('button', { class: 'data-link', type: 'button', onClick }, trigger.children as any)
    : cloneVNode(trigger, { onClick })
})
export const DetailsPopover = block('CapacityDetails', (p, k) =>
  h(PopoverRoot, null, {
    default: () => [
      h(PopoverTrigger, { asChild: true }, { default: k }),
      h(PopoverPortal, null, {
        default: () =>
          h(
            PopoverContent,
            { class: 'order-popover', sideOffset: 6 },
            { default: () => [h('strong', p.title), p.content] },
          ),
      }),
    ],
  }),
)
export const Panel = block('OrderPanel', (p, k) =>
  h('section', { class: ['order-panel', p.class], style: p.style }, [
    p.title || p.extra
      ? h('header', { class: 'order-panel-head' }, [
          p.title ? h('h2', [p.title]) : null,
          p.extra ? h('div', { class: 'order-panel-tools' }, [p.extra]) : null,
        ])
      : null,
    p.tabList
      ? h(IndoSegmented, {
          value: p.activeTabKey || '__all',
          options: p.tabList.map((t: { key: string; tab: string }) => ({ label: t.tab, value: t.key || '__all' })),
          onChange: (v) => p.onTabChange(v === '__all' ? '' : v),
        })
      : null,
    ...k(),
  ]),
)
function dialog(drawer: boolean) {
  return block(drawer ? 'OrderDrawer' : 'OrderDialog', (p, k) => {
    if (!p.open) return null
    const width = parseFloat(p.width)
    const wide = String(p.width).includes('vw') || width >= 1000
    const close = () => {
      if (p.confirmLoading || p.closable === false) return
      ;(drawer ? p.onClose : p.onCancel)?.()
    }
    return h(
      drawer ? IndoDrawer : IndoModal,
      {
        open: true,
        title: typeof p.title === 'string' ? p.title : '单据明细',
        size: wide ? 'wide' : width >= 740 ? 'xl' : width >= 600 ? 'lg' : 'md',
        ...(drawer ? { side: 'right' as const } : {}),
        fullscreen: p.width === '100vw',
        'onUpdate:open': (o) => {
          if (!o) close()
        },
        class: p.rootClassName,
      },
      {
        default: () => [typeof p.title === 'object' ? p.title : null, ...k()],
        extra: p.extra ? () => p.extra : undefined,
        footer:
          p.footer === null || (drawer && !p.footer)
            ? undefined
            : p.footer
              ? () => p.footer
              : () => [
                  h(
                    IndoButton,
                    { variant: 'outline', disabled: p.confirmLoading, onClick: close },
                    () => p.cancelText || '取消',
                  ),
                  h(
                    IndoButton,
                    {
                      loading: p.confirmLoading,
                      disabled: p.okButtonProps?.disabled,
                      onClick: async () => {
                        await p.onOk?.()
                      },
                    },
                    () => p.okText || '确认',
                  ),
                ],
      },
    )
  })
}
export const EditDialog = dialog(false),
  EditDrawer = dialog(true)
export const ViewTabs = defineComponent({
  name: 'OrderViews',
  props: ['items', 'defaultActiveKey', 'activeKey', 'onChange'],
  setup(p) {
    const tab = ref(p.defaultActiveKey || p.items?.[0]?.key)
    return () =>
      h(
        IndoTabs,
        {
          label: '业务视角',
          tabs: (p.items || []).map((t: { key: string; label: string; children: VNodeChild }) => ({
            value: t.key,
            label: t.label,
          })),
          modelValue: p.activeKey || tab.value,
          'onUpdate:modelValue': (v) => {
            tab.value = v
            p.onChange?.(v)
          },
        },
        Object.fromEntries(
          (p.items || []).map((t: { key: string; label: string; children: VNodeChild }) => [
            t.key,
            () => t.children,
          ]),
        ),
      )
  },
})
export const GridFoot = block('OrderSummary', (_, k) => h(Fragment, k()))
