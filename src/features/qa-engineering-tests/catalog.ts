import type { FactoryContextId, Tone } from '@/data/enterpriseMock'
import type {
  QaEngineeringTest,
  QaEngineeringTestDraft,
  QaEngineeringTestFilters,
  QaEngineeringTestStage,
  QaEngineeringTestStatus,
  QaEngineeringTestType,
  QaEngineeringVerdict,
  QaItemResult,
  QaStatusMeta,
  QaTestItem,
  QaTestItemTemplate,
  QaTestTypeDefinition,
} from './types'

const TEST_ITEM_CLAUSE = {
  ep: ['按送测要求'],
  drop: ['8.5.2', '8.5.3', '8.5.4', '8.5.5'],
  tensile: ['8.3.2', '8.3.3', '8.3.4'],
  torque: ['8.2.2', '8.2.3', '8.2.4'],
  transport: ['2.1', '2.2', '2.3', '2.4'],
  aging: ['6.2', '6.3', '6.4'],
  'salt-spray': ['8.2', '8.3', '8.4'],
} satisfies Record<QaEngineeringTestType, string[]>

export const QA_TEST_TYPES: readonly QaTestTypeDefinition[] = [
  {
    id: 'ep',
    name: 'EP 测试',
    shortName: 'EP',
    standard: '按本单送测要求',
    method: '人工判定',
    summary: '记录 EP 样板的测试结果',
    accent: '#0f766e',
    items: [
      { name: 'EP 样板判定', clause: TEST_ITEM_CLAUSE.ep[0]!, kind: 'visual' },
    ],
  },
  {
    id: 'drop',
    name: '跌落测试',
    shortName: '跌落',
    standard: 'EN71-1 8.5 / ASTM F963 8.7',
    method: '6 面 3 次 · 760 mm · 水泥地面',
    summary: '验证跌落后结构、功能、小零件与锐边安全',
    accent: '#0f766e',
    items: [
      { name: '外壳与结构破裂', clause: TEST_ITEM_CLAUSE.drop[0]!, kind: 'visual' },
      { name: '功能与动作正常', clause: TEST_ITEM_CLAUSE.drop[1]!, kind: 'visual' },
      { name: '小零件暴露', clause: TEST_ITEM_CLAUSE.drop[2]!, kind: 'visual' },
      { name: '锐边与尖点', clause: TEST_ITEM_CLAUSE.drop[3]!, kind: 'visual' },
    ],
  },
  {
    id: 'tensile',
    name: '拉力测试',
    shortName: '拉力',
    standard: 'EN71-1 8.3 / ASTM F963 8.3',
    method: '90 N 保持 10 s · 5 件',
    summary: '验证可抓取部件、缝线与接缝的抗拉强度',
    accent: '#1d4ed8',
    items: [
      { name: '最大拉力', clause: TEST_ITEM_CLAUSE.tensile[0]!, kind: 'numeric', unit: 'N', limit: 90, comparator: 'gte' },
      { name: '部件脱落', clause: TEST_ITEM_CLAUSE.tensile[1]!, kind: 'visual' },
      { name: '缝线与接缝', clause: TEST_ITEM_CLAUSE.tensile[2]!, kind: 'visual' },
    ],
  },
  {
    id: 'torque',
    name: '扭力测试',
    shortName: '扭力',
    standard: 'EN71-1 8.2 / ASTM F963 8.2',
    method: '0.45 N·m 保持 10 s · 5 件',
    summary: '验证部件抗扭转、松动与功能异常',
    accent: '#b45309',
    items: [
      { name: '最大扭力', clause: TEST_ITEM_CLAUSE.torque[0]!, kind: 'numeric', unit: 'N·m', limit: 0.45, comparator: 'gte' },
      { name: '部件松动', clause: TEST_ITEM_CLAUSE.torque[1]!, kind: 'visual' },
      { name: '功能异常', clause: TEST_ITEM_CLAUSE.torque[2]!, kind: 'visual' },
    ],
  },
  {
    id: 'transport',
    name: '运输测试',
    shortName: '运输',
    standard: 'ISTA 1A / 客户运输标准',
    method: '跌落 10 次 + 随机振动 30 min',
    summary: '验证包装、内衬与产品在运输后的完好性',
    accent: '#0e7490',
    items: [
      { name: '外箱与封口破损', clause: TEST_ITEM_CLAUSE.transport[0]!, kind: 'visual' },
      { name: '内包装位移', clause: TEST_ITEM_CLAUSE.transport[1]!, kind: 'visual' },
      { name: '产品功能', clause: TEST_ITEM_CLAUSE.transport[2]!, kind: 'visual' },
      { name: '外观刮伤', clause: TEST_ITEM_CLAUSE.transport[3]!, kind: 'visual' },
    ],
  },
  {
    id: 'aging',
    name: '老化测试',
    shortName: '老化',
    standard: 'ASTM F1980 / 客户老化标准',
    method: '60 °C / 48 h 恒温',
    summary: '验证材料色差、变形与功能稳定性',
    accent: '#a16207',
    items: [
      { name: '色差 ΔE', clause: TEST_ITEM_CLAUSE.aging[0]!, kind: 'numeric', unit: 'ΔE', limit: 3, comparator: 'lte' },
      { name: '材质变形', clause: TEST_ITEM_CLAUSE.aging[1]!, kind: 'visual' },
      { name: '功能正常', clause: TEST_ITEM_CLAUSE.aging[2]!, kind: 'visual' },
    ],
  },
  {
    id: 'salt-spray',
    name: '盐雾测试',
    shortName: '盐雾',
    standard: 'ASTM B117 / ISO 9227',
    method: '5% NaCl · 35 °C · 24 h',
    summary: '验证镀层、五金件耐腐蚀与功能',
    accent: '#475569',
    items: [
      { name: '腐蚀面积', clause: TEST_ITEM_CLAUSE['salt-spray'][0]!, kind: 'numeric', unit: '%', limit: 5, comparator: 'lte' },
      { name: '镀层起泡', clause: TEST_ITEM_CLAUSE['salt-spray'][1]!, kind: 'visual' },
      { name: '功能正常', clause: TEST_ITEM_CLAUSE['salt-spray'][2]!, kind: 'visual' },
    ],
  },
]

