"""Huakang C cutting intake for Kingdee compact and levelled exports."""
from base64 import b64encode
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
from pathlib import PurePath
from zipfile import ZipFile

import openpyxl
from fastapi import HTTPException
from pydantic import Field

from app.services.cutting_kingdee_lines import resolve
from sqlalchemy import select

from app.models.cutting_ops import CuttingMaster
from app.services import cutting_ops as c, cutting_schemas as s
from app.services.cutting_bom_import import Confirm as FileCommand, MAX_BYTES
from app.services.cutting_schedule_import import text
from app.services.order_workbook_bounds import worksheet_bounds

ACTION = 'kingdee-import'
HEADER = ['物料编码', '物料名称', '属性', '单位', '用量']


class Confirm(FileCommand):
    create_materials: bool
    selection: str | None = Field(default=None, max_length=800000, exclude_if=lambda v: v is None)


class Recover(s.Strict):
    command: Confirm


def _number(value, where):
    try:
        n = Decimal(value)
    except InvalidOperation:
        raise HTTPException(422, where + '用量缺失或格式无效')
    c.require(n.is_finite() and 0 <= n <= 100000000 and -6 <= n.as_tuple().exponent <= 8,
              where + '用量须为非负数，最多六位小数', 422)
    return n


def _sheet(book, sheet):
    title = sheet.title
    sheet.reset_dimensions()
    height, width = worksheet_bounds(book, sheet, 1000, 13, f'{title} 超出 1000 行或 13 列', 422)
    levelled = width == 13
    current = pending = None
    indirect = False
    stack = []
    found = False
    for i, cells in enumerate(sheet.iter_rows(max_row=height, max_col=width), 1):
        where = f'{title} 第 {i} 行：'
        c.require(not any(x.data_type in ('f', 'e') for x in cells), where + '不支持公式或错误单元格', 422)
        fields = [text(x) for x in cells]
        if not any(fields):
            c.require(not pending, where + '裁片和对应布料之间不能有空行', 422)
            continue
        c.require(sheet.sheet_state == 'visible', where + '非空工作表不可隐藏', 422)
        if not found and fields[:5] == HEADER and width in (5, 6):
            found = True
            continue
        found = True
        if levelled:
            blank, depth, code, name, attr, version, status, unit, num, den, std, _, actual = fields
            c.require(not blank and depth in ('0', '1', '2', '3', '4'), where + '层级或列位置不符', 422)
            level = int(depth)
            c.require(level <= len(stack) and (level == 0) == code.startswith('04-08-'),
                      where + '层级跳跃或根项编码不符', 422)
            stack = stack[:level]
            parent = stack[-1] if stack else ''
            stack.append(code)
            amount = _number(actual, where)
            c.require(_number(std, where) == amount, where + '标准用量与实际数量不一致', 422)
            if level:
                c.require(_number(den, where) == 1 and _number(num, where) == amount,
                          where + '仅支持分母为 1 且分子与标准用量一致的层级表', 422)
            else:
                c.require(amount == 1 and _number(num, where) == _number(den, where) == 0,
                          where + '根项基数不符', 422)
            c.require(not status or status == '已审核', where + '请核对金蝶审核状态', 422)
        else:
            c.require(width in (5, 6), where + '仅支持金蝶五／六列简表或十三列层级表', 422)
            code, name, attr, unit, quantity = fields[:5]
            version = ''
            amount = _number(quantity, where)
        c.require(code and name and unit and len(name) <= 120 and len(code) <= 77 and
                  attr in ('自制', '委外', '外购'), where + '请核对物料编码、名称、属性和单位', 422)
        fabric = code.startswith(('01-', '04-06-'))
        if pending:
            c.require(fabric and attr in ('外购', '委外') and unit == '码' and amount > 0 and
                      (not levelled or parent == pending['code']), where + '上一裁片缺少直接对应的正用量布料（码）', 422)
            pending.update(material=code, material_name=name, attribute=attr, quantity=format(amount, 'f'), row=i)
            indirect = attr == '委外'
            pending = None
            continue
        if code.startswith('04-08-'):
            indirect = False
            c.require(attr == '自制' and unit == '套' and (levelled or amount == 0),
                      where + '根项应为自制套装，简表根用量为 0', 422)
            if current:
                yield current
            current = dict(item_no=title, root=code, code='KD-' + code, name=name, version=version,
                           row=i, parts=[], excluded=[])
            continue
        c.require(current and amount > 0, where + '缺少成品根项或子项用量无效', 422)
        if code.startswith('04-01-'):
            c.require(not levelled or amount == 1, where + '层级表多片裁片的展开倍数需工程核对，请改用每套净用量模板', 422)
            c.require(attr == '自制' and unit.casefold() == 'pcs' and amount == int(amount) <= 100000
                      and (not levelled or parent.startswith(('04-10-', '04-04-', '04-03-'))),
                      where + '请核对裁片上级、属性、单位或整数片数', 422)
            c.require(not any(p['code'] == code for p in current['parts']), where + '同款裁片编码重复', 422)
            pending = dict(code=code, name=name, pieces=int(amount), part_row=i)
            current['parts'].append(pending)
        else:
            c.require(fabric or code.startswith(('04-10-', '04-04-', '04-03-', '02-', '03-')),
                      where + '未识别的物料类型，请核对来源', 422)
            if levelled:
                c.require(not parent.startswith('04-01-') and (not fabric or parent.startswith(('04-04-', '04-03-', '04-06-'))),
                          where + '裁片存在额外子项或布料层级不明', 422)
                if code.startswith(('04-10-', '04-04-', '04-03-')):
                    expected_parent = '04-08-' if code.startswith('04-10-') else '04-10-'
                    c.require(parent.startswith(expected_parent), where + '工序上级不符，请核对层级', 422)
                    c.require(amount == 1, where + '上级数量不是 1，请核对展开倍数', 422)
            if fabric:
                c.require(unit == '码', where + '未识别布料单位', 422)
                c.require(levelled or indirect, where + '布料没有明确对应的裁片或委外工序，请核对来源', 422)
            else:
                indirect = code.startswith(('04-04-', '04-03-')) and attr == '委外'
            current['excluded'].append(dict(row=i, code=code, name=name, quantity=format(amount, 'f'), unit=unit,
                                            fabric=fabric, attribute=attr))
    c.require(not pending, f'{title} 末行裁片缺少布料', 422)
    c.require(not found or current, f'{title} 没有有效成品', 422)
    if current:
        yield current


