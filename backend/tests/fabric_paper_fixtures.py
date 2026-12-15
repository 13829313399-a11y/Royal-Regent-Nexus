from collections import defaultdict
from decimal import Decimal

from test_fabric_master_chase import master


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