export const QA_STATUS_META: Record<QaEngineeringTestStatus, QaStatusMeta> = {
  pending: { label: '待测试', tone: 'slate' },
  testing: { label: '测试中', tone: 'teal' },
  review: { label: '待审核', tone: 'amber' },
  archived: { label: '已归档', tone: 'green' },
}

export const QA_DISABLED_META: QaStatusMeta = { label: '已停用', tone: 'slate' }

export const QA_STATUS_FILTER_OPTIONS: ReadonlyArray<{ value: QaEngineeringTestFilters['status']; label: string }> = [
  { value: 'all', label: '全部状态' },
  { value: 'active', label: '在测' },
  { value: 'pending', label: '待测试' },
  { value: 'testing', label: '测试中' },
  { value: 'review', label: '待审核' },
  { value: 'archived', label: '已归档' },
  { value: 'disabled', label: '已停用' },
]

export function displayStatusMeta(record: Pick<QaEngineeringTest, 'status' | 'disabled'>): QaStatusMeta {
  return record.disabled ? QA_DISABLED_META : QA_STATUS_META[record.status]
}

export const QA_VERDICT_LABEL: Record<QaEngineeringVerdict, string> = {
  pass: '合格',
  fail: '不合格',
}

export const QA_STATUS_ORDER: readonly QaEngineeringTestStatus[] = ['pending', 'testing', 'review', 'archived']

export const QA_SOURCES = ['工程送测', '业务送测', '客诉复测', '内部抽测'] as const

export const QA_CUSTOMERS = [
  '360', '彩星', '迪士尼', '施信', '银辉', 'BuzzBee',
  'Dickie', 'EDU', 'Maxx', 'MMI', 'ShuShupapa', 'TMAX',
]

export const QA_TEST_STAGES: readonly QaEngineeringTestStage[] = ['EP', 'FEP', 'PP']

export const SILVERLIT_REPORTS = [
  { id: 'ep-01', label: 'EP 全面测试 01', type: 'ep', format: '01' },
  { id: 'ep-02', label: 'EP 全面测试 02', type: 'ep', format: '02' },
  { id: 'salt-01', label: '盐雾测试 01', type: 'salt-spray', format: '01' },
  { id: 'paper-01', label: '水溶模胶纸老化/跌落 01', type: 'aging', format: '01' },
] as const

export const QA_FACTORY_LABEL: Record<string, string> = {
  'huakang-a': '华康 A',
  'huakang-b': '华康 B',
  'huakang-c': '华康 C',
  'huakang-d': '华康 D',
  huadeng: '华登',
  huaxing: '华兴',
  group: '集团汇总',
}

