<script setup lang="ts">
import { computed, nextTick, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ArrowRight, UserRound, AtSign, Phone, Mail, BriefcaseBusiness, Building2, CircleAlert, Check, ChevronDown, Network, RefreshCw } from '@lucide/vue'
import AuthField from '@/components/auth/AuthField.vue'
import AuthPasswordField from '@/components/auth/AuthPasswordField.vue'
import AuthRegistrationReceipt from '@/components/auth/AuthRegistrationReceipt.vue'
import { useRegistrationForm } from '@/composables/useRegistrationForm'
import { getPmcPositionShortcuts } from '@/data/positionCatalog'
import { newPasswordHint } from '@/lib/authFormValidation'
import { useLoginUsernameOnReturn } from '@/lib/authAccountPreference'
const router = useRouter(), route = useRoute()
const { form, step, organizations, organization, departments, catalogState, catalogNotice, loadCatalog, errors, message, submitting, receipt, submittedSummary, next, submit, restart } = useRegistrationForm()
const positionShortcuts = computed(() => getPmcPositionShortcuts(form.org_unit_id, form.department))
let pickedTitle = ''
function pickTitle(title: string) {
  pickedTitle = title
  form.position = title
  delete errors.value.position
}
watch(positionShortcuts, titles => {
  if (pickedTitle && form.position === pickedTitle && !titles.includes(pickedTitle)) {
    form.position = ''
    pickedTitle = ''
  }
})
const steps = [
  { label: '基础信息', description: '请填写真实姓名和联系方式，方便管理员核验身份。' },
  { label: '组织岗位', description: '请选择所在组织和部门，填写实际工作职位。' },
  { label: '设置密码', description: '设置登录密码，核对信息后提交申请。' },
] as const
const basics = [
  { name: 'username', label: '企业账号 / 工号', icon: AtSign, auto: 'username', placeholder: '请输入企业账号或工号' },
  { name: 'display_name', label: '姓名', icon: UserRound, auto: 'name', placeholder: '请输入真实姓名' },
  { name: 'phone', label: '手机', icon: Phone, auto: 'tel', placeholder: '请输入手机号码' },
  { name: 'email', label: '邮箱', icon: Mail, auto: 'email', placeholder: '请输入邮箱地址' },
] as const
async function back(value: number) { if (submitting.value || value > step.value) return; step.value = value; message.value = ''; await nextTick(); document.querySelector<HTMLElement>('[data-auth-step-title]')?.focus() }
useLoginUsernameOnReturn(() => receipt.value ? submittedSummary.value.username : '')
async function login() { await router.push({ name: 'login', query: route.query.redirect ? { redirect: route.query.redirect } : {} }) }
</script>
<template>
  <AuthRegistrationReceipt v-if="receipt" :receipt="receipt" :summary="submittedSummary" @login="login" @restart="restart" />
  <div v-else class="ng-page-enter ng-registration">
    <header class="ng-form-header">
      <h1 tabindex="-1" data-auth-step-title aria-describedby="register-step-description">申请开通账号</h1>
      <p id="register-step-description">{{ steps[step - 1]?.description }}</p>
    </header>
    <ol class="ng-stepper" aria-label="账号申请进度">
      <li v-for="(item, index) in steps" :key="item.label" :aria-current="step === index + 1 ? 'step' : undefined" :class="{ 'ng-step-done': step > index + 1 }">
        <button type="button" :disabled="step < index + 1 || submitting" @click="back(index + 1)">
          <span class="ng-step-index" aria-hidden="true">
            <Check v-if="step > index + 1" :size="14" :stroke-width="2.4" />
            <template v-else>{{ index + 1 }}</template>
          </span>
          {{ item.label }}
        </button>
      </li>
    </ol>
    <form novalidate :aria-busy="submitting" @submit.prevent="step < 3 ? next() : submit()" @keydown.enter="event => { if (event.isComposing) event.preventDefault() }">
      <div v-if="message || Object.keys(errors).length" class="ng-alert" data-tone="error" role="alert"><CircleAlert class="ng-icon" aria-hidden="true" />{{ message || '请检查标出的信息' }}</div>
      <section v-if="step === 1" key="basic" class="ng-page-enter" aria-label="基础信息">
        <AuthField v-for="item in basics" :key="item.name" :id="`register-${item.name}`" :label="item.label" :error="errors[item.name]"
          :label-note="item.name === 'phone' ? '（手机或邮箱至少填写一项）' : undefined" v-slot="field">
          <div class="ng-control">
            <component :is="item.icon" class="ng-icon" aria-hidden="true" />
            <input :id="`register-${item.name}`" v-model="form[item.name]" :name="item.name" :autocomplete="item.auto"
              :type="item.name === 'email' ? 'email' : item.name === 'phone' ? 'tel' : 'text'"
              :required="item.name === 'username' || item.name === 'display_name'" :placeholder="item.placeholder"
              :aria-invalid="field.invalid" :aria-describedby="field.describedby" @input="delete errors[item.name]" />
          </div>
        </AuthField>
      </section>
      <section v-else-if="step === 2" key="organization" class="ng-page-enter" aria-label="组织岗位">
        <div v-if="catalogState !== 'ready'" class="ng-alert" role="status">
          {{ catalogState === 'loading' ? '正在加载组织目录' : catalogState === 'empty' ? '暂时没有可申请的组织，请联系管理员' : '组织目录暂时无法加载' }}
        </div>
        <p v-if="catalogNotice" class="auth-hint" role="status">{{ catalogNotice }}</p>
        <AuthField id="register-organization" label="所属组织" :error="errors.org_unit_id || errors.factory_id" v-slot="field">
          <div class="ng-control ng-select">
            <Building2 class="ng-icon" aria-hidden="true" />
            <select id="register-organization" v-model="form.org_unit_id" name="org_unit_id" required :disabled="catalogState !== 'ready'" :aria-invalid="field.invalid" :aria-describedby="field.describedby" @change="delete errors.org_unit_id">
              <option value="" disabled>请选择所属组织</option>
              <option v-for="org in organizations" :key="org.id" :value="org.id">{{ org.name }}</option>
            </select>
            <ChevronDown class="ng-icon" aria-hidden="true" />
          </div>
        </AuthField>
        <AuthField id="register-department" label="部门" :error="errors.department" v-slot="field">
          <div class="ng-control ng-select">
            <Network class="ng-icon" aria-hidden="true" />
            <select id="register-department" v-model="form.department" name="department" required :disabled="catalogState !== 'ready' || !organization" :aria-invalid="field.invalid" :aria-describedby="field.describedby" @change="delete errors.department">
              <option value="" disabled>{{ organization ? '请选择部门' : '请先选择所属组织' }}</option>
              <option v-for="dept in departments" :key="dept.code" :value="dept.code">{{ dept.name }}</option>
            </select>
            <ChevronDown class="ng-icon" aria-hidden="true" />
          </div>
        </AuthField>
        <AuthField id="register-position" label="实际职位" :error="errors.position" v-slot="field">
          <div class="ng-control">
            <BriefcaseBusiness class="ng-icon" aria-hidden="true" />
            <input id="register-position" v-model="form.position" name="position" required placeholder="请填写实际职位" autocomplete="organization-title" :aria-invalid="field.invalid" :aria-describedby="field.describedby" @input="pickedTitle = ''; delete errors.position" />
          </div>
          <div v-if="positionShortcuts.length" class="ng-position-suggestions" role="group" aria-label="常用职位">
            <span class="auth-hint">常用职位</span>
            <button v-for="title in positionShortcuts" :key="title" type="button" class="ng-text-link" @click="pickTitle(title)">{{ title }}</button>
          </div>
        </AuthField>
        <div class="ng-catalog-tools">
          <span class="auth-hint">{{ [organization?.name, departments.find(d => d.code === form.department)?.name, form.position].filter(Boolean).join(' · ') }}</span>
          <button type="button" class="ng-text-link" :disabled="catalogState === 'loading'" @click="loadCatalog">
            <RefreshCw class="ng-icon" aria-hidden="true" />{{ catalogState === 'ready' ? '刷新组织目录' : '重新加载目录' }}
          </button>
        </div>
      </section>
      <section v-else key="password" class="ng-page-enter" aria-label="设置密码">
        <AuthPasswordField id="register-password" v-model="form.password" name="password" label="登录密码" placeholder="请设置登录密码" :hint="newPasswordHint" :error="errors.password" :disabled="submitting" @update:model-value="delete errors.password" />
        <AuthPasswordField id="register-confirm-password" v-model="form.confirm_password" name="confirm_password" label="确认密码" placeholder="请再次输入登录密码" :error="errors.confirm_password" :disabled="submitting" @update:model-value="delete errors.confirm_password" />
        <section class="ng-summary" aria-label="申请信息摘要">
          <div class="ng-summary-top"><h3>申请信息</h3><button class="ng-text-link" type="button" :disabled="submitting" @click="back(1)">修改信息</button></div>
          <dl>
            <dt>申请人</dt><dd>{{ form.display_name }} · {{ form.username }}</dd>
            <dt>组织</dt><dd>{{ organization?.name }} / {{ departments.find(d => d.code === form.department)?.name }}</dd>
            <dt>职位</dt><dd>{{ form.position }}</dd>
            <template v-if="form.phone.trim()"><dt>手机</dt><dd>{{ form.phone }}</dd></template>
            <template v-if="form.email.trim()"><dt>邮箱</dt><dd>{{ form.email }}</dd></template>
          </dl>
        </section>
      </section>
      <div class="ng-form-actions">
        <button v-if="step > 1" class="ng-secondary" type="button" :disabled="submitting" @click="back(step - 1)"><ArrowLeft class="ng-icon" aria-hidden="true" />上一步</button>
        <button class="ng-primary" type="submit" :disabled="submitting">
          <span v-if="submitting" class="ng-spinner" aria-hidden="true" />{{ submitting ? '正在提交' : step === 3 ? '提交账号申请' : '下一步' }}
          <ArrowRight v-if="!submitting" class="ng-icon ng-arrow" aria-hidden="true" />
        </button>
      </div>
      <p v-if="step === 3" class="ng-form-note">管理员核验组织和职位后分配访问权限，审批通过后即可登录。</p>
    </form>
  </div>
</template>
