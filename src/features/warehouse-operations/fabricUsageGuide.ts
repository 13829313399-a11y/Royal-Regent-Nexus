export const fabricGuideTitle = '布料仓使用教程'
export const fabricGuideIntro = '华康 C 仓管和仓库主管可按下面的步骤办理。先认实物、再找原单，结果不清楚时先查记录。'
export const fabricGuidePhotoNote = '章节配图取自 1440×900 模拟库，红框编号对应操作步骤。办理时请核对当前厂区、权限和实物。'

export const fabricGuideGroups = ['每天日常工作', '常见特殊情况', '月底对账与报表', '上线初始化'] as const
export const fabricGuideMarks = ['①', '②', '③', '④'] as const
export const fabricGuideWorkflow = {
  src: '/fabric-guide/warehouse/workflow.svg',
  width: 1320,
  height: 240,
  alt: '布料仓每天的工作顺序',
  labels: ['看工作看板', '导采购追货', '实收验货入库', '按卷发料 / 委外', '退料与冲销更正', '月底核账与客户库存'],
}

export type FabricGuideDestination = { label: string; path: string; query: Record<string, string> }
type StepNumber = 1 | 2 | 3 | 4

interface GuidePhoto {
  src: string
  width: 1440
  height: 900
  marks: { step: StepNumber; label: string }[]
  caption: string
}

interface GuideChapter {
  id: string
  number: string
  group: typeof fabricGuideGroups[number]
  title: string
  entry: string
  summary: string
  steps: string[]
  result: string
  reminders: string[]
  photos: GuidePhoto[]
  destinations: FabricGuideDestination[]
  table?: { title: string; headings: string[]; rows: string[][] }
}

function photo(file: string, ...targets: [StepNumber, string][]): GuidePhoto {
  const marks = targets.map(([step, label]) => ({ step, label }))
  return {
    src: '/fabric-guide/warehouse/' + file + '.svg',
    width: 1440, height: 900, marks,
    caption: marks.map(({ step, label }) => fabricGuideMarks[step - 1] + ' ' + label).join(' · '),
  }
}

function at(label: string, section: string, view: string, extra?: Record<string, string>): FabricGuideDestination {
  return { label, path: '/modules/pmc-warehouse/fabric-warehouse/' + section, query: { factory: 'huakang-c', view, ...extra } }
}

function handover(label: string, tab: 'documents' | 'scan'): FabricGuideDestination {
  return { label, path: '/modules/pmc-warehouse/material-handover', query: { factory: 'huakang-c', tab } }
}

