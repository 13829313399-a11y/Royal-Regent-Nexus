import { defineComponent, useId } from 'vue'
import { kit, type Model } from './kit'
import { engineering } from './engineering'
import { warehouse } from './warehouse'
import { quality } from './quality'
import { trade } from './trade'

export function modelFor(id: string, department?: string) {
  if (id === 'carton-mark-check' && department === 'pmc-warehouse') return 'carton-artwork'
  if (id === 'inspection-operations' && department === 'qa') return 'qa-inspection'
  return id
}
export const models: Record<string, Model> = { ...engineering, ...warehouse, ...quality, ...trade }
export const CraftObject = defineComponent({
  name: 'CraftObject',
  props: { kind: { type: String, required: true } },
  setup(props) {
    const id = 'part-' + useId().replace(/[^a-z0-9_-]/gi, '') + '-'
    return () => {
      const k = kit(id)
      return k.render(models[props.kind]!(k), props.kind)
    }
  },
})
