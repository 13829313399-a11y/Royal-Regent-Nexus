<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, CircleAlert } from '@lucide/vue'
import AuthPasswordField from '@/components/auth/AuthPasswordField.vue'
import { useAuthStore } from '@/stores/auth'
import { applyDefaultLanding, resolvePostLoginRedirect } from '@/lib/postLoginRedirect'
import { authProblem } from '@/lib/authProblem'
import { newPasswordErrors, newPasswordHint, passwordError, focusFirstError, type FieldErrors } from '@/lib/authFormValidation'
const authStore = useAuthStore(), route = useRoute(), router = useRouter()
const currentPassword = ref(''), newPassword = ref(''), confirmPassword = ref(''), submitting = ref(false), changed = ref(false), errorMessage = ref(''), errors = ref<FieldErrors>({})
let disposed = false
async function navigate() { try { const target = applyDefaultLanding(resolvePostLoginRedirect(router, route.query.redirect), authStore); const failure = await router.replace(target); if (failure) throw failure } catch { errorMessage.value = '密码已更新，暂时无法打开工作页面，请重试进入。' } }
async function submitPasswordChange() {
  if (submitting.value) return
  if (changed.value) { await navigate(); return }
  errors.value = newPasswordErrors(newPassword.value, confirmPassword.value)
  const currentError = passwordError(currentPassword.value, false)
  if (currentError) errors.value = { current_password: currentError, ...errors.value }
  if (newPassword.value && currentPassword.value === newPassword.value) errors.value.new_password = '新密码不能与当前密码相同'
  errorMessage.value = ''
  if (Object.keys(errors.value).length) { errorMessage.value = '请检查标出的密码信息'; await nextTick(); focusFirstError(errors.value); return }
  submitting.value = true
  try {
    await authStore.changePassword({ current_password: currentPassword.value, new_password: newPassword.value, confirm_password: confirmPassword.value })
    if (disposed) return
    currentPassword.value = ''; newPassword.value = ''; confirmPassword.value = ''; changed.value = true
    await navigate()
  } catch (error) { if (!disposed) { const problem = authProblem(error); errorMessage.value = problem.message; errors.value = problem.fieldErrors; await nextTick(); focusFirstError(errors.value) } }
  finally { if (!disposed) submitting.value = false }
}
onBeforeUnmount(() => { disposed = true; currentPassword.value = ''; newPassword.value = ''; confirmPassword.value = '' })
</script>
<template>
  <div class="ng-page-enter">
    <header class="ng-form-header">
      <h1 tabindex="-1">{{ changed ? '密码已更新' : '修改登录密码' }}</h1>
      <p v-if="!changed">请输入当前密码，再设置一个不同的新密码。</p>
    </header>
    <div v-if="errorMessage" class="ng-alert" data-tone="error" role="alert"><CircleAlert class="ng-icon" aria-hidden="true" />{{ errorMessage }}</div>
    <form novalidate :aria-busy="submitting" @submit.prevent="submitPasswordChange" @keydown.enter="event => { if (event.isComposing) event.preventDefault() }">
      <template v-if="!changed">
        <AuthPasswordField id="change-current-password" v-model="currentPassword" name="current_password" label="当前密码" placeholder="请输入当前密码" autocomplete="current-password" :error="errors.current_password" :disabled="submitting" @update:model-value="delete errors.current_password" />
        <AuthPasswordField id="change-new-password" v-model="newPassword" name="new_password" label="新密码" placeholder="请输入新密码" :hint="newPasswordHint" :error="errors.new_password" :disabled="submitting" @update:model-value="delete errors.new_password" />
        <AuthPasswordField id="change-confirm-password" v-model="confirmPassword" name="confirm_password" label="确认新密码" placeholder="请再次输入新密码" :error="errors.confirm_password" :disabled="submitting" @update:model-value="delete errors.confirm_password" />
      </template>
      <button class="ng-primary" type="submit" :disabled="submitting">
        <span v-if="submitting" class="ng-spinner" aria-hidden="true" />{{ submitting ? '正在更新密码' : changed ? '进入工作空间' : '更新密码并继续' }}
        <ArrowRight v-if="!submitting" class="ng-icon ng-arrow" aria-hidden="true" />
      </button>
      <p v-if="!changed" class="ng-form-note">修改后，本浏览器会保持登录。其他设备需重新登录，之前的找回密码申请也会失效。</p>
    </form>
  </div>
</template>
