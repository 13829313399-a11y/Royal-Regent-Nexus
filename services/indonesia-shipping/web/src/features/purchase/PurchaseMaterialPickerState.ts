import { computed, ref, shallowRef, watch } from 'vue'
import { api, type Material } from '../../api/client'
import { useNavigationDraft } from '../../auth/navigationState'
import {
  purchaseMaterialChoices,
  selectedPurchaseMaterials,
  type PurchaseMaterialChoice,
  type PurchaseMaterialGroup,
} from '../../utils/purchaseMaterialSelection'
export interface MaterialPickerProps {
  codes: string[]
  groups?: PurchaseMaterialGroup[]
  resolveCode: (code: string) => string
  generate: boolean
  onCancel: () => void
  onConfirm: (choices: PurchaseMaterialChoice[]) => Promise<boolean> | boolean
  onBatchConfirm: (choices: PurchaseMaterialChoice[]) => Promise<boolean> | boolean
}
export function useMaterialPicker(props: MaterialPickerProps) {
  const code = ref(''),
    search = ref(''),
    keys = ref<string[]>([]),
    quantities = ref<Record<string, number>>({}),
    choices = shallowRef<PurchaseMaterialChoice[]>([])
  const loading = ref(false),
    saving = ref(false),
    error = ref(''),
    retry = ref(0)
  function resetSelection() {
    keys.value = []
    quantities.value = {}
  }
  const requests = computed(() =>
    props.groups?.length
      ? props.groups.map((group) => props.resolveCode(group.code))
      : code.value
        ? [code.value]
        : [],
  )
  watch(
    [() => JSON.stringify([requests.value, props.groups]), retry],
    async (_key, _previous, cleanup) => {
      let current = true
      cleanup(() => {
        current = false
      })
      resetSelection()
      choices.value = []
      error.value = ''
      const codes = [...new Set(requests.value)]
      loading.value = !!codes.length
      if (!codes.length) return
      try {
        const entries = await Promise.all(
          codes.map(
            async (c) => [c, (await api.get<Material[]>('/materials', { params: { code: c } })).data] as const,
          ),
        )
        if (!current) return
        const byCode = new Map(entries)
        choices.value = props.groups?.length
          ? props.groups.flatMap((g) =>
              purchaseMaterialChoices(byCode.get(props.resolveCode(g.code)) || [], g.code, g),
            )
          : purchaseMaterialChoices(byCode.get(code.value) || [], code.value)
      } catch {
        if (current) error.value = '物料加载失败，请重试。不会使用不完整资料下单。'
      } finally {
        if (current) loading.value = false
      }
    },
    { immediate: true },
  )
  const visible = computed(() => {
    const q = search.value.trim().toLowerCase()
    return choices.value.filter((c) =>
      [
        c.productCode,
        c.label,
        c.material.name_zh,
        c.material.material_code,
        c.material.spec,
        c.material.supplier,
      ].some((v) =>
        String(v || '')
          .toLowerCase()
          .includes(q),
      ),
    )
  })
  const selected = computed(() => selectedPurchaseMaterials(choices.value, keys.value, quantities.value))
  async function confirm(batch = false) {
    if (saving.value || loading.value) return
    if (!selected.value.length || selected.value.some((c) => !Number.isFinite(c.quantity) || c.quantity <= 0)) {
      error.value = '请勾选物料，并为每条已选物料填写大于 0 的订单量。'
      return
    }
    saving.value = true
    error.value = ''
    try {
      if (await (batch ? props.onBatchConfirm : props.onConfirm)(selected.value)) props.onCancel()
    } catch {
      error.value = '下单未完成，请核对采购单列表后再重试，避免重复下单。'
    } finally {
      saving.value = false
    }
  }
  useNavigationDraft(() => keys.value.length > 0, saving)
  return {
    code,
    search,
    visible,
    keys,
    quantities,
    loading,
    saving,
    error,
    selected,
    confirm,
    resetSelection,
    retry: () => retry.value++,
  }
}
