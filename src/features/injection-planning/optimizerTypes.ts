export type Mode = "incremental" | "urgent" | "breakdown" | "global";
export type Strategy = "stable" | "delivery";
export interface Order {
  id: string;
  code: string;
  name: string | null;
  order_no: string | null;
  due: string | null;
  machine_id: string | null;
  machine: string | null;
  sequence: number | null;
  fixed: string | null;
  ready: boolean;
}
export interface Point {
  machine: string;
  machine_id: string;
  sequence: number;
  locked: boolean;
  start: string | null;
  end: string | null;
  scenario_start?: string | null;
  scenario_end?: string | null;
  scenario_stock_in?: string | null;
  scenario_slack?: string | null;
  stock_in: string | null;
  due: string | null;
  slack: string | null;
  setup_minutes?: string | null;
}
export interface Difference {
  demand_id: string;
  code: string;
  direct?: boolean;
  selected: boolean;
  outside: boolean;
  reason?: string;
  before: Point | null;
  after: Point | null;
}
export interface PlanOption {
  id: string;
  version: number;
  status: string;
  reason: string;
}
export interface ScopeData {
  factory_id: string;
  revision: number;
  as_of: string;
  published: string | null;
  machines: { id: string; code: string; name?: string }[];
  orders: Order[];
  total: number;
  fixed_count: number;
  plans: PlanOption[];
  overview: Difference[];
  plan: PlanOption;
  objectives: string[];
  rules: string;
  algorithm: string;
}
export interface Metrics {
  jobs: number;
  unknown: number;
  late: number;
  late_days: number;
  urgent_late: number;
  urgent_late_days: number;
  setup_minutes: number;
  setup_unknown: number;
  mold_unknown: number;
  color_unknown: number;
  rank_unknown: number;
  spray_conflicts: number;
  queue_gap_minutes: number;
  excess_machine_a: number;
  mold_changes: number;
  color_changes: number;
  material_changes: number;
  color_reversals: number;
  changed: number;
}
export interface Variant {
  id: Strategy;
  feasible: boolean;
  applicable: boolean;
  metrics: Metrics;
  moves_count: number;
  differences_count: number;
  blockers_count: number;
  unplaced_count: number;
}
export interface SolveInput {
  mode: Mode;
  machine_ids: string[];
  demand_ids: string[];
  urgent_ids: string[];
  all_in_range: boolean;
  start: string;
  end: string;
  expected_revision: number;
  operation_id: string;
  budget_seconds: number;
  seed: number;
  plan_id?: string | null;
  reference_plan_id?: string | null;
  failed_machine_id?: string | null;
  fault?: { start: string; end: string } | null;
  as_of?: string | null;
}
export interface Run {
  id: string;
  snapshot_id?: string;
  can_replay?: boolean;
  replay?: boolean;
  incumbent_feasible?: boolean;
  search_positions_scope?: string;
  order_labels?: Record<string, string>;
  state: string;
  stage: string;
  progress: number;
  stale: boolean;
  created_at: string;
  input: SolveInput;
  variants: Variant[];
  basis?: { factory_revision: number; as_of: string; plan_version: number };
  baseline?: Metrics;
  fault_baseline?: Metrics | null;
  reference?: {
    id: string;
    version: number;
    metrics: Metrics;
    blockers: number;
  } | null;
  timings?: {
    prepare_seconds: number;
    solve_seconds: number;
    verify_seconds: number;
    total_seconds: number;
    peak_memory_mib: number | null;
  };
}
export interface Issue {
  demand_id: string;
  code: string;
  rule?: string;
  scenario?: string;
  reason: string;
}
export interface VariantData {
  differences: Difference[];
  blockers: Issue[];
  unplaced: Issue[];
  moves: { demand_id: string; code?: string | null }[];
  differences_count: number;
  blockers_count: number;
  unplaced_count: number;
  moves_count: number;
}
export interface Comparison {
  priority_conflicts?: {machine_id:string;family:string;urgent_code:string;spray_code:string}[];
  priority_conflicts_count?: number;
  token: string;
  applicable: boolean;
  changed: number;
  differences: Difference[];
  blockers: Issue[];
  differences_count: number;
  blockers_count: number;
  metrics: Metrics;
}
export const modeNames: Record<Mode, string> = {
  incremental: "增量排产",
  urgent: "紧急插单",
  breakdown: "故障重排",
  global: "全局优化",
};
export const strategyNames: Record<Strategy, string> = {
  stable: "队列稳定方案",
  delivery: "交期优先方案",
};
export const runState: Record<string, string> = {
  queued: "等待求解",
  running: "正在求解",
  completed: "已完成",
  timed_out: "预算已用尽",
  failed: "求解失败",
  cancelled: "已取消",
  cancelling: "正在取消",
  stale: "输入已过期",
  discarded: "已放弃",
};
export const running = (s?: string) =>
  s === "queued" || s === "running" || s === "cancelling";
