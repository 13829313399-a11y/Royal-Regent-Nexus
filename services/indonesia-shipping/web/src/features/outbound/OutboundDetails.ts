import { node } from '../orders/controls'
export function Field({ label, children }: { label: string; children: any }) {
  return node(
    'label',
    { style: { display: 'flex', flexDirection: 'column', gap: 4 } },
    node('span', { style: { fontSize: 12, color: '#666' } }, label),
    children,
  )
}
