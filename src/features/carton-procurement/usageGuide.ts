export type CartonGuideDestination =
  | 'dashboard' | 'master-data' | 'opening-inventory' | 'orders' | 'carton-marks' | 'weekly-check'
  | 'receipts' | 'receipt-history' | 'supplier-receiving' | 'inventory' | 'inventory-movements'
  | 'closing' | 'audit' | 'feedback'

export const cartonWarehouseGuideGroups = ['每天日常工作', '常见特殊情况', '月底月结专章', '上线初始化'] as const
export type CartonWarehouseGuideGroup = typeof cartonWarehouseGuideGroups[number]
type LegacyGuideGroup = '首次启用' | '每天工作' | '需要时处理'

export interface CartonGuideImage {
  src: string
  alt: string
  caption: string
  width?: number
  height?: number
}

export interface CartonGuideSection<Destination extends string = CartonGuideDestination, Group extends string = LegacyGuideGroup> {
  id: string
  number: string
  group: Group
  title: string
  summary: string
  entry: string
  destination: Destination
  actionLabel: string
  steps: string[]
  result: string
  reminders: string[]
  image?: CartonGuideImage
  images?: CartonGuideImage[]
  table?: { columns: string[]; rows: string[][] }
}

export const cartonWarehouseWorkflow = {
  src: '/carton-guide/warehouse/workflow.svg',
  alt: '仓库日常顺序 看待办 → 核排期 → 新建或发送订单 → 核实到货入库 → 登记实发出库 → 核对月结',
  caption: '有排期、有到货或有领用时，再办理对应步骤。',
  width: 1080,
  height: 194,
}

function photo(file: string, caption: string): CartonGuideImage {
  return { src: `/carton-guide/warehouse/${file}.svg`, alt: caption, caption, width: 1440, height: 900 }
}

type WarehouseGuideSection = CartonGuideSection<CartonGuideDestination, CartonWarehouseGuideGroup>

