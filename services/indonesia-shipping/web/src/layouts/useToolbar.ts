import { onMounted, onBeforeUnmount, watch, type Ref } from 'vue'
import { nexusFactory } from '../deployment'
import { isNexusSessionLocked } from '../auth/permissions'

export function useToolbar(
  embedded: boolean,
  enabled: Ref<boolean>,
  count: Ref<number | null>,
  actions: { menu: () => void; alerts: () => void },
) {
  let id = ''
  function publish(active = true, returnFocus?: 'menu') {
    if (!embedded || !id) return
    const allowed = active && enabled.value && !isNexusSessionLocked()
    window.parent.postMessage(
      {
        type: 'nexus-shipping-toolbar-state',
        factory: nexusFactory(),
        id,
        active,
        ...(returnFocus ? { returnFocus } : {}),
        alertsEnabled: allowed,
        count: allowed ? (count.value ?? 0) : 0,
      },
      window.location.origin,
    )
  }
  function receive(event: MessageEvent) {
    const command = event.data
    if (
      !embedded ||
      event.origin !== window.location.origin ||
      event.source !== window.parent ||
      command?.type !== 'nexus-shipping-toolbar' ||
      command.factory !== nexusFactory() ||
      isNexusSessionLocked()
    )
      return
    if (command.action === 'connect' && typeof command.id === 'string' && command.id) {
      id = command.id
      publish()
      return
    }
    if (!id || command.id !== id) return
    if (command.action === 'alerts' && enabled.value) actions.alerts()
    if (command.action === 'menu') actions.menu()
  }
  watch([enabled, count], () => publish(), { flush: 'sync' })
  onMounted(() => {
    if (embedded) {
      window.addEventListener('message', receive)
      window.parent.postMessage(
        { type: 'nexus-shipping-toolbar-ready', factory: nexusFactory() },
        window.location.origin,
      )
    }
  })
  onBeforeUnmount(() => {
    window.removeEventListener('message', receive)
    publish(false)
    id = ''
  })
  return () => {
    if (!isNexusSessionLocked()) publish(true, 'menu')
  }
}