const saltReport01: QaTestTypeDefinition = {
  ...QA_TEST_TYPES.find(definition => definition.id === 'salt-spray')!,
  standard: '银辉盐雾测试报告 01',
  method: '在浓度（盐：5％水：95％）的盐水环境里放置到盐水挥发完',
  summary: '记录盐雾测试后的表面变化，并附测试前后照片。',
  items: [{ name: '盐雾', clause: '盐雾报告 01', kind: 'visual' }],
}

const paperReport01: QaTestTypeDefinition = {
  ...QA_TEST_TYPES.find(definition => definition.id === 'aging')!,
  name: '水溶模胶纸老化/跌落',
  standard: '银辉水溶模胶纸老化/跌落测试报告 01',
  method: '跌落 36 英寸 × 10 次；58℃ 焗炉老化 48 小时',
  summary: '分别记录跌落和老化后的样品情况及判定。',
  items: [
    { name: '跌落', clause: '可靠/安全 36 英寸 × 10 次', kind: 'visual' },
    { name: '老化测试', clause: '58℃ 焗炉放置 48 小时', kind: 'visual' },
  ],
}

export function testTypeDefinition(type: QaEngineeringTestType, protocol?: QaEngineeringTestDraft['protocol']): QaTestTypeDefinition {
  if (type === 'aging' && protocol === 'paper-01') return paperReport01
  if (type === 'salt-spray' && protocol === 'salt-01') return saltReport01
  return QA_TEST_TYPES.find(candidate => candidate.id === type) ?? QA_TEST_TYPES.find(candidate => candidate.id === 'drop')!
}

export function testTypeName(type: QaEngineeringTestType): string {
  return testTypeDefinition(type).name
}

export function testTypeTone(type: QaEngineeringTestType): Tone {
  return type === 'salt-spray' ? 'slate' : 'teal'
}

export function statusLabel(status: QaEngineeringTestStatus): string {
  return QA_STATUS_META[status].label
}

export function itemLimitLabel(item: QaTestItem): string {
  if (item.kind === 'visual') return '外观与功能'
  if (item.limit === undefined) return '按标准判定'
  const comparator = item.comparator === 'lte' ? '≤' : '≥'
  return `${comparator} ${item.limit}${item.unit ? ` ${item.unit}` : ''}`
}

export function itemValueLabel(item: QaTestItem): string {
  if (item.value === null) return '—'
  return `${item.value}${item.unit ? ` ${item.unit}` : ''}`
}

export function buildTestItems(type: QaEngineeringTestType, idPrefix = 'item', protocol?: QaEngineeringTestDraft['protocol']): QaTestItem[] {
  return testTypeDefinition(type, protocol).items.map((template: QaTestItemTemplate, index) => ({
    id: `${idPrefix}-${index + 1}`,
    name: template.name,
    clause: template.clause,
    kind: template.kind,
    unit: template.unit,
    limit: template.limit,
    comparator: template.comparator,
    value: null,
    result: null,
  }))
}

/**
 * 数值项按标准和限值自动判定；外观/功能项使用人工判定结果。
 * 未知或不完整的数据返回 null，界面不得把它显示成合格或不合格。
 */
export function evaluateItem(item: QaTestItem): QaItemResult | null {
  if (item.kind === 'visual') return item.result
  if (item.value === null || item.limit === undefined || !item.comparator) return null
  if (Number.isNaN(item.value)) return null
  const passed = item.comparator === 'gte' ? item.value >= item.limit : item.value <= item.limit
  return passed ? 'pass' : 'fail'
}

export function withMeasuredValue(item: QaTestItem, value: number | null): QaTestItem {
  if (item.kind !== 'numeric') return item
  const normalized = value === null || Number.isNaN(value) ? null : value
  const next = { ...item, value: normalized }
  return { ...next, result: evaluateItem(next) }
}

export function withVisualResult(item: QaTestItem, result: QaItemResult | null): QaTestItem {
  if (item.kind !== 'visual') return item
  const next = { ...item, result }
  return { ...next, result: evaluateItem(next) }
}

export function judgedItemCount(record: QaEngineeringTest): number {
  return record.items.filter(item => item.result !== null).length
}

export function itemsVerdict(items: readonly QaTestItem[]): QaEngineeringVerdict | null {
  if (!items.length) return null
  if (items.some(item => item.result === null)) return null
  return items.some(item => item.result === 'fail') ? 'fail' : 'pass'
}

