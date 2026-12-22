"""A sales SKU may draw on a different MO without changing ledger identity."""
from copy import deepcopy
from io import BytesIO

import openpyxl
import pytest

from app.services import customer_order_unified as service
from app.services.huaxing_order_legacy import edu_grouped_export as grouped
from test_customer_order_edu_grouped_export import template, reserve, find_row
from test_customer_order_edu_ledger_compat import db, engine, edu_preview, save
from test_customer_order_huaxing_unified import data
from test_customer_schedule_workbooks import accounts, endpoint, upload, ok, read
from test_edu_order_identity import po_bytes, preview_args


TH = 'F12-TH001-00020000'
BL = 'F12-BL201-C2010000'
SKUS = ['F12-TH001-C2010024', 'F12-TH001-C2010100', 'F12-BL201-C2010100']


def stock(balance='=3000-1020'):
    wb = template()
    reserve(wb, 6, product=TH, reference='EDUHX00015', po='123456', quantity=balance)
    wb['ITEM表']['L6'] = '1/12'
    reserve(wb, 9, product=BL, reference='EDUHX00016', po='123457', quantity=864)
    wb['ITEM表']['L9'] = '12/24'
    wb['ITEM表']['A13'] = '已验货OK订单'
    return wb


def batch(wb):
    po = po_bytes(['C1', 'C2', 'C2'], products=SKUS, quantities=[480, 900, 360],
                  pos=['扣数PO#123456', '123456', '从PO#123457扣'])
    return preview_args(po, wb)


def balance(ws, ref):
    return grouped.reservation_balance(ws.cell(find_row(ws, ref), 11).value)


def test_shared_mo_keeps_both_sales_items_and_only_debits_existing_stock_once():
    args = batch(stock())
    output, _, preview = service.export_unified_customer_schedule(**args)
    rows = preview['rows']
    assert [r['product_no'] for r in rows] == SKUS
    assert [r['reference_no'] for r in rows] == ['EDUHX00015-1', 'EDUHX00015-2', 'EDUHX00016-1']
    assert [r['carton_count'] for r in rows] == ['40', '75', '15']
    assert all(i['code'] != 'missing_case_pack' for r in rows for i in r['issues'])
    replay, _, _ = service.export_unified_customer_schedule(**{**args, 'schedule_content': output})
    for content in (output, replay):
        wb = openpyxl.load_workbook(BytesIO(content))
        assert 'PO订单' not in wb
        ws = wb['ITEM表']
        assert [balance(ws, ref) for ref in ('EDUHX00015', 'EDUHX00016')] == [600, 504]
        assert [ws.cell(find_row(ws, 'EDUHX00015') - i, 8).value for i in (2, 1)] == SKUS[:2]
        assert sum(grouped.is_reservation_row(ws, n) for n in range(4, ws.max_row + 1)) == 2


@pytest.mark.parametrize('amount', [1000, 0, '=SUM(K1:K2)'])
def test_shared_mo_is_not_overdrawn_or_replaced(amount):
    output, _, preview = service.export_unified_customer_schedule(**batch(stock(amount)))
    assert all(r['_edu_skip_reservation'] and not r['edu_reservation_row'] for r in preview['rows'][:2])
    book = openpyxl.load_workbook(BytesIO(output))
    ws = book['ITEM表']
    assert ws.cell(find_row(ws, 'EDUHX00015'), 11).value == amount
    assert 'PO订单' not in book and balance(ws, 'EDUHX00016') == 504


def test_exact_sku_first_and_directed_pair_never_crosses_po_or_unknown_tail():
    wb = stock()
    reserve(wb, 10, product=SKUS[0], reference='EDUHX00017', po='123456', quantity=500)
    def candidates(sku, po):
        return [s['row'] for s in grouped.po_reservations(wb, dict(product_no=sku, po_no=po))]
    assert candidates(SKUS[0], '123456') == [10]
    assert candidates(SKUS[1], '123457') == []
    assert candidates('F12-TH001-C2010025', '123456') == []
    assert candidates(SKUS[0], '需出新代工PO') == []
    reserve(wb, 14, product=SKUS[1], reference='EDUHX00018', po='123456', quantity=500)
    assert candidates(SKUS[1], '123456') == [6]