def parse(content, filename):
    c.require(PurePath(filename).suffix.lower() == '.xlsx' and 0 < len(content) <= MAX_BYTES,
              '请选择不超过 5 MB 的金蝶 .xlsx 原表', 422)
    try:
        with ZipFile(BytesIO(content)) as archive:
            files = archive.infolist()
            c.require(len(files) <= 200 and sum(f.file_size for f in files) <= 20*1024*1024 and
                      not any('externallinks/' in f.filename.lower() or f.filename.lower().endswith('vbaproject.bin')
                              for f in files), '工作簿超限，或含宏、外部链接', 422)
        book = openpyxl.load_workbook(BytesIO(content), read_only=True, keep_links=False)
        try:
            c.require(len(book.worksheets) <= 20, '一次最多 20 张工作表', 422)
            styles = [style for sheet in book for style in _sheet(book, sheet)]
        finally:
            book.close()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, '无法读取金蝶原表，请检查文件及列格式') from exc
    c.require(0 < len(styles) <= 50, '一次请导入 1 至 50 款', 422)
    c.require(len({r['root'] for r in styles}) == len(styles), '工作簿内成品编码重复，请核对分款', 422)
    return styles


def preview(db, user, content, filename, styles, selection=None):
    styles = resolve(db, styles, selection)
    digest = sha256(content).hexdigest()
    errors, materials = [], {}
    for style in styles:
        loc = f"{style['item_no']} 第 {style['row']} 行"
        parts = style['parts']
        c.require(0 < len(parts) <= 200, loc + '：每款需要 1 至 200 种裁片', 422)
        groups = {}
        for line in style['lines']:
            if line['department'] != '裁床':
                continue
            code = line['code']
            item = materials.setdefault(code, dict(code=code, name=line['name'], unit=line['unit'], version=0, id=None))
            c.require(item['name'] == line['name'] and item['unit'] == line['unit'],
                      loc + '：同编码布料名称或单位冲突 ' + code, 422)
            group = groups.setdefault(code, dict(code=code, attribute=line['attribute'], unit=line['unit'],
                                                  parts=[], rows=[], total=Decimal(0)))
            if line['attribute'] != '物料库':
                c.require(group['attribute'] in ('物料库', line['attribute']),
                          loc + '：同款布料供料属性冲突 ' + code, 422)
                group['attribute'] = line['attribute']
            if line['part'] not in group['parts']:
                group['parts'].append(line['part'])
            group['rows'].append(line['row'])
            group['total'] += Decimal(line['quantity'])
            c.require(group['total'] < 10**12, loc + '：物料每套合计过大', 422)
        c.require(len(groups) <= 300, loc + '：单款最多 300 种裁床物料', 422)
        style['materials'] = [dict(g, total=format(g['total'], 'f')) for g in groups.values()]
        style['pieces'] = sum(p['pieces'] for p in parts)
        style['yards'] = format(sum(g['total'] for g in groups.values() if g['unit'] == '码'), 'f')
    c.require(len(materials) <= 500, '单批布料编码超过 500 种，请拆分', 422)
    for item in db.scalars(select(CuttingMaster).where(CuttingMaster.factory_id == c.FACTORY,
                           CuttingMaster.kind == 'material', CuttingMaster.code.in_(materials.keys()))):
        target = materials[item.code]
        ref = c.view(db, item)
        target.update(id=item.id, version=item.version)
        data = ref['data']
        if ref['status'] != 'active' or data['unit'] != target['unit'] or data['category'] != 'fabric' or data['name'] != target['name']:
            errors.append(f'{item.code} 已有裁床物料停用或名称、类别、单位不一致，请核对主档')
    existing = db.scalars(select(CuttingMaster.code).where(CuttingMaster.factory_id == c.FACTORY,
                          CuttingMaster.kind == 'bom', CuttingMaster.code.in_([r['code'] for r in styles])))
    for code in sorted(existing):
        next(style for style in styles if style['code'] == code)['exists'] = True
        errors.append(f'{code} 已存在，请在原 BOM 中核对或修订')
    missing = [m for m in materials.values() if not m['id']]
    if missing and not c.allowed(user, 'master_write'):
        errors.append('请由有物料维护权限的人员先补齐缺少的裁床物料，再重新预览')
    result = dict(file_name=filename, file_sha256=digest, styles=styles, materials=materials, missing=missing, errors=errors)
    result['fingerprint'] = None if errors else c.payload_fingerprint(
        dict(actor=user.id, preview=result, selection=selection), ACTION+'-v2')
    return result


