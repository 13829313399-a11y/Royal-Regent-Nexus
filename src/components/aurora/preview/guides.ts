import {
  CalendarDays,
  CalendarRange,
  ChartNoAxesCombined,
  ClipboardList,
  Send,
  Inbox,
  ChartColumn,
  ClipboardCheck,
  FileCheck2,
  Camera,
  ScanText,
  FileText,
  Boxes,
  Activity,
  Wrench,
  Factory,
  Layers,
  Scissors,
  Receipt,
  BookOpen,
  type LucideIcon,
} from '@lucide/vue'
import type { EnterpriseModule } from '@/data/enterpriseMock'

type Feature = [LucideIcon, string, string, string?]
type Guide = { color: string; title: string; features: Feature[] }
// Descriptions are scoped to a visible directory entry. No extra routes, counts or permission claims.
const guides: Record<string, Guide> = {
  'spray-production': {
    color: '#147795',
    title: '跟进喷油批次与工序交收',
    features: [
      [Inbox, '来料登记', '按批次核对来料和待加工数量。'],
      [CalendarRange, '工序排产', '安排喷油工序，跟进实绩与质量。'],
      [ClipboardCheck, '交收核对', '核对用料、交收记录与月结。'],
    ],
  },
  'production-plan': {
    color: '#225ed1',
    title: '从月计划排到每一天',
    features: [
      [CalendarRange, '月度排产', '按月拆分产能，安排各产线的生产任务。', '按月拆分产能'],
      [CalendarDays, '日程调整', '细化每日安排，处理跨线调度和临时插单。', '处理跨线排程与插单'],
      [ChartNoAxesCombined, '计划对比', '对照计划与实际进度，查看跨厂调度差异。', '对照实际进度'],
    ],
  },
  'molding-sample-production-task': {
    color: '#008473',
    title: '从工程发单到啤办完成',
    features: [
      [Inbox, '接收任务', '查看工程新建或审核流转的啤办单。', '接收工程啤办单'],
      [ClipboardList, '记录生产', '按单回填实际用料、啤办费用和遇到的问题。', '回填用料和费用'],
      [Send, '回传工程', '将完成状态、日期和执行记录传回原单。', '同步完成记录'],
    ],
  },
  'inspection-operations': {
    color: '#165db5',
    title: '掌握本厂验货进度与结果',
    features: [
      [ChartColumn, '质量概览', '从仪表板查看本厂验货情况和质量统计。', '查看本厂统计'],
      [ClipboardCheck, '验货明细', '查找验货记录，录入现场检查结果。', '录入现场结果'],
      [FileCheck2, '审核与报表', '按权限审核验货记录，查看汇总报表。', '复核记录与报表'],
    ],
  },
  'supplier-quality': {
    color: '#006f62',
    title: '跟踪每批来料的验货结果',
    features: [
      [Camera, '来料登记', '在手机上选择供应商，拍摄来料单。', '登记供应商和来料单'],
      [ClipboardCheck, '现场评分', '记录问题、标注照片，完成本次评分。', '记录问题并评分'],
      [ChartColumn, '供应商档案', '在看板查看近期评分，追溯异常批次。', '查看评分与异常批次'],
    ],
  },
  'carton-mark-check': {
    color: '#a3520b',
    title: '对照打印原稿，逐项核验箱唛',
    features: [
      [FileText, '确认原稿', '使用纸箱部已核对通过的打印 PDF。', '选用已核对的 PDF'],
      [Camera, '采集照片', '上传现场纸箱正唛和侧唛的清晰照片。', '上传正唛和侧唛'],
      [ScanText, '核对文字', '复核文字差异并保留结果，图案由人工确认。', '复核并保存差异'],
    ],
  },
  'injection-scheduling': {
    color: '#ac510d',
    title: '注塑排产中枢',
    features: [
      [Factory, '机台排期', '查看车间队列与交期变化。', '试排与发布'],
      [CalendarDays, '换模安排', '跟进已发布的换模顺序。', '查看现场进度'],
      [ClipboardList, '产量登记', '打印登记表，逐笔核对班次产量。', '核对欠数'],
    ],
  },
  'three-d-printing': {
    color: '#007d84',
    title: '跟踪打印机、生产记录和物料',
    features: [
      [Activity, '设备状态', '查看联网机台的打印进度、温度和运行状态。', '查看进度和温度'],
      [Boxes, '生产与库存', '查询打印历史、产品图片和物料出入库记录。', '追溯打印与物料'],
      [Wrench, '计划与维护', '安排生产计划，记录机台维护和相关成本。', '安排生产和维护'],
    ],
  },
  'uv-printing': {
    color: '#7045ae',
    title: '安排 UV 打印，跟踪机台与交接',
    features: [
      [CalendarDays, '任务排程', '安排打印任务，查看机台现场。', '排任务、看机台'],
      [ClipboardCheck, '班次交接', '核对班次产量，记录品质交接。', '核数与品质交接'],
      [Boxes, '材料核算', '核对打印任务的材料用量。', '核对用料'],
    ],
  },
  cutting: {
    color: '#6b50b6',
    title: '安排本厂与外发裁剪',
    features: [
      [Scissors, '裁剪安排', '查看排期，登记裁剪数量。', '排期与填数'],
      [Boxes, '物料库存', '查询物料库存和基础资料。', '查询库存'],
      [Receipt, '费用与月结', '核对实际材料费用，处理月结。', '核对费用'],
    ],
  },
  'molding-sample': {
    color: '#1565a8',
    title: '从工程开单跟进到出办',
    features: [
      [ClipboardList, '工程登记', '登记啤办单，核对颜色和用料。'],
      [Layers, '试啤跟进', '跟进主管审核和生产回传。'],
      [FileCheck2, '出办确认', '结合 QA 对办结果确认出办。'],
    ],
  },
  'bom-process': {
    color: '#175988',
    title: '核对物料结构和工艺路线',
    features: [
      [Boxes, '物料结构', '查看组成物料及层级关系。'],
      [Layers, '工艺步骤', '核对各工序的安排。'],
      [Activity, '版本追踪', '对照版本与变更记录。'],
    ],
  },
  ecn: {
    color: '#167569',
    title: '工程变更如何流转',
    features: [
      [FileText, '变更申请', '整理变更对象和原因。'],
      [Layers, '影响分析', '梳理涉及的物料、工序和版本。'],
      [ClipboardCheck, '审批与冻结', '规划审批路径和版本冻结。'],
    ],
  },
  drawings: {
    color: '#105593',
    title: '整理图纸和模具资料',
    features: [
      [FileText, '图纸归档', '按图纸和版本整理资料。'],
      [Boxes, '模具台账', '关联模具和对应图纸。'],
      [BookOpen, '借阅记录', '追溯借阅与相关变更。'],
    ],
  },
  maintenance: {
    color: '#70502d',
    title: '设备与治具的维护范围',
    features: [
      [Wrench, '点检计划', '安排设备和治具点检。'],
      [ClipboardList, '维修记录', '记录故障与维修过程。'],
      [Activity, '保养任务', '跟进寿命预警和保养安排。'],
    ],
  },
  'material-purchasing': {
    color: '#633c92',
    title: '从已确认需求生成采购单',
    features: [
      [ClipboardList, '采购准备', '核对已固定的需求和数量。'],
      [ClipboardCheck, '制单与审核', '整理采购单，交负责人内部审核。'],
      [FileText, '数量调整', '跟进取消和改量申请。'],
    ],
  },
  'process-material-dates': {
    color: '#6b489a',
    title: '分别确认各工序的物料期',
    features: [
      [FileText, '需求核对', '查看业务部已提交的用料需求。'],
      [CalendarRange, '工序填期', '分别填写裁床、车缝等工序的物料期。'],
      [CalendarDays, '日期核对', '按工序检查已填日期和待填项目。'],
    ],
  },
  'fabric-warehouse': {
    color: '#08797c',
    title: '按批次和缸号追踪布料',
    features: [
      [Inbox, '采购来源', '核对来料对应的采购资料。'],
      [Boxes, '仓库收发', '跟进布料与辅料的收发记录。'],
      [Layers, '批次库存', '按批次、缸号核对结存。'],
    ],
  },
  'material-handover': {
    color: '#0a747f',
    title: '从交接单追踪每批实收实发',
    features: [
      [FileText, '交接制单', '供应商上传资料并打印交接单。'],
      [ScanText, '扫码交接', '仓库扫码，分批登记实际收发数量。'],
      [Receipt, '月结对账', '按实际交接数量核对仓库月结。'],
    ],
  },
  'semi-finished-warehouse': {
    color: '#5754a5',
    title: '跟进半成品在外和回仓情况',
    features: [
      [Send, '发出与回收', '按轮次跟进加工发出和回货。'],
      [Boxes, '在外跟进', '核对未回收数量和返修情况。'],
      [Inbox, '包装交接', '查看后续包装交接的安排。'],
    ],
  },
  'carton-procurement': {
    color: '#8e5521',
    title: '从纸箱规格跟进到收料',
    features: [
      [ClipboardList, '录单与规格', '录入订单，复用历史纸箱规格。'],
      [CalendarDays, '交期与收料', '跟进交期，核对分批到货。'],
      [Boxes, '库存与齐套', '核对库存月结和齐套反馈。'],
    ],
  },
  'carton-supplier': {
    color: '#644292',
    title: '协同确认纸箱交期和发货',
    features: [
      [FileText, '采购单', '按权限核对已下单的明细。'],
      [Send, '交期与发货', '供应商确认交期并登记发货。'],
      [Inbox, '收料反馈', '内部仓管核实实际收料情况。'],
    ],
  },
  'carton-artwork': {
    color: '#177566',
    title: '印刷前核对箱唛内容',
    features: [
      [FileText, '客人原件', '按订单核对客人提供的箱唛 Excel。'],
      [ScanText, '排版比对', '逐项比对印刷 PDF 与原始文字。'],
      [Camera, '现场核验', '核对后的资料供 QC 现场验货使用。'],
    ],
  },
  'raw-material-management': {
    color: '#076d60',
    title: '追踪原料从建档到领用',
    features: [
      [Boxes, '原料资料', '按货号核对原料档案。'],
      [ClipboardList, '仓库领料', '查看本厂领料单与领用记录。'],
      [Layers, '批次流水', '按库存批次追溯收发变化。'],
    ],
  },
  'shipping-management': {
    color: '#135da4',
    title: '从订舱邮件跟进到提单核对',
    features: [
      [Send, '邮件导入', '核对订舱邮件和附件中的资料。'],
      [CalendarRange, '工厂排期单', '按本厂排期跟进柜单、车单与补料。'],
      [ClipboardCheck, '提单核对', '查找提单并核对装运资料。'],
    ],
  },
  'incoming-inspection': {
    color: '#067264',
    title: '按批次记录来料与成品检验',
    features: [
      [Inbox, '来料验收', '核对来料批次和验收结果。'],
      [ClipboardCheck, '成品抽检', '记录抽样情况和 AQL 检验结果。'],
      [BookOpen, '批次归档', '按批次查阅检验记录。'],
    ],
  },
  'qa-inspection': {
    color: '#12695a',
    title: '从质量汇总追溯验货明细',
    features: [
      [ChartColumn, '质量仪表板', '查看当前范围内的验货情况。'],
      [ClipboardCheck, '明细与审核', '核对验货明细和审核记录。'],
      [FileText, '验货报表', '查阅汇总报表。客排期尚未接通。'],
    ],
  },
  'quality-exception': {
    color: '#a0521e',
    title: '追踪异常从登记到复判',
    features: [
      [FileText, '异常登记', '记录问题和涉及的批次。'],
      [Activity, '复判路径', '梳理复判结果与责任归属。'],
      [ClipboardCheck, '关闭复盘', '跟进处理时效和关闭情况。'],
    ],
  },
  'quality-reports': {
    color: '#117568',
    title: '整理周报与客户报告',
    features: [
      [CalendarDays, '质量周报', '按周整理质量情况。'],
      [ChartColumn, '客户报告', '汇集客户报告所需资料。'],
      [Layers, '留样归档', '关联留样记录和报告附件。'],
    ],
  },
  'material-planning': {
    color: '#a03b4d',
    title: '按订单试算用料与损耗',
    features: [
      [Boxes, '用料试算', '关联客户订单，核对用量和损耗。'],
      [CalendarRange, '采购填期', '提交需求，由采购填写工序物料期。'],
      [ClipboardCheck, '业务自审', '由原业务人员核对并自审。'],
    ],
  },
  'internal-quote-desk': {
    color: '#96314e',
    title: '分段协作完成整单报价',
    features: [
      [FileText, '批量建单', '业务或工程建单，每单最多 20 款。'],
      [Layers, '分段协作', '按九个责任分段接续填写。'],
      [ClipboardCheck, '整单审核', '指定审核人核对整单，按权限输出。'],
    ],
  },
  'customer-price-conversion': {
    color: '#007363',
    title: '将内部报价转换为客户报价',
    features: [
      [ClipboardList, '选择客户', '按客户选择适用的报价模板。'],
      [FileText, '报价转换', '导入内部报价，仅转换允许对客的字段。'],
      [Send, '输出与对比', '导出报客价 Excel，核对版本差异。'],
    ],
  },
  'indonesia-shipping': {
    color: '#a23246',
    title: '跟进印尼订单从采购到报关',
    features: [
      [Boxes, '资料与采购', '维护客户、货号、物料和采购资料。'],
      [Factory, '生产与出库', '核对生产单、排期和出库记录。'],
      [Send, '走货与报关', '整理走货明细并导出报关单据。'],
    ],
  },
  'po-schedule-intake': {
    color: '#a83147',
    title: '把客户 PO 和排期汇入订单中心',
    features: [
      [Inbox, '原件导入', '导入客户 PO 和排期，保留原件。'],
      [ClipboardCheck, '订单核对', '核对订单事实、版本和异常。'],
      [CalendarRange, '厂区总排期', '按月汇总厂区排期，供生产查阅。'],
    ],
  },
  'indonesia-invoice-reconciliation': {
    color: '#076770',
    title: '比对 RRI 与 RRM 票据',
    features: [
      [Receipt, '双票导入', '整理客户票与供应商票。'],
      [ScanText, '逐项核对', '比对票据字段和金额。'],
      [ChartColumn, '差异复核', '汇总金额差异，跟进待复核事项。'],
    ],
  },
  'mainland-invoice': {
    color: '#066274',
    title: '按厂区模板生成大陆发票',
    features: [
      [Factory, '适用范围', '华康 A/C 用 A 记录，B/D 用 B 记录。华兴、华登使用本厂记录。'],
      [FileText, '生成与下载', '导入记录，生成并下载发票。'],
      [Inbox, '文件留存', '本版不保存服务器台账，请保留下载文件。'],
    ],
  },
}
export function guideFor(m: EnterpriseModule, kind = m.id): Guide {
  if (kind === 'bom-process' && m.title === '工程 BOM')
    return {
      color: '#175988',
      title: '核对工程物料和多层用料',
      features: [
        [Boxes, '物料档案', '核对物料资料与多层用料。'],
        [Layers, '工序清单', '查阅对应工序和工程资料。'],
        [FileCheck2, '历史核对', '对照历史导入和审核留存。'],
      ],
    }
  if (kind === 'carton-artwork' && m.owner === '供应商协同')
    return {
      color: '#177566',
      title: '核对本供应商订单的箱唛',
      features: [
        [FileText, '客人原件', '选择订单对应的客人 Excel。'],
        [Inbox, '印刷文件', '上传对应的印刷 PDF。'],
        [ScanText, '内容核对', '对照原件核对排版文字。'],
      ],
    }
  return guides[kind] ?? { color: '#24598e', title: m.title, features: [[BookOpen, '功能说明', m.summary]] }
}
