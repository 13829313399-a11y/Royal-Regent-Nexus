import type { PasswordResetMatchedUser, PasswordResetRequestDetail, PasswordResetReviewRequest } from '@/api/system'

export interface ResetTargetChoice {
  manual: boolean
  person: PasswordResetMatchedUser | null
  confirmed: boolean
}

export function initialResetTarget(): ResetTargetChoice {
  return { manual: false, person: null, confirmed: false }
}

/** Resolve only an explicit, currently valid choice before sending an approval. */
export function resetApprovalTarget(
  row: PasswordResetRequestDetail, choice: ResetTargetChoice,
): Pick<PasswordResetReviewRequest, 'target_user_id' | 'confirm_target_change'> | null {
  if (row.status !== 'pending' || !row.available_actions?.includes('approve')) return null
  if (!choice.manual) return row.matched_user?.status === 'active' ? {} : null
  if (!row.can_select_target || !choice.person || choice.person.status !== 'active') return null
  const changed = !!row.matched_user && row.matched_user.id !== choice.person.id
  if (changed && !choice.confirmed) return null
  return {
    target_user_id: choice.person.id,
    ...(changed ? { confirm_target_change: true } : {}),
  }
}