def confirm(db, user, body, content, styles):
    fresh = preview(db, user, content, body.file_name, styles, body.selection)
    styles = fresh['styles']
    c.require(fresh['fingerprint'] == body.fingerprint and body.expected_version == 0, '资料或文件已变化，请重新预览')
    c.require(bool(fresh['missing']) == body.create_materials, '请明确核对本次新增物料范围')
    if body.create_materials:
        c.authorize(user, body.factory_id, 'master_write')
    def save(kind, code, data):
        return c.save(db, user, s.Save(factory_id=c.FACTORY, operation_id=body.operation_id,
                      expected_version=0, reason=body.reason, kind=kind, code=code, data=data))
    for item in fresh['missing']:
        ref = save('material', item['code'], dict(name=item['name'], category='fabric', unit='码',
                   source_reference='金蝶 ' + body.file_sha256))
        item.update(id=ref['id'], version=ref['version'])
    codes = []
    for style in styles:
        requirements = []
        for group in style['materials']:
            ref = fresh['materials'][group['code']]
            rows = '、'.join(str(row) if row else '新增' for row in group['rows'])
            requirements.append(dict(material_id=ref['id'], material_version=ref['version'], part_codes=group['parts'],
                quantity_per_set=group['total'], unit=group['unit'], stage='裁剪', required_for_cutting=True,
                note=f"{group['attribute']} · 原表行 {rows}"[:300]))
        source = f"金蝶 {style['item_no']} 行{style['row']} {body.file_sha256}"
        save('bom', style['code'], dict(name=style['name'], item_no=style['item_no'], style=style['root'],
             color='见原表规格', source_reference=source, requirements=requirements,
             parts=[dict(code=p['code'], name=p['name'], pieces_per_set=p['pieces']) for p in style['parts']]))
        codes.append(style['code'])
    # The original is part of the atomic receipt only, never the API response.
    return dict(codes=codes, created_materials=len(fresh['missing']), file_name=body.file_name,
                file_sha256=body.file_sha256, original_base64=b64encode(content).decode('ascii'),
                import_audit=dict(reason=body.reason, changes={style['code']: style.get('changes', []) for style in styles}))


def public_result(result):
    return {key: result[key] for key in ('codes', 'created_materials', 'file_name', 'file_sha256')}
