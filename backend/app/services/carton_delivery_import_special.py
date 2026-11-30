"""Typed special-order matching for supplier originals; never fabricate contracts."""
from decimal import Decimal
from app.services.carton_procurement_imports import _dongkang_identity


def archived_order_numbers(db, factory, supplier_id):
    from sqlalchemy import or_, select
    from app.models.carton_special_requests import SpecialRequest, SpecialVersion
    from app.services.carton_special_requests import deleted_predicate
    published = select(SpecialVersion.id).where(SpecialVersion.factory_id == factory,
        SpecialVersion.request_id == SpecialRequest.id, SpecialVersion.action == "SEND").exists()
    query = select(SpecialRequest.request_no).where(SpecialRequest.factory_id == factory,
        SpecialRequest.supplier_id == supplier_id, SpecialRequest.kind.in_(("SAMPLE", "WORKSHOP_MISC")),
        SpecialRequest.status != "SUBMITTED", ~deleted_predicate(),
        or_(SpecialRequest.origin == "SUPPLIER_EXTRA", published))
    return {_dongkang_identity(number) for number in db.scalars(query)}


def validate_native_price(item, selected):
    """Keep the reviewed original price and explicit free choice on SP papers."""
    from app.schemas.carton_supplier_portal import ShipLine
    from pydantic import ValidationError
    price = item['unit_price']
    item['free_confirmed'] = bool(selected and selected.get('free_confirmed'))
    if price is None:
        item['reason'] = '原送货单缺少单价，请供应商补齐原单；免费纸品请明确填写零'
    elif Decimal(str(price)) < 0:
        item['reason'] = '原送货单价不能为负数'
    elif Decimal(str(price)) == 0 and not item['free_confirmed']:
        item.update(free_confirmation_required=True, reason='原单价为零，请明确确认本行免费并重新校验')
    elif item['free_confirmed'] and Decimal(str(price)) != 0:
        item['reason'] = '只有原单价为零的纸品可以确认免费'
    else:
        try:
            ShipLine(order_line_id=item['order_line_id'], issue_id=item['issue_id'],
                     quantity=item['delivered_quantity'], unit_price=price, free_confirmed=item['free_confirmed'])
        except ValidationError:
            item['reason'] = '原送货数量或单价格式超出范围；数量最多4位小数，单价最多6位小数'
        else:
            item.update(status='READY', reason='已匹配样板或杂单')
