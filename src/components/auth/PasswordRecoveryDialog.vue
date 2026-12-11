<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription } from 'reka-ui'
import { ArrowRight, AtSign, CircleAlert, MessageSquareText, RefreshCw, UserRound, ContactRound, X } from '@lucide/vue'
import { useRouter } from 'vue-router'
import { authApi, type PasswordResetClaimResponse } from '@/api/auth'
import { authProblem } from '@/lib/authProblem'
import { type FieldErrors } from '@/lib/authFormValidation'
import { formatBusinessDateTime } from '@/lib/dateTime'
import AuthField from './AuthField.vue'
const props = defineProps<{ open: boolean; username: string; claim: PasswordResetClaimResponse | null; refreshing: boolean; refreshError: string }>()
const emit = defineEmits<{ 'update:open': [boolean]; refresh: [] }>()
const router = useRouter()
const recoveryFields = [
  { key: 'username', label: '企业账号', note: '（忘记可不填）', icon: AtSign, placeholder: '请输入企业账号或工号', required: false, max: 64, autocomplete: 'username' },
  { key: 'display_name', label: '姓名', note: '', icon: UserRound, placeholder: '请输入真实姓名', required: true, max: 128, autocomplete: 'name' },
  { key: 'contact', label: '联系电话或邮箱', note: '', icon: ContactRound, placeholder: '请输入手机号或邮箱地址', required: true, max: 128, autocomplete: 'email' },
  { key: 'note', label: '说明', note: '（选填）', icon: MessageSquareText, placeholder: '可补充厂区、部门等信息', required: false, max: 500, autocomplete: 'off' },
] as const
const form = reactive({ username: '', display_name: '', contact: '', note: '' })
const errors = ref<FieldErrors>({}), message = ref(''), submitting = ref(false)
const submittedId = ref(''), previousClaimId = ref('')
const waitingForSubmittedClaim = ref(false)
watch(() => props.claim, claim => {
  if (waitingForSubmittedClaim.value) {
    const confirmed = submittedId.value === 'submitted'
      ? Boolean(claim?.request_id && claim.request_id !== previousClaimId.value)
      : claim?.request_id === submittedId.value
    if (confirmed) { waitingForSubmittedClaim.value = false; submittedId.value = claim!.request_id; message.value = '' }
  } else if (submittedId.value && claim && claim.request_id !== submittedId.value) {
    // After the receipt is confirmed, later cookie/account changes are authoritative.
    submittedId.value = ''; message.value = ''
  }
})
const displayedRequestId = computed(() => waitingForSubmittedClaim.value
  ? (submittedId.value === 'submitted' ? '' : submittedId.value)
  : props.claim?.request_id || (submittedId.value === 'submitted' ? '' : submittedId.value))
