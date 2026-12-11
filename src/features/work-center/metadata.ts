import { Bell, Factory, FileSpreadsheet, Info, PackageCheck, ShieldCheck, UserCheck } from '@lucide/vue'
import { factoryContexts } from '@/data/enterpriseMock'
import type { WorkEntry } from './types'

export function normalizeFactory(scope: unknown) {
  return typeof scope === 'string' && factoryContexts.some((f) => f.id !== 'group' && f.id === scope)
    ? scope
    : 'authorized'
}

const modules = {
  molding: { label: '啤办', icon: Factory, color: 'bg-teal-50 text-teal-800' },
  internal_quote: { label: '内部报价', icon: FileSpreadsheet, color: 'bg-blue-50 text-blue-800' },
  carton_supplier: { label: '供应商送货', icon: PackageCheck, color: 'bg-amber-50 text-amber-800' },
  position_reviews: { label: '岗位核对', icon: UserCheck, color: 'bg-slate-100 text-teal-800' },
  account_requests: { label: '账户申请', icon: ShieldCheck, color: 'bg-slate-100 text-slate-700' },
  identity: { label: '任职知会', icon: Bell, color: 'bg-sky-50 text-sky-800' },
}
export const moduleMeta = (key: string) =>
  modules[key as keyof typeof modules] ?? {
    label: '其他事项',
    icon: Info,
    color: 'bg-muted text-muted-foreground',
  }
export const canArchive = (entry: WorkEntry) =>
  entry.kind === 'info' || ['resolved', 'cancelled', 'superseded'].includes(entry.lifecycle ?? '')
export const attentionGroup = (entry: WorkEntry) =>
  entry.priority === 'urgent' ? '逾期 / 紧急' : responsibilityLabel(entry)

const stages: Record<string, { label: string; action: string }> = {
  position_review: { label: '待核对', action: '核对岗位与权限' },
  registration: { label: '待审核', action: '审核注册申请' },
  password_reset: { label: '待核验', action: '核验密码重置申请' },
  password_reset_claim: { label: '等待中', action: '等待申请人完成密码重置' },
  identity_approval: { label: '待审核', action: '审核职位与权限调整' },
  supervisor_review: { label: '待主管审核', action: '审核啤办单' },
  manager_review: { label: '待经理审核', action: '审核啤办单' },
  rework: { label: '待重填', action: '重填啤办单' },
  production_start: { label: '待生产', action: '安排生产' },
  production_fill: { label: '待回传', action: '回传生产结果' },
  problem: { label: '待处理问题', action: '处理生产问题' },
  fill: { label: '待填写', action: '填写报价' },
  review: { label: '待审核', action: '审核部门报价' },
  final_submit: { label: '待提交', action: '提交报价审核' },
  whole_review: { label: '待审核', action: '审核这批报价' },
  final_review: { label: '待终审', action: '审核这批报价' },
  receipt: { label: '待验收', action: '核实这张送货单' },
  receipt_correction: { label: '待更正', action: '更正送货验收' },
}
const stageOf = (entry: WorkEntry) =>
  (entry.stage_code ?? entry.actions[0]?.target?.query.stage ?? '').split(':')[0] || ''

const defaultTitles: Record<string, string> = {
  position_reviews: '核对岗位与权限',
  molding: '处理啤办单',
  internal_quote: '处理内部报价',
  carton_supplier: '核实这张送货单',
  account_requests: '处理账户申请',
}
export function entryTitle(entry: WorkEntry) {
  const reference = entry.reference_label.trim(), title = entry.title.trim()
  if (title && title !== reference && (!reference || title.includes(reference))) return title
  const action = title && title !== reference ? title :
    stages[stageOf(entry)]?.action || (entry.kind === 'task' ? defaultTitles[entry.module] || '查看事项' : '查看知会')
  return reference ? `${action} · ${reference}` : action
}

export function stageLabel(entry: WorkEntry) {
  if (entry.verification_state === 'unverified') return '待核对'
  if (stageOf(entry) === 'position_result' && entry.title.includes('需要补充')) return '已退回'
  if (entry.kind === 'info') return '知会'
  if (entry.lifecycle === 'resolved') return '已完成'
  if (entry.lifecycle === 'cancelled') return '已取消'
  if (entry.lifecycle === 'superseded') return '已更新'
  if (!entry.can_act_now) return '等待中'
  if (entry.module === 'position_reviews') return '待核对'
  return stages[stageOf(entry)]?.label ||
    (entry.stage_label && entry.stage_label !== entry.title ? entry.stage_label : '待处理')
}

