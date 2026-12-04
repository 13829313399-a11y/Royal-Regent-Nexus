export const planningFactories = ['huaxing', 'huakang-a', 'huakang-b', 'huadeng'] as const
export type PlanningFactory = (typeof planningFactories)[number]

export function isPlanningFactory(value: unknown): value is PlanningFactory {
  return planningFactories.some((factory) => factory === value)
}

export const factoryNames: Record<PlanningFactory, string> = {
  huaxing: '华兴',
  'huakang-a': '华康 A',
  'huakang-b': '华康 B',
  huadeng: '华登',
}
export const viewTitles = {
  plan: '生产日计划',
  gantt: '辅助排产',
  optimizer: '智能排产',
  schedule: '手工排程',
  shifts: '班次报工',
  master: '厂区基础资料',
  imports: 'Excel 接管核对',
  readiness: '现场资料就绪',
  ledger: '期初与候选',
  history: '生产历史',
  board: '车间大屏',
} as const
export type WorkView = keyof typeof viewTitles
export type DayView = Extract<WorkView, 'plan' | 'schedule' | 'shifts' | 'gantt'>

export function availableViews(actions: string[], optimizerEnabled = false, readinessEnabled = false): WorkView[] {
  const any = (...keys: string[]) => keys.some((k) => actions.includes(k))
  const allowed: Record<WorkView, boolean> = {
    plan: any(
      'plan_read',
      'plan_write',
      'plan_publish',
      'execution_write',
      'material_ready',
      'quality_confirm',
      'report_write',
      'report_correct',
    ),
    gantt: any('plan_read', 'plan_write', 'plan_publish'),
    optimizer: optimizerEnabled && any('plan_read', 'plan_write', 'plan_publish'),
    schedule: any('plan_write', 'plan_publish'),
    shifts: any('report_write'),
    master: any('read'),
    imports:
      any('import_preview', 'import_confirm', 'template_approve') ||
      (any('source_download') && any('cost_read')),
    readiness: readinessEnabled && any('read', 'plan_read', 'plan_write', 'plan_publish', 'import_preview'),
    ledger: any('read', 'opening_correct'),
    history: any('history_read'),
    board: any('board_read'),
  }
  return (Object.keys(viewTitles) as WorkView[]).filter((key) => allowed[key])
}

export function landingView(views: WorkView[], actions: string[]) {
  return (
    [
      'plan',
      'board',
      'history',
      'imports',
      ...(actions.includes('opening_correct') ? ['ledger'] : []),
      'master',
      'ledger',
    ] as WorkView[]
  ).find((view) => views.includes(view))
}
