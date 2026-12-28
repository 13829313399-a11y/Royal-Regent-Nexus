import type { FabricGroupIssue, FabricIssueGroupSave } from '@/api/warehouseOperations'
export type PendingGroupCommand = { kind: 'group'; body: FabricIssueGroupSave } | { kind: 'issue'; body: FabricGroupIssue }
export const pendingGroupCommands = new Map<string, PendingGroupCommand>()

export function readGroupCommand(user: string): PendingGroupCommand | undefined {
  if (!user) return
  if (pendingGroupCommands.has(user)) return pendingGroupCommands.get(user)
  try {
    const stored = sessionStorage.getItem(`fabric-issue-group:${user}`)
    if (!stored) return
    const command = JSON.parse(stored) as PendingGroupCommand
    if ((command.kind === 'group' || command.kind === 'issue') && typeof command.body?.request_id === 'string') return command
  } catch { /* Browsers may disable storage. */ }
}

export function keepGroupCommand(user: string, command?: PendingGroupCommand) {
  if (command) pendingGroupCommands.set(user, command)
  else pendingGroupCommands.delete(user)
  try {
    const key = `fabric-issue-group:${user}`
    if (command) sessionStorage.setItem(key, JSON.stringify(command))
    else sessionStorage.removeItem(key)
  } catch { /* Keep the request in memory when storage is unavailable. */ }
}
