/** Curated one-click quick reasons for high-frequency carton actions (Group A & Group B). */
export const CARTON_REASON_PRESETS = {
  // Group A (previously optional)
  customerResponsibility: ['交接调整', '替班代管', '新增负责客户', '调岗/离职交接'],
  markStatusNote: ['客户邮件确认', '签样通过', '沿用历史确认稿', '待业务核对'],
  receiptReversal: ['数量录错', '仓位选错', '单价录错', '重复入库'],

  // Group B (optional + quick-pick + audit trail)
  priceCorrection: ['按原送货单核价', '供应商调价确认', '补录历史缺价', '录入错误更正', '按协商价结算'],
  orderModify: ['客户改期', '客户加单', '客户减量', '录入错误修正'],
  orderDueDate: ['客户改期', '验货/走货期调整', '生产排期调整', '供应商交期协商'],
  orderAppend: ['客户加单', '补足损耗', '新增配套纸品', '录入错误修正'],
  orderReduce: ['客户减量', '客户取消订单', '库存余料抵用', '录入错误修正'],
  orderCancel: ['客户取消订单', '重复建单', '换合同重下', '录入错误修正'],
  orderSplit: ['分批出货拆单', '客户拆合同', '按交期拆单', '印刷/工艺不同拆单'],
  receivingDiff: ['供应商少送', '到货破损受潮', '印刷/尺寸不合格拒收', '送错货退回', '余量不再补送结案'],
  receiptLink: ['先收货后补送货单', '供应商后补原单', '补录核对关联'],
  returnHandling: ['质量不良退货', '余料/取消单退货', '送错货退回', '按协商退货结算'],
  returnDate: ['按实际签收日期归月', '按原退货凭证核实', '录入日期错误更正'],
  scheduleMark: ['历史已下单', '已单独通知东康', '合并其他单已下'],
  stocktakeDiff: ['实盘盘盈', '破损/报废盘亏', '漏登补平', '错发/串货差异'],
} as const
