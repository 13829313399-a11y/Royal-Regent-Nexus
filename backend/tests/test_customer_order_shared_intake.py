"""Factory-scoped PO intake, checked with synthetic customer formats and real logins."""
from io import BytesIO

from openpyxl import Workbook, load_workbook
import pytest

from test_buzzbee_workbook_collaboration import accounts
from test_customer_order_huaxing_unified import data, template
from test_customer_order_ledger import db, engine
from test_customer_order_zuru_unified import po_book
from test_zuru_original_summary import original_book


def jianwen():
    book = Workbook()
    for line in (
        'STROTTMAN', 'Date Purchase Order # Terms', '07/01/2026 PO123 NET',
        '1234-1-F1 6,000 Case $125.00 $750,000.00', 'STROTTMAN Toy',
        'Special Instructions 750K', '15-Aug-2026 01-Aug-2026',
    ):
        book.active.append([line])
    return book


@pytest.mark.parametrize('factory,customer,other,expected', [
    ('huakang-a', 'strottman', 'huakang-c', 1),
    ('huadeng', 'zuru', 'huaxing', 2),
])
def test_new_factory_entries_are_isolated_and_repeatable(accounts, factory, customer, other, expected):
    client = accounts('entry_owner', factory=factory)
    sibling = accounts('entry_other', factory=other, role='sales_customer_owner')
    params = {'factory_id': factory}
    fields = dict(params, received_date='2026-07-01')
    for path in ('history/customers', 'schedule/customers'):
        response = client.get('/api/customer-order-ledger/' + path, params=params)
        assert response.status_code == 200
        assert [item['code'] for item in response.json()['items']].count(customer) == 1

    po, schedule = (jianwen(), template(customer)) if customer == 'strottman' else (po_book(), original_book())
    files = [('po_files', ('PO.xlsx', data(po))), ('schedule_file', ('schedule.xlsx', data(schedule)))]
    base = f'/api/customer-orders/{customer}'
    save = f'/api/customer-order-ledger/imports/{customer}'
    response = client.post(base + '/preview-batch', data=fields, files=files)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview['factory_id'] == factory and preview['customer_code'] == customer
    assert len(preview['rows']) == expected
    assert all(row['id'].startswith(f'{factory}-{customer}-') for row in preview['rows'])
    if customer == 'strottman':
        row, = preview['rows']
        assert row['input_template'] == 'HUAKANG_A_STROTTMAN_PO_V1'
        assert (row['product_no'], row['quantity'], row['units_per_carton']) == ('1234-1', '750000', '125')
        assert row['requested_ship_date'] == '2026-08-01' and '2026-08-15' in row['packaging']
        assert row['unit_price_usd'] == '1' and row['amount_usd'] == '750000'
    controls = dict(fields, confirmed='true', preview_fingerprint=preview['preview_fingerprint'])
    for path in (base + '/preview-batch', save, base + '/export-batch'):
        denied = sibling.post(path, data=controls, files=files)
        assert denied.status_code == 403, (path, denied.text)
    for created in (expected, 0):
        response = client.post(save, data=controls, files=files)
        assert response.status_code == 200, response.text
        result = response.json()
        assert (result['created_count'], result['existing_count'], result['unapplied_count']) == (
            created, expected - created, 0,
        )
    lines = '/api/customer-order-ledger/lines'
    assert client.get(lines, params=params).json()['total'] == expected
    assert sibling.get(lines, params={'factory_id': other}).json()['total'] == 0
    response = client.post(base + '/export-batch', data=controls, files=files)
    assert response.status_code == 200, response.text
    book = load_workbook(BytesIO(response.content))
    if customer == 'strottman':
        assert book['ITEM表']['H4'].value == '1234-1'
        for sheet in ('接单表', '正单评审表'):
            assert book[sheet]['G4'].value == '1234-1'
            assert [book[sheet][c + '4'].value for c in 'NPQ'] == [7.75, 1, 750000]
    else:
        assert book['新单数据'].max_row == 3
        assert book['9560接单表_新单']['F2'].value == '9560-S001'
    book.close()


@pytest.mark.parametrize('instructions', [
    '无总件数', 'Special Instructions 100K', 'Special Instructions 750K, 3000 cases',
    'Special Instructions 750K or 720K', 'Special Instructions 750K',
])
def test_jianwen_cannot_assign_ambiguous_case_quantity(instructions):
    from app.services.customer_order_unified import CustomerOrderUnifiedError, _create_customer_rows

    book = jianwen()
    book.active['A6'] = instructions
    if instructions == 'Special Instructions 750K':
        book.active.append(['1234-2-F1 6,000 Case $125.00 $750,000.00'])
    with pytest.raises(CustomerOrderUnifiedError, match='建文'):
        _create_customer_rows('strottman', 'huakang-a', [('order.xlsx', data(book))], '2026-07-01', None)


@pytest.mark.parametrize('quantities', [(750000,), (150000, 600000)])
def test_jianwen_existing_delivery_lots_do_not_get_an_extra_total(quantities):
    from app.services.customer_order_unified import export_unified_customer_schedule

    schedule = template('strottman')
    for i, qty in enumerate(quantities, 4):
        for s in schedule:
            offset = 1 if s.title == 'ITEM表' else 0
            for col, value in ((3, 'PO123'), (4, 'PO123'), (6, 'Strottman'), (7, '1234-1'), (10, qty)):
                s.cell(i, col + offset, value)
    content = data(schedule)
    result, _, preview = export_unified_customer_schedule(
        customer_code='strottman', factory_id='huakang-a', received_date='2026-07-01',
        po_files=[('order.xlsx', data(jianwen()))], schedule_file_name='schedule.xlsx', schedule_content=content,
    )
    assert any(i['code'] == 'delivery_lots_existing' for i in preview['rows'][0]['issues'])
    assert result == content


