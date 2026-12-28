import type { IssueMatchPrompt } from '@/api/warehouseOperations'

export function issueMatchPrompt(error: unknown): IssueMatchPrompt | undefined {
  const response = (error as { response?: { status?: number; data?: { detail?: IssueMatchPrompt } } })?.response
  const detail = response?.data?.detail
  if (response?.status !== 409 || detail?.code !== 'ISSUE_MATCH_REQUIRED'
      || !detail.token || !Array.isArray(detail.rows) || !detail.rows.length) return
  return detail
}

export interface HeldIssue<T> { prompt: IssueMatchPrompt; command: T }