const responsibilities: Record<WorkEntry['viewer_relation'], string> = {
  assignee: '指派给我', candidate: '团队队列', watcher: '我跟进的', recipient: '知会给我',
}
export const responsibilityLabel = (entry: WorkEntry) => responsibilities[entry.viewer_relation]

export function factoryLabel(entry: WorkEntry) {
  const { source_factory: source, execution_factory: execution } = entry
  return source && execution && source.id !== execution.id ? `${source.label} → ${execution.label}` :
    source?.label || execution?.label || ''
}

export function activityDescription(summary: string, actor?: string | null) {
  if (!actor || !summary.startsWith(actor)) return summary
  const rest = summary.slice(actor.length)
  return /^[\s：:]/.test(rest) ? rest.replace(/^[\s：:]+/, '') || summary : summary
}

export function recordedProgress(entry: WorkEntry) {
  if (entry.updated_at && entry.updated_at !== entry.opened_at) return '源业务资料已更新'
  if (entry.opened_at) return '事项已发起'
  return '暂无已记录的进展'
}

const boilerplate = new Set([
  '员工岗位资料已更新；确认前原权限保持不变。',
  '核对实到、破损与拒收数量后，使用原收料流程确认。',
  '报价流程或成果已更新，请在原单据查看授权范围内的资料。',
  '源业务阶段已变化，请查看原单据的当前进展。',
  '生产问题仍开放，请在原单据核实处理。',
  '请核对目标职位、权限包和生效范围后办理。',
  '任职信息发生变化，请刷新账户上下文，提交业务前重新核对当前权限和厂区。',
])
export function entrySummary(entry: WorkEntry) {
  if (
    boilerplate.has(entry.summary) ||
    entry.summary === entry.reference_label ||
    entry.summary === entry.title
  )
    return ''
  return (entry.summary || '').replace(/；请核对申请组织与任职资料。$/, '')
}

export function entryProgress(entry: WorkEntry) {
  const activity = entry.latest_activity
  if (activity?.summary) {
    return [activity.actor_name, activityDescription(activity.summary, activity.actor_name)].filter(Boolean).join(' ')
  }
  return entrySummary(entry) || recordedProgress(entry)
}

const tracks: Record<string, { labels: string[]; stages: Record<string, number> }> = {
  molding: {
    labels: ['工程提交', '主管审核', '经理终审', '生产执行', '完成'],
    stages: {
      rework: 0,
      supervisor_review: 1,
      manager_review: 2,
      production_start: 3,
      production_fill: 3,
      problem: 3,
    },
  },
  internal_quote: {
    labels: ['部门填写', '汇总提交', '审核把关', '发布生效'],
    stages: { fill: 0, review: 0, final_submit: 1, whole_review: 2, final_review: 2 },
  },
  carton_supplier: {
    labels: ['供应商发货', '仓库验收收料', '入账完成'],
    stages: { receipt: 1, receipt_correction: 1 },
  },
  position_reviews: { labels: ['资料申报', '管理核对', '权限生效'], stages: { position_review: 1 } },
  identity: { labels: ['提交调整', '审批核对', '生效'], stages: { identity_approval: 1 } },
  registration: { labels: ['提交注册', '审核批准', '账号激活'], stages: { registration: 1 } },
  password: {
    labels: ['发起申请', '核验批准', '原浏览器重设'],
    stages: { password_reset: 1, password_reset_claim: 2 },
  },
}
export function workflow(entry: WorkEntry) {
  if (
    entry.kind !== 'task' ||
    !['open', 'in_progress'].includes(entry.lifecycle ?? '') ||
    entry.verification_state !== 'verified'
  )
    return null
  const stage = stageOf(entry)
  const key =
    entry.module === 'account_requests'
      ? stage === 'registration'
        ? 'registration'
        : 'password'
      : entry.module
  const track = tracks[key],
    current = track?.stages[stage]
  if (!track || current === undefined) return null
  const warning = (
    { rework: '驳回或撤回重填', problem: '待处理问题', receipt_correction: '冲销更正' } as Record<
      string,
      string
    >
  )[stage]
  return { labels: track.labels, current, warning }
}
