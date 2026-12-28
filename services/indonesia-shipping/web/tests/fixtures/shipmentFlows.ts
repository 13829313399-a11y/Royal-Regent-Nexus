import { shipmentActions } from '../../src/features/shipments/actions'
import * as grid from '../../src/features/shipments/gridEvents'
import { orderPrompt } from '../../src/features/orders/prompts'
import { confirm as confirmImport } from '../../src/features/shipments/importActions'
// Use the same operations as the Vue workspace. Each test supplies only the API, state and clocks it exercises.
export function shipmentFixture(state: Record<string, any>): any {
  const x = state as any
  x.redoHistory ??= { current: [] }
  x.setRedoCount ??= (value: number) => { x.redoCount = value }
  x.setEditorLoadError ??= (message: string) => { x.editorLoadError = message }
  const operations = {
    ...shipmentActions(x),
    ...Object.fromEntries(
      Object.entries(grid).map(([key, fn]) => [key, (...args: any[]) => (fn as Function)(x, ...args)]),
    ),
    confirm: () => confirmImport(x),
  }
  for (const [key, value] of Object.entries(operations)) if (!(key in state)) state[key] = value
  state.prompt ??= state.Modal ?? orderPrompt
  return x
}
