"""Read-only conversion and round-trip coverage, without any customer files."""
from io import BytesIO

from fastapi import HTTPException
import openpyxl
import pytest
from sqlalchemy import func, select

from app.api import customer_order_ledger as api
from app.api.customer_order import CUSTOMER_FACTORY_OPTIONS, CUSTOMER_NAMES
from app.services.customer_order_history_export import export_history_heyuan
from app.services.customer_order_unified import ensure_unified_schedule
from test_customer_order_history_layouts import BASE, DETAIL, HEADER, MAXX, excel, read
from test_customer_order_ledger import Line, Source, client, db, engine, get_current_user, user


def convert(raw, factory='huaxing', customer='maxx'):
    return export_history_heyuan(raw, '客户排期.xlsx', factory, customer, CUSTOMER_NAMES)


def post(client, raw, factory='huaxing', customer='maxx'):
    return client.post(BASE + 'export-heyuan', files={'schedule_file': ('客户排期.xlsx', raw)},
                       data={'factory_id': factory, 'customer_code': customer})


def test_download_before_preview_read_only_and_permission_recheck(client, db, monkeypatch):
    raw = excel(('KFC公仔接单表', MAXX))
    client.test_app.dependency_overrides[get_current_user] = lambda: user(['read'])
    reply = post(client, raw)
    assert reply.status_code == 200
    assert reply.headers['cache-control'] == 'no-store'
    assert reply.headers['content-disposition'].endswith('.xlsx')
    assert post(client, raw, customer='jakks').status_code == 400
    assert post(client, raw, factory='huakang-d').status_code == 403
    assert post(client, raw, customer='edu').status_code == 400
    assert post(client, b'not a workbook').status_code == 400
    client.test_app.dependency_overrides[get_current_user] = lambda: user(['read'], department='warehouse')
    assert post(client, raw).status_code == 403
    client.test_app.dependency_overrides[get_current_user] = lambda: user(['read'])
    monkeypatch.setattr(api, 'refresh_history_user', lambda request, db: user([]))
    assert post(client, raw).status_code == 403
    assert db.scalar(select(func.count()).select_from(Line)) == 0
    assert db.scalar(select(func.count()).select_from(Source)) == 0


def test_all_registered_customer_scopes_export_and_read_back(db):
    raw = excel(('ITEM表', [HEADER + ['单价USD', '单价HK', '订单单价RMB'], DETAIL + [1.2345, 8.56, 7.12]]))
    for customer, factories in CUSTOMER_FACTORY_OPTIONS.items():
        for factory in factories:
            content = convert(raw, factory, customer)
            ensure_unified_schedule('统一排期.xlsx', content, factory_id=factory, customer_code=customer)
            parsed = read(db, content, factory, customer)
            row, = parsed['rows']
            assert parsed['layout'] == 'heyuan' and row['section'] == 'unknown'
            assert not row['blocked'] and row['data']['contract_no'] == '000017'
            assert [row['data']['unit_price_' + k] for k in ('usd', 'hkd', 'cny')] == ['1.2345', '8.56', '7.12']
            assert convert(content, factory, customer) == content


def test_preserves_native_blocks_stock_lineage_and_text(db):
    raw = excel(('接单表', [MAXX[0] + ['备注'], MAXX[1] + ['{=1+2}'],
                          ['PO-3', '/', '002', 5, 1, '2026-02-30', '核对'],
                          ['备料单'], ['PO-4', '/', '03', 7, 1, None, None],
                          ['取消单'], ['PO-5', '/', '04', 9, 1, None, None],
                          ['已走货'], ['PO-6', '/', '05', 11, 1, None, None]]),
                ('ITEM表-隐藏页', [HEADER, DETAIL]))
    content = convert(raw)
    book = openpyxl.load_workbook(BytesIO(content))
    assert book['接单表']['P5'].value == 1.245
    assert book['正单评审表']['T5'].data_type == 's'
    assert book['ITEM表']['AD5'].value == '{=1+2}'
    assert book['原表明细1']['G5'].value == '2026-02-30'
    assert book['ITEM表']['H6'].value == '002'
    assert not any(cell.data_type == 'f' for ws in book for row in ws for cell in row)
    book.close()
    rows = read(db, content)['rows']
    assert [(r['section'], r['blocked']) for r in rows] == [
        ('unknown', False), ('unknown', True), ('stock', True), ('cancelled', False), ('shipped', False)]
    assert '原排期仍需核对' in ' '.join(rows[1]['issues'])
    for factory, customer in [('huaxing', 'edu'), ('huakang-c', 'maxx')]:
        with pytest.raises(HTTPException, match='其他厂区或客户'):
            read(db, content, factory, customer)


