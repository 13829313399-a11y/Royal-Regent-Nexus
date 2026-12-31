import { computed, watch, type Ref } from 'vue'
import type { RoleSummary } from '@/api/iam'
import { isHuakangCWarehousePosition, positionMatchesPosting, shippingAdminRoleId } from '@/data/positionCatalog'

/** Keep the pending choice in sync with the actual posting, including a transfer. */
export function usePostingRoles<T extends { role_id: string }>(
  roles: Ref<RoleSummary[]>,
  roleId: Ref<string>,
  organization: Ref<string>,
  department: Ref<string>,
  staged: Ref<T[]>,
) {
  const matches = (id: string) => positionMatchesPosting(id, organization.value, department.value)
  const postingRoles = computed(() => roles.value.filter(role => matches(role.id)))
  const fixedPosting = computed(() =>
    isHuakangCWarehousePosition(roleId.value) && matches(roleId.value)
      ? { department: department.value, factory_scope: { kind: 'selected' as const, factory_ids: [organization.value] } }
      : null,
  )
  watch([organization, department, roleId], () => {
    if (!matches(roleId.value)) roleId.value = ''
    if (staged.value.some(role => !matches(role.role_id))) {
      staged.value = staged.value.filter(role => matches(role.role_id))
    }
  })
  const shippingSelected = computed(() => roleId.value === shippingAdminRoleId)
  return { postingRoles, fixedPosting, shippingSelected }
}
