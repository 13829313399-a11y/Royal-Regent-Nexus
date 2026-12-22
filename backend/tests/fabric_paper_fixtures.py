from collections import defaultdict
from decimal import Decimal

from test_fabric_master_chase import master


def restore_pre_fee_order(order):
    """Reconstruct a stored pre-pricing engineering order before its first event."""
    from sqlalchemy import select
    from app.db import SessionLocal
    from app.models.warehouse_operations import WarehouseOperation
    from app.services import warehouse_operations as wh

    with SessionLocal() as db:
        rows = db.scalars(select(WarehouseOperation).where(
            WarehouseOperation.warehouse == 'fabric', WarehouseOperation.factory_id == 'huakang-c',
            WarehouseOperation.kind.in_(('SUB_ORDER', 'SUB_ACTION')))).all()
        assert not any(wh.entry_data(row)['data'].get('order_id') == order['id'] for row in rows)
        row, = [r for r in rows if wh.entry_data(r)['data'].get('id') == order['id']]
        data = wh.entry_data(row)['data']
        assert data.pop('fee_version') == 1
        data['trace_attribution'] = data['process'] == '贴合'
        for output in data['outputs']:
            assert output.pop('pricing') is None
            for key in ('estimated_amount', 'material_id', 'article_no', 'specification'):
                output.pop(key)
        row.payload_json = wh.dump(data)
        db.commit()
        return data


def paper_requirements(client, batches):
    """Build test engineering lines for the specified stock without binding the plan to a roll."""
    state = client.get('/api/warehouse-operations/fabric/subcontract', params={'factory_id': 'huakang-c'}).json()
    stock = {row['id']: row for row in state['stock']}
    materials = {row['item_code']: row for row in state['materials']}
    totals = defaultdict(Decimal)
    for row in batches:
        batch = stock[row['id']]
        code = batch['item_code']
        if code not in materials:
            result = client.post('/api/fabric-warehouse/master', json=master(
                code=code, name=batch['item_name'], data={'unit': batch['unit'], 'category': batch['material_category']}))
            assert result.status_code == 200, result.text
            materials[code] = result.json()
        totals[code] += Decimal(row['quantity'])
    return [dict(id=materials[code]['id'], revision=materials[code]['revision'], quantity=str(q))
            for code, q in totals.items()]
