export const WAREHOUSE_FACTORY = 'huakang-c'
export const WAREHOUSE_HOME = '/modules/pmc-warehouse'
export const fabricWarehouseRouteNames: Record<string, string> = {
  overview: 'fabric-warehouse-overview',
  receipts: 'fabric-warehouse-receipts',
  inventory: 'fabric-warehouse-inventory',
  exceptions: 'fabric-warehouse-exceptions',
  closing: 'fabric-warehouse-closing',
  master: 'fabric-warehouse-master',
  activity: 'fabric-warehouse-activity',
}
export const FABRIC_RECORD_KIND_BY_VIEW: Record<string, string> = { issues: 'ISSUE', transfers: 'TRANSFER', returns: 'RETURN' }
export const initializationViews = ['opening', 'cutover']
export function fabricInitializationAccess(auth: { can: (permission: string, factory: string, department: string) => boolean }) {
  const allowed = (code: string) => auth.can(code, WAREHOUSE_FACTORY, 'pmc-warehouse')
  // Match the existing inventory-setup and cutover posting capabilities.
  const opening = ['fabric_operations:read', 'fabric_operations:operate', 'fabric_operations:approve_issue',
    'fabric_operations:correct'].every(allowed)
  if (!opening) return []
  return allowed('fabric_warehouse:read') && allowed('fabric_operations:master') ? initializationViews : ['opening']
}
export const SEMI_MOVEMENT_KIND_BY_VIEW: Record<string, string> = { issues: 'ISSUE', transfers: 'TRANSFER', returns: 'RETURN' }
export const isWarehouseFactory = (value: unknown) => value === WAREHOUSE_FACTORY

export interface WarehouseView {
  id: string
  title: string
  description: string
  columns: string[]
  actions: string[]
}
export interface WarehouseSection {
  path: string
  title: string
  description: string
  views: WarehouseView[]
}
export interface WarehouseWorkspace {
  id: string
  title: string
  summary: string
  sections: WarehouseSection[]
}
const view = (id: string, title: string, description: string, columns: string, actions = ''): WarehouseView => ({
  id, title, description, columns: columns.split('｜'), actions: actions ? actions.split('｜') : [],
})
const section = (path: string, title: string, description: string, views: WarehouseView[]): WarehouseSection => ({ path, title, description, views })

