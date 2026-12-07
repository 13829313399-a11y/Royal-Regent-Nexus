import { h, type VNodeChild } from 'vue'
export const FieldDescriptions = (p: { items: { key: string; label: string; children: VNodeChild }[] }) =>
  h(
    'dl',
    { class: 'ship-import-fields' },
    p.items.map((i) => h('div', { key: i.key }, [h('dt', i.label), h('dd', i.children as any)])),
  )
export const RecordImage = (p: { src: string; width?: number; height?: number }) =>
  h('img', {
    src: p.src,
    width: p.width || 48,
    height: p.height || 48,
    alt: '导入物料图片',
    loading: 'lazy',
    style: { objectFit: 'contain' },
  })