export function recordVerdict(record: QaEngineeringTest): QaEngineeringVerdict | null {
  return itemsVerdict(record.items)
}

export function isTestComplete(record: QaEngineeringTest): boolean {
  return record.items.length > 0 && record.items.every(item => item.result !== null)
}

export function filterEngineeringTests(
  records: readonly QaEngineeringTest[],
  filters: QaEngineeringTestFilters,
  factoryId: FactoryContextId,
): QaEngineeringTest[] {
  const query = filters.query.trim().toLowerCase()
  return records
    .filter(record => factoryId === 'group' || record.sample.factoryId === factoryId)
    .filter((record) => {
      if (filters.status === 'all') return true
      if (filters.status === 'disabled') return Boolean(record.disabled)
      if (filters.status === 'active') {
        return !record.disabled && (record.status === 'pending' || record.status === 'testing')
      }
      return !record.disabled && record.status === filters.status
    })
    .filter(record => filters.type === 'all' || record.type === filters.type)
    .filter(record => !filters.types?.length || filters.types.includes(record.type))
    .filter(record => !filters.excludeDisabled || !record.disabled)
    .filter(record => !filters.stage || filters.stage === 'all' || record.stage === filters.stage)
    .filter(record => !filters.year || filters.year === 'all' || record.createdAt.startsWith(filters.year))
    .filter(record => {
      if (!query) return true
      return [
        record.id,
        record.requestNo,
        record.brand ?? '',
        record.sample.sku,
        record.sample.name,
        record.sample.customer,
        record.sample.batch,
        record.epReport?.documentName ?? record.documentName ?? '',
        record.standard,
      ].some(value => value.toLowerCase().includes(query))
    })
    .sort(compareTests)
}

function compareTests(a: QaEngineeringTest, b: QaEngineeringTest): number {
  if (Boolean(a.disabled) !== Boolean(b.disabled)) return a.disabled ? 1 : -1
  if (a.priority !== b.priority) return a.priority === 'urgent' ? -1 : 1
  if (a.status === 'archived' && b.status !== 'archived') return 1
  if (b.status === 'archived' && a.status !== 'archived') return -1
  return a.dueDate.localeCompare(b.dueDate) || a.id.localeCompare(b.id)
}

export interface QaEngineeringTestStats {
  inProgress: number
  awaitingReview: number
  overdue: number
  completedThisMonth: number
  archived: number
  disabled: number
  passRate: number | null
  stageMix: Array<{ stage: QaEngineeringTestStage; count: number }>
  typeMix: Array<{ type: QaEngineeringTestType; count: number }>
}

export function computeEngineeringTestStats(
  records: readonly QaEngineeringTest[],
  today: string,
): QaEngineeringTestStats {
  const active = records.filter(record => !record.disabled)
  const archived = active.filter(record => record.status === 'archived')
  const passed = archived.filter(record => record.verdict === 'pass').length
  const month = today.slice(0, 7)
  return {
    inProgress: active.filter(record => record.status === 'pending' || record.status === 'testing').length,
    awaitingReview: active.filter(record => record.status === 'review').length,
    overdue: active.filter(record => record.status !== 'archived' && record.dueDate < today).length,
    completedThisMonth: archived.filter(record => (record.archivedAt ?? '').slice(0, 7) === month).length,
    archived: archived.length,
    disabled: records.length - active.length,
    passRate: archived.length ? Math.round((passed / archived.length) * 100) : null,
    stageMix: QA_TEST_STAGES.map(stage => ({
      stage,
      count: active.filter(record => record.stage === stage).length,
    })),
    typeMix: QA_TEST_TYPES.map(definition => ({
      type: definition.id,
      count: active.filter(record => record.type === definition.id).length,
    })),
  }
}

export function shanghaiToday(now: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(now)
  const value = (type: string) => parts.find(part => part.type === type)?.value ?? ''
  return `${value('year')}-${value('month')}-${value('day')}`
}

export function shanghaiTimeStamp(now: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(now)
  const value = (type: string) => parts.find(part => part.type === type)?.value ?? ''
  return `${value('year')}-${value('month')}-${value('day')} ${value('hour')}:${value('minute')}`
}

export function addDays(date: string, days: number): string {
  const [year, month, day] = date.split('-').map(Number)
  const next = new Date(Date.UTC(year ?? 1970, (month ?? 1) - 1, (day ?? 1) + days, 12))
  return next.toISOString().slice(0, 10)
}

