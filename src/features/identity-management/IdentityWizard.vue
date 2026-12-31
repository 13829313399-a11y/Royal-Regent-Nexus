<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { BriefcaseBusiness } from '@lucide/vue'
import { usePostingRoles } from './usePostingRoles'
import { isHuakangCWarehousePosition, shippingAdminRoleId, shippingScopeAllowed } from '@/data/positionCatalog'
import { isShippingFactory } from '@/data/shippingFactories'
import {
  identityApi,
  changeLabels,
  type ChangeKind,
  type ChangePayload,
  type ChangeRecord,
  type ChangePreview,
  type PersonIdentity,
  type OrganizationCatalog,
} from '@/api/identity'
import { iamApi, type RoleSummary } from '@/api/iam'
import { getApiErrorMessage } from '@/lib/http'
import { createRandomUuid } from '@/lib/randomUuid'
import Button from '@/components/ui/button/Button.vue'
import AccessImpact from './AccessImpact.vue'
import { departmentName } from './positionLabels'
const props = defineProps<{ person: PersonIdentity; catalog: OrganizationCatalog; purpose?: 'position-permissions' }>()
const emit = defineEmits<{
  saved: [row: ChangeRecord]
  dirty: [value: boolean]
  busy: [value: boolean]
  draft: [description: string]
  pending: [record: { id: string; revision: number; state: string; command: { record: ChangeRecord; preview: ChangePreview; key: string } } | null]
}>()
const step = ref(props.purpose ? 2 : 1)
const stepHeading = ref<HTMLElement>()
const kind = ref<ChangeKind>(
  props.person.employment_status === 'left'
    ? 'rehire'
    : props.person.identity_mode === 'legacy'
      ? 'confirm_identity'
      : 'primary_assignment_transfer',
)
const org = ref(props.person.primary_assignment?.org_unit_id || props.person.primary_org_unit_id || props.person.primary_factory_id)
const department = ref(props.person.primary_department)
const title = ref(props.person.position)
const name = ref(props.person.display_name)
const source = ref(props.person.primary_assignment?.id || '')
const reason = ref('')
const assignmentType = ref('regular')
const until = ref('')
const effectiveAt = ref('')
const roleId = ref('')
const roleDepartment = ref(props.person.primary_department)
const factories = ref<string[]>([])
const scopeKind = ref('home')
const roles = ref<RoleSummary[]>([])
const selectedRoles = ref<NonNullable<ChangePayload['new_assignment']>['role_bindings']>([])
const { postingRoles, fixedPosting, shippingSelected } = usePostingRoles(roles, roleId, org, department, selectedRoles)
const clearPackages = ref(false)
const hasBusinessPackage = computed(() => selectedRoles.value.some(role => !isHuakangCWarehousePosition(role.role_id)))
const disposition = ref<Record<string, string>>({})
const exceptionDecisions = ref<Record<string, string>>({})
const busy = ref(false)
const error = ref('')
const record = ref<ChangeRecord>()
const impact = ref<ChangePreview>()
const checked = ref(false)
const uncertain = ref(false)
const savedNotice = ref('')
const submitKey = ref(createRandomUuid())
let pendingCommand: { record: ChangeRecord; preview: ChangePreview; key: string } | undefined
const clock = ref(Date.now())
let revision = 0
let previewRevision = -1
let alive = true
const timer = window.setInterval(() => {
  clock.value = Date.now()
}, 1000)
const expired = computed(() =>
  Boolean(impact.value && Date.parse(impact.value.expires_at) <= clock.value),
)
const needsAssignment = computed(() =>
  ['confirm_identity', 'primary_assignment_transfer', 'add_assignment', 'rehire'].includes(
    kind.value,
  ),
)
const confirmedLegacy = computed(() =>
  Boolean(
    (props.person.primary_org_unit_id || props.person.primary_factory_id) &&
    props.person.primary_department &&
    props.person.confirmation_status === 'confirmed',
  ),
)
const roleDepartments = computed(() => [
  ...new Map(
    props.catalog.organizations.flatMap((o) => o.departments).map((d) => [d.code, d]),
  ).values(),
])
const currentOrg = computed(() => props.catalog.organizations.find((o) => o.id === org.value))
const orgName = (id: string) => props.catalog.organizations.find(o => o.id === id || o.factory_id === id)?.name || id
const roleName = (role: RoleSummary) => role.is_system_position
  ? `${role.position_department_name || departmentName(role.position_department)} · ${role.name}（内置职位）`
  : `${role.name}（${role.source === 'database' ? '自定义' : '通用'}）`
