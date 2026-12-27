<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import SemiUsageGuide from './SemiUsageGuide.vue'
import { useAuthStore } from '@/stores/auth'
import { fabricInitializationAccess, type WarehouseWorkspace } from './navigation'

import FabricUsageGuide from './FabricUsageGuide.vue'
import type { FabricGuideDestination } from './fabricUsageGuide'

const router = useRouter()
const auth = useAuthStore()
const setupAccess = computed(() => fabricInitializationAccess(auth))
defineProps<{ warehouse: WarehouseWorkspace; rememberedView?: string }>()
const open = defineModel<boolean>('open', { required: true })
async function openDestination(destination: FabricGuideDestination) {
  const failure = await router.push({ path: destination.path, query: destination.query })
  if (!failure || router.currentRoute.value.fullPath === router.resolve(destination).fullPath) open.value = false
}
</script>

<template>
  <FabricUsageGuide v-if="warehouse.id === 'fabric-warehouse' && open" :setup-access="setupAccess" @close="open = false" @navigate="openDestination" />
  <SemiUsageGuide v-else-if="warehouse.id === 'semi-finished-warehouse' && open" :warehouse="warehouse"
    :remembered-view="rememberedView" @close="open = false" />
</template>
