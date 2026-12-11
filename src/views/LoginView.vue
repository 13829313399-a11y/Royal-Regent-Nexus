<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ArrowRight, Check, UserRound, CircleAlert, X } from '@lucide/vue'
import { useRoute, useRouter } from 'vue-router'
import AuthField from '@/components/auth/AuthField.vue'
import AuthPasswordField from '@/components/auth/AuthPasswordField.vue'
import PasswordRecoveryDialog from '@/components/auth/PasswordRecoveryDialog.vue'
import CuttingAcceptanceNotice from '@/features/cutting-operations/CuttingAcceptanceNotice.vue'
import { readRecentAccount, saveRecentAccount, removeRecentAccount, takeLoginUsername } from '@/lib/authAccountPreference'
import { authProblem } from '@/lib/authProblem'
import { focusFirstError, passwordError, type FieldErrors } from '@/lib/authFormValidation'
import { applyDefaultLanding, resolvePostLoginRedirect } from '@/lib/postLoginRedirect'
import { useAuthStore } from '@/stores/auth'
import { useAuthDeadline } from '@/composables/useAuthDeadline'
import { usePasswordResetClaim } from '@/composables/usePasswordResetClaim'
const route = useRoute(), router = useRouter(), authStore = useAuthStore()
const recentAccount = ref(readRecentAccount())
const username = ref(takeLoginUsername(route.meta) || recentAccount.value?.username || '')
// A previously saved username is not consent to a longer session.
const password = ref(''), keepSignedIn = ref(false)
const retryingLogout = ref(false)
const passwordInput = ref<InstanceType<typeof AuthPasswordField>>()
const isSubmitting = ref(false), errorMessage = ref(''), errors = ref<FieldErrors>({})
const navigationFailed = ref(false), recoveryOpen = ref(false)
const { remaining, setRetryAfter } = useAuthDeadline()
const { claim, refreshing, refreshError, refresh } = usePasswordResetClaim()
let disposed = false
function focusPasswordInput(event: KeyboardEvent) {
  if (event.isComposing || !username.value.trim()) return
  event.preventDefault()
  if (!isSubmitting.value) passwordInput.value?.focus()
}
function clearRecentAccount() { removeRecentAccount(); recentAccount.value = null; keepSignedIn.value = false; username.value = '' }
function continueRecent() { username.value = recentAccount.value?.username ?? ''; passwordInput.value?.focus() }
async function retryLogout() {
  if (retryingLogout.value) return
  retryingLogout.value = true
  errorMessage.value = ''
  try {
    await authStore.logout()
    if (!disposed) await router.replace({ name: 'login', query: { logged_out: '1' } })
  } catch {
    errorMessage.value = '仍无法确认退出，请检查网络后重试。'
  } finally { retryingLogout.value = false }
}
async function navigate() {
  try {
    const target = applyDefaultLanding(resolvePostLoginRedirect(router, route.query.redirect), authStore)
    const failure = await router.replace(authStore.currentUser?.force_password_change ? { name: 'change-password', query: target === '/' ? {} : { redirect: target } } : target)
    if (failure) throw failure
    navigationFailed.value = false
  } catch { navigationFailed.value = true; errorMessage.value = '已登录，暂时无法打开工作页面。' }
}
async function submitLogin(event?: Event) {
  if ((event as KeyboardEvent | undefined)?.isComposing || isSubmitting.value || remaining.value > 0) return
  if (navigationFailed.value) { await navigate(); return }
  errors.value = {}; errorMessage.value = ''
  if (!username.value.trim()) errors.value.username = '请输入企业账号'
  const invalidPassword = passwordError(password.value, false)
  if (invalidPassword) errors.value.password = invalidPassword
  if (Object.keys(errors.value).length) { errorMessage.value = '请检查账号和密码'; await nextTick(); focusFirstError(errors.value); return }
  isSubmitting.value = true
  try {
    const persist = keepSignedIn.value
    const user = await authStore.login({ username: username.value.trim(), password: password.value, keep_signed_in: persist })
    if (disposed) return
    if (persist) saveRecentAccount(user)
    else removeRecentAccount()
    password.value = ''
    await navigate()
  } catch (error) {
    if (disposed) return
    const problem = authProblem(error)
    errorMessage.value = problem.message; errors.value = problem.fieldErrors
    if (problem.code === 'AUTH_LOGIN_THROTTLED' || problem.retryAfter > 0) setRetryAfter(problem.retryAfter)
    await nextTick(); focusFirstError(errors.value)
  } finally { if (!disposed) isSubmitting.value = false }
}
onMounted(() => { if (route.query.expired === '1') errorMessage.value = '登录状态已过期，请重新登录后继续。' })
onBeforeUnmount(() => { disposed = true; password.value = '' })
</script>
<template>
  <div class="ng-page-enter">
    <CuttingAcceptanceNotice />
    <header class="ng-form-header">
      <h1 tabindex="-1">欢迎回来</h1>
      <p>{{ route.query.redirect ? '登录后继续刚才的操作。' : '使用企业账号，进入你的工作空间。' }}</p>
    </header>
    <section v-if="route.query.logout_failed === '1'" class="ng-claim">
      <p role="alert">{{ errorMessage || '未能确认退出，本浏览器可能仍处于登录状态。请重试后再离开。' }}</p>
      <button type="button" class="ng-text-link" :disabled="retryingLogout" @click="retryLogout">{{ retryingLogout ? '正在退出…' : '重试退出' }}</button>
    </section>
    <template v-else>
      <div v-if="recentAccount" class="auth-recent"><button type="button" @click="continueRecent">继续使用上次账号<small>{{ recentAccount.displayName || recentAccount.username }} · {{ recentAccount.username }}</small></button><button class="ng-eye" type="button" aria-label="清除记住的账号" @click="clearRecentAccount"><X :size="16" /></button></div>
      <section v-if="claim && claim.status !== 'none'" class="ng-claim" aria-label="密码恢复申请状态"><div><strong>{{ claim.message }}</strong><button type="button" class="ng-text-link" @click="recoveryOpen = true">查看密码恢复申请 →</button></div></section>
      <form class="ng-login-form" novalidate :aria-busy="isSubmitting" @submit.prevent="submitLogin" @keydown.enter="event => { if (event.isComposing) event.preventDefault() }">
        <div v-if="errorMessage" class="ng-alert" data-tone="error" role="alert"><CircleAlert class="ng-icon" aria-hidden="true" />{{ errorMessage }}</div>
        <AuthField id="login-username" label="企业账号 / 工号" :error="errors.username" v-slot="field">
          <div class="ng-control">
            <UserRound class="ng-icon" aria-hidden="true" />
            <input id="login-username" v-model="username" name="username" required autocomplete="username" autocapitalize="off" :spellcheck="false" placeholder="请输入企业账号或工号" :aria-invalid="field.invalid" :aria-describedby="field.describedby" :disabled="isSubmitting" @input="delete errors.username" @keydown.enter="focusPasswordInput" />
          </div>
        </AuthField>
        <AuthPasswordField ref="passwordInput" id="login-password" v-model="password" name="password" label="登录密码" placeholder="请输入登录密码" autocomplete="current-password" :error="errors.password" :disabled="isSubmitting" @update:model-value="delete errors.password" />
        <div class="ng-form-options">
          <label class="ng-checkbox">
            <span class="ng-check-mark">
              <input v-model="keepSignedIn" type="checkbox" :disabled="isSubmitting || navigationFailed" aria-describedby="login-remember-note" />
              <Check aria-hidden="true" />
            </span>
            保持登录 7 天
          </label>
          <button class="ng-text-link" type="button" @click="recoveryOpen = true">忘记密码？</button>
          <p id="login-remember-note" class="ng-login-note">
            仅建议在个人设备上启用。<span v-if="keepSignedIn">此浏览器会记住账号。</span><span v-else class="ng-login-duration">默认登录 12 小时。</span>
          </p>
        </div>
        <button class="ng-primary" type="submit" :disabled="isSubmitting || remaining > 0"><span v-if="isSubmitting" class="ng-spinner" aria-hidden="true" />{{ isSubmitting ? '正在登录' : remaining > 0 ? `${remaining} 秒后可重试` : '进入工作空间' }}<ArrowRight v-if="!isSubmitting" class="ng-icon ng-arrow" aria-hidden="true" /></button>
      </form>
      <PasswordRecoveryDialog v-model:open="recoveryOpen" :username="username" :claim="claim" :refreshing="refreshing" :refresh-error="refreshError" @refresh="refresh" />
    </template>
  </div>
</template>