def test_legacy_zero_budget_warns_without_correcting_old_stock_twice():
    wb = stock()
    args = batch(wb)
    legacy = template()
    old, _, _ = service.export_unified_customer_schedule(**{**args, 'schedule_content': data(legacy)})
    book = openpyxl.load_workbook(BytesIO(old))
    reserve(book, 18, product=TH, reference='EDUHX00030', po='123456', quantity=1980)
    output, _, preview = service.export_unified_customer_schedule(**{**args, 'schedule_content': data(book)})
    assert ['请核对原 MO' in str(r['issues']) for r in preview['rows']] == [True, True, False]
    assert balance(openpyxl.load_workbook(BytesIO(output))['ITEM表'], 'EDUHX00030') == 1980


@pytest.mark.parametrize('reverse', [False, True])
def test_same_source_derived_pack_replay_preserves_original_ledger(db, reverse):
    payload = edu_preview(product=SKUS[0], qty='480')
    payload['rows'][0].update(source_po_file_name='EDU.xls', units_per_carton='', carton_count='')
    enriched = deepcopy(payload)
    enriched['rows'][0].update(units_per_carton='12', carton_count='40')
    enriched['rows'][0]['lineage']['units_per_carton'] = '同 PO 对应备料行的装箱数'
    a, b = (enriched, payload) if reverse else (payload, enriched)
    existing = save(db, a)['items'][0]
    replay = save(db, b)
    assert replay['created_count'] == 0 and replay['items'][0]['id'] == existing['id']
    assert replay['items'][0]['data']['units_per_carton'] == a['rows'][0]['units_per_carton']
    enriched['rows'][0]['carton_count'] = '39'
    assert save(db, enriched)['created_count'] == 1


@pytest.mark.parametrize('stale', ['', 'balance', 'renamed'])
def test_online_mo_is_guarded_by_original_balance_and_receipt(accounts, stale):
    from app.api.customer_order_ledger import transaction
    from app.db import SessionLocal
    from app.services.customer_order_ledger import import_preview

    client = accounts('edu_mo')
    registered = add_mirrors(stock(1600) if stale == 'balance' else stock(), 1980)
    if stale == 'renamed':
        registered['接单表']['C7'] = '备料'  # Independently editable summary.
    ok(upload(client, 'edu', data(registered), 0))
    if stale == 'renamed':
        summary = next(r for r in read(client, 'edu')['rows'] if r['position'] == 7)
        edit = dict(sheet='order', row_id=summary['id'], field='po_no', base_value='123456',
                    base_version=0, value='222222')
        changed = ok(client.patch(endpoint('edu') + '/cells', params={'factory_id':'huaxing'}, json={'edits':[edit]}))
        assert changed['updated'] == 1
    args = batch(stock())
    output, _, preview = service.export_unified_customer_schedule(**args)
    for expected in (3, 0):
        with SessionLocal() as session:
            result = transaction(session, lambda: import_preview(session, preview=preview,
                files=[(*args['po_files'][0], 'formal')], source_kind='formal', actor='test', reason='',
                controls={}, sync_buzzbee=True, native_schedule=output))
        assert result['created_count'] == expected
        if stale and expected:
            assert '未同步扣料' in str(result['schedule_sync']['warnings'])
        content = client.get(endpoint('edu') + '/export', params={'factory_id': 'huaxing'}).content
        book = openpyxl.load_workbook(BytesIO(content))
        ws = book['ITEM表']
        summary = book['接单表']
        assert grouped.reservation_balance(summary['J7'].value) == (1980 if stale else 600)
        assert book['正单评审表']['J7'].value == "='ITEM表'!K6"
        for name in grouped.SHEETS[1:]:
            assert not grouped.is_reservation_row(book[name], find_row(book[name], 'EDUHX00015-1'))
        if stale == 'renamed':
            assert summary['E7'].value == '222222'
        assert balance(ws, 'EDUHX00015') == {'':600, 'balance':1600, 'renamed':1980}[stale]
        assert balance(ws, 'EDUHX00016') == 504
        for ref in ('EDUHX00015-1', 'EDUHX00015-2', 'EDUHX00016-1'):
            pos = find_row(ws, ref)
            assert pos < grouped._boundary(ws) and not grouped.is_reservation_row(ws, pos)