@pytest.mark.parametrize('change', ['quantity', 'archived', 'po', 'customer'])
def test_jianwen_uncertain_old_rows_never_count_as_existing(change):
    from app.services.customer_order_unified import create_unified_customer_preview

    schedule = template('strottman')
    s = schedule['ITEM表']
    index = 10 if change == 'archived' else 4
    for col, value in ((4, 'PO123'), (5, 'PO123'), (8, '1234-1'), (11, 750001 if change == 'quantity' else 750000)):
        s.cell(index, col, value)
    if change == 'po':
        s['F4'] = 'PO321'
    if change == 'customer':
        s['G4'] = 'OTHER'
    preview = create_unified_customer_preview(
        customer_code='strottman', factory_id='huakang-a', received_date='2026-07-01',
        po_files=[('order.xlsx', data(jianwen()))], schedule_file_name='schedule.xlsx', schedule_content=data(schedule),
    )
    assert any(i['code'] == 'delivery_lots_review' for i in preview['rows'][0]['issues'])


def test_jianwen_pieces_are_not_cases():
    from app.services.customer_order_unified import _create_customer_rows

    book = jianwen()
    book.active['A4'] = '1234-1-F1 6,000 PCS $125.00 $750,000.00'
    book.active['A6'] = ''
    rows, _, _ = _create_customer_rows('strottman', 'huakang-a', [('order.xlsx', data(book))], '2026-07-01', None)
    assert rows[0]['quantity'] == '6000'
    assert not rows[0].get('carton_count')


@pytest.mark.parametrize('factory,customer', [('huakang-a', 'strottman'), ('huadeng', 'zuru')])
def test_native_po_after_history_migration_preserves_opening_and_reuses_lots(db, factory, customer):
    from datetime import date
    from app.services import customer_order_history as history, customer_order_ledger as ledger
    from app.services.customer_order_unified import export_unified_customer_schedule
    from app.schemas.customer_order_ledger import HistorySelection

    po = jianwen() if customer == 'strottman' else po_book()
    options = dict(customer_code=customer, factory_id=factory, received_date='2026-07-01',
                   po_files=[('order.xlsx', data(po))], schedule_file_name='schedule.xlsx')
    from app.api.customer_order import _export_mapped_customer_schedule
    content, _, initial = _export_mapped_customer_schedule(**options, schedule_content=data(template(customer)))
    parsed = history.preview(db, content, 'schedule.xlsx', factory, customer, customer.upper())
    selected = [HistorySelection(id=r['id'], status='active', opening_shipped_quantity='20') for r in parsed['rows']]
    assert len(selected) == len(initial['rows'])
    assert not parsed['summary']['blocked'], [r['issues'] for r in parsed['rows']]
    if customer == 'zuru':
        stale = load_workbook(BytesIO(content))
        stale['ITEM表']['M4'] = '=CEILING(K5/L5,1)'
        rows, _ = history.parse_workbook(data(stale), factory=factory, customer=customer)
        assert rows[0]['blocked'] and any('箱数' in message for message in rows[0]['issues'])
    history.confirm(db, parsed=parsed, content=content, selections=selected, fingerprint=parsed['fingerprint'],
                    cutoff_date=date(2025, 1, 1), reason='核对历史走货', actor='test')
    db.commit()
    repeated, _, preview = export_unified_customer_schedule(**options, schedule_content=content)
    assert repeated == content
    for batch in (initial, preview):
        result = ledger.import_preview(db, preview=batch, files=[(*options['po_files'][0], 'formal')],
                                       source_kind='formal', actor='test', reason='', controls={})
        db.commit()
        assert result['created_count'] == 0 and result['existing_count'] == len(selected)
        for item in result['items']:
            assert int(item['shipped_quantity']) == 20
            assert item['data']['history_migration']['sheet'] == 'ITEM表'


@pytest.mark.parametrize('factory,customer', [('huakang-a', 'strottman'), ('huadeng', 'zuru')])
def test_new_entries_keep_pack_and_standard_independent_of_another_order(factory, customer):
    from app.services.customer_order_unified import create_unified_customer_preview

    book = jianwen() if customer == 'strottman' else po_book()
    if customer == 'strottman':
        book.active['A4'] = '1234-1-F1 6,000 PCS $125.00 $750,000.00'
        book.active['A6'] = ''
    schedule = template(customer)
    sheet = schedule['ITEM表']
    sheet['E4'] = 'DIFFERENT'
    sheet['H4'] = '1234-1' if customer == 'strottman' else '9560-S001'
    sheet['G4'] = 'STROTTMAN' if customer == 'strottman' else 'Example Retail'
    sheet['I4'], sheet['L4'], sheet['N4'], sheet['T4'] = '唯一品名', 99, '旧单标准', '旧单包装'
    preview = create_unified_customer_preview(
        customer_code=customer, factory_id=factory, received_date='2026-07-01',
        po_files=[('order.xlsx', data(book))], schedule_file_name='schedule.xlsx', schedule_content=data(schedule),
    )
    row = preview['rows'][0]
    assert row['product_name_zh'] == '唯一品名' and row['units_per_carton'] != '99'
    assert row['standard'] != '旧单标准' and row['packaging'] != '旧单包装'