function sharedSections(semi: boolean): WarehouseSection[] {
  return [
    section('exceptions', '异常处理', '差异有来源、处理有依据，更正保留原记录。', semi ? [
      view('differences', '单据更正', '先办待审批事项。收货归属更正单独审批，冲销记录可查原单和依据。', '更正日期｜原业务｜产品｜数量｜更正依据｜经办人'),
      view('rework', '不良与返修', '核对待处理不良、送修在外与返修回仓。', '产品｜数量｜原单｜承修方｜状态｜操作'),
      view('holds', '受限库存', '查看当前受限批次，在管控记录中核对暂停、解除及冲销依据。', '产品 / 款式｜生产单号｜加工状态｜批次｜仓位｜数量｜单位｜原因｜处理意见'),
    ] : [
      view('differences', '单据更正', '查看已办理的冲销记录，按原业务追溯单据和更正原因。', '更正日期｜原业务｜物料｜数量｜更正原因｜经办人'),
      view('count-reviews', '盘差复核', '核对已入账差异，打开盘点原单填写复核结论。', '盘点单｜范围｜状态｜负责人'),
      view('holds', '受限库存', '核对历史暂停或不合格批次，可按实物调仓；质量处理由 QC 负责。', '物料｜批次｜仓位｜数量｜单位｜限制状态'),
    ]),
    section('closing', '月结对账', semi ? '由实际收发记录汇总，差异处理后再确认月结。' : '手动与扫码统一汇总数量，按供应商收料、领用方发料分别核对。', [
      view('monthly', semi ? '收发存月报' : '收发数量汇总', semi ? '按仓库、加工状态、库存类型和原单位分别核对，支持导出 Excel。' : '实际收发按归属账期汇总。手动和扫码分别留痕，物料与单位分开核对。', semi ? '月份｜产品 / 款式｜加工状态｜仓库｜库存类型｜原单位｜期初｜入库｜出库｜盘点调整｜期末｜核对状态' : '月份｜往来方｜物料｜单位｜手动实收｜扫码实收｜手动发料｜扫码发料｜冲销｜车间退料', '导出月报'),
      view('reconciliation', semi ? '加工交接对账' : '供应商收料对账', semi ? '分开核对原料、加工产出和返修数量。加工厂账单按加工厂核价、查争议与赔偿。' : '手动入库（含采购实收）与扫码实收合并，按供应商及送货单核对数量和参考单价。', semi ? '月份｜加工任务｜加工方｜产品｜原单位投入｜回仓产出｜在外｜返修' : '月份｜供应商｜送货单号｜库存凭证｜物料｜手动实收｜扫码实收｜冲销｜单位｜参考单价', '导出对账单'),
      ...(!semi ? [view('recipients', '领用方发料对账', '手动与扫码出库合并，按领用方核对实发、冲销及车间退料；已纳入裁床领料实发。', '月份｜领用方｜物料｜单位｜手动实发｜扫码实发｜冲销｜车间退料｜净发料', '导出对账单')] : []),
      ...(!semi ? [view('customer-inventory', '客户库存汇总', '按客户、币种和入库单价核对布料库存，可展开物料和仓位。', '客户｜币种｜结余数量｜已核价库存金额｜待核价｜待换算', '导出 Excel')] : []),
      ...(!semi ? [view('spool-monthly', '线筒月报', '按业务日期统计收发、空筒交接及结余。', '月份｜供应商｜领用方｜月初｜本月净收发｜空筒交接｜月末', '导出月报')] : []),
      view('records', semi ? '月结记录' : '月底交账', semi ? '先看月结检查。有权主管签认数量，按签认次序查原件。补录和冲销须先按权限解锁。' : '确认结存与未解决差异，已确认月份的更正需保留依据。', semi ? '月份｜状态｜核对指标｜经办人｜北京时间｜依据' : '月份｜仓库｜数量核对｜金额核对｜未解决差异｜确认人｜确认时间｜状态', '确认月结'),
    ]),
    section('master', '基础资料', '统一识别物料、往来单位与仓位，历史单据保留当时资料。', [
      view('items', semi ? '产品与加工状态' : '物料资料', semi ? '按产品、款式和加工状态识别半成品；车缝完成与充棉完成分开记录。' : '保留新旧物料编码对应关系，规格、颜色与材质清楚可查。', semi ? '产品编码｜货号｜款式｜名称｜加工状态｜单位｜状态' : '物料编码｜旧编码｜名称｜规格｜颜色｜材质｜单位｜状态', '新增资料'),
      view('units', '计量单位', semi ? '维护收发凭证使用的原单位，数量按原单位登记。' : '维护码、米、卷等计量单位；物料换算仅保存有依据的资料，不自动换算收发数量。', semi ? '单位编码｜名称｜状态' : '单位编码｜单位名称｜状态｜适用物料｜换算依据', semi ? '新增单位' : '新增单位｜维护物料换算'),
      view('partners', semi ? '往来单位' : '供应商资料', semi ? '按用途管理来单部门、内部车间、包装部门和外发加工厂。有权限的人员可在加工厂报价中维护单价。' : '维护供应商固定编号、名称和联系信息，用于送货识别与收料对账。', semi ? '单位编码｜名称｜类型｜联系人｜联系方式｜状态' : '供应商编号｜名称｜联系人｜联系方式｜状态', semi ? '新增单位' : '新增供应商'),
      ...(!semi ? [view('processors', '加工厂', '维护委外加工厂及适用工艺。', '加工厂编号｜名称｜适用工艺｜联系人｜电话｜状态')] : []),
      ...(!semi ? [
        view('customers', '客户资料', '查找历史单据中的客户名称。', '客户名称｜类别｜来源｜可使用的页面'),
        view('recipients', '领用部门与班组', '核对华康 C 领料部门和实际去向。', '部门｜班组｜来源'),
        view('reasons', '常用业务原因', '按业务选择常用原因，办理时仍可补充。', '适用业务｜原因｜可使用的页面'),
      ] : []),
      view('locations', '仓库与仓位', '按仓库维护仓位；停用保留历史，修改名称不代表实物移库。', '仓库｜仓位编码｜仓位名称｜状态', '新增仓位'),
    ]),
    section('activity', '操作日志', semi ? '按时间查阅收发、管控和更正记录，前往原业务单据办理。' : '按操作时间追溯已登记业务，查看经办人、原单和办理依据。', [
      view('all', '全部操作', semi ? '只读查阅业务日期、登记时间、经办人和依据，可查看详情、打印或前往原业务单据。' : '只读查询收发、仓位核实、历史质检、期初与盘点入账；按时间、业务类型、经办人和冲销状态筛选。采购实收按批次列示，导入撤销、资料修改与盘点草稿记录在各业务页面查看。', semi ? '操作时间｜操作人｜业务类型｜单据编号｜操作｜修改前｜修改后｜原因' : '操作时间 / 业务日期｜经办人｜业务 / 状态｜物料 / 来源凭证｜操作内容 / 原因｜操作'),
    ]),
  ]
}