watch(org, () => {
  if (!currentOrg.value?.departments.some((d) => d.code === department.value)) department.value = ''
})
const choices = computed(
  () =>
    (props.person.employment_status === 'left'
      ? ['rehire']
      : props.person.identity_mode === 'legacy'
        ? ['confirm_identity', 'freeze', 'unfreeze', 'leave']
        : Object.keys(changeLabels).filter(
            (k) => !['confirm_identity', 'rehire'].includes(k),
          )) as ChangeKind[],
)
void iamApi
  .listRoles()
  .then((result) => {
    if (alive) roles.value = result.filter((r) => r.id !== 'admin')
  })
  .catch((e) => {
    if (alive) error.value = getApiErrorMessage(e)
  })
watch([busy, uncertain], () => emit('busy', busy.value || uncertain.value), { flush: 'sync' })
watch(
  [
    kind,
    org,
    department,
    title,
    name,
    source,
    reason,
    assignmentType,
    until,
    effectiveAt,
    selectedRoles,
    disposition,
    exceptionDecisions,
  ],
  () => {
    ++revision
    impact.value = undefined
    checked.value = false
    emit('dirty', true)
  },
  { deep: true, flush: 'sync' },
)
watch(kind, () => {
  if (record.value && record.value.request_type !== kind.value) {
    savedNotice.value = `原事项草稿 ${record.value.id} 已保留，可到变更办理继续处理。`
    record.value = undefined
  }
  assignmentType.value = kind.value === 'add_assignment' ? 'part_time' : 'regular'
})
function go(value: number) {
  if (busy.value || uncertain.value) return
  step.value = value
  void nextTick(() => stepHeading.value?.focus())
}
const shippingScopeInvalid = computed(() => shippingSelected.value &&
  !shippingScopeAllowed(scopeKind.value, factories.value, org.value))
const unavailableShippingHome = computed(() => needsAssignment.value && kind.value !== 'confirm_identity' &&
  !isShippingFactory(org.value) && selectedRoles.value.some(role =>
    role.role_id === shippingAdminRoleId && role.factory_scope.kind === 'home'))
