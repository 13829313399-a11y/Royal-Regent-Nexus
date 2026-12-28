import type { CartonGuideImage, CartonGuideSection } from './usageGuide'

export type CartonSupplierGuideDestination =
  | 'supplier-orders' | 'supplier-documents' | 'supplier-shipments'
  | 'supplier-settlements' | 'supplier-activity' | 'supplier-carton-mark' | 'supplier-feedback'

export const cartonSupplierGuideGroups = ['每天日常协同', '常见变更与资料协同', '月底对账与查错反馈'] as const
export type CartonSupplierGuideGroup = typeof cartonSupplierGuideGroups[number]

export const cartonSupplierWorkflow = {
  src: '/carton-guide/supplier-workflow.svg',
  alt: '东康日常顺序：看厂区与待办 → 核对接单 → 下载采购单 → 导入原送货单 → 看验收 → 对账签认',
  caption: '跟着原单办事。月底核对退货和应结金额，再按页面权限办理确认或异议。',
  width: 1080,
  height: 194,
}

function photo(file: string, caption: string): CartonGuideImage {
  return { src: `/carton-guide/supplier/${file}.svg`, alt: caption, caption, width: 1440, height: 900 }
}

export const cartonSupplierGuideSections: CartonGuideSection<CartonSupplierGuideDestination, CartonSupplierGuideGroup>[] = [
  {
    id: 'supplier-start', number: '01', group: '每天日常协同', title: '先看协同工作台与厂区筛选',
    summary: '先选对厂区，再分清哪些事今天要办。',
    entry: '订单管理 → 厂区 / 供应商协同工作台', destination: 'supplier-orders', actionLabel: '打开订单管理',
    steps: [
      '在「订单管理」用「厂区」筛选本次要办的服务厂区，展开订单前再核对目的厂区。',
      '在「供应商协同工作台」依次看「订单与变更」「纸品资料更正」「补单接单与交期」「核价 / 改价」。',
      '看「待接单」「待发货」「待仓库验收」计数，办完用右上角「刷新」复查。',
    ],
    reminders: ['「核价 / 改价」显示的数量看旁边的厂区名。接单、发货前都要再看原单的目的厂区。'],
    result: '厂区选对，知道下一张要办的是订单、送货单还是变更待办。',
    images: [photo('guide01', '① 厂区筛选 · ② 工作台四类待办 · ③ 收发进度计数')],
  },
  {
    id: 'supplier-accept', number: '02', group: '每天日常协同', title: '核对订单并确认接单',
    summary: '用现行采购版本接单，变更时及时回告可做到的交期。',
    entry: '订单管理 → 明细 / 确认接单 / 批量确认接单', destination: 'supplier-orders', actionLabel: '打开订单管理',
    steps: [
      '点订单「明细」，核对当前采购版本、逐项纸品数量和计划交期。',
      '单张点「确认接单」，多张先勾选再点「批量确认接单」，填承诺交期并确认。',
      '交期变了，回该单点「更新承诺交期」，多张勾选后用「批量改承诺交期」。',
    ],
    reminders: ['剩余需求含在途数量。变更待生成时显示上版剩余需求。能继续发多少请看「当前可发」，变更待生成、新版未接齐或暂停发货时为 0。', '批量操作后先看成功和失败结果，只重办未成功的订单。', '尚在办理的样板或杂单沿原单办理。发生改单时，先看新版本。'],
    result: '原订单能查到本次接单结果和承诺交期。',
    images: [photo('guide02-a', '① 原订单明细'), photo('guide02-b', '② 批量确认接单与承诺交期'), photo('guide02-c', '③ 批量改承诺交期')],
  },
  {
    id: 'supplier-documents', number: '03', group: '每天日常协同', title: '查看采购单与导出东康模板',
    summary: '按用途下载已接齐的采购单。',
    entry: '采购单与送货单 → 更多筛选 / 导出东康导入模板', destination: 'supplier-documents', actionLabel: '打开采购单与送货单',
    steps: [
      '接齐订单后按弹窗提示导出，也可打开「采购单与送货单」按厂区或采购单号查找。',
      '展开「更多筛选」，用「东康模板」选「未导出」或「已导出」，核对采购单号。',
      '勾选适用的正单，点「导出东康导入模板」；样板与杂单用「预览并导出」下载普通表格。',
    ],
    reminders: [
      '样板单和杂单请在普通采购表按「订单类型」和逐行「纸品子货号」核对，旧版未登记的货号留空。',
      '合并采购单要等所含订单全部接齐；重导仍用原采购单号。',
      '若接齐前有成员改单换版，原合并号不会生成模板。请分别查找各成员已接齐版本的独立采购单号（如 P00、A01）。某成员首次有可导版本时按该版全量导出，此后追加只导相对已发布版本的新增数量。',
    ],
    result: '下载文件类型正确，数量、采购单号和厂区与台账一致。',
    images: [photo('guide03', '① 采购单与送货单 · ② 东康模板筛选 · ③ 两种导出入口')],
  },
  {
    id: 'supplier-dispatch', number: '04', group: '每天日常协同', title: '导入原送货单确认发货',
    summary: '按原单登记这次真正发出去的纸品。',
    entry: '订单管理 → 导入送货单', destination: 'supplier-orders', actionLabel: '打开订单管理',
    steps: [
      '在「订单管理」点「导入送货单」，选真实发货的原表。',
      '在导入预览核对目的厂区、送货单号、日期、数量、单价和关联订单，有待核对的行先处理。',
      '新发货点「确认 X 张送货单发货」。匹配到仓库已手工入库的同批货时，选「后补凭证，仅关联已有入库」后提交。',
    ],
    reminders: [
      '样板、杂单填真实 SP 订单号，匹配当前已接单的纸品；同张送货单可以混装。',
      '确实免费才确认免费。空价或没有确认免费的零价，按待核价处理。',
      '后补凭证关联已有入库，避免同批货再入库一次。',
    ],
    result: '新发货能在本厂查到待验收原单，后补凭证能追到已有入库记录。',
    images: [photo('guide04-a', '① 导入送货单'), photo('guide04-b', '② 原表预览与订单匹配 · ③ 确认所选送货单')],
  },
  {
    id: 'supplier-feedback', number: '05', group: '每天日常协同', title: '看仓库实际验收结果',
    summary: '查清仓库收了多少、还差多少和哪些要重送。',
    entry: '发货与仓库反馈 → 送货单明细 / 验收记录', destination: 'supplier-shipments', actionLabel: '打开发货与仓库反馈',
    steps: [
      '点「发货与仓库反馈」，按厂区和送货单号找到原送货单。',
      '展开「送货单明细」，核对累计到货、破损、拒收与有效入库数量。',
      '遇到短送、拒收或原收料冲销，先看原单的验收记录，再按「当前可发」安排后续送货。',
    ],
    reminders: ['整批拒收时有效入库为零，仍要核对未完成的订单数量。'],
    result: '原送货单的验收记录与后续应送的数量能对上。',
    images: [photo('guide05', '① 发货与仓库反馈 · ② 送货单明细 · ③ 验收记录')],
  },
  {
    id: 'supplier-changes', number: '06', group: '常见变更与资料协同', title: '处理订单变更、催货、取消与资料更正',
    summary: '按仓库最新发来的内容安排生产和发货。',
    entry: '订单管理 → 供应商协同工作台 / 订单行', destination: 'supplier-orders', actionLabel: '打开订单管理',
    steps: [
      '在「订单与变更」打开最新版本，对照追加、减量和交期。按页面明确同意或提出异议，确认后再安排生产和发货。',
      '看到红色「急单」点「确认收到催货」；出现「有订单取消，请核对生产及 ERP 原单」时，核对后点「确认收到取消通知」。',
      '打开「纸品资料更正」或「补单接单与交期」，核对更正前后内容或补单数量、交期，再按页面确认。',
      '看到「补单已撤销 · 停止供应」时，按补单号核对数量和原因，立即停止这张补单的生产和发货，点「确认收到停止通知」。',
    ],
    reminders: [
      '签收后这张补单的通知会结束。点「显示已完成回执」可查原追加记录和旧回执。',
      '已读通知或之前已接单，都不能代替停供签收。原采购单和其他补单按各自状态办理。',
      '纸品资料更正期间先暂停该纸品发货，双方确认后按新资料办。',
    ],
    result: '新的数量、交期或停产安排与原单及本次回执一致。',
    images: [photo('guide06-a', '① 订单与变更'), photo('guide06-b', '② 急单与取消回执'), photo('guide06-c', '③ 纸品资料更正和补单接单与交期')],
  },
  {
    id: 'supplier-help', number: '07', group: '常见变更与资料协同', title: '箱唛资料上传与查看',
    summary: '把箱唛原件关联到对应订单，按需要共享给服务厂区。',
    entry: '页面顶部 → 箱唛资料库 → 快速上传', destination: 'supplier-carton-mark', actionLabel: '打开箱唛资料库',
    steps: [
      '从顶部进「箱唛资料库」，点「快速上传」，选要上传的文件并核对关联订单。',
      '在「共享厂区（默认无）」只勾确实需要看这份文件的服务厂区，再提交。',
      '回到资料库看关联订单、状态和原文件。有预览稿时再打开核对。',
    ],
    reminders: ['共享厂区都留空时，资料仅供应商可见。', '快速上传需要本厂箱唛资料维护权限。'],
    result: '关联订单、共享厂区、原文件和预览稿都核对过。',
    images: [photo('guide07-a', '① 箱唛资料库与快速上传'), photo('guide07-b', '② 共享厂区（默认无）'), photo('guide07-c', '③ 资料库的订单关联和文件入口')],
  },
  {
    id: 'supplier-monthly', number: '08', group: '月底对账与查错反馈', title: '本月对账与退货签收',
    summary: '先结清退货与价格再核对供应商全月货款。',
    entry: '月结对账 → 退货核对 / 本月对账', destination: 'supplier-settlements', actionLabel: '打开月结对账',
    steps: [
      '在「退货核对」按实物核对并签收，核实带出的退货价，或按页面填写约定退货价。',
      '在「本月对账」核对厂区，再选月份和原账币种，逐项看送货、退货、退款与应结。待核价的回工作台「核价 / 改价」核对原送货价。',
      '有筛选时点「清空客户/搜索」，核对全厂金额。东康授权人员和仓方有本厂签认权限的纸箱部主管或经理，均可先点「确认全月对账」。若仓库已先确认，东康核实后可以确认，也可以提出异议。',
      '差异可直接沟通。需在系统留记录时点「提出异议」，勾选一条或多条明细，或选「整月账单」。填写至少 4 字的原因，点「提交异议」。核实后双方重新确认，谁先都可以。',
    ],
    reminders: ['只有一个可对账厂区时，页面直接采用该厂区。', '系统异议可选。有待核对异议时点「查看异议并核对」，可点「前往核对」追查原行，从退货单点「返回本月对账」回原处。有误先更正原单，核实无误可直接复签，核对说明选填，双方须重新确认同一版。可展开「异议与更正记录」查历史。', '退货与退款按凭证核对。价格有差异先查原送货单。需要重开已签月份时，请联系本厂有重开权限的纸箱部主管或经理。'],
    result: '显示「双方已确认」才算完成。需要留档时点「导出已确认原版 Excel」。',
    images: [photo('guide08-a', '① 退货核对与签收'), photo('guide08-b', '② 对账月份、原账币种和当前对账范围'), photo('guide08-c', '③ 全月对账确认与异议区')],
  },
  {
    id: 'supplier-report', number: '09', group: '月底对账与查错反馈', title: '报错、超时防重与问题反馈',
    summary: '提交结果不清楚时先查单据，再决定是否重试。',
    entry: '采购单与送货单 / 发货与仓库反馈 / 操作日志 / 反馈与变更', destination: 'supplier-feedback', actionLabel: '打开反馈与变更',
    steps: [
      '超时或页面报错，先记下厂区和单号，到「采购单与送货单」或「发货与仓库反馈」查原结果。',
      '还不清楚时查「操作日志」，已成功的单沿原单继续，确认未成功再重试。',
      '确有问题点「反馈与变更」，附厂区、单号、错误发生时间和脱敏截图。',
    ],
    reminders: ['提交后看到「已保存」但刷新或下载失败，先查原结果，再单独补做刷新或下载。'],
    result: '原单处理结果查清楚了，仍未解决的问题能根据反馈定位。',
    images: [photo('guide09', '① 原单查询入口 · ② 操作日志 · ③ 反馈与变更')],
  },
]

export const cartonSupplierChecklist = [
  '待接和变更都已核对版本、厂区及承诺交期。',
  '当日真实发货已登记，后补凭证已关联原入库。',
  '已看过仓库验收的短送、破损、拒收及冲销。',
  '共享的箱唛文件、关联订单与厂区都核对过。',
  '待核价、退货和月结疑问留有可追溯的原单。',
]