export const cartonGuideSections: WarehouseGuideSection[] = [
  {
    id: 'dashboard', number: '01', group: '每天日常工作', title: '每天先看工作看板',
    summary: '上班先看本厂今天要收货、跟单和核排期的事项。',
    entry: '工作看板', destination: 'dashboard', actionLabel: '打开工作看板',
    steps: ['看页顶「当前厂区」，确认是今天办理的厂。', '先查「供应商送货待核实」和「供应商变更通知」，跟进承诺交期与改单确认，再看「待跟进订单」和「业务排期提醒」。', '从事项找到原单办完，回看板点「刷新」，确认状态已更新。'],
    reminders: ['客户筛选影响排期和订单，供应商待办按当前厂区汇总。'],
    result: '每条待办都知道该找哪张原单和接下来怎么处理。',
    images: [photo('guide01', '① 当前厂区 · ② 今日待办 · ③ 刷新看板')],
  },
  {
    id: 'schedule', number: '02', group: '每天日常工作', title: '排期核对与下单',
    summary: '先查排期有没有对应订单，再按实际需求下单。',
    entry: '订单管理 → 排期核对与交期提醒 → 排期核对', destination: 'weekly-check', actionLabel: '打开排期核对',
    steps: ['在「全厂当前有效排期汇总」看最新排期，核对客户、合同、货号、交期和关联订单。「核对历史」保留原行和查货提醒。从历史或提醒点「查看当前排期」，可回到汇总办理。', '已有订单点「查看原单」。有「发给供应商」时，核对待发送的原单再确认。确需新下单才点「去下单」。', '同客户、同货号有多条时，勾选后点「同货号批量下单」。也可以从行内选择同货号排期。', '核对带出的基础资料、计划交期和逐单数量。平卡按箱配套时选对应纸箱、填每箱用量，核对后创建。'],
    reminders: [
      '显示「全量排期缺行」时，先找业务核实。确需采购，点右上角「补导排期」，选对客户和包含该行的最新排期文件，确认导入。',
      '批量箱重默认收起，已有净重或毛重时自动展开。',
      '改动后自动保存本机草稿。同一账号在同一厂区可继续上次草稿。',
    ],
    result: '每条新排期都有一张对应的待发送订单。',
    images: [photo('guide02-a', '排期原单与同货号批量下单'), photo('guide02-b', '④ 批量表单核对交期和纸品')],
  },
  {
    id: 'purchase', number: '03', group: '每天日常工作', title: '手工新建订单并发给供应商',
    summary: '有新需求时手工建单，核对后发送给供应商。',
    entry: '订单管理 → 订单台账 → 新建订单', destination: 'orders', actionLabel: '打开订单台账',
    steps: ['在台账点「新建订单」，选择正单、样板或杂单，保存前可切换。', '填合同、交期和纸品。核对自动带出的计数单位，每箱净重、毛重按需选填，再保存。', '回台账点「发给供应商」，或勾选后批量发送。按需从「采购单」下载正单采购单。'],
    reminders: ['箱类默认「个」，卡板默认「张」。基础资料已设有其他单位时，沿用原单位。', '毛重至少等于净重。样板和杂单按其页面状态确认后进入协同。', '单量很大时，也可从「导入 / 模板」批量建单。'],
    result: '订单类型、纸品和发送状态都能在原台账查到。',
    images: [photo('guide03-a', '① 新建订单选择类型'), photo('guide03-b', '② 核对纸品及选填箱重'), photo('guide03-c', '③ 台账里的发给供应商')],
  },
  {
    id: 'carton-mark-library', number: '04', group: '每天日常工作', title: '箱唛资料上传与查看',
    summary: '补齐箱唛文件，让仓库能从对应排期找到资料。',
    entry: '订单管理 → 箱唛资料库 / 排期合同列', destination: 'carton-marks', actionLabel: '打开箱唛资料库',
    steps: ['进「箱唛资料库」，先按客户、货号或状态查已有资料。', '点「快速上传」多选文件，核对本批状态和共享范围，逐件核对订单关联再保存。', '回排期点合同旁的箱唛标签，查看对应文件和当前状态。'],
    reminders: ['逐件看上传返回结果，有失败只重试失败项。'],
    result: '箱唛文件、关联订单和当前状态能在原记录核对。',
    images: [photo('guide04-a', '① 箱唛筛选区 · ② 快速上传'), photo('guide04-b', '③ 排期侧的箱唛标签')],
  },
  {
    id: 'receive', number: '05', group: '每天日常工作', title: '到货验收入库与选仓位',
    summary: '按这次实到验收，将可用纸品放进本厂实际仓位。',
    entry: '收料入库 → 供应商发货待收 / 待收订单（手动收料）', destination: 'receipts', actionLabel: '打开收料入库',
    steps: ['供应商已发系统送货单，就到「供应商发货待收」打开原单，核实这次实际收到的纸品。', '没走系统送货单但有订单，就到「待收订单（手动收料）」。点纸品整行或方框选本次到货，再登记收料。', '填本次实到、破损、拒收和其他不可用。点仓位框选本厂启用仓位，核对分配合计后确认入库。', '如果弹出「剩余待收数量已全部被待确认收料单占用」，点「前往收料历史处理」。到货就确认原单入库，录错就作废后重录。'],
    reminders: ['有效入库量＝实际收到数量－破损－拒收－其他不可用。本送货单待收看本单还有多少没送到，采购订单待收看该纸品累计还差多少有效入库量。', '零单价要按实情区分「暂未定价」与「免费赠送」。', '后补的系统送货单先查原收料，能关联原单就沿原单核对，库存只记一次。'],
    result: '这批送货、有效入库量和实际仓位都能回查。',
    images: [photo('guide05-supplier', '① 供应商发货待收入口'), photo('guide05-b', '② 选择本次到货纸品'), photo('guide05-c', '③ 核对实到数量和入库仓位'), photo('guide05-d', '④ 待确认占满时前往收料历史')],
  },
  {
    id: 'outbound', number: '06', group: '每天日常工作', title: '车间领料登记出库',
    summary: '按车间实际领走的数量登记出库。',
    entry: '库存管理 → 实时库存 / 收发汇总 / 库存流水', destination: 'inventory', actionLabel: '打开实时库存',
    steps: ['在「实时库存」按货号、合同或仓位找纸品，核对结余。', '点库存行「出库」，或勾选后「登记所选库存出库」。填实际发出数量、来源单号和领用车间，核对用途及仓位再确认。', '去「收发汇总」看进出总账，再到「库存流水」按单号核对这笔出库。'],
    reminders: ['跨仓位领用时，每个仓位分别填实际发出的数量。'],
    result: '库存按实发扣减，流水里能找到原单和仓位。',
    images: [photo('guide06-stock', '① 从实时库存核对结余'), photo('guide06-b', '② 填实发数量并核对仓位'), photo('guide06-c', '③ 收发汇总和库存流水入口')],
  },
  {
    id: 'batch-append', number: '07', group: '常见特殊情况', title: '改单、追加、改交期、拆单与催急单',
    summary: '订单有变化，就从要处理的原单下手。',
    entry: '订单台账 → 更多 / 批量操作栏', destination: 'orders', actionLabel: '打开订单台账',
    steps: ['在订单台账找到原单，点「更多」，按实际情况选改单、加减数量、改交期、拆单或催交。', '几张单都要加量时，勾选订单后用批量操作栏，点「批量追加」。', '核对改了哪张单、哪项纸品和哪个交期，确认后看变更记录与供应商确认状态。'],
    reminders: ['日常改单、追加、改交期、拆单和取消的原因选填，可点常见理由或手写。', '删除订单、短送结案后重开原单余量等高风险操作须手写原因。', '多选订单追加保留原单号、已收数量和历史记录。'],
    result: '原单的数量、交期、催交或拆单结果可回查。',
    images: [photo('guide07-a', '① 原订单的更多操作'), photo('guide07-b', '② 勾选后用批量追加'), photo('guide07-c', '③ 检查原单和本次调整量')],
  },
  {
    id: 'price', number: '08', group: '常见特殊情况', title: '缺价或改价一步核价',
    summary: '有凭证后给原收料补价或改价。',
    entry: '收料入库 → 收料历史 → 核价 / 改价', destination: 'receipt-history', actionLabel: '打开收料历史',
    steps: ['点「核价 / 改价」，在待办中打开原收料和对应纸品。', '按凭证填新单价，核对币种和纸品，确认是补缺价还是改原价。', '仓管提交后由主管审核一次生效。主管自己办时可直接生效，办完回批次查有效价。'],
    reminders: ['收料改价须能核对原送货行与供应商凭据。旧直收缺少此项依据时，可查原收料和库存流水，不能据此改成本或供应商应付。', '日常核价或改价原因选填，提异议须手写原因。'],
    result: '原凭证与现在的有效单价都查得到。',
    images: [photo('guide08-b', '新单价和币种 · 主管保存并生效')],
  },
  {
    id: 'correction', number: '09', group: '常见特殊情况', title: '退货、录错冲销、盘点与样板杂单收料',
    summary: '按实物和原凭证处理退货、录错、盘点和无单到货。',
    entry: '原订单 → 订单退货 / 收料历史 / 库存盘点 / 供应商发货待收', destination: 'receipts', actionLabel: '打开收料入库',
    steps: ['实物退给供应商，在台账原单点「订单退货」。需要换补从原单另办「补单」，实际退货日期有误由主管在「退货核对」更正。', '收料录错去「收料历史」找原单。待确认用「作废」，已入库点「冲销本次收料」。核对收料单号、日期和数量，只冲销这张收料单的全部明细，其他收料保留。', '进入「库存管理 → 库存盘点」先看「盘点记录」。已有草稿点「继续盘点」。新建时点「新建盘点单」并勾选库存，或在实时库存勾选后点「盘点所选库存」。核对范围，点「生成盘点单」，再填实盘量。填齐并核对账面截止时点后点「确认提交」。系统按本厂规则和经办权限直接入账或提交主管确认。待主管确认时库存不变，主管从盘点记录打开原单确认差额入账。', '有样板、杂单沿原单收。没有采购单时，从供应商原送货单按实际用途核实样板、杂单或明确的免费赠送，再按页面入库。'],
    reminders: ['作废待确认单必须手写原因。退货日期更正原因选填。', '退货以实际交接日期归月，贷项和现金退款分别核对凭证。', '有正式采购就先核对并关联原订单。无单来货如实分类，保留原送货来源。'],
    result: '每笔处理都找得到原单，数量、仓位和分类与实物一致。',
    images: [photo('guide09-a', '① 从原订单办理退货'), photo('guide09-b', '② 在收料历史找原单更正'), photo('guide09-c', '③ 打开库存盘点登记实盘'), photo('guide09-d', '④ 核对供应商送货来源与业务类型')],
  },
  {
    id: 'failure', number: '10', group: '常见特殊情况', title: '报错、超时防重与问题反馈',
    summary: '提交没看到结果时，先查原记录再决定下一步。',
    entry: '订单台账 / 收料历史 / 操作日志 → 反馈与变更', destination: 'feedback', actionLabel: '打开问题反馈',
    steps: ['碰到报错先看提示，记下单号。若提示已保存但刷新或下载失败，刷新台账后核对原单。', '提交超时时，先按单号查对应台账、收料历史或操作日志。有「核对原提交结果」时先点它，确认未成功再重试。', '仍有问题就在右上角点「反馈与变更」，写厂区、单号、当时的操作和提示，可附脱敏截图。'],
    reminders: ['本机草稿只保存在当前浏览器。下单、入库和出库都先核对是否已经办成。'],
    result: '已查清原单状态，或已提交能定位到原单的问题。',
    images: [photo('guide10-a', '① 刷新台账 · ② 按单号查原结果'), photo('guide10-b', '③ 填写问题反馈')],
  },
  {
    id: 'monthly', number: '11', group: '月底月结专章', title: '月底对账与库存成本月结',
    summary: '对外核供应商货款，对内算仓库库存成本并锁账。',
    entry: '月结对账 → 本月对账 / 退货核对 / 仓库内部 · 库存成本月结', destination: 'closing', actionLabel: '打开月结对账',
    steps: ['仓库和东康各自进「月结对账 → 本月对账」，选同一厂区、月份和币种。系统按验收记录自动汇总，双方无需做表或导入。核对数量、单价和金额，差异查原单。历史 Excel 仅供内部补查送货款，扣费另核。', '进「退货核对」，逐笔核实实际退货、签收、贷项和现金退款，按各自凭证归月。', '有筛选时点「清空客户/搜索」，核对账期和全厂金额。仓库主管和东康授权人员都能先点「确认全月对账」。另一方可确认，也可点「提出异议」，勾选明细或选「整月账单」，填写至少 4 字的原因后点「提交异议」。已通过微信核实的差异无需另提异议。', '进「仓库内部 · 库存成本月结」，选月份就能查看期初、收发和结余。需要正式锁账时，主管再生成草稿、核实并锁账。'],
    reminders: [
      '可按需在系统中提出异议。有异议时，点「查看异议并核对」→「前往核对」查原行。从退货单点「返回本月对账」回原处。有误先更正原单，无误可直接复签，核对说明选填。双方须重新确认同一版。可展开「异议与更正记录」查历史。',
      '现金退款按实际到账月核对。到账月已双签，先由主管重开该月，再登记、核实或作废。次月到账不用重开已签的退货月。',
      '已确认的月份漏登退货时，主管先核实原月份和币种，有筛选时点「清空客户/搜索」。点「重开本月对账」，写明原因并确认。按实际交接日补退后双方重新确认，原确认版保留。库存锁账和已核销记录须另行处理。',
    ],
    result: '对外账显示「双方已确认」才算完成，可查全月对账版本。对内账可查库存成本和锁账状态。',
    images: [photo('guide11-a', '① 本月对账待处理清单'), photo('guide11-b', '② 退货核对入口'), photo('guide11-c', '③ 确认或导出全月对账'), photo('guide11-d', '④ 内部库存成本月结与草稿')],
    table: {
      columns: ['角色', '对外货款对账', '内部库存成本月结'],
      rows: [
        ['仓管', '核对验收和原凭证，提交缺价处理。', '录齐实收、实发和盘点，协助核草稿。'],
        ['主管', '核价，核退货贷项和退款，处理对账版本及异议。', '核对成本和结存，月底执行最终锁账。'],
        ['供应商', '按送货单、退货签收和凭证核金额，按可用入口确认或提异议。', '提供必要原凭证，由仓库内部核结。'],
      ],
    },
  },
  {
    id: 'master', number: '12', group: '上线初始化', title: '基础资料与客户认领',
    summary: '先维护常用资料，再按实际分工认领客户。',
    entry: '基础资料 → 基础设置 / 货号与包装 / 客户责任范围', destination: 'master-data', actionLabel: '打开基础资料',
    steps: ['选对厂区，在「基础设置」检查客户、仓位和交期规则。', '到「货号与包装」维护纸品类型、纸质、规格和计数单位。', '展开「客户责任范围」，在对应客户点「我来负责」。需要同事协作时点「授权同事」。', '交接时在原客户点「退出负责」，核对后「确认退出」。有协作者时先处理授权或请主管转交。'],
    reminders: ['收货只选启用仓位。有本厂收料权限即可收各客户来货，无需逐个认领。'],
    result: '下单能带出常用纸品，收料能选实际仓位，客户负责人也查得到。',
    images: [photo('guide12-a', '① 基础设置及交期规则'), photo('guide12-b', '② 货号与包装资料'), photo('guide12-c', '③ 按客户认领或授权'), photo('guide12-d', '④ 核对后确认退出负责')],
  },
  {
    id: 'opening', number: '13', group: '上线初始化', title: '期初库存与历史旧单衔接',
    summary: '把切换日的实存和旧单未到货分开录。',
    entry: '库存管理 → 期初库存 / 订单台账 → 在途采购期初导入', destination: 'opening-inventory', actionLabel: '打开期初库存',
    steps: ['先在订单台账「导入 / 模板」选「在途采购期初导入」。逐行核对原订、切前已收和剩余量，再确认。', '按切换当天实盘结果，去「期初库存」下载模板。分仓填原入库时间、月首生效日及人民币成本单价，原供应商、原凭证号选填。', '核对预览后确认，在实时库存逐仓核实结余。缺价可留待核价。'],
    reminders: ['已入期初的现存余货只记一次。台账已有的在办单沿原单收。', '切前已收只作采购进度。到货后从原单续收，东康期初往来另按原币双方确认。'],
    result: '实存和未到量各归其位，库存和待收都能查原凭据。',
    images: [photo('guide13-a', '① 下载期初库存模板 · ② 导入前核对预览')],
  },
]

export const cartonDailyChecklist = [
  '今天的供应商送货、变更确认和业务排期已核对。',
  '待跟进和待发送的订单都清楚下一步。',
  '本次实到、不可用量和实际入库仓位已核对。',
  '车间实发已登记，库存流水能追到原单。',
  '缺价、退货和结果待核对的单已跟进。',
]
