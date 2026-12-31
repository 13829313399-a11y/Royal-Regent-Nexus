import type { ProductionFactoryContextId } from '@/data/enterpriseMock'
import {
  QA_TEST_STAGES,
  addDays,
  buildTestItems,
  itemsVerdict,
  shanghaiToday,
  testTypeDefinition,
  withMeasuredValue,
  withVisualResult,
} from './catalog'
import type {
  QaEngineeringTest,
  QaEngineeringTestStage,
  QaEngineeringTestStatus,
  QaEngineeringTestType,
  QaTestItem,
} from './types'

interface DemoSeed {
  key: string
  type: QaEngineeringTestType
  factory: ProductionFactoryContextId
  status: QaEngineeringTestStatus
  createdOffset: number
  dueOffset: number
  sku: string
  name: string
  customer: string
  batch: string
  quantity: number
  source: string
  owner: string
  reviewer: string
  priority: 'normal' | 'urgent'
  fill: 'none' | 'partial' | 'all'
  failItem?: number
  stage?: QaEngineeringTestStage
  returnReason?: string
  note?: string
  disabled?: boolean
}

const OWNER_CHEN = 'QA 工程测试员 · 陈'
const OWNER_LI = 'QA 工程测试员 · 李'
const OWNER_ZHOU = 'QA 工程测试员 · 周'
const REVIEWER_LIN = 'QA 主管 · 林'
const REVIEWER_HE = 'QA 经理 · 何'

