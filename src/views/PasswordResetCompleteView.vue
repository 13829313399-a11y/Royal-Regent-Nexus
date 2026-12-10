<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { ArrowLeft, ArrowRight, Check, CircleAlert, RefreshCw } from '@lucide/vue'
import { authApi } from '@/api/auth'
import AuthPasswordField from '@/components/auth/AuthPasswordField.vue'
import { usePasswordResetClaim } from '@/composables/usePasswordResetClaim'
import { authProblem } from '@/lib/authProblem'
import { newPasswordErrors, newPasswordHint, focusFirstError, type FieldErrors } from '@/lib/authFormValidation'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { useAuthStore } from '@/stores/auth'
import { announceSessionBoundary } from '@/lib/authenticationGeneration'
import { useLoginUsernameOnReturn } from '@/lib/authAccountPreference'
const recoveredUsername = ref('')
useLoginUsernameOnReturn(() => recoveredUsername.value)
const { claim, refreshing, refreshError, refresh } = usePasswordResetClaim()
const auth = useAuthStore()
const newPassword = ref(''), confirmPassword = ref(''), submitting = ref(false), completed = ref(false), message = ref(''), errors = ref<FieldErrors>({})
const title = computed(() => completed.value ? '重置完成' : claim.value?.can_complete ? '设置新密码' : '密码恢复申请')
let disposed = false
async function submit() {
  if (submitting.value || !claim.value?.can_complete || completed.value) return
  errors.value = newPasswordErrors(newPassword.value, confirmPassword.value)
  message.value = ''
  if (Object.keys(errors.value).length) { message.value = '请检查标出的密码信息'; await nextTick(); focusFirstError(errors.value); return }
  submitting.value = true
  try {
    const result = await authApi.completePasswordResetClaim({ new_password: newPassword.value, confirm_password: confirmPassword.value })
    if (disposed) return
    newPassword.value = ''; confirmPassword.value = ''; completed.value = true; message.value = result.message
    recoveredUsername.value = result.username
    auth.clearSession(); announceSessionBoundary()
    await nextTick(); document.querySelector<HTMLElement>('h1')?.focus()
  } catch (error) {
    if (disposed) return
    const problem = authProblem(error); message.value = problem.message; errors.value = problem.fieldErrors
    if (problem.code === 'AUTH_RESET_INVALIDATED') await refresh()
    await nextTick(); focusFirstError(errors.value)
  } finally { if (!disposed) submitting.value = false }
}
onBeforeUnmount(() => { disposed = true; newPassword.value = ''; confirmPassword.value = '' })
</script>
<template>
  <div class="ng-page-enter">
    <div v-if="completed" class="ng-success-icon"><Check class="ng-icon" aria-hidden="true" /></div>
    <header class="ng-form-header">
      <h1 tabindex="-1">{{ title }}</h1>
      <p role="status">{{ completed ? message || '密码已成功重置，请使用新密码登录。' : claim?.message || '请在提交申请时使用的浏览器中完成重置。' }}</p>
      <p v-if="!completed && claim?.expires_at" class="ng-expiry">有效期至 {{ formatBusinessDateTime(claim.expires_at) }}<template v-if="claim.expires_in_seconds != null">（刷新时剩余 {{ Math.ceil(claim.expires_in_seconds / 60) }} 分钟）</template></p>
    </header>
    <p v-if="refreshing && !claim" class="auth-status" role="status">正在确认申请状态</p>
    <p v-if="refreshError && !completed" class="ng-alert" data-tone="error" role="status">{{ refreshError }}</p>
    <div v-if="message && !completed" class="ng-alert" data-tone="error" role="alert"><CircleAlert class="ng-icon" aria-hidden="true" />{{ message }}</div>
    <template v-if="!completed">
      <form v-if="claim?.can_complete" novalidate :aria-busy="submitting" @submit.prevent="submit" @keydown.enter="event => { if (event.isComposing) event.preventDefault() }">
        <AuthPasswordField id="reset-new-password" v-model="newPassword" name="new_password" label="新密码" placeholder="请输入新密码" :hint="newPasswordHint" :error="errors.new_password" :disabled="submitting" @update:model-value="delete errors.new_password" />
        <AuthPasswordField id="reset-confirm-password" v-model="confirmPassword" name="confirm_password" label="确认新密码" placeholder="请再次输入新密码" :error="errors.confirm_password" :disabled="submitting" @update:model-value="delete errors.confirm_password" />
        <button class="ng-primary" type="submit" :disabled="submitting">
          <span v-if="submitting" class="ng-spinner" aria-hidden="true" />{{ submitting ? '正在设置密码' : '确认设置新密码' }}
          <ArrowRight v-if="!submitting" class="ng-icon ng-arrow" aria-hidden="true" />
        </button>
      </form>
      <div class="ng-reset-links">
        <RouterLink class="ng-text-link" :to="{ name: 'login' }"><ArrowLeft class="ng-icon" aria-hidden="true" />返回登录</RouterLink>
        <button class="ng-text-link" type="button" :disabled="refreshing || submitting" @click="refresh">
          <RefreshCw class="ng-icon" aria-hidden="true" />{{ refreshing ? '正在刷新' : '刷新申请状态' }}
        </button>
      </div>
    </template>
    <template v-else>
      <p v-if="recoveredUsername" class="auth-status">你的登录账号：<strong class="break-all">{{ recoveredUsername }}</strong></p>
      <RouterLink class="ng-primary" :to="{ name: 'login', query: { logged_out: '1' } }">返回登录<ArrowRight class="ng-icon ng-arrow" aria-hidden="true" /></RouterLink>
    </template>
  </div>
</template>
