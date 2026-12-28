import { h, type VNodeChild } from 'vue'
export const FieldDescriptions = (p: { items: { key: string; label: string; children: VNodeChild }[] }) =>
  h(
    'dl',
    { class: 'ship-import-fields' },
    p.items.map((i) => h('div', { key: i.key }, [h('dt', i.label), h('dd', i.children as any)])),
  )