const SEEDS: readonly DemoSeed[] = [
  // 华康 A
  { key: 'a1', type: 'drop', factory: 'huakang-a', status: 'pending', createdOffset: -2, dueOffset: -1, sku: 'RC-1168', name: '1:16 遥控越野车', customer: 'ZURU', batch: 'B2609-04', quantity: 5, source: '工程送测', owner: OWNER_CHEN, reviewer: REVIEWER_LIN, priority: 'urgent', fill: 'none', note: '新模首办，需在走货前完成 6 面跌落' },
  { key: 'a2', type: 'drop', factory: 'huakang-a', status: 'pending', createdOffset: -1, dueOffset: 1, sku: 'RC-2044', name: '遥控攀爬车', customer: 'ZURU', batch: 'B2611-07', quantity: 3, source: '业务送测', owner: OWNER_CHEN, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'none' },
  { key: 'a3', type: 'tensile', factory: 'huakang-a', status: 'testing', createdOffset: -4, dueOffset: -2, sku: 'PL-3021', name: '毛绒熊 30cm', customer: 'WMC', batch: 'B2611-01', quantity: 5, source: '客诉复测', owner: OWNER_LI, reviewer: REVIEWER_LIN, priority: 'urgent', fill: 'partial', note: '客户投诉眼睛拉力不足，复测同批 5 件' },
  { key: 'a4', type: 'drop', factory: 'huakang-a', status: 'testing', createdOffset: -6, dueOffset: 1, sku: 'RC-1168', name: '1:16 遥控越野车', customer: 'ZURU', batch: 'B2609-04', quantity: 5, source: '工程送测', owner: OWNER_CHEN, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'all', returnReason: '第 3 次跌落后前壳卡扣松动，请补充 5 件复测并附功能视频。' },
  { key: 'a5', type: 'transport', factory: 'huakang-a', status: 'review', createdOffset: -5, dueOffset: 3, sku: 'BK-1204', name: '积木套装 120pcs', customer: 'ZURU', batch: 'B2611-03', quantity: 2, source: '业务送测', owner: OWNER_ZHOU, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'all' },
  { key: 'a6', type: 'torque', factory: 'huakang-a', status: 'archived', createdOffset: -12, dueOffset: -5, sku: 'DC-5508', name: '合金车模 5 件套', customer: 'WMU', batch: 'B2610-12', quantity: 5, source: '内部抽测', owner: OWNER_LI, reviewer: REVIEWER_HE, priority: 'normal', fill: 'all' },
  { key: 'a7', type: 'aging', factory: 'huakang-a', status: 'archived', createdOffset: -10, dueOffset: -3, sku: 'BB-7710', name: '泡泡枪', customer: 'WMC', batch: 'B2610-08', quantity: 3, source: '工程送测', owner: OWNER_ZHOU, reviewer: REVIEWER_HE, priority: 'normal', fill: 'all', failItem: 0 },

  // 华康 B
  { key: 'b1', type: 'tensile', factory: 'huakang-b', status: 'pending', createdOffset: -1, dueOffset: 2, sku: 'PL-2518', name: '毛绒兔 25cm', customer: 'WMC', batch: 'B2610-09', quantity: 5, source: '业务送测', owner: OWNER_LI, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'none' },
  { key: 'b2', type: 'torque', factory: 'huakang-b', status: 'testing', createdOffset: -2, dueOffset: 1, sku: 'AS-3310', name: '拼装恐龙', customer: 'WMU', batch: 'B2611-02', quantity: 4, source: '工程送测', owner: OWNER_CHEN, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'partial' },
  { key: 'b3', type: 'transport', factory: 'huakang-b', status: 'review', createdOffset: -4, dueOffset: 2, sku: 'BB-8802', name: '电动泡泡机', customer: 'ZURU', batch: 'B2611-06', quantity: 2, source: '业务送测', owner: OWNER_ZHOU, reviewer: REVIEWER_LIN, priority: 'urgent', fill: 'all' },
  { key: 'b4', type: 'salt-spray', factory: 'huakang-b', status: 'archived', createdOffset: -14, dueOffset: -4, sku: 'MW-6603', name: '金属回力车', customer: 'WMU', batch: 'B2611-04', quantity: 6, source: '内部抽测', owner: OWNER_LI, reviewer: REVIEWER_HE, priority: 'normal', fill: 'all' },

  // 华康 C
  { key: 'c1', type: 'aging', factory: 'huakang-c', status: 'testing', createdOffset: -3, dueOffset: -1, sku: 'BT-4401', name: '沙滩玩具套装', customer: 'WMC', batch: 'B2610-11', quantity: 3, source: '工程送测', owner: OWNER_ZHOU, reviewer: REVIEWER_LIN, priority: 'urgent', fill: 'partial' },
  { key: 'c2', type: 'salt-spray', factory: 'huakang-c', status: 'review', createdOffset: -5, dueOffset: 4, sku: 'RB-9902', name: '遥控船', customer: 'ZURU', batch: 'B2610-03', quantity: 4, source: '业务送测', owner: OWNER_CHEN, reviewer: REVIEWER_HE, priority: 'normal', fill: 'all' },
  { key: 'c3', type: 'drop', factory: 'huakang-c', status: 'archived', createdOffset: -16, dueOffset: -6, sku: 'VN-3308', name: '搪胶公仔', customer: 'WMC', batch: 'B2610-01', quantity: 5, source: '客诉复测', owner: OWNER_LI, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'all', failItem: 2 },

  // 华康 D
  { key: 'd1', type: 'transport', factory: 'huakang-d', status: 'pending', createdOffset: -3, dueOffset: -2, sku: 'KT-7701', name: '厨房玩具套装', customer: 'WMU', batch: 'B2610-06', quantity: 2, source: '业务送测', owner: OWNER_ZHOU, reviewer: REVIEWER_LIN, priority: 'urgent', fill: 'none' },
  { key: 'd2', type: 'tensile', factory: 'huakang-d', status: 'archived', createdOffset: -18, dueOffset: -7, sku: 'RB-2206', name: '婴儿摇铃', customer: 'WMU', batch: 'B2611-05', quantity: 8, source: '内部抽测', owner: OWNER_LI, reviewer: REVIEWER_HE, priority: 'normal', fill: 'all' },

  // 华登
  { key: 'h1', type: 'drop', factory: 'huadeng', status: 'pending', createdOffset: 0, dueOffset: 3, sku: 'DR-5501', name: '遥控无人机', customer: 'WMC', batch: 'B2610-10', quantity: 3, source: '工程送测', owner: OWNER_CHEN, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'none' },
  { key: 'h2', type: 'tensile', factory: 'huadeng', status: 'testing', createdOffset: -2, dueOffset: 0, sku: 'BP-2209', name: '卡通背包', customer: 'WMU', batch: 'B2611-10', quantity: 4, source: '客诉复测', owner: OWNER_LI, reviewer: REVIEWER_LIN, priority: 'urgent', fill: 'partial' },
  { key: 'h3', type: 'aging', factory: 'huadeng', status: 'review', createdOffset: -6, dueOffset: 1, sku: 'TG-8806', name: '声光玩具枪', customer: 'ZURU', batch: 'B2610-05', quantity: 3, source: '业务送测', owner: OWNER_ZHOU, reviewer: REVIEWER_HE, priority: 'normal', fill: 'all' },
  { key: 'h4', type: 'transport', factory: 'huadeng', status: 'archived', createdOffset: -11, dueOffset: -2, sku: 'BT-4412', name: '沙滩桶', customer: 'WMC', batch: 'B2611-11', quantity: 2, source: '内部抽测', owner: OWNER_CHEN, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'all' },

  // 华兴
  { key: 'x1', type: 'salt-spray', factory: 'huaxing', status: 'testing', createdOffset: -1, dueOffset: 2, sku: 'MW-6603', name: '金属回力车', customer: 'WMU', batch: 'B2611-04', quantity: 6, source: '工程送测', owner: OWNER_ZHOU, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'partial' },
  { key: 'x2', type: 'transport', factory: 'huaxing', status: 'review', createdOffset: -7, dueOffset: 5, sku: 'PZ-1207', name: '木质拼图', customer: 'WMU', batch: 'B2610-02', quantity: 2, source: '业务送测', owner: OWNER_LI, reviewer: REVIEWER_HE, priority: 'normal', fill: 'all' },
  { key: 'x3', type: 'torque', factory: 'huaxing', status: 'archived', createdOffset: -15, dueOffset: -1, sku: 'TR-6604', name: '电动火车', customer: 'ZURU', batch: 'B2611-12', quantity: 5, source: '内部抽测', owner: OWNER_CHEN, reviewer: REVIEWER_LIN, priority: 'urgent', fill: 'all' },
  { key: 'x4', type: 'salt-spray', factory: 'huaxing', status: 'archived', createdOffset: -22, dueOffset: -9, sku: 'MW-6603', name: '金属回力车', customer: 'WMU', batch: 'B2611-04', quantity: 6, source: '内部抽测', owner: OWNER_ZHOU, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'all', disabled: true, note: '客户标准已废止，保留历史记录并停用' },

  // 历史年度（用于按年筛选）
  { key: 'old1', type: 'drop', factory: 'huakang-a', status: 'archived', createdOffset: -420, dueOffset: -400, sku: 'PL-1908', name: '毛绒熊 25cm（旧款）', customer: 'WMC', batch: 'B2509-02', quantity: 5, source: '业务送测', owner: OWNER_LI, reviewer: REVIEWER_HE, priority: 'normal', fill: 'all', stage: 'PP' },
  { key: 'old2', type: 'tensile', factory: 'huaxing', status: 'archived', createdOffset: -500, dueOffset: -480, sku: 'RC-1801', name: '遥控车旧款', customer: 'ZURU', batch: 'B2507-05', quantity: 3, source: '客诉复测', owner: OWNER_CHEN, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'all', failItem: 1, stage: 'EP' },
  { key: 'paper', type: 'aging', factory: 'huaxing', status: 'archived', createdOffset: -2, dueOffset: -1, sku: 'WP-2601', name: '水溶模胶纸', customer: '内部', batch: 'B2611-20', quantity: 3, source: '工程送测', owner: OWNER_ZHOU, reviewer: REVIEWER_LIN, priority: 'normal', fill: 'all', stage: 'EP', note: '水溶模胶纸老化/跌落专项报告' },
]

