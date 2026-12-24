"""Resolve per-style edits against server-parsed rows and the local material catalog."""
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field, TypeAdapter, ValidationError
from sqlalchemy import select

from app.models.cutting_ops import CuttingMaster
from app.services import cutting_ops as c, cutting_schemas as s


class Edit(s.Strict):
    # A zero source row means an addition. Omitted source rows stay unchanged.
    row: Annotated[int, Field(strict=True, ge=0, le=1000)]
    deleted: Annotated[bool, Field(strict=True)] = False
    source_row: Annotated[int, Field(strict=True, ge=1, le=1000)] | None = None
    material_id: s.Text | None = None
    material_version: Annotated[int, Field(strict=True, ge=1)] | None = None
    part: s.Code | None = None
    department: Literal['裁床', '车缝', '手工', '手工／车缝', '委外', '其他'] | None = None
    quantity: Annotated[str, Field(pattern=r'^[0-9]{1,9}(\.[0-9]{1,6})?$')] | None = None
    unit: s.Text | None = None


class Style(s.Strict):
    code: s.Code
    edits: Annotated[list[Edit], Field(max_length=1200)]


_selection = TypeAdapter(Annotated[list[Style], Field(min_length=1, max_length=50)])


def source_lines(style):
    lines = [dict(row=p['row'], code=p['material'], name=p['material_name'], attribute=p['attribute'],
                  unit='码', quantity=p['quantity'], department='裁床', part=p['code'], fabric=True)
             for p in style['parts']]
    for r in style['excluded']:
        if r['code'].startswith(('04-10-', '04-04-', '04-03-')):
            continue
        lines.append(dict(**r, department='委外' if r['fabric'] else '手工／车缝', part=None))
    return sorted(lines, key=lambda line: line['row'])


def _apply(style, edits, catalog):
    originals = {line['row']: line for line in style['lines']}
    parts = {p['code'] for p in style['parts']}
    seen, additions = set(), []
    result = originals.copy()
    for edit in edits:
        loc = f"{style['code']} " + (f"第 {edit.row} 行" if edit.row else '新增行')
        before = originals.get(edit.row)
        if edit.row:
            c.require(before and edit.row not in seen, loc + '不属于本款可编辑物料或行号重复', 422)
            seen.add(edit.row)
        if edit.deleted:
            c.require(before and edit.model_fields_set == {'row', 'deleted'}, loc + '删除参数无效', 422)
            del result[edit.row]
            continue
        c.require(edit.quantity and edit.department and edit.unit, loc + '请填写用量、单位及领料部门', 422)
        c.require(edit.part is None or edit.part in parts, loc + '裁片不属于当前款', 422)
        try:
            amount = TypeAdapter(s.Quantity).validate_python(edit.quantity)
        except ValidationError as exc:
            raise HTTPException(422, loc + '每套用量须为正数，最多六位小数') from exc
        c.require(amount <= 100000000, loc + '用量过大', 422)
        if edit.material_id:
            c.require(edit.source_row is None, loc + '请只选择一种物料来源', 422)
            material = catalog.get(edit.material_id)
            c.require(material and material['status'] == 'active' and material['version'] == edit.material_version,
                      loc + '物料已变化，请重新选择有效版本')
            data = material['data']
            c.require(edit.unit == data['unit'], loc + '单位与物料版本不一致', 422)
            line = dict(row=edit.row, code=material['code'], name=data['name'], attribute='物料库',
                        fabric=data['category'] == 'fabric', material_id=material['id'], version=material['version'])
        else:
            source = originals.get(edit.source_row) if edit.source_row else before
            c.require(source and edit.material_version is None, loc + '请选择本款原表物料或物料库版本', 422)
            line = dict(source, row=edit.row)
            if edit.source_row:
                line['source_row'] = edit.source_row
            if edit.department == '裁床':
                c.require(edit.unit == source['unit'], loc + '变更裁床单位请选用对应物料库版本', 422)
        if edit.department == '裁床':
            c.require(line['fabric'] and edit.part, loc + '裁床用料须选择布料和所属裁片', 422)
        line.update(part=edit.part, department=edit.department, unit=edit.unit, quantity=edit.quantity)
        if edit.row:
            result[edit.row] = line
        else:
            additions.append(line)
    style['lines'] = [*result.values(), *additions]
    missing = parts - {r['part'] for r in style['lines'] if r['department'] == '裁床'}
    c.require(not missing, style['code'] + ' 裁片缺少裁床用料：' + '、'.join(sorted(missing)), 422)
    style['changes'] = [dict(before=originals[i], after=result.get(i)) for i in sorted(seen)]
    style['changes'].extend(dict(before=None, after=line) for line in additions)


def resolve(db, styles, selection):
    if selection is None:
        chosen = [Style(code=x['code'], edits=[]) for x in styles]
    else:
        try:
            chosen = _selection.validate_json(selection)
        except ValidationError as exc:
            raise HTTPException(422, '请勾选款式并核对物料行，数量须为正数且最多六位小数') from exc
    by_code = {s['code']: s for s in styles}
    c.require(len(set(x.code for x in chosen)) == len(chosen) and all(x.code in by_code for x in chosen),
              '所选成品重复或不属于本文件', 422)
    ids = {e.material_id for x in chosen for e in x.edits if e.material_id}
    c.require(len(ids) <= 500, '单批物料库引用超过 500 种，请拆分', 422)
    catalog = {m.id: c.view(db, m) for m in db.scalars(select(CuttingMaster).where(
        CuttingMaster.factory_id == c.FACTORY, CuttingMaster.kind == 'material', CuttingMaster.id.in_(ids)))}
    selected = []
    for entry in chosen:
        style = by_code[entry.code]
        style['lines'] = source_lines(style)
        if entry.edits:
            _apply(style, entry.edits, catalog)
        selected.append(style)
    return selected
