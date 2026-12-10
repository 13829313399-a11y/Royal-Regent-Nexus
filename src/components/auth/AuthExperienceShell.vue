<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { KeyRound, UserPlus } from '@lucide/vue'
import AuthBrandScene from './AuthBrandScene.vue'
import { prepareWelcomeSeal } from '@/components/aurora/instrument/motion'
import './auth-experience.css'
const route = useRoute()
const router = useRouter()
const formRegion = ref<HTMLElement>()
const hasEntryNavigation = computed(() => route.name === 'login' || route.name === 'register')

function target(name: string) {
  return { name, query: typeof route.query.redirect === 'string' ? { redirect: route.query.redirect } : {} }
}

function arrow(event: KeyboardEvent) {
  if (event.isComposing || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return
  event.preventDefault()
  void router.push(target(route.name === 'login' ? 'register' : 'login'))
}

watch(() => route.name, async () => {
  await nextTick()
  formRegion.value?.querySelector('h1')?.focus()
})
</script>
<template>
  <div class="rr-auth ng-shell" :data-page="route.name">
    <a class="auth-skip" href="#auth-content">跳到表单</a>
    <div class="ng-board">
      <AuthBrandScene />
      <section class="ng-panel" aria-label="企业账号入口">
        <nav v-if="hasEntryNavigation" class="ng-panel-nav" :data-page="route.name" aria-label="认证入口" @keydown="arrow">
          <RouterLink class="ng-tab" :to="target('login')" :aria-current="route.name === 'login' ? 'page' : undefined">
            <span class="ng-tab-label"><KeyRound class="ng-icon" aria-hidden="true" /><span class="ng-tab-text">企业登录</span></span>
          </RouterLink>
          <RouterLink class="ng-tab" :to="target('register')" :aria-current="route.name === 'register' ? 'page' : undefined">
            <span class="ng-tab-label"><UserPlus class="ng-icon" aria-hidden="true" /><span class="ng-tab-text">申请账号</span></span>
          </RouterLink>
        </nav>
        <main id="auth-content" ref="formRegion" class="ng-form-region" tabindex="-1" @input="route.name === 'login' && prepareWelcomeSeal()"><slot /></main>
        <footer class="ng-panel-footer">华登集团 · 统一身份入口</footer>
      </section>
    </div>
  </div>
</template>