export const WAREHOUSES: WarehouseWorkspace[] = [
  {
    id: 'fabric-warehouse', title: '布料仓', summary: '布料与辅料的收货、领用、批次库存和月结。',
    sections: [
      section('overview', '工作看板', '集中查看待收、待发、缺料和待处理事项。', [
        view('pending', '仓库待办', '查看待追采购明细、待入库送货单和待发领料申请，进入对应业务办理。', '事项｜来源单据｜往来单位｜要求日期｜办理状态'),
      ]),
      section('receipts', '收料入库', '接收采购提供的订单资料、核对待收物料，再登记实际入库。', [
        view('import-review', '订单导入', '导入采购跟踪表，核对后保存采购来源；已回料只作历史参考，实际入库另行登记。', '导入批次｜文件名｜工作表 / 行号｜采购订单｜来源明细｜物料｜数量｜单位｜重复检查｜校验问题｜核对状态', '导入采购订单'),
        view('pending', '待收料', '统一跟进正常采购与补数，从对应采购明细登记实收，也可通过送货单或扫码收料。', '来源｜采购单号｜送货单号｜来源明细｜供应商｜物料｜送货量｜单位｜预计到货｜状态', '登记入库'),
        view('history', '入库记录', '查询手动及送货单入库，核对原凭证、采购归属及分仓明细。录错入库在此冲销。', '入库单号｜收货日期｜供应商｜来源单据｜物料编码｜实收量｜单位｜批次 / 缸号｜仓位｜质量状态｜单据详情'),
        view('procurement-interface', '采购接口', '接收已下达的采购订单及变更；当前预留入口，尚未连接采购系统。', '来源系统｜采购单｜明细｜同步状态'),
      ]),
      section('inventory', '库存管理', '按物料、批次及仓位查库存，按实际数量发料。', [
        view('stock', '库存台账', '查看已入库物料的当前结余，直接选择批次出库或调仓。', '物料编码｜名称规格｜单位｜仓位｜批次 / 缸号｜关联订单｜账面数量｜可用数量｜质量状态'),
        view('pending-issues', '领料申请', '查看已登记的领料需求与发料进度，按申请核对并办理实际出库。', '申请单号｜放产单号｜领料方｜物料｜申请量｜已发量｜待发量｜单位｜用途'),
        view('subcontract', '委外加工', '按委外单办理原料实发、加工回仓和凭单领用。', '委外单｜加工厂｜工艺｜交期｜产物｜回仓进度'),
        view('spools', '线筒借还', '登记供应商和车间的线筒发出、退回与当前欠筒。', '往来对象｜日期｜发出｜退回｜欠筒｜经办'),
        view('movements', '收发记录', '从入库行退给供应商，从出库行办理车间退料。录错出库时，打开原单详情办理冲销。', '业务日期｜记账时间｜业务类型｜来源单据｜原记录 / 更正关联｜物料｜批次 / 缸号｜来源仓位｜目标仓位 / 去向｜数量｜单位｜经办人'),
        view('order-summary', '订单收发汇总', '按订单、物料和原单位核对入库、出库、调整与记录结余，保留冲销证据。', '采购单｜放产单｜供应商｜物料｜单位｜记录期初｜净入库｜净出库｜调整｜记录结余'),
        view('stocktake', '库存盘点', '按仓位和批次清点，记录实盘与差异，确认后按差额调整。', '盘点单｜批次｜账面数量｜实盘数量｜差异｜原因｜状态'),
        view('opening', '期初库存', '下载模板、预览核对后建立尚未登记的历史实物结余。', '截止日｜来源清单｜物料｜仓位｜缸号｜卷号｜原单位数量'),
        view('cutover', '活账切账', '四类活账在同一工作簿核对，切账时一次入账。', '切账日｜来源 ID｜工作表与原行｜处理结果')
      ]),
      ...sharedSections(false),
    ],
  },
  {
    id: 'semi-finished-warehouse', title: '半成品仓', summary: '加工回货、二次加工、在外跟进与包装交接。',
    sections: [
      section('overview', '工作看板', '查看待收货、加工在外、包装待签收、实收超计划、待处理不良和返修在外。', [
        view('pending', '今日待办', '按欠收、在外、待签和不良事项找到原单。主管还可从「待审批」进入对应单据。', '事项｜生产单号｜产品 / 部位｜待办数量｜交期｜原单'),
      ]),
      section('receipts', '收料入库', '接收外发厂、内部车间和手工回货，逐批核数。', [
        view('pending', '放产追货', '按生产单核对计划、实际入库、加工流转和包装签收。', '生产单号｜产品 / 部位｜布标｜放产明细｜计划 / 实收｜待收量', '登记实收'),
        view('import-review', '放产表导入', '按工作表核对放产计划，确认后登记生产单、产品与计划应收。', '导入批次｜文件名｜工作表 / 行号｜来源单据｜来源明细｜产品 / 加工状态｜计划数量｜单位｜核对结果', '导入放产'),
        view('processing', '加工交接', '按加工任务核对发出、在外、加工回货和原物料退回。', '加工方｜生产单号｜发出量｜原料核销｜回仓产出｜应回日期'),
        view('history', '入库记录', '查询放产实收、无单先到货和加工回货，按原凭证核对产品、数量与仓位。', '入库单号｜收货日期｜来源单位｜来源单据｜生产单号｜产品 / 款式｜加工状态｜批次｜实收量｜单位｜仓位｜质量状态｜单据详情', '登记收货'),
      ]),
      section('inventory', '库存管理', '仓内库存与加工在外分别展示，按加工状态管理半成品。', [
        view('stock', '库存台账', '按产品、加工状态和仓位查库存，直接出库或调仓，加工在外另行跟踪。', '产品编码｜货号 / 款式｜生产单号｜加工状态｜批次｜仓位｜账面数量｜可用数量｜单位｜质量状态'),
        view('packaging', '包装交接', '核对包装实发、包装岗位回执、实收退料和待签差额。', '交接单号｜交接日期｜包装车间｜生产单号｜产品 / 款式｜加工状态｜批次｜实发量｜实收量｜单位｜交接状态', '登记交接｜打印交接单'),
        view('pending-issues', '领料申请', '按纸单代录申请，从申请行办理发料。明确不再领用时按该行申请关闭未发余量。', '申请单号｜生产单号｜领用方｜产品 / 款式｜加工状态｜申请量｜已发量｜待发量｜单位｜用途', '代录领料单'),
        view('movements', '收发记录', '按日期、业务和经办人查实物变动，从原出库单登记退料。', '业务日期｜记账时间｜业务类型｜来源单据｜原记录 / 更正关联｜产品 / 款式｜加工状态｜批次｜来源仓位｜目标仓位 / 去向｜数量｜单位｜经办人'),
        view('opening', '期初库存', '核实截止日，逐笔承接或用模板导入实物。资料不足的旧记录从缺单待核跟进。', '库存截止日｜原始清单｜产品｜加工状态｜仓位｜批号｜原单位数量'),
        view('stocktake', '库存盘点', '仓管按批次清点，主管核对实盘与差异后过账。', '盘点单｜批次｜账面数量｜实盘数量｜差异｜原因｜状态'),
      ]),
      ...sharedSections(true),
    ],
  },
]

export function warehousePath(warehouse: WarehouseWorkspace, sectionPath = 'overview') {
  return `${WAREHOUSE_HOME}/${warehouse.id}/${sectionPath}`
}