function fillItems(
  type: QaEngineeringTestType,
  id: string,
  fill: DemoSeed['fill'],
  failItem?: number,
): QaTestItem[] {
  const items = buildTestItems(type, id)
  if (fill === 'none') return items
  const limit = Math.min(items.length, fill === 'partial' ? 2 : items.length)
  return items.map((item, index) => {
    if (index >= limit) return item
    const shouldFail = failItem === index
    if (item.kind === 'numeric') {
      const base = item.limit ?? 1
      const value = item.comparator === 'lte'
        ? Number((base * (shouldFail ? 1.6 : 0.6)).toFixed(2))
        : Number((base * (shouldFail ? 0.86 : 1.06)).toFixed(2))
      return withMeasuredValue(item, value)
    }
    return withVisualResult(item, shouldFail ? 'fail' : 'pass')
  })
}

function attachmentNames(type: QaEngineeringTestType, status: QaEngineeringTestStatus) {
  const name = testTypeDefinition(type).shortName
  if (status === 'pending') return []
  const base = [
    { name: `${name}前外观.jpg`, kind: 'photo' as const, meta: '1.6 MB · JPG' },
    { name: `${name}原始记录.pdf`, kind: 'document' as const, meta: '482 KB · PDF' },
  ]
  if (status === 'testing') return base.slice(0, 1)
  return [...base, { name: `${name}设备曲线.csv`, kind: 'log' as const, meta: '36 KB · CSV' }]
}

