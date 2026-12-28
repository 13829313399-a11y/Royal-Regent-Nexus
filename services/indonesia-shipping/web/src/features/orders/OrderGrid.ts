import { ChevronDown, ChevronRight } from '@lucide/vue'
import { defineComponent, Fragment, h, ref, useId, watch } from 'vue'
import IndoEmptyState from '../../components/ui/IndoEmptyState.vue'
import IndoSkeleton from '../../components/ui/IndoSkeleton.vue'
import IndoPageSize from '../../components/ui/IndoPageSize.vue'
import IndoTableShell from '../../components/ui/IndoTableShell.vue'
export const OrderGrid = defineComponent({
  name: 'OrderGrid',
  inheritAttrs: false,
  props: [
    'columns',
    'dataSource',
    'rowKey',
    'rowClassName',
    'rowSelection',
    'expandable',
    'pagination',
    'loading',
    'scroll',
    'summary',
    'footer',
    'locale',
    'title',
  ],
  setup(p) {
    const selectionName = 'order-selection-' + useId()
    const expanded = ref(new Set<string | number>()),
      page = ref(1),
      pageSize = ref(0)
    watch(
      () => p.dataSource,
      () => {
        if (p.pagination?.resetOnDataChange) page.value = 1
      },
    )
    return () => {
      const rows: Record<string, any>[] = p.dataSource ?? [],
        cols: Record<string, any>[] = (p.columns ?? []).filter((c: Record<string, any>) => !c.hidden),
        endColumn = cols.at(-1)?.fixed === 'right' ? cols.at(-1) : undefined,
        sel = p.rowSelection,
        exp = p.expandable
      const size = Number(p.pagination?.pageSize || pageSize.value || p.pagination?.defaultPageSize || 25),
        total = p.pagination?.total ?? rows.length
      const current = Math.min(p.pagination?.current || page.value, Math.max(1, Math.ceil(total / size))),
        start = p.pagination === false || p.pagination?.current ? 0 : (current - 1) * size
      const visible = p.pagination === false ? rows : rows.slice(start, start + size),
        keyOf = (r: Record<string, any>, i: number) =>
          typeof p.rowKey === 'function' ? p.rowKey(r, i) : (r[p.rowKey || 'id'] ?? i)
      const keyList = visible.map((r, i) => keyOf(r, start + i)),
        selected: (string | number)[] = sel?.selectedRowKeys ?? []
      function select(key: any, checked: boolean) {
        sel?.onChange?.(
          sel.type === 'radio'
            ? [key]
            : checked
              ? [...new Set([...selected, key])]
              : selected.filter((k) => k !== key),
        )
      }
      const toggle = (key: any) => {
        const v = new Set(expanded.value)
        if (v.has(key)) v.delete(key)
        else v.add(key)
        expanded.value = v
      }
      const count = cols.length + Number(!!sel) + Number(!!exp)
      const label =
        cols
          .map((c) => (typeof c.title === 'string' ? c.title : ''))
          .filter(Boolean)
          .slice(0, 3)
          .join('、') || '业务明细'
      return h(
        IndoTableShell,
        {
          class: 'order-grid',
          label,
          page: current,
          total: p.pagination !== false ? total : undefined,
          pageSize: size,
          'onUpdate:page': (n: number) => {
            page.value = n
            p.pagination?.onChange?.(n, size)
          },
          style: {
            '--table-min': typeof p.scroll?.x === 'number' ? p.scroll.x + 'px' : undefined,
            '--table-max': typeof p.scroll?.y === 'number' ? p.scroll.y + 'px' : p.scroll?.y || undefined,
          },
        },
        {
          head: () =>
            h('tr', [
              exp ? h('th', { scope: 'col', 'aria-label': '展开明细' }) : null,
              sel
                ? h(
                    'th',
                    { scope: 'col' },
                    sel.type === 'radio'
                      ? '选择'
                      : h('input', {
                          type: 'checkbox',
                          name: selectionName + '-all',
                          'aria-label': '选择本页',
                          checked: keyList.length > 0 && keyList.every((k) => selected.includes(k)),
                          onChange: (e) => {
                            const keys = keyList.filter((_, i) => !sel.getCheckboxProps?.(visible[i])?.disabled)
                            sel.onChange(
                              (e.target as HTMLInputElement).checked
                                ? [...new Set([...selected, ...keys])]
                                : selected.filter((k) => !keys.includes(k)),
                            )
                          },
                        }),
                  )
                : null,
              ...cols.map((c) =>
                h(
                  'th',
                  {
                    scope: 'col',
                    class: c === endColumn ? 'order-pinned-end' : undefined,
                    style: {
                      minWidth: c.width ? Math.min(c.width, 240) + 'px' : undefined,
                      textAlign: c.align,
                    },
                  },
                  c.title,
                ),
              ),
            ]),
          default: () =>
            p.loading
              ? [h('tr', [h('td', { colspan: count }, [h(IndoSkeleton, { rows: 3, label: '正在加载' + label })])])]
              : !visible.length
                ? [
                    h('tr', [
                      h('td', { colspan: count }, [
                        typeof p.locale?.emptyText === 'object'
                          ? p.locale.emptyText
                          : h(IndoEmptyState, {
                              title: p.locale?.emptyText || '暂无记录',
                              description: '可调整筛选条件或刷新当前列表。',
                            }),
                      ]),
                    ]),
                  ]
                : [
                    ...visible.map((r, i) => {
                      const index = start + i,
                        key = keyOf(r, index),
                        canOpen = !!exp && (!exp.rowExpandable || exp.rowExpandable(r)),
                        open = canOpen && expanded.value.has(key)
                      return h(Fragment, { key }, [
                        h('tr', { class: p.rowClassName?.(r, index) }, [
                          exp
                            ? h(
                                'td',
                                canOpen
                                  ? [
                                      h(
                                        'button',
                                        {
                                          type: 'button',
                                          class: 'icon-action',
                                          'aria-label': (open ? '收起' : '展开') + '明细 ' + key,
                                          'aria-expanded': open,
                                          onClick: () => toggle(key),
                                        },
                                        [h(open ? ChevronDown : ChevronRight, { size: 15 })],
                                      ),
                                    ]
                                  : [],
                              )
                            : null,
                          sel
                            ? h('td', [
                                h('input', {
                                  name: selectionName,
                                  type: sel.type === 'radio' ? 'radio' : 'checkbox',
                                  'aria-label': '选择 ' + key,
                                  checked: selected.includes(key),
                                  disabled: sel.getCheckboxProps?.(r)?.disabled,
                                  onChange: (e) => select(key, (e.target as HTMLInputElement).checked),
                                }),
                              ])
                            : null,
                          ...cols.map((c) => {
                            const attr = c.onCell?.(r, index) || {},
                              k = c.dataIndex,
                              v = Array.isArray(k) ? k.reduce((v, k) => v?.[k], r) : r[k]
                            return h(
                              'td',
                              {
                                class: [attr.className, c === endColumn && 'order-pinned-end'],
                                style: { textAlign: c.align, ...attr.style },
                                title: c.ellipsis && typeof v === 'string' ? v : undefined,
                              },
                              [c.render ? c.render(v, r, index) : v == null || v === '' ? '—' : String(v)],
                            )
                          }),
                        ]),
                        open
                          ? h('tr', { class: 'expansion' }, [
                              h('td', { colspan: count }, [exp.expandedRowRender(r, index)]),
                            ])
                          : null,
                      ])
                    }),
                    p.summary?.(visible),
                    p.footer ? h('tr', [h('td', { colspan: count }, [p.footer(visible)])]) : null,
                  ],
          pagination: p.pagination?.showSizeChanger
            ? () =>
                h(IndoPageSize, {
                  modelValue: size,
                  options: [...new Set([10, 20, 30, 50, 100, size])].sort((a, b) => a - b),
                  'onUpdate:modelValue': (value: number) => {
                    pageSize.value = value
                    page.value = 1
                  },
                })
            : undefined,
        },
      )
    }
  },
})
