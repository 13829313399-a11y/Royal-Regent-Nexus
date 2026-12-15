"""Blank field reconciliation sheets for a factory's carton cutover."""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.services.carton_procurement import CARTON_DEFAULT_SUPPLIER_CODE


def field_workbook(factory, supplier):
    book = Workbook()
    guide = book.active
    guide.title = "办理说明"
    guide.append(["核对项目", "现有办理入口", "现场核对依据"])
    guide.append(["适用厂区", factory, "每厂填写一份。此表只供现场对照，填写结果由各岗位在相应页面办理。"])
    guide.append(["在用客户", "基础设置 → 客户与规则", "保留本厂客户编号及已有业务来源。新客户先核对业务客户，再维护仓库客户。"])
    guide.append(["客户责任", "基础设置 → 客户责任范围", "沿用在职账号、岗位及已有责任范围。需调整时由有权人员认领或分配。"])
    guide.append(["东康", "本表的“东康身份”页、东康供应商门户", "按厂区和固定供应商代码核对系统记录。用已有账号登录原门户，在有正式共享单据的厂区核对采购版本。"])
    guide.append(["纸品包装", "基础设置 → 纸品选项、货号与包装 → 下载货号包装模板", "已有配置保留。补录使用对应模板预览及确认。二维纸品保留二维，按原单位填写。"])
    guide.append(["仓库仓位", "基础设置 → 车间与仓位", "保留已用仓位编号。补录可下载仓位模板。停用仓位上如有库存，先核对实物。"])
    guide.append(["价格与币种", "采购单纸品明细、收料单及期初库存对应行", "每行核实单价、币种、计价单位及依据，按原币分别核对。已确认采购价格按正式采购版本查证。"])
    guide.append(["月首往来", "应付与付款 → 提出期初余额、东康 → 收款与往来", "按厂区、币种和方向填写底表。线上逐笔提出、东康同意、内部确认。底表仅供双方核对，金额为零时明确填写 0。"])
    guide.append(["在用箱唛", "箱唛资料库 → 更多 → 关联订单、供应商门户 → 箱唛模板库", "先找到原件与在用版本，再按新承接采购单号勾选，保留其他在用关联。复查采购单与东康可见版本。"])
    guide.append(["历史箱唛原件", "箱唛资料库 → 资料详情、客户订单中心 → 箱唛资料", "核对版本、原件与共享范围。旧来源在仓库只读，仍在用的由具备业务原件维护权限的原上传人或管理员在客户订单中心核实。"])

    def sheet(name, fields):
        page = book.create_sheet(name)
        page.append(fields)
        return page

    vendor = sheet("东康身份", ["厂区", "固定供应商代码", "本厂供应商记录ID", "系统状态", "现场核对人", "门户核对结果"])
    status = "缺少固定代码记录"
    if supplier:
        status = "启用" if supplier.status == "ACTIVE" else "停用"
    vendor.append([factory, CARTON_DEFAULT_SUPPLIER_CODE, supplier.id if supplier else None, status])
    sheet("客户责任", ["厂区", "仓库客户编号", "客户名称", "业务来源客户编号", "负责人企业账号", "协作人员企业账号", "现场核对结果"])
    sheet("纸品包装", ["厂区", "货号", "配置组", "纸品行号", "纸品类型", "纸质", "长", "宽", "高", "尺寸单位",
                   "计量单位", "每箱装产品数", "计算方式", "对应箱行号", "每箱配套用量", "现场核对结果"])
    sheet("仓库仓位", ["厂区", "仓库", "仓位编号", "启用状态", "实物核对结果"])
    sheet("价格币种", ["厂区", "仓库客户编号", "采购单号或期初凭据号", "纸品行号", "货号", "纸品类型", "规格", "尺寸单位",
                   "计价单位", "单价", "原币种", "核价依据", "现场核对结果"])
    sheet("月首往来底表", ["厂区", "固定供应商代码", "币种", "月首切账日", "方向（应付／预付）", "原币金额（含明确零）",
                     "我方凭证号／依据", "东康凭证号／依据", "双方核对结果"]).append([factory, CARTON_DEFAULT_SUPPLIER_CODE])
    sheet("箱唛对应", ["厂区", "客户", "货号", "合同号", "客户PO（如有）", "原件文件名", "原件标识（如有）", "在用版本", "共享范围", "新承接采购单号", "供应商可见版本", "现场核对结果"])
    for page in book:
        page.freeze_panes = "A2"
        for cell in page[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="165E61")
            width = max(18, len(cell.value) * 2 + 4)
            page.column_dimensions[get_column_letter(cell.column)].width = width
            if page != guide:
                page.column_dimensions[get_column_letter(cell.column)].number_format = "@"
    guide.column_dimensions["B"].width = 52
    guide.column_dimensions["C"].width = 84
    for row in guide.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        guide.row_dimensions[row[0].row].height = 38
    output = BytesIO()
    book.save(output)
    return output.getvalue()