function archiveOffset(today: string, dueOffset: number): string {
  const offset = Math.min(dueOffset + 1, 0)
  return addDays(today, offset)
}

/** 明确标注的演示数据；不得当作正式业务记录或导入来源。 */
export function createDemoEngineeringTests(today: string = shanghaiToday()): QaEngineeringTest[] {
  const sequenceByDate = new Map<string, number>()
  return SEEDS.map((seed, index) => {
    const stage = seed.stage ?? QA_TEST_STAGES[index % QA_TEST_STAGES.length]!
    const createdAt = addDays(today, seed.createdOffset)
    const dateKey = createdAt.replaceAll('-', '').slice(2)
    const sequence = (sequenceByDate.get(dateKey) ?? 0) + 1
    sequenceByDate.set(dateKey, sequence)
    const id = `ET-${dateKey}-${String(sequence).padStart(3, '0')}`
    const definition = testTypeDefinition(seed.type)
    const dueDate = addDays(today, seed.dueOffset)
    const items = fillItems(seed.type, id, seed.fill, seed.failItem)
    const shouldArchive = seed.status === 'archived'
    const archivedAt = shouldArchive ? archiveOffset(today, seed.dueOffset) : undefined
    const verdict = seed.status === 'review' || shouldArchive ? itemsVerdict(items) : null
    const timeline: QaEngineeringTest['timeline'] = [{
      id: `${id}-t1`,
      at: `${createdAt} 09:20`,
      actor: seed.owner,
      action: '创建测试单',
      note: seed.note,
    }]
    if (seed.fill !== 'none') {
      timeline.push({
        id: `${id}-t2`,
        at: `${addDays(createdAt, 1)} 10:05`,
        actor: seed.owner,
        action: '开始测试并录入首轮实测',
      })
    }
    if (seed.status === 'review' || shouldArchive) {
      timeline.push({
        id: `${id}-t3`,
        at: `${addDays(createdAt, 2)} 16:40`,
        actor: seed.owner,
        action: '提交审核',
      })
    }
    if (shouldArchive) {
      timeline.push({
        id: `${id}-t4`,
        at: `${archivedAt} 11:15`,
        actor: seed.reviewer,
        action: '审核通过，报告归档',
        note: verdict === 'fail' ? '判定不合格，已通知工程与业务复判' : '尺寸、功能与外观符合送测要求',
      })
    }
    if (seed.returnReason) {
      timeline.push({
        id: `${id}-t5`,
        at: `${addDays(createdAt, 3)} 14:30`,
        actor: seed.reviewer,
        action: '审核退回',
        note: seed.returnReason,
      })
    }
    return {
      id,
      requestNo: `TR-${createdAt.slice(2, 4)}${createdAt.slice(5, 7)}-${String(sequence).padStart(3, '0')}`,
      type: seed.type,
      stage,
      sample: {
        sku: seed.sku,
        name: seed.name,
        customer: seed.customer,
        batch: seed.batch,
        quantity: seed.quantity,
        source: seed.source,
        factoryId: seed.factory,
      },
      standard: definition.standard,
      method: definition.method,
      owner: seed.owner,
      reviewer: seed.reviewer,
      priority: seed.priority,
      dueDate,
      createdAt,
      archivedAt,
      status: seed.status,
      verdict,
      disabled: seed.disabled ?? false,
      reportNo: shouldArchive ? `QAR-${createdAt.replaceAll('-', '').slice(2)}-${String(sequence).padStart(3, '0')}` : undefined,
      returnReason: seed.returnReason,
      items,
      attachments: attachmentNames(seed.type, seed.status),
      timeline,
    }
  })
}
