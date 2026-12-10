<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { authApi } from '@/api/auth'
import AuthFactoryPortal from './AuthFactoryPortal.vue'

const brandLogoSrc = '/brand/huadeng_group_dynamic_logo_topbar.svg'
const desktop = ref(false)
const reduced = ref(true)
const hidden = ref(false)
const organizations = ref<{ id: string; name: string }[]>([])
const running = computed(() => !reduced.value && !hidden.value)
let desktopQuery: MediaQueryList | undefined
let motionQuery: MediaQueryList | undefined
let disposed = false

function syncEnvironment() {
  desktop.value = desktopQuery?.matches ?? false
  reduced.value = motionQuery?.matches ?? false
  hidden.value = document.hidden
}

async function loadOrganizations() {
  try {
    const result = await authApi.organizationCatalog()
    // The original scene also has a seat for group general affairs, but
    // it is labelled only if the public catalog exposes that organization.
    if (!disposed) organizations.value = result.organizations
      .filter(org => (org.id === org.factory_id || org.id === 'group-management') && org.name.trim())
      .map(({ id, name }) => ({ id, name }))
  } catch { /* Keep the unlabelled scene when the public catalog is unavailable. */ }
}

onMounted(() => {
  desktopQuery = window.matchMedia?.('(min-width: 900px)')
  motionQuery = window.matchMedia?.('(prefers-reduced-motion: reduce)')
  for (const query of [desktopQuery, motionQuery]) query?.addEventListener('change', syncEnvironment)
  document.addEventListener('visibilitychange', syncEnvironment)
  syncEnvironment()
  void loadOrganizations()
})

onBeforeUnmount(() => {
  disposed = true
  for (const query of [desktopQuery, motionQuery]) query?.removeEventListener('change', syncEnvironment)
  document.removeEventListener('visibilitychange', syncEnvironment)
})
</script>

<template>
  <aside
    class="ng-brand"
    aria-label="华登集团数字化协作平台"
  >
    <header class="ng-brand-header">
      <div class="ng-logo" aria-hidden="true">
        <img :src="brandLogoSrc" alt="" />
      </div>
      <div class="ng-brand-name">
        <div class="ng-brand-word">Royal Regent <b>Nexus</b></div>
        <div class="ng-brand-sub">华登集团 · 数字化协作平台</div>
      </div>
    </header>

    <h2 class="ng-heading">让每一次协作，<span>从容启程。</span></h2>

    <div class="ng-art">
      <AuthFactoryPortal :organizations="organizations" :desktop="desktop" :running="running" />
    </div>
  </aside>
</template>