export const fabricGuideChapters: GuideChapter[] = [
  {
    id: 'dashboard', number: '01', group: fabricGuideGroups[0], title: '每天先看工作看板', entry: '工作看板',
    summary: '开工先确认今天要跟哪张采购单、收哪批货、发哪笔料。',
    steps: [
      '看「采购追货」，先核对逾期、今日到期和待复期的采购明细。',
      '看「供应商送货待入库」，点对应送货单，核对货到了多少。',
      '看「领料申请」，打开原申请核对物料、用量和待发数量。',
      '看当前库存结存，按原单位核对。办完一笔回看板点「刷新」。',
    ],
    result: '待办状态已更新，尚未办完的单据留待继续跟进。',
    reminders: ['工作看板统计口径按来源分别计算。采购追货按明细计项，送货待入库按整单计张。同一批货可能同时入列，两项不能相加作为订单总数。'],
    photos: [photo('guide01', [1, '采购追货'], [2, '供应商送货待入库'], [3, '领料申请'], [4, '核对当前库存结存'])],
    destinations: [at('打开工作看板', 'overview', 'pending')],
  },
  {
    id: 'purchase', number: '02', group: fabricGuideGroups[0], title: '导入采购跟踪表与追货', entry: '收料入库 → 订单导入 / 待收料',
    summary: '先把采购来源核对进系统，再按待收状态跟货。',
    steps: [
      '在「订单导入」选采购跟踪表 XLSX，优先用推荐范围，检查未回、补数未回及移入已回的记录。',
      '点「读取并核对」，看新增、变化和阻断项，核对后再保存。',
      '打开「待收料」，用未齐料、采购报到货·待核对、复期已过或订单变更·未读跟货。',
      '从看板定位进来，可点「查看全部待收料」。误导入到最近导入记录撤销。',
    ],
    result: '待收料能查到本次导入的来源和状态，库存仍按实收记账。',
    reminders: ['导入采购表不增加库存。已有实收的导入批次不能撤销。', '采购接口尚未自动对接，按现有表格导入。'],
    photos: [
      photo('guide02', [1, '文件和导入范围'], [2, '读取并核对']),
      photo('guide02b', [3, '待收料状态胶囊']),
      photo('guide02c', [4, '最近导入记录']),
    ],
    destinations: [at('打开订单导入', 'receipts', 'import-review'), at('打开待收料', 'receipts', 'pending')],
  },
  {
    id: 'receiving', number: '03', group: fabricGuideGroups[0], title: '采购收料入库（单笔 / 批量 / 无单先收）', entry: '收料入库 → 待收料',
    summary: '每笔只记本次点到的货。能找到采购单就从原明细登记。',
    steps: [
      '按物料汇总点「查看采购明细」做单笔，或切「按采购明细」勾选多行做批量入库。',
      '填本次实点，分别登记破损、拒收和其他不可用量，从实点中扣除。',
      '选启用的正式仓位。布料每项填缸号，卷号选填，辅料和线不填缸卷号。',
      '暂时没有采购单时点「无单手动入库」，之后到「入库记录」补关联。',
    ],
    result: '入库记录能查到实收和分仓。补关联后，采购来源客名会同步到批次。',
    reminders: ['日常收料不手填客名。客名跟采购来源，空白显示「未注明客户」。', '手工入库按实点合计记送货量，纸单短少写备注。已实点但全部不可用时，保存为零入库差异。', '单笔或批量提示来源冲突时先点「刷新最新来源」，核对最新待收量、仓位与保留的缸卷明细，再保存。'],
    photos: [
      photo('guide03', [1, '按采购明细、批量或单笔登记']),
      photo('guide03b', [2, '实点和不可用量'], [3, '仓位与缸卷号']),
      photo('guide03c', [4, '无单手动入库']),
    ],
    destinations: [at('打开待收料', 'receipts', 'pending'), at('打开入库记录', 'receipts', 'history')],
  },
  {
    id: 'handover', number: '04', group: fabricGuideGroups[0], title: '送货单入库与扫码收料', entry: '收料入库 → 待收料 → 送货单入库 / 扫码入库',
    summary: '先定位送货单，再按实物逐行收货。',
    steps: [
      '点「送货单入库」打开供应商已确认的单据，或点「扫码入库」扫交接二维码。',
      '勾选本次实际到仓行，逐行写实际数量、仓位和适用的缸卷号。',
      '选对应采购明细。归属不清时选「采购待核对」并写原因，之后到入库记录补关联。',
      '纸质送货单可在单据管理上传。核对原件和明细后，按页面提示确认并打印原单。',
    ],
    result: '交接单显示本次实收，没收到的数量仍留在原单。',
    reminders: ['列表与扫码办理用的是同一张单。同一批货只登记一次。', '供应商专用链接不显示终端客户。'],
    photos: [
      photo('guide04', [1, '送货单与扫码入口']),
      photo('guide04b', [2, '实物收料明细'], [3, '采购明细与采购待核对']),
      photo('guide04c', [4, '纸质原单上传']),
    ],
    destinations: [handover('打开送货单入库', 'documents'), handover('打开扫码入库', 'scan')],
  },
  {
    id: 'stock', number: '05', group: fabricGuideGroups[0], title: '库存台账查库存、按卷发料与调仓', entry: '库存管理 → 库存台账 / 领料申请',
    summary: '先找实际的卷、缸和仓位，有领料申请就沿原申请分批发。',
    steps: [
      '在「库存台账」按物料、仓位或缸卷找批次，核对结余和客名。按客户筛选用「客户库存汇总」。',
      '裁床领料在「领料申请」找原单，选实际卷缸发料。同订单多张申请用「同订单配套发料」。',
      '无系统申请时，从「库存台账」行内出库，或勾选批次批量出库。',
      '移位从原批次点「调仓」，核对目标仓位和数量。',
    ],
    result: '发料后待发量已更新。调仓前后全仓总量一致。',
    reminders: ['裁床发料可填仓管纸单号，留空沿用申请来源号。配套会优先推荐同缸，按实物确认。', '调仓保留原批次客户、单价与质量限制。'],
    photos: [
      photo('guide05', [1, '库存批次、客名和仓位']),
      photo('guide05b', [2, '领料申请与同订单配套发料']),
      photo('guide05c', [3, '出库与批量选择'], [4, '原批次调仓']),
    ],
    destinations: [at('打开库存台账', 'inventory', 'stock'), at('打开领料申请', 'inventory', 'pending-issues')],
  },
  {
    id: 'subcontract', number: '06', group: fabricGuideGroups[0], title: '委外加工（捆条与贴合）', entry: '库存管理 → 委外加工',
    summary: '加工货先回布料仓点收，再按原委外单或裁床申请发料。',
    steps: [
      '点「新建委外单」，选加工厂、捆条或贴合工艺，登记应回产物。',
      '从原委外单选料并实发。货到后登记送达，点清实际数量才入仓。',
      '看三点轴和原单，分清厂欠、待点收、累计实收和仓内可领，再按部门纸单或裁床原申请发。',
      '需要追料、退回原料、退厂返工或手动结单时回原单。已收齐和已结单可收起。',
    ],
    result: '产物各自按原单位核对，仓内可领对得上已点收批次。',
    reminders: ['电绣、丝印待工程指定加工厂后开放。买回已贴合的料走采购收料。', '手动结单之前先点清已经到货的数量，少回填原因。'],
    photos: [
      photo('guide06', [1, '新建委外单']),
      photo('guide06b', [2, '原单的实发、送达与点收'], [3, '产物进度与仓内可领'], [4, '原单跟进与结单']),
    ],
    destinations: [at('打开委外加工', 'inventory', 'subcontract'), at('打开加工厂资料', 'master', 'processors')],
  },
  {
    id: 'returns', number: '07', group: fabricGuideGroups[1], title: '车间退料与退给供应商（含免费补回）', entry: '库存管理 → 收发记录',
    summary: '先分清是谁退给谁，再从库存凭证找到原单。',
    steps: [
      '车间退料筛「出库」，从原发料单点「退料」，按本次实物分批退。',
      '退供应商筛「入库」，在原入库行点「退给供应商」，核对批次与可退量。',
      '按实际选「供应商责任 · 需免费补回」（默认）或「退货不补 · 直接扣减对账」。',
      '需免费补回时，在原退料行点「登记补回」，分批登记实收和新批次。',
    ],
    result: '车间退料、退供应商和免费补回各有记录，剩余可退或待补数量可查。',
    reminders: ['车间退料不能超过原单可退量，沿用原批次客户与单价。', '免费补回进入新批次，沿用原批次客户、原入库单价、币种及估价依据。按原退料行核对待补数量，采购已收与应付不重复增加。两种退供应商方式都不回增采购待收。需要付费重买时走采购补数。'],
    photos: [
      photo('guide07', [1, '出库记录的退料入口']),
      photo('guide07b', [2, '原入库行的供应商退料'], [3, '退货处理方式']),
      photo('guide07c', [4, '原退料行登记补回']),
    ],
    destinations: [at('打开收发记录', 'inventory', 'movements')],
  },
  {
    id: 'corrections', number: '08', group: fabricGuideGroups[1], title: '录错冲销、标识更正与受限库存', entry: '收料入库 → 入库记录 / 库存管理 → 收发记录 / 异常处理',
    summary: '数量或仓位录错走冲销，标签或客名录错走标识更正。',
    steps: [
      '录错入库到「入库记录」找原收料单，录错出库到「收发记录」找原发料单。主管核对原单、写原因再冲销。',
      '改标识从原入库或库存批次进入，可更正入库单号、未冲销布料缸卷、备注或客户归属。',
      '从「异常处理 → 受限库存」看历史暂停或不合格批次，按实物调仓后仍保留原限制。',
    ],
    result: '原单和更正原因都能追查，库存及关联进度按实际更正结果显示。',
    reminders: ['冲销和标识更正需要更正权限，原单已有后续业务时不能直接冲销。', '标识更正不改数量和金额，送货单和扫码原单号固定。', '质检由 QC 负责。'],
    photos: [
      photo('guide08', [1, '原入库单与冲销']),
      photo('guide08b', [2, '入库标识更正']),
      photo('guide08c', [3, '受限库存']),
    ],
    destinations: [at('打开入库记录', 'receipts', 'history'), at('打开收发记录', 'inventory', 'movements'), at('打开受限库存', 'exceptions', 'holds')],
  },
  {
    id: 'counts', number: '09', group: fabricGuideGroups[1], title: '库存盘点与提交报错 / 超时防重', entry: '库存管理 → 库存盘点 / 操作日志',
    summary: '每次只盘选中的批次，结果不明先核对再处理。',
    steps: [
      '在「库存盘点」勾选实物批次，填实盘量。实物为零要填 0，有盈亏写原因。',
      '先保存实盘草稿。主管复核差异和日期后点「确认盘点并入账」。',
      '系统提示所选批次已变动时，点「更新账面并重盘」。其他批次正常收发。',
      '报错或超时先查「操作日志」「入库记录」或「收发记录」，确认原提交状态后再处理。',
    ],
    result: '盘点状态显示已入账，差异可追查。保存结果不明的单据已查原单。',
    reminders: ['普通刷新不会重置实盘。选中批次出库再冲销也要更新账面并重盘。', '跨日补录按实物业务日记账。盘点当日在当天仍可顺序办理收发。从次日起，该批次不能补到已确认盘点日或更早日期。盘点次日及以后仍需逐日检查库存和原单额度。', '如果表单提示保留原提交内容，按页面提示核对或用原内容重试，别另开一单。'],
    photos: [
      photo('guide09', [1, '所选批次和实盘量'], [2, '保存草稿与确认入账'], [3, '更新账面并重盘']),
      photo('guide09b', [4, '操作日志检索']),
    ],
    destinations: [at('打开库存盘点', 'inventory', 'stocktake'), at('打开操作日志', 'activity', 'all')],
  },
  {
    id: 'monthly', number: '10', group: fabricGuideGroups[2], title: '订单汇总、月度数量对账与客户库存汇总', entry: '库存管理 → 订单收发汇总 / 月结对账',
    summary: '按原单、业务月份和原单位核数量，再按客户核对结存。',
    steps: [
      '在「订单收发汇总」按采购单查全周期的进出、调整和结余。',
      '到「月结对账」分别看收发数量汇总、供应商收料对账和领用方发料对账。',
      '到「客户库存汇总」，选实时或指定业务日，查看各客户数量和按原入库单据价计算的估值。',
      '按筛选范围导出 Excel。月报按数值明细核量，客户汇总用表内公式核数量和估值。',
    ],
    result: '原单、月报和导出能按原单位逐项对上，待核价或待换算的库存单列。',
    reminders: ['月度数量合并手动和扫码，车间退料扣减净发料，期初和盘点不算本月收发。不同单位不相加。', '客户空白归「未注明客户」，来源明确写「共用」的才归「共用」。', '免费补回按原批次估值，缺少原价的数量列待核价，明确零价按零金额列示。正式月结锁账和财务计价尚未开放。导出表用于核对，付款由财务按正式凭证办理。'],
    table: {
      title: '角色分工对比',
      headings: ['谁来办', '月底核对什么'],
      rows: [
        ['仓管', '按实物和原凭证查收发，核对供应商收料、领用方实发和退料。'],
        ['主管', '复核差异、冲销及盘点依据，检查报表里的待核价和待换算。'],
        ['采购与裁床', '采购核来源单和送货归属，裁床核原申请、签收及退料。'],
      ],
    },
    photos: [
      photo('guide10', [1, '订单收发汇总及筛选']),
      photo('guide10b', [2, '月度数量对账页签']),
      photo('guide10c', [3, '客户与截止日筛选'], [4, '导出 Excel']),
    ],
    destinations: [at('打开订单收发汇总', 'inventory', 'order-summary'), at('打开收发数量汇总', 'closing', 'monthly'), at('打开客户库存汇总', 'closing', 'customer-inventory')],
  },
  {
    id: 'master', number: '11', group: fabricGuideGroups[3], title: '基础资料维护与启用', entry: '基础资料 → 仓库与仓位 / 物料资料 / 计量单位 / 供应商资料 / 加工厂',
    summary: '先把收料会用到的仓位、物料和单位建对，再开始办理。',
    steps: [
      '从「仓库与仓位」建正式仓位并启用，核对所属仓库和物料分区。',
      '到「物料资料」核对从采购归集的待确认物料，补齐分类和原单位后启用。',
      '到「计量单位」维护现用单位。需要换算时保存有依据的换算信息。',
      '到「供应商资料」维护供应商固定编号，到「加工厂」维护厂名和适用委外工艺。',
    ],
    result: '新收料能选到已启用的仓位和正确物料，旧凭证仍能查到原记录。',
    reminders: ['没有正式仓位不能入库。停用仓位只能发走或调走，改名不会移动实物。', '换算资料仅作依据，系统目前不会自动换算库存。'],
    photos: [
      photo('guide11', [1, '仓位维护与启用']),
      photo('guide11b', [2, '待确认物料']),
      photo('guide11c', [3, '计量单位'], [4, '供应商资料与加工厂页签']),
    ],
    destinations: [at('打开仓库与仓位', 'master', 'locations'), at('打开物料资料', 'master', 'items')],
  },
  {
    id: 'opening', number: '12', group: fabricGuideGroups[3], title: '期初库存导入与历史旧单衔接', entry: '库存管理 → 期初库存 / 收料入库 → 订单导入',
    summary: '还在仓的实物和没到货的旧采购单分开处理。',
    steps: [
      '切换日先盘实物。有更正权限的人下载期初模板，按原单位填实存量、正式仓位和缸卷号。',
      '有明确客名可以填，空白归「未注明客户」。填好截止日和来源清单，预览无冲突再导入。',
      '未到货旧采购单走「订单导入」，导入后到「待收料」继续跟货。',
    ],
    result: '存量只记一次，未到货旧单保留在待收料里。',
    reminders: ['原采购表的已回数量是历史参考，不增加库存。已盘进期初的实物不要再补记一笔收料。'],
    photos: [
      photo('guide12', [1, '下载期初模板'], [2, '截止日、清单与预览核对']),
      photo('guide12b', [3, '旧采购单走订单导入']),
    ],
    destinations: [at('打开期初库存', 'inventory', 'opening'), at('打开订单导入', 'receipts', 'import-review')],
  },
]

export const fabricGuideChecklistTitle = '每天收尾，再检查这五件事'
export const fabricGuideChecklistNote = '勾选仅用于本次阅读自查，不会修改业务记录。'
export const fabricGuideChecklist = [
  '看板刷新过，没收完、没发完的事项还在对应原单。',
  '今天实收的数量、缸卷和仓位都与实物一致。',
  '裁床发料、委外回仓和退料都能找到原凭证。',
  '待补采购和结果不明的提交已经查单，没有重复记账。',
  '有差异或受限库存，已按原单留痕并交对应岗位跟进。',
]