function addRole() {
  if (shippingScopeInvalid.value) return
  const target = fixedPosting.value ?? {
    department: shippingSelected.value ? 'shipping' : roleDepartment.value,
    factory_scope: { kind: scopeKind.value, factory_ids: shippingSelected.value && scopeKind.value === 'home' ? [] : [...factories.value] },
  }
  if (!postingRoles.value.some(role => role.id === roleId.value) || !target.department) return
  if (
    selectedRoles.value.some(
      (r) => r.role_id === roleId.value && r.department === target.department,
    )
  ) {
    error.value = '此权限包和部门已添加，请移除后调整范围'
    return
  }
  selectedRoles.value.push({
    role_id: roleId.value,
    ...target,
  })
}
const beijing = (value: string) => `${value.length === 16 ? value + ':00' : value}+08:00`
function payload(): ChangePayload {
  const value: ChangePayload = {
    request_type: kind.value,
    target_user_id: props.person.id,
    reason: reason.value || changeLabels[kind.value],
    base_identity_version: props.person.identity_version,
    base_authorization_version: props.person.authorization_version,
    binding_dispositions:
      kind.value === 'confirm_identity'
        ? props.person.role_bindings
            .filter((b) => b.state === 'active')
            .map((b) => ({ binding_id: b.id, source: disposition.value[b.id] || '' }))
        : [],
    exception_decisions: props.person.overrides
      .filter((o) => exceptionDecisions.value[o.id])
      .map((o) => ({ override_id: o.id, decision: exceptionDecisions.value[o.id]! })),
  }
  if (['primary_assignment_transfer', 'end_assignment', 'upgrade_packages'].includes(kind.value))
    value.source_assignment_id = source.value
  if (kind.value === 'profile_correction') {
    value.official_position_title = title.value
    value.display_name = name.value
  }
  if (needsAssignment.value)
    value.new_assignment = {
      org_unit_id: org.value,
      department_code: department.value,
      official_position_title: title.value,
      assignment_type: assignmentType.value,
      is_primary: kind.value !== 'add_assignment',
      role_bindings:
        kind.value === 'confirm_identity' ? [] : JSON.parse(JSON.stringify(selectedRoles.value)),
      ...(until.value ? { valid_until: beijing(until.value) } : {}),
    }
  if (
    effectiveAt.value &&
    props.catalog.scheduling_enabled &&
    ['primary_assignment_transfer', 'add_assignment', 'end_assignment'].includes(kind.value)
  )
    value.effective_at = beijing(effectiveAt.value)
  return value
}
async function makePreview() {
  if (busy.value || uncertain.value || !props.catalog.writes_enabled || unavailableShippingHome.value) return
  if (props.purpose && kind.value === 'primary_assignment_transfer' && !hasBusinessPackage.value && !clearPackages.value) {
    error.value = '请添加调整后需要保留的权限包；如需清空主职权限，请明确勾选确认。'
    return
  }
  const version = revision
  const submitted = payload()
  busy.value = true
  error.value = ''
  impact.value = undefined
  checked.value = false
  try {
    const draft = await identityApi.draft(submitted, record.value)
    if (!alive) return
    record.value = draft
    savedNotice.value = `草稿已保存：${draft.id}。关闭后可在变更办理中查看。`
    emit('draft', savedNotice.value)
    if (version === revision) emit('dirty', false)
    const result = await identityApi.preview(draft.id)
    if (!alive || version !== revision || record.value.id !== draft.id) return
    impact.value = result
    previewRevision = version
    submitKey.value = createRandomUuid()
    step.value = 3
    void nextTick(() => stepHeading.value?.focus())
  } catch (e) {
    if (alive && version === revision) error.value = getApiErrorMessage(e)
  } finally {
    if (alive) busy.value = false
  }
}
function finish(row: ChangeRecord) {
  emit('pending', null)
  emit('dirty', false)
  uncertain.value = false
  emit('saved', row)
}
async function verifyResult() {
  if (!record.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const previousRevision = record.value.revision
    const result = await identityApi.change(record.value.id)
    if (!alive) return
    record.value = result
    if (['applied', 'scheduled', 'pending_approval'].includes(result.state)) finish(result)
    else if (result.state === 'draft') {
      if (result.revision !== previousRevision) {
        uncertain.value = false
        emit('pending', null)
        impact.value = undefined
        checked.value = false
        step.value = 2
        error.value = '草稿版本已变化，请重新核对并预览。'
      } else error.value = '尚未观察到原请求变化。请稍后核查，勿重新发起办理。'
    } else {
      uncertain.value = false
      emit('pending', null)
      impact.value = undefined
      error.value = `当前状态：${result.state}，请到变更办理查看。`
    }
  } catch (e) {
    if (alive) error.value = `结果仍待核查：${getApiErrorMessage(e)}`
  } finally {
    if (alive) busy.value = false
  }
}
async function submit(retry = false) {
  if (
    !props.catalog.writes_enabled ||
    busy.value ||
    (retry ? !uncertain.value || !pendingCommand : uncertain.value || !record.value || !impact.value || !checked.value || expired.value || previewRevision !== revision)
  )
    return
  busy.value = true
  error.value = ''
  try {
    if (!retry) pendingCommand = { record: JSON.parse(JSON.stringify(record.value)), preview: JSON.parse(JSON.stringify(impact.value)), key: submitKey.value }
    const command = pendingCommand!
    emit('pending', { id: command.record.id, revision: command.record.revision, state: command.record.state, command })
    const row = await identityApi.commit(command.record, command.preview, command.key)
    if (alive) finish(row)
  } catch (e) {
    if (!alive) return
    const status = (e as { response?: { status?: number } }).response?.status
    uncertain.value = !status || status === 408 || status >= 500
    error.value = uncertain.value
      ? '提交结果待核查。请先查询服务器结果，避免重复办理。'
      : getApiErrorMessage(e)
    if (!uncertain.value) {
      emit('pending', null)
      impact.value = undefined
      checked.value = false
      step.value = 2
    }
  } finally {
    if (alive) busy.value = false
  }
}
onBeforeUnmount(() => {
  alive = false
  window.clearInterval(timer)
  emit('busy', false)
})
</script>
<template>
  <div class="iamx-wizard">
    <p v-if="!catalog.writes_enabled" class="iamx-notice" role="status">当前仅可查看，任职办理尚未启用。</p>
    <nav class="iamx-stepper" aria-label="办理步骤">
      <button
        v-for="(label, index) in ['选择事项', '填写资料', '核对影响']"
        :key="label"
        :aria-current="step === index + 1 ? 'step' : undefined"
        :disabled="busy || uncertain || index + 1 > step"
        @click="go(index + 1)"
      >
        <span>{{ index + 1 }}</span
        >{{ label }}
      </button>
    </nav>
    <p v-if="error" role="alert" class="iamx-error">{{ error }}</p>
    <p v-if="savedNotice" role="status" class="iamx-notice">{{ savedNotice }}</p>
    <p v-if="purpose" class="iamx-notice">管理员可直接调整此人的正式职位并组合多个内置或自定义权限包，无需员工先提交申请。原独立授权、明确禁止和历史记录会保留；系统管理权仍从个人例外入口单独办理。</p>
    <p v-if="uncertain" class="iamx-notice">
      页面关闭不会取消服务器办理。<Button variant="outline" :disabled="busy" @click="verifyResult"
        >核查提交结果</Button
      ><Button variant="outline" :disabled="busy" @click="submit(true)">使用原办理内容重试</Button>
    </p>
    <Transition name="iamx-step" mode="out-in" @after-enter="stepHeading?.focus()"
      ><section :key="step">
        <h3 ref="stepHeading" tabindex="-1">
          {{ step === 1 ? '这次需要办理什么？' : step === 2 ? changeLabels[kind] : '确认此次变更' }}
        </h3>
        <template v-if="step === 1"
          ><p class="iamx-muted">为 {{ person.display_name }} 选择一项办理事项</p>
          <div class="iamx-task-choices">
            <button
              v-for="choice in choices"
              :key="choice"
              :aria-pressed="kind === choice"
              @click="kind = choice"
            >
              <BriefcaseBusiness :size="20" /><span
                >{{ changeLabels[choice]
                }}<small>{{
                  choice === 'confirm_identity'
                    ? '核实原有授权，建立正式任职'
                    : choice === 'primary_assignment_transfer'
                      ? '调整主职组织、部门和职位'
                      : choice === 'add_assignment'
                        ? '增加兼任或临时支援'
                        : '核对资料后预览实际影响'
                }}</small></span
              >
            </button>
          </div>
          <footer class="iamx-action-bar">
            <p>选择事项不会改变现有权限。</p>
            <Button @click="go(2)">下一步：填写资料</Button>
          </footer></template
        >
        <form v-else-if="step === 2" class="iam-wizard" @submit.prevent="makePreview">
          <fieldset :disabled="busy || uncertain" class="iamx-form">
            <label
              v-if="
                ['primary_assignment_transfer', 'end_assignment', 'upgrade_packages'].includes(kind)
              "
              >来源任职<select v-model="source">
                <option v-for="a in person.active_assignments_summary" :key="a.id" :value="a.id">
                  {{ a.org_name }} · {{ a.official_position_title
                  }}{{ a.is_primary ? '（主职）' : '（兼任）' }}
                </option>
              </select></label
            >
            <div v-if="needsAssignment" class="iam-fields">
              <label
                >正式组织<select
                  v-model="org"
                  :disabled="kind === 'confirm_identity' && confirmedLegacy"
                >
                  <option
                    v-for="o in catalog.organizations.filter(
                      (o) => o.kind !== 'group' && o.status === 'active',
                    )"
                    :key="o.id"
                    :value="o.id"
                  >
                    {{ o.name }}
                  </option>
                </select></label
              >
              <label
                >正式部门<select
                  v-model="department"
                  :disabled="kind === 'confirm_identity' && confirmedLegacy"
                >
                  <option v-for="d in currentOrg?.departments" :key="d.code" :value="d.code">
                    {{ d.name }}
                  </option>
                </select></label
              >
              <label
                >正式职位<input
                  v-model="title"
                  required
                  maxlength="128"
                  :readonly="kind === 'confirm_identity' && confirmedLegacy"
              /></label>
              <label
                >任职类型<select v-model="assignmentType">
                  <option value="regular">长期任职</option>
                  <option value="part_time">兼任</option>
                  <option value="temporary">临时支援</option>
                  <option value="acting">临时代理</option>
                </select></label
              >
              <label v-if="kind !== 'confirm_identity'"
                >结束时间（北京时间，可空）<input v-model="until" type="datetime-local"
              /></label>
            </div>
            <div v-if="kind === 'profile_correction'" class="iam-fields">
              <label>姓名<input v-model="name" required /></label
              ><label>正式职位<input v-model="title" required /></label>
            </div>
            <fieldset v-if="needsAssignment && kind !== 'confirm_identity'">
              <legend>权限包与业务范围</legend>
              <p>正式部门和权限包作用部门分别确认。未选择权限包的任职不产生操作权限。</p>
              <p v-if="purpose">这里填写调整后完整的主职权限包清单，支持添加多个权限包。保存前会列出新增与停止的实际权限。</p>
              <div class="iam-fields">
                <label
                  >权限包<select v-model="roleId">
                    <option value="">请选择</option>
                    <option v-for="r in postingRoles" :key="r.id" :value="r.id">{{ roleName(r) }}</option>
                  </select></label
                ><label v-if="!fixedPosting && !shippingSelected"
                  >权限作用部门<select v-model="roleDepartment">
                    <option v-for="d in roleDepartments" :key="d.code" :value="d.code">
                      {{ d.name }}
                    </option>
                  </select></label
                ><label v-if="!fixedPosting"
                  >业务范围<select v-model="scopeKind">
                    <option value="home" :disabled="shippingSelected && !isShippingFactory(org)">本任职厂区</option>
                    <option value="selected">选择厂区</option>
                    <option value="all_current" :disabled="shippingSelected">当前全部厂区</option>
                  </select></label
                >
              </div>
              <p v-if="fixedPosting" class="iamx-muted">华康 C · PMC仓库，仅登记职位，不附带业务权限。</p>
              <div v-else-if="scopeKind === 'selected'" class="iam-checks">
                <label
                  v-for="o in catalog.organizations.filter((o) => o.kind === 'factory')"
                  :key="o.id"
                  ><input v-model="factories" type="checkbox" :value="o.id"
                    :disabled="shippingSelected && !isShippingFactory(o.id) && !factories.includes(o.id)" />{{ o.name }}</label
                >
              </div>
              <p v-if="shippingSelected" class="iamx-muted">作用部门为船务部。仅限华康 A、B、D、华兴和华登，多厂请逐一勾选。</p>
              <Button type="button" variant="outline" :disabled="shippingScopeInvalid" @click="addRole">添加权限包</Button>
              <p v-if="unavailableShippingHome" role="alert" class="pw-notice">
                {{ orgName(org) }}没有船务部。请移除按本任职厂区添加的船务管理员，如需跨厂办理，请重新选择业务厂区。
              </p>
              <ul class="iam-package-list">
                <li v-for="(r, i) in selectedRoles" :key="i">
                  {{ roles.find((role) => role.id === r.role_id)?.name }} · {{ departmentName(r.department) }} ·
                  {{
                    r.factory_scope.kind === 'home'
                      ? '本厂'
                      : r.factory_scope.kind === 'all_current'
                        ? '当前全部厂区'
                        : r.factory_scope.factory_ids.map(orgName).join('、')
                  }}
                  <Button type="button" variant="outline" size="sm" @click="selectedRoles.splice(i, 1)">移除</Button>
                </li>
              </ul>
              <label v-if="purpose && kind === 'primary_assignment_transfer' && !hasBusinessPackage"><input v-model="clearPackages" type="checkbox" />确认不配置主职权限包，停止原主职权限</label>
            </fieldset>
            <fieldset v-if="kind === 'confirm_identity'">
              <legend>逐项核实历史授权来源</legend>
              <p>确认会保留当前正式资料及原有权限范围。请选择每条授权的真实归属。</p>
              <label
                v-for="b in person.role_bindings.filter((b) => b.state === 'active')"
                :key="b.id"
                >{{ b.role_name }} · {{ orgName(b.factory_id) }} / {{ departmentName(b.department)
                }}<select v-model="disposition[b.id]" required>
                  <option value="">请核实来源</option>
                  <option value="assignment">属于本次主职</option>
                  <template v-if="!isHuakangCWarehousePosition(b.role_id)">
                    <option value="individual_exception">独立个人能力</option>
                    <option value="external_collaboration">独立外部协作</option>
                    <option value="system_administration">独立系统管理</option>
                  </template>
                </select></label
              >
            </fieldset>
            <fieldset
              v-if="
                person.overrides.length &&
                ['confirm_identity', 'primary_assignment_transfer'].includes(kind)
              "
            >
              <legend>个人例外处理</legend>
              <label v-for="o in person.overrides" :key="o.id"
                >{{ o.effect === 'deny' ? '明确禁止' : '单独允许' }}：{{ o.permission_code }} ·
                {{ o.factory_id
                }}<select v-model="exceptionDecisions[o.id]">
                  <option value="">
                    {{ o.effect === 'deny' ? '按原范围保留' : '请确认处理方式' }}
                  </option>
                  <option value="keep_original_scope">按原范围保留</option>
                  <option value="end">明确终止</option>
                </select></label
              >
            </fieldset>
            <label
              v-if="
                catalog.scheduling_enabled &&
                ['primary_assignment_transfer', 'add_assignment', 'end_assignment'].includes(kind)
              "
              >预约生效时间（北京时间，留空立即）<input v-model="effectiveAt" type="datetime-local"
            /></label>
            <p v-else class="iam-muted">本次按立即办理；临时任职到期由服务器时间判断。</p>
            <label
              >办理原因<textarea
                v-model="reason"
                rows="2"
                maxlength="2000"
                :placeholder="changeLabels[kind]"
              />
            </label>
          </fieldset>
          <footer class="iamx-action-bar">
            <Button type="button" variant="outline" :disabled="busy" @click="go(1)">上一步</Button
            ><Button type="submit" :disabled="busy || uncertain || unavailableShippingHome">{{
              busy ? '正在核对…' : '保存草稿并预览影响'
            }}</Button>
          </footer>
        </form>
        <template v-else
          ><AccessImpact v-if="impact" :preview="impact" />
          <p v-if="expired" role="alert" class="iamx-error">预览已过期，请返回资料页重新预览。</p>
          <label v-if="impact" class="iamx-actions"
            ><input
              v-model="checked"
              type="checkbox"
              :disabled="busy || uncertain || expired"
            />我已核对组织、权限差异及交接范围</label
          >
          <footer class="iamx-action-bar">
            <Button variant="outline" :disabled="busy || uncertain" @click="go(2)">返回修改</Button
            ><Button
              :disabled="busy || uncertain || !impact || !checked || expired"
              @click="submit()"
              >{{
                busy ? '正在办理…' : impact?.requires_approval ? '提交审核' : '确认办理'
              }}</Button
            >
          </footer></template
        >
      </section></Transition
    >
  </div>
</template>

<style scoped>
.iam-package-list { display: grid; gap: 8px; margin-block: 12px; }
.iam-package-list li { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 12px; border: 1px solid var(--border); border-radius: 8px; overflow-wrap: anywhere; }
.iam-package-list li button { flex-shrink: 0; }
</style>