def test_empty_and_incomplete_files_cannot_become_orders(db):
    with pytest.raises(HTTPException, match='没有可转换'):
        convert(excel(('接单表', [MAXX[0]])))
    raw = excel(('Strottman放产表', [['放产日期', '放产单号', '合同号', '货号', '数量', '货期'],
                                   ['2026-09-11', 'SO1', '0005', 'X2', 5, '2026-12-10']]))
    converted = convert(raw, 'huakang-c', 'strottman')
    row, = read(db, converted, 'huakang-c', 'strottman')['rows']
    assert row['blocked'] and '放产通知' in ' '.join(row['issues'])


def test_casdon_customer_po_precedes_contract_and_blank_falls_back(db):
    raw = excel(('2026年未验货订单', [['合同号', '客PO', '货号', 'PO走货期', '数量'],
                          ['00000001', '00120', '0123', '2026-12-20', 150],
                          ['00000002', None, '0456', '2026-12-23', 190]]))
    content = convert(raw, 'huadeng', 'casdon')
    rows = read(db, content, 'huadeng', 'casdon')['rows']
    assert [r['data']['po_no'] for r in rows] == ['00120', '00000002']
    assert [r['data']['contract_no'] for r in rows] == ['00000001', '00000002']


def test_incomplete_category_pages_are_converted_instead_of_returned_unchanged():
    from app.services.customer_order_unified import ITEM_HEADERS, ORDER_HEADERS
    for customer, tab in [('maxx', 'ITEM表-A'), ('buzzbee', 'ITEM表-公仔')]:
        raw = excel(('接单表', [[], [], ORDER_HEADERS]), ('正单评审表', [[], [], ORDER_HEADERS]),
                    (tab, [[], [], ITEM_HEADERS, [None] * 3 + ['C1', '0001', 'P1', 'ABC', 'A2', '', '', 10]]))
        content = convert(raw, customer=customer)
        assert content != raw
        ensure_unified_schedule('统一排期.xlsx', content, factory_id='huaxing', customer_code=customer)
        book = openpyxl.load_workbook(BytesIO(content))
        assert book['ITEM表']['H5'].value == 'A2'
        assert book['ITEM表']['AO5'].value == tab
        book.close()


def test_conversion_preserves_operational_fields():
    headers = ['是否上系统', '放产日期', '抽板日期', '第三方公证行验货', '验货结果']
    values = ['是', '2026-08-10', '2026-10-12', '客户验货', '合格']
    raw = excel(('接单表', [MAXX[0] + headers, MAXX[1] + values]))
    book = openpyxl.load_workbook(BytesIO(convert(raw)))
    assert [book['ITEM表'][column + '5'].value for column in ['V', 'W', 'X', 'AA', 'AB']] == values
    book.close()


@pytest.mark.parametrize('change', ['remove_marker', 'remove_reason', 'repeat_reason'])
def test_missing_provenance_cannot_release_a_review_hold(db, change):
    raw = excel(('Strottman放产表', [['放产日期', '放产单号', '合同号', '货号', '数量', '货期'],
                                   ['2026-09-11', 'SO1', '0005', 'X2', 5, '2026-12-10']]))
    book = openpyxl.load_workbook(BytesIO(convert(raw, 'huakang-c', 'strottman')))
    if change == 'remove_marker':
        del book['映射说明']
    elif change == 'remove_reason':
        book['ITEM表']['AR3'].value = None
    else:
        book['ITEM表']['AT3'] = '原表待核对原因'
    result = BytesIO()
    book.save(result)
    book.close()
    with pytest.raises(HTTPException, match='重新导出完整统一表'):
        read(db, result.getvalue(), 'huakang-c', 'strottman')


@pytest.mark.parametrize('missing', ['divider', 'review_note'])
def test_jakks_rebuilds_incomplete_workbooks_for_unified_reader(missing):
    from app.services.customer_order_unified import ITEM_HEADERS, ORDER_HEADERS, read_unified_history
    row = [None] * 3 + ['C1', '0001', 'P1', 'ABC', 'A2', '', '', 10]
    review = ORDER_HEADERS[:19] if missing == 'review_note' else ORDER_HEADERS
    divider = [] if missing == 'divider' else ['取消单']
    raw = excel(('接单表', [[], [], ORDER_HEADERS, divider]),
                ('正单评审表', [[], [], [], review, divider]),
                ('ITEM表', [[], [], ITEM_HEADERS, row, divider]))
    content = convert(raw, 'huadeng', 'jakks')
    assert content != raw
    ensure_unified_schedule('统一排期.xlsx', content, factory_id='huadeng', customer_code='jakks')
    assert len(read_unified_history(content, factory_id='huadeng', customer_code='jakks')) == 1
