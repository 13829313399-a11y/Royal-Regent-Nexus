<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { Check, ChevronDown, Building2 } from '@lucide/vue'
import {
  SelectRoot,
  SelectTrigger,
  SelectPortal,
  SelectContent,
  SelectViewport,
  SelectItem,
  SelectItemText,
  SelectItemIndicator,
} from 'reka-ui'
import { type FactoryContextId, factoryContexts } from '@/data/enterpriseMock'
import { useHomeAppearance } from '@/composables/useHomeAppearance'
import { navigationScope } from './scope'
const props = defineProps<{ items: typeof factoryContexts; value: FactoryContextId; prompt?: boolean }>()
defineEmits<{ select: [id: FactoryContextId] }>()
const label = (f: (typeof factoryContexts)[number]) => (f.id === 'group' ? '集团' : f.shortName)
const route = useRoute()
// A restored store selection without a matching URL still needs explicit confirmation.
// Leave the list unselected so choosing the same site also emits a change on touch screens.
const confirmed = computed(() =>
  props.value === 'group' || navigationScope(route) === 'collaboration' || route.query.factory === props.value ? props.value : '',
)
const current = computed(() => props.items.find((f) => f.id === props.value) ?? props.items[0]!)
const { density, effectiveMotion } = useHomeAppearance()
</script>
<template>
  <SelectRoot :model-value="confirmed" @update:model-value="(v) => $emit('select', v as FactoryContextId)">
    <SelectTrigger
      class="av-factory-trigger"
      :aria-label="prompt ? '选择业务厂区' : '当前厂区，' + label(current)"
      ><Building2 :size="15" />{{ prompt ? '选择厂区' : label(current) }}<ChevronDown :size="14"
    /></SelectTrigger>
    <SelectPortal
      ><SelectContent
        position="popper"
        align="end"
        :side-offset="8"
        data-home-experience="aurora-v5"
        :data-home-density="density"
        :data-home-motion="effectiveMotion"
        class="av-picker"
      >
        <SelectViewport
          ><SelectItem v-for="f in items" :key="f.id" :value="f.id">
            <SelectItemText>{{ label(f) }}</SelectItemText
            ><SelectItemIndicator><Check :size="16" /></SelectItemIndicator> </SelectItem
        ></SelectViewport> </SelectContent
    ></SelectPortal>
  </SelectRoot>
</template>
