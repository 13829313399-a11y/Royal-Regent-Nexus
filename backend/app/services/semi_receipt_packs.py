"""Optional physical packing notes, never a stock unit conversion."""

from decimal import Decimal
from fastapi import HTTPException
from app.services import warehouse_operations as wh


def normalize(rows, actual, confirmed=False):
    out = []
    total = Decimal(0)
    for row in rows:
        kind = row['kind']
        count = row.get('count', '1')
        size = row.get('per_pack', '')
        if not size:
            raise HTTPException(422, '填写包装数量后请补每包装实点数，或移除这行包装')
        units = wh.quantity(size, '每包装实点数', allow_zero=False)
        n = Decimal(1) if kind == 'LOOSE' else wh.quantity(count, '包装个数', allow_zero=False)
        if n != n.to_integral_value():
            raise HTTPException(422, '箱袋数量须为整数')
        total += n * units
        if total >= Decimal('1000000000000'):
            raise HTTPException(422, '包装合计超过可登记的数量范围')
        out.append(
            {'kind': kind, 'count': wh.text(n), 'per_pack': wh.text(units), 'total': wh.text(n * units)}
        )
    diff = bool(out and total != wh.decimal(actual))
    if diff and not confirmed:
        raise HTTPException(422, '箱袋明细合计与本次实点不同，请核实并确认仍按实点总数入库')
    return out, diff