def add_mirrors(wb, amount):
    from test_customer_order_edu_grouped_export import GREEN
    from copy import copy
    for name in grouped.SHEETS[1:]:
        sheet = wb[name]
        sheet['C7'], sheet['D7'], sheet['E7'], sheet['G7'] = 'PO订单', 'EDUHX00015', '123456', TH
        sheet['J7'] = amount if name == '接单表' else "='ITEM表'!K6"
        for cell in sheet[7]:
            cell.fill = copy(GREEN)
    return wb


@pytest.mark.parametrize('amount', [1000, 1980])
def test_summary_and_item_balances_change_together_or_not_at_all(amount):
    content, _, preview = service.export_unified_customer_schedule(**batch(add_mirrors(stock(), amount)))
    wb = openpyxl.load_workbook(BytesIO(content))
    ok_group = amount == 1980
    item = wb['ITEM表']
    assert balance(item, 'EDUHX00015') == (600 if ok_group else 1980)
    summary = wb['接单表']
    assert grouped.reservation_balance(summary.cell(find_row(summary, 'EDUHX00015'), 10).value) == (
        600 if ok_group else 1000)
    review = wb['正单评审表']
    assert review.cell(find_row(review, 'EDUHX00015'), 10).value == f"='ITEM表'!K{find_row(item,'EDUHX00015')}"
    assert bool(preview['rows'][0]['_edu_skip_reservation']) != ok_group


def test_new_po_label_is_not_an_existing_po_number():
    wb = stock()
    reserve(wb, 10, product=SKUS[0], reference='EDUHX00019', po='需出新代工PO', quantity=750)
    args = preview_args(po_bytes(['C7'], products=SKUS[:1], quantities=[480], pos=['需出新代工PO']), wb)
    output, _, preview = service.export_unified_customer_schedule(**args)
    assert not preview['rows'][0]['edu_reservation_row']
    assert balance(openpyxl.load_workbook(BytesIO(output))['ITEM表'], 'EDUHX00019') == 750


def test_old_generated_workbook_and_ledger_do_not_reinsert_renumbered_orders(accounts, monkeypatch):
    from app.api.customer_order_ledger import transaction
    from app.db import SessionLocal
    from app.services.customer_order_ledger import import_preview

    args = batch(stock())
    from app.services.huaxing_order_legacy import edu_grouped_export as exporter
    with monkeypatch.context() as old_version:
        old_version.setattr(exporter, '_MO_PRODUCTS', {})
        legacy, _, old = service.export_unified_customer_schedule(**args)
    assert [r['reference_no'] for r in old['rows']] == ['EDUHX00017', 'EDUHX00018', 'EDUHX00019']
    client = accounts('edu_replay')
    ok(upload(client, 'edu', legacy, 0))
    native, _, current = service.export_unified_customer_schedule(**args)
    again, _, replay = service.export_unified_customer_schedule(**{**args, 'schedule_content': native})
    for preview, output, expected in ((old, None, 3), (current, native, 0), (replay, again, 0)):
        with SessionLocal() as session:
            result = transaction(session, lambda: import_preview(session, preview=preview,
                files=[(*args['po_files'][0], 'formal')], source_kind='formal', actor='test', reason='',
                controls={}, sync_buzzbee=bool(output), native_schedule=output))
        assert result['created_count'] == expected
        if output:
            assert result['schedule_sync']['added'] == 0
            assert result['schedule_sync']['pending'] == 3, result['schedule_sync']
