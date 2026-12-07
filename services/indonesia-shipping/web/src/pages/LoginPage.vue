<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Anchor, ArrowRight } from '@lucide/vue'
import { useAuth } from '../auth/useAuth'
import IndoButton from '../components/ui/IndoButton.vue'
import { workspaceMenu } from '../layouts/workspaceMenu'
const auth = useAuth(),
  router = useRouter(),
  route = useRoute()
const username = ref(''),
  password = ref(''),
  error = ref(''),
  busy = ref(false)
async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await auth.login(username.value, password.value)
    const dest = route.query.from
    await router.replace(
      typeof dest === 'string' &&
        workspaceMenu(auth.canAccess).some((g) => g.children.some((i) => i.path === dest))
        ? dest
        : '/',
    )
  } catch (e) {
    error.value =
      (e as { response?: { data?: { error?: string } } }).response?.data?.error ||
      '登录失败，请核对用户名与密码后重试。'
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <main class="access-wrap">
    <form class="access-panel" @submit.prevent="submit">
      <Anchor class="access-mark" />
      <p class="kicker">INDONESIA SHIPPING</p>
      <h1>印尼走货明细</h1>
      <p>请使用分配的独立工作区账号登录。</p>
      <label>
        用户名
        <input
          id="shipping-login-username"
          name="shipping-login-username"
          v-model="username"
          required
          autofocus
          autocomplete="username"
        />
      </label>
      <label>
        密码
        <input
          id="shipping-login-password"
          name="shipping-login-password"
          v-model="password"
          required
          type="password"
          autocomplete="current-password"
        />
      </label>
      <p v-if="error" role="alert">{{ error }}</p>
      <IndoButton type="submit" :loading="busy">
        登录工作区
        <ArrowRight :size="16" />
      </IndoButton>
    </form>
  </main>
</template>