export function formatMonthDay(date: string): string {
  const [, month, day] = date.split('-')
  return `${month}-${day}`
}

export function dueDateLabel(dueDate: string, today: string): { text: string; overdue: boolean; dueToday: boolean } {
  if (dueDate < today) {
    const days = Math.max(1, Math.round((Date.parse(today) - Date.parse(dueDate)) / 86_400_000))
    return { text: `逾期 ${days} 天`, overdue: true, dueToday: false }
  }
  if (dueDate === today) return { text: '今天到期', overdue: false, dueToday: true }
  return { text: `${formatMonthDay(dueDate)} 到期`, overdue: false, dueToday: false }
}

function nextSequence(records: readonly QaEngineeringTest[], prefix: string): number {
  const used = records
    .map(record => record.id)
    .filter(id => id.startsWith(prefix))
    .map(id => Number(id.slice(prefix.length)))
    .filter(value => Number.isFinite(value))
  return (used.length ? Math.max(...used) : 0) + 1
}

function nextRequestNo(records: readonly QaEngineeringTest[], today: string): string {
  const month = `TR-${today.slice(2, 4)}${today.slice(5, 7)}`
  const used = records
    .map(record => record.requestNo)
    .filter(value => value.startsWith(month))
    .map(value => Number(value.slice(month.length + 1)))
    .filter(value => Number.isFinite(value))
  return `${month}-${String((used.length ? Math.max(...used) : 0) + 1).padStart(3, '0')}`
}

export function createEngineeringTest(
  draft: QaEngineeringTestDraft,
  records: readonly QaEngineeringTest[],
  factoryId: Exclude<FactoryContextId, 'group'>,
  today: string,
  actor = 'QA 工程测试员 · 演示',
  now: Date = new Date(),
): QaEngineeringTest {
  const datePrefix = `ET-${today.slice(2, 4)}${today.slice(5, 7)}${today.slice(8, 10)}`
  const sequence = nextSequence(records, `${datePrefix}-`)
  const id = `${datePrefix}-${String(sequence).padStart(3, '0')}`
  const definition = testTypeDefinition(draft.type, draft.protocol)
  return {
    id,
    requestNo: nextRequestNo(records, today),
    brand: draft.brand?.trim() || undefined,
    documentName: !draft.protocol && (draft.type === 'drop' || draft.type === 'aging') ? draft.documentName?.trim() || undefined : undefined,
    type: draft.type,
    stage: draft.stage,
    sample: {
      sku: draft.sku.trim(),
      name: draft.name.trim(),
      customer: draft.customer.trim(),
      batch: draft.batch.trim() || '待补批次',
      quantity: draft.quantity,
      source: draft.source,
      factoryId,
    },
    standard: definition.standard,
    method: definition.method,
    owner: actor,
    reviewer: '待指派',
    priority: draft.priority,
    dueDate: draft.dueDate,
    createdAt: today,
    status: 'pending',
    verdict: null,
    disabled: false,
    items: buildTestItems(draft.type, id, draft.protocol),
    attachments: [],
    timeline: [{
      id: `${id}-t1`,
      at: shanghaiTimeStamp(now),
      actor,
      action: '创建测试单',
      note: draft.note.trim() || undefined,
    }],
  }
}

export function nextReportNo(records: readonly QaEngineeringTest[], today: string): string {
  const prefix = `QAR-${today.replaceAll('-', '').slice(2)}`
  const used = records
    .map(record => record.reportNo ?? '')
    .filter(value => value.startsWith(prefix))
    .map(value => Number(value.slice(prefix.length + 1)))
    .filter(value => Number.isFinite(value))
  return `${prefix}-${String((used.length ? Math.max(...used) : 0) + 1).padStart(3, '0')}`
}

export function replaceTest(
  records: readonly QaEngineeringTest[],
  id: string,
  update: (record: QaEngineeringTest) => QaEngineeringTest,
): QaEngineeringTest[] {
  return records.map(record => (record.id === id ? update(record) : record))
}

export function appendTimeline(
  record: QaEngineeringTest,
  actor: string,
  action: string,
  note?: string,
  now: Date = new Date(),
): QaEngineeringTest {
  return {
    ...record,
    timeline: [...record.timeline, {
      id: `${record.id}-t${record.timeline.length + 1}-${record.timeline.length}`,
      at: shanghaiTimeStamp(now),
      actor,
      action,
      note,
    }],
  }
}
