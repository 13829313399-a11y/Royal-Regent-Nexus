import { defineComponent, h, onScopeDispose, ref, shallowRef, type VNodeChild } from 'vue'
import IndoButton from '../../components/ui/IndoButton.vue'
import IndoModal from '../../components/ui/IndoModal.vue'
type Prompt = {
  width?: number
  title: string
  content: VNodeChild
  okText?: string
  cancelText?: string
  onOk?: () => unknown
  onCancel?: () => void
}
const current = shallowRef<Prompt | null>(null)
export const orderPrompt = {
  confirm(p: Prompt) {
    if (current.value) {
      p.onCancel?.()
      return
    }
    current.value = p
  },
  warning(p: Prompt) {
    this.confirm(p)
  },
}
export const OrderPrompts = defineComponent({
  name: 'OrderPrompts',
  setup() {
    const busy = ref(false)
    function close() {
      if (busy.value) return
      current.value?.onCancel?.()
      current.value = null
    }
    onScopeDispose(() => {
      current.value?.onCancel?.()
      current.value = null
    })
    async function accept() {
      if (!current.value || busy.value) return
      busy.value = true
      try {
        await current.value.onOk?.()
        current.value = null
      } catch {
        /* 操作方已说明校验或服务错误，保留确认内容供核对。 */
      } finally {
        busy.value = false
      }
    }
    return () =>
      current.value
        ? h(
            IndoModal,
            {
              open: true,
              title: current.value.title,
              size: 'lg',
              'onUpdate:open': (open) => {
                if (!open) close()
              },
            },
            {
              default: () => current.value?.content,
              footer: () => [
                h(
                  IndoButton,
                  { variant: 'outline', disabled: busy.value, onClick: close },
                  () => current.value?.cancelText || '取消',
                ),
                h(IndoButton, { loading: busy.value, onClick: accept }, () => current.value?.okText || '确认'),
              ],
            },
          )
        : null
  },
})
