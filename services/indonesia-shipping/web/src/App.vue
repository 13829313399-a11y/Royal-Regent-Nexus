<script setup lang="ts">
import { computed, watch } from 'vue'
import { useRouter } from 'vue-router'
import { AuthProvider, type ShippingAuth } from './auth/useAuth'
import { sessionFingerprint } from './auth/permissions'
import { nexusBase } from './deployment'
import AccessNotice from './pages/AccessNotice.vue'
import IndoSkeleton from './components/ui/IndoSkeleton.vue'
import IndoToastHost from './components/ui/IndoToastHost.vue'
import IndoConfirmDialog from './components/ui/IndoConfirmDialog.vue'
const props = defineProps<{ auth: ShippingAuth }>()
const router = useRouter()
const fingerprint = computed(() => sessionFingerprint(props.auth.session.value))
watch(
  () => props.auth.session.value,
  (session) => {
    if (!session && !props.auth.loading.value && !nexusBase()) void router.replace('/login')
  },
)
</script>
<template>
  <AuthProvider :auth="auth">
    <div v-if="auth.loading.value" class="access-wrap"><IndoSkeleton label="正在核对账号与厂区权限" /></div>
    <AccessNotice v-else-if="!auth.session.value && nexusBase()" />
    <RouterView v-else :key="fingerprint" />
    <IndoToastHost />
    <IndoConfirmDialog host />
  </AuthProvider>
</template>