const showForm = computed(() => !waitingForSubmittedClaim.value && (!props.claim || ['none','rejected','expired','legacy_invalid'].includes(props.claim.status)))
const dialogTitle = computed(() => {
  if (waitingForSubmittedClaim.value || props.claim?.status === 'pending') return '申请已提交'
  if (props.claim?.can_complete) return '审核已通过'
  return props.claim?.status === 'completed' ? '重置完成' : '找回密码'
})
let opener: HTMLElement | null = null, disposed = false
watch(() => props.open, value => { if (value) { opener = document.activeElement as HTMLElement; if (!form.username) form.username = props.username; emit('refresh') } })
function close() { emit('update:open', false) }
function closed(event: Event) { event.preventDefault(); if (opener?.isConnected) opener.focus() }
function initialFocus(event: Event) { event.preventDefault(); void nextTick(() => (document.querySelector<HTMLElement>('.ng-dialog input') ?? document.querySelector<HTMLElement>('.ng-dialog h2'))?.focus()) }
async function submit() {
  if (submitting.value) return
  errors.value = {}; message.value = ''
  for (const { key, label, required, max } of recoveryFields) {
    const value = form[key].trim()
    if (required && !value) errors.value[key] = `请填写${label}`
    else if (value.length > max) errors.value[key] = `${label}不能超过 ${max} 个字符`
  }
  if (Object.keys(errors.value).length) { message.value = '请检查标出的信息'; await nextTick(); const first = Object.keys(errors.value)[0]; document.querySelector<HTMLElement>(`.ng-dialog [name="${first}"]`)?.focus(); return }
  submitting.value = true
  try {
    const response = await authApi.requestPasswordReset({ username: form.username.trim(), display_name: form.display_name.trim(), contact: form.contact.trim(), note: form.note.trim() })
    if (disposed) return
    previousClaimId.value = props.claim?.request_id ?? ''
    submittedId.value = response.request_id ?? 'submitted'; message.value = response.message
    waitingForSubmittedClaim.value = true; emit('refresh')
  } catch (error) { if (!disposed) { const problem = authProblem(error); message.value = problem.uncertain ? '申请结果暂未确认，请先刷新状态核对，勿连续重复提交。' : problem.message; errors.value = problem.fieldErrors } }
  finally { if (!disposed) submitting.value = false }
}
async function complete() { close(); await router.push({ name: 'reset-password' }) }
onBeforeUnmount(() => { disposed = true })
</script>
<template>
  <DialogRoot :open="open" @update:open="emit('update:open', $event)"><DialogPortal>
    <DialogOverlay class="rr-auth ng-overlay" />
    <DialogContent class="rr-auth ng-dialog" @close-auto-focus="closed" @escape-key-down="event => { if (event.isComposing) event.preventDefault() }" @open-auto-focus="initialFocus">
      <div class="ng-dialog-inner">
        <header class="ng-dialog-head">
          <div>
            <DialogTitle tabindex="-1">{{ dialogTitle }}</DialogTitle>
            <DialogDescription role="status">{{ showForm ? '管理员核验身份后，你可以在此浏览器设置新密码。' : waitingForSubmittedClaim ? message : claim?.message }}</DialogDescription>
          </div>
          <button class="ng-dialog-close" type="button" aria-label="关闭找回密码" @click="close"><X class="ng-icon" aria-hidden="true" /></button>
        </header>
        <p v-if="refreshError" class="ng-alert" data-tone="error" role="status">{{ refreshError }}</p>
        <div v-if="message && !waitingForSubmittedClaim" class="ng-alert" data-tone="error" role="alert"><CircleAlert class="ng-icon" aria-hidden="true" />{{ message }}</div>
        <section v-if="claim && claim.status !== 'none' && !waitingForSubmittedClaim">
          <p v-if="showForm" class="auth-status" role="status">{{ claim.message }}</p>
          <p v-if="claim.expires_at" class="ng-expiry">有效期至 {{ formatBusinessDateTime(claim.expires_at) }}<template v-if="claim.expires_in_seconds != null">（刷新时剩余 {{ Math.ceil(claim.expires_in_seconds / 60) }} 分钟）</template></p>
          <button v-if="claim.can_complete" class="ng-primary" type="button" @click="complete">进入设置密码<ArrowRight class="ng-icon ng-arrow" aria-hidden="true" /></button>
        </section>
        <form v-if="showForm" novalidate :aria-busy="submitting" @submit.prevent="submit" @keydown.enter="event => { if (event.isComposing) event.preventDefault() }">
          <AuthField v-for="item in recoveryFields" :key="item.key" :id="`recovery-${item.key}`" :label="item.label" :label-note="item.note" :error="errors[item.key]" v-slot="field">
            <div class="ng-control">
              <component :is="item.icon" class="ng-icon" aria-hidden="true" />
              <input :id="`recovery-${item.key}`" v-model="form[item.key]" :name="item.key" :placeholder="item.placeholder" :autocomplete="item.autocomplete" :required="item.required" :maxlength="item.max" :aria-invalid="field.invalid" :aria-describedby="field.describedby" :disabled="submitting" @input="delete errors[item.key]" />
            </div>
          </AuthField>
          <button class="ng-primary" type="submit" :disabled="submitting">
            <span v-if="submitting" class="ng-spinner" aria-hidden="true" />{{ submitting ? '正在提交' : '提交密码重置申请' }}
            <ArrowRight v-if="!submitting" class="ng-icon ng-arrow" aria-hidden="true" />
          </button>
        </form>
        <p v-if="displayedRequestId" class="auth-hint">申请编号：{{ displayedRequestId }}</p>
        <button type="button" class="ng-text-link auth-restart" :disabled="refreshing || submitting" @click="emit('refresh')">
          <RefreshCw class="ng-icon" aria-hidden="true" />{{ refreshing ? '正在刷新状态' : '刷新申请状态' }}
        </button>
        <p v-if="claim?.status !== 'completed'" class="ng-dialog-note">请保留当前浏览器的网站数据，清除后需重新申请。<template v-if="!claim?.can_complete">审核通过后，请在 4 小时内设置新密码。</template></p>
      </div>
    </DialogContent>
  </DialogPortal></DialogRoot>
</template>
