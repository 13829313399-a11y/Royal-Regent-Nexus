"""Strict, paginated reconciliation of the four live-account templates."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils.exceptions import InvalidFileException

FACTORY = 'huakang-c'
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 5_000
INSTRUCTIONS = '填写说明'
MANIFEST = '来源清单'
COMMON = {'source_id': '来源 ID', 'factory': '厂区', 'old_sheet': '原表名', 'old_row': '原表行号'}
MASTER = {'code': '编码', 'name': '名称'}
MATERIAL, UNIT, SUPPLIER, PROCESSOR, LOCATION = ('资料-物料', '资料-单位', '资料-供应商', '资料-加工厂', '资料-仓位')
OPENING, IN_TRANSIT, SUBCONTRACT, CHECKLIST = ('期初库存', '在途待收', '在办委外', '防漏核对')
PRICE = {'price_kind': '计价标识', 'price': '单价', 'currency': '币种'}
SHEETS = {
    MATERIAL: {**MASTER, 'category': '物料分类', 'unit': '库存单位', 'spec': '规格', 'color': '色号'},
    UNIT: MASTER,
    SUPPLIER: {**MASTER, 'contact': '联系人', 'phone': '电话'},
    PROCESSOR: {**MASTER, 'processes': '工艺（、分隔）', 'contact': '联系人', 'phone': '电话'},
    LOCATION: {**MASTER, 'warehouse': '仓库', 'category': '物料分类'},
    OPENING: {'code': '物料编码', 'place': '仓位编码', 'supplier': '原供应商编码', 'quantity': '净结存', 'lot': '缸号', 'roll': '卷号',
              'source_type': '来源分类', 'usage': '用途', 'status': '库存状态', 'customer': '客户',
              'original_customer': '原客户', 'release': '放产单号', 'voucher': '原凭证号', **PRICE, 'remark': '依据或备注'},
    IN_TRANSIT: {'code': '物料编码', 'supplier': '供应商编码', 'voucher': '采购或自采单号', 'line': '原单明细号',
                 'source_type': '来源分类', 'usage': '用途', 'quantity': '待收数量', 'ordered': '原订数量', 'received': '原账已收数量',
                 'price': '原币单价', 'currency': '币种',
                 'expected': '预计到料日', 'customer': '客户', 'release': '放产单号'},
    SUBCONTRACT: {'processor': '加工厂编码', 'process': '工艺', 'voucher': '原委外单号', 'send_voucher': '原实发凭证号',
                  'code': '原料编码', 'output': '应回物料编码', 'raw': '待结转原料数量', 'raw_outside': '加工厂实物余料', 'quantity': '尚未送达数量',
                  'uncounted': '已送待点收数量', 'expected': '交期', 'customer': '客户', 'release': '放产单号', **PRICE},
    CHECKLIST: {'kind': '事项', 'voucher': '原凭证号', 'quantity': '未办数量', 'resolution': '接续方式',
                'reference': '系统原单 ID 或旧账结清依据', 'code': '物料编码', 'supplier': '供应商编码',
                'customer': '客户', **PRICE, 'remark': '核对备注'},
}
HEADERS = {**{name: {**COMMON, **fields} for name, fields in SHEETS.items()},
           MANIFEST: {'source_id': '来源 ID', 'sheet': '去向工作表'}}
TEXT_FIELDS = {'source_id', 'code', 'place', 'lot', 'roll', 'supplier', 'processor', 'output', 'voucher', 'line',
               'release', 'send_voucher', 'reference'}
CHECK_KINDS = ('已退待补', '裁床已发未签', '待审业务')


@dataclass
class Record:
    sheet: str
    row: int
    values: dict[str, str]
    errors: list[str] = field(default_factory=list)
    result: dict = field(default_factory=dict)

    def public(self):
        return dict(sheet=self.sheet, row=self.row, source_id=self.values.get('source_id', ''),
                    old_sheet=self.values.get('old_sheet', ''), old_row=self.values.get('old_row', ''),
                    label=self.values.get('name') or self.values.get('voucher') or self.values.get('code', ''),
                    action='ERROR' if self.errors else self.result.get('action', 'NEW'), errors=self.errors,
                    target=self.result.get('target', ''))


def template():
    workbook = Workbook()
    instructions = workbook.active
    instructions.title = INSTRUCTIONS
    for line in (
        '华康 C 布料仓 · 活账切账模板',
        '四类活账一起核对。没有业务的模块保留空页；旧历史、零结存、已结案及已收齐单据留在旧账。',
        '先从原表整理来源清单。每个来源 ID 全工作簿唯一，并与对应工作表逐项一致。请将编号按文本填写以保留前导零。',
        '厂区填 huakang-c 或华康 C。原表名及原表行号用于回查。按原库存单位填数量和单价。日期填 YYYY-MM-DD。',
        '物料分类填布料、辅料或线。来源分类填采购部采购、仓内自采或客供物料。用途填本厂用或发印尼。',
        '状态填正常、共用、无单、呆滞或报减值。共用填写原客户、原放产和依据。布料每个实际卷一行。',
        '计价标识填计价或仅备注。计价及仓内自采在途用人民币 CNY。仅备注批次金额为零，单价和币种可一并留空。客供物料只填仅备注。',
        '在途若有原订和旧账已收，两个数量都填，原订减旧收等于待收。原采购明细号沿用新版追货表的稳定 ID。',
        '委外同一原单可填写多条原料和产物，实发只列一次。待结转原料含已加工但尚未入库的投入，实物余料是厂内未加工量。',
        '委外分开写尚未送达与已送待点收，切账时不再次发料或重复入库。'
        '防漏核对逐项填写已退待补、裁床已发未签、待审业务。接续填系统接续或旧账已清。'
        '有现行系统原单时填原单 ID；旧账已清时填旧账结清凭据、未办数量填 0。',
        '纸单待补或裁床未签可填期初承接。待补填写原供应商及估值，裁床须关联真实领料申请。这里只接续余额。',
        '无事项仍须在向导逐项确认已查旧账。修正全部错误后再确认。确认前旧账及现有库均不会变更。',
    ):
        instructions.append([line])
    instructions.column_dimensions['A'].width = 116
    instructions['A1'].font = Font(bold=True, size=16, color='245047')
    for name, fields in HEADERS.items():
        sheet = workbook.create_sheet(name)
        sheet.append(list(fields.values()))
        sheet.freeze_panes = 'D2' if name != MANIFEST else 'B2'
        for cell, key in zip(sheet[1], fields, strict=True):
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill('solid', fgColor='245047')
            column = sheet.column_dimensions[cell.column_letter]
            column.width = max(15, len(str(cell.value)) * 2 + 3)
            if key in TEXT_FIELDS:
                column.number_format = '@'
        sheet.auto_filter.ref = sheet.dimensions
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def clean(cell):
    value = cell.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()[:10]
    return str(value).strip() if value is not None else ''


def sheet_records(sheet, fields):
    if (sheet.max_row or 0) > MAX_ROWS + 1 or (sheet.max_column or 0) > len(fields) + 32:
        return [Record(sheet.title, 1, {}, ['工作表范围超出模板，请只保留需导入的活账行列'])]
    rows = sheet.iter_rows()
    header = next(rows, ())
    if [clean(cell) for cell in header[:len(fields)]] != list(fields.values()) or any(
            clean(cell) for cell in header[len(fields):]):
        return [Record(sheet.title, 1, {}, ['表头与模板不一致，请保留列名及顺序'])]
    result = []
    for number, cells in enumerate(rows, 2):
        if not any(clean(cell) for cell in cells):
            continue
        values = {key: clean(cell) for key, cell in zip(fields, cells)}
        record = Record(sheet.title, number, values)
        if any(clean(cell) for cell in cells[len(fields):]):
            record.errors.append('存在模板外数据列，请核对列位')
        for key, cell in zip(fields, cells):
            if cell.data_type in {'f', 'e'}:
                record.errors.append(f'{fields[key]}须为原始值，请粘贴数值或文本')
            elif len(values[key]) > (500 if key == 'remark' else 128):
                record.errors.append(f'{fields[key]}过长')
            elif key in TEXT_FIELDS and cell.value is not None and not isinstance(cell.value, str):
                record.errors.append(f'{fields[key]}须按文本填写，保留前导零')
        if not values.get('source_id'):
            record.errors.append('缺少来源 ID')
        if sheet.title != MANIFEST:
            if values.get('factory') not in {FACTORY, '华康 C', '华康C'}:
                record.errors.append('厂区须为华康 C')
            if not values.get('old_sheet') or not values.get('old_row', '').isdigit() or int(values['old_row']) < 1:
                record.errors.append('请填写原表名及大于 0 的原表行号')
        result.append(record)
        if len(result) > MAX_ROWS:
            raise HTTPException(422, f'{sheet.title}超过 {MAX_ROWS} 条，请核对工作簿范围')
    return result


def read(content, filename):
    if len(content) > MAX_BYTES or not filename.lower().endswith('.xlsx'):
        raise HTTPException(422, '请选择不超过 8 MB 的 .xlsx 活账模板')
    try:
        with ZipFile(BytesIO(content)) as source:
            if sum(entry.file_size for entry in source.infolist()) > 48 * 1024 * 1024:
                raise HTTPException(422, '工作簿展开后过大，请移除无关表格和图片')
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
    except (BadZipFile, InvalidFileException, KeyError, ValueError, OSError) as exc:
        raise HTTPException(422, '无法读取 Excel 工作簿，请使用下载的切账模板') from exc
    try:
        result = []
        for name, fields in HEADERS.items():
            if name not in workbook:
                result.append(Record(name, 1, {}, ['缺少工作表；无记录时也请保留表头']))
            else:
                result.extend(sheet_records(workbook[name], fields))
        for name in set(workbook.sheetnames) - set(HEADERS) - {INSTRUCTIONS}:
            result.append(Record(name, 1, {}, ['出现模板外工作表，请移出本次切账工作簿']))
        if len(result) > 2 * MAX_ROWS:
            raise HTTPException(422, f'四类活账合计最多 {MAX_ROWS} 个来源 ID')
    finally:
        workbook.close()
    data = [item for item in result if item.sheet != MANIFEST and item.values]
    listed = [item for item in result if item.sheet == MANIFEST and item.values]
    actual = Counter(item.values['source_id'] for item in data)
    expected = Counter(item.values['source_id'] for item in listed)
    destination = {item.values['source_id']: item.values['sheet'] for item in listed}
    for item in data:
        identity = item.values['source_id']
        if identity and actual[identity] > 1:
            item.errors.append('来源 ID 在工作簿中重复')
        if expected[identity] != 1 or destination.get(identity) != item.sheet:
            item.errors.append('来源清单缺行、重号或去向页不一致')
    for item in listed:
        identity = item.values['source_id']
        if expected[identity] > 1:
            item.errors.append('来源清单中的 ID 重复')
        if item.values['sheet'] not in SHEETS:
            item.errors.append('去向工作表不属于四类活账或防漏核对')
        if identity and actual[identity] == 0:
            item.errors.append('来源清单有该 ID，数据页没有对应行')
    if not data:
        result.append(Record(MANIFEST, 1, {}, ['工作簿没有可核对的活账或防漏凭证']))
    return result
