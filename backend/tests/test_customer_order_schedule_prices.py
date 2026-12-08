"""The uploaded schedule may provide a scoped, auditable fallback for a missing PO price."""
from io import BytesIO

from openpyxl import Workbook, load_workbook

from app.services import customer_order_schedule_prices as prices
from app.services import customer_order_unified as service
from app.services.customer_order_manual import apply_overrides_to_preview
from app.services.customer_order_shushupapa import prepare_row as prepare_shushupapa


BAR = prices.RULES[('huaxing', 'barter')]
SHU = prices.RULES[('huaxing', 'shushupapa')]
CAS = prices.RULES[('huadeng', 'casdon')]


def summary(sheet, number, customer, item, pack, price, po):
    values = {2: '正单', 3: 'TNT/123', 5: po, 6: customer, 7: item, 10: 12, 11: pack, 14: price}
    for column, value in values.items():
        sheet.cell(number, column, value)


def template():
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, headers in (('接单表', service.ORDER_HEADERS), ('正单评审表', service.ORDER_HEADERS),
                          ('ITEM表', service.ITEM_HEADERS)):
        sheet = workbook.create_sheet(name)
        header = 4 if name == '正单评审表' else 3
        for column, value in enumerate(headers, 1):
            sheet.cell(header, column, value)
        sheet.cell(12, 1, '取消单')
    return workbook


def po(**kwargs):
    return {'id': 'test-row', 'po_no': '0123', 'product_no': '8123-X', 'customer_name': 'WM USA',
            'order_type': '正单', 'quantity': '1', 'units_per_carton': '4', 'issues': [], **kwargs}


def apply(row, index, rule=BAR, source_pack='4'):
    prices.apply_schedule_price(row, index, rule, 'test.xlsx', source_pack=source_pack)


def test_conflict_same_po_and_independent_lines():
    workbook = template()
    order = workbook['接单表']
    summary(order, 4, 'WM USA', '8123-X', 4, 12.345, '0123')
    summary(order, 5, 'WM USA', '8123-X', 4, 11.62, '0124')
    summary(order, 6, 'WM USA', '8123-X', 8, 9.6, '0123')
    summary(order, 7, 'Other', '8123-X', 4, 8.5, '0123')
    summary(order, 8, 'WM USA', '8123X', 4, 7, '0123')
    summary(order, 13, 'WM USA', '8123-X', 4, 6, '0123')
    order['A14'] = '已走货订单'
    summary(order, 15, 'WM USA', '8123-X', 4, 12.345, '0123')
    index = prices.read_schedule_prices(workbook, BAR)

    exact = po()
    apply(exact, index)
    assert exact['unit_price_hkd'] == '12.345'
    assert exact['amount_hkd'] == '12.35'
    assert '接单表!N4' in exact['lineage']['unit_price_hkd']
    assert exact['_po_price_history_fields'] == ['amount_hkd', 'unit_price_hkd']
    workbook.close()

    ambiguous = po(po_no='0456')
    apply(ambiguous, index)
    assert 'unit_price_hkd' not in ambiguous
    assert [item['code'] for item in ambiguous['issues']] == ['schedule_price_conflict']

    for unresolved in (po(customer_name='Different'), po(product_no='8123'), po(amount_hkd='259')):
        apply(unresolved, index)
        assert 'unit_price_hkd' not in unresolved
    unknown_pack = po()
    apply(unknown_pack, index, source_pack='')
    assert 'unit_price_hkd' not in unknown_pack
    zero = po(unit_price_usd='0', amount_usd='0')
    apply(zero, index)
    assert zero['unit_price_usd'] == '0' and 'unit_price_hkd' not in zero


def test_shushupapa_direct_usd_price_not_other_currency_and_row_four_header():
    workbook = template()
    review = workbook['正单评审表']
    summary(review, 5, 'WM USA', '8123-X', 4, 19.99, '0123')
    review['P5'] = 2.58
    out = BytesIO()
    workbook.save(out)
    service.ensure_unified_schedule('a.xlsx', out.getvalue(), factory_id='huaxing', customer_code='shushupapa')
    row = po(_huaxing_customer='shushupapa')
    apply(row, prices.read_schedule_prices(workbook, SHU), SHU)
    assert row['unit_price_usd'] == '2.58' and 'unit_price_hkd' not in row
    assert '正单评审表!P5' in row['po_price_source']
    apply_overrides_to_preview({'rows': [row]}, [
        {'row_id': row['id'], 'field': 'unit_price_usd', 'value': '0'},
    ])
    assert row['unit_price_usd'] == '0' and not row['amount_usd']

    for record in ({'unit_price': 3.8}, {'amount': 50, 'source_currency': 'EUR'},
                   {'amount': 50, 'source_currency': 'USD'}):
        source_price = po(_huaxing_customer='shushupapa')
        prepare_shushupapa(source_price, record)
        apply(source_price, prices.read_schedule_prices(workbook, SHU), SHU)
        assert not source_price['unit_price_usd'] and 'po_price_source' not in source_price
    workbook.close()


def test_casdon_hkd_fallback_keeps_original_values_and_invalidates_price_after_key_edit():
    workbook = template()
    summary(workbook['接单表'], 4, 'WM USA', '8123-X', 4, 12.345, '0123')
    index = prices.read_schedule_prices(workbook, CAS)
    workbook.close()
    source_amount = po(_regional_customer='casdon', _huadeng_source_currency='USD', amount_usd='50')
    apply(source_amount, index, CAS)
    assert 'unit_price_hkd' not in source_amount
    assert source_amount['amount_usd'] == '50'

    row = po(_regional_customer='casdon', _huadeng_source_currency='USD')
    apply(row, index, CAS)
    assert row['_huadeng_source_currency'] == 'HKD'
    assert row['unit_price_hkd'] == '12.345'
    apply_overrides_to_preview({'rows': [row]}, [
        {'row_id': row['id'], 'field': 'quantity', 'value': '3'},
    ])
    assert row['amount_hkd'] == '37.04'
    apply_overrides_to_preview({'rows': [row]}, [
        {'row_id': row['id'], 'field': 'customer_name', 'value': 'Different'},
    ])
    assert row['_huadeng_source_currency'] == 'USD'
    assert row['unit_price_hkd'] == row['amount_hkd'] == ''
    assert 'schedule_price_identity_edited' in [i['code'] for i in row['issues']]


def test_generated_price_cells_do_not_reuse_other_row_formulas():
    workbook = template()
    order, review = (workbook[name] for name in prices.SUMMARIES)
    order['N5'] = '=12.99'
    order['P5'] = '=N5*0.98'
    prices.write_huaxing_summary_prices(workbook, 5, 6, po(unit_price_hkd='12.345'))
    assert order['N5'].value == 12.345
    assert "'接单表'!N5" in review['N6'].value
    assert 'ROUND(J5*N5,2)' in order['O5'].value
    assert order['P5'].value is None
    prices.write_huaxing_summary_prices(workbook, 5, 6, po())
    data = BytesIO()
    workbook.save(data)
    reloaded = load_workbook(data, read_only=True)
    assert reloaded['接单表']['N5'].value is None
    assert reloaded['正单评审表']['N6'].value is None
    reloaded.close()
    workbook.close()
