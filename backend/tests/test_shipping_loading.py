import json
from types import SimpleNamespace

import pytest
import xlrd

from app.services import shipping_loading
from app.services.shipping_loading import _hq_payload, _line_from_item, compute_totals, render_xls


def test_line_math_and_totals():
    fields = {'contract_no': 'SC700140332-1000'}
    line = _line_from_item({
        'product_code': '20 374 2018', 'product_name': '线控垃圾车',
        'quantity': 600, 'cartons': 50, 'gross_weight': 201, 'net_weight': 138, 'cbm': 1.55,
    }, fields)
    assert line['contract'] == 'SC700140332-1000'
    assert line['quantity'] == 600
    assert line['cartons'] == 50
    assert line['grossPerCarton'] == 4.02
    assert line['netPerCarton'] == 2.76
    assert line['grossWeight'] == 201
    assert line['netWeight'] == 138
    assert line['department'] == 'W'

    totals = compute_totals([line, {**line, 'id': 'b', 'quantity': 2075, 'cartons': 75,
                                    'grossWeight': 500, 'netWeight': 400, 'cbm': 2}])
    assert totals == {'quantity': 2675, 'cartons': 125, 'grossWeight': 701, 'netWeight': 538, 'cbm': 3.55}


def test_draft_carries_source_metadata_for_each_cargo_line(monkeypatch):
    task = SimpleNamespace(id='schedule-1', customer='排期洋行', items_json=json.dumps([
        {'product_code': 'A001', 'contract_no': '00012', 'country': '德国', 'brand': '品牌一',
         'quantity': 21, 'cartons': 2, 'gross_weight': 7, 'cbm': 0.5, 'customer_po': '00007'},
        {'product_code': 'A002', 'contract_no': '00013', 'country': '法国', 'brand': '品牌二'},
    ]))
    db = SimpleNamespace(scalar=lambda _query: task)
    monkeypatch.setattr(shipping_loading, 'authorize', lambda _user, _factory, _action: None)
    monkeypatch.setattr(shipping_loading, 'task_fields', lambda _db, _task: {'contract_no': 'header-contract'})
    monkeypatch.setattr(shipping_loading, '_existing_doc_number', lambda *_args: 'W11')
    monkeypatch.setattr(shipping_loading, '_header', lambda *_args: {})

    result = shipping_loading.draft(db, None, 'huaxing', task.id)
    first, second = result['lines']
    assert first['contract'] == 'header-contract'
    assert first['cartonMark'] == '00007'
    assert (first['quantity'], first['cartons'], first['grossWeight'], first['cbm']) == (21, 2, 7, 0.5)
    assert first['source'] == {
        'contract': '00012', 'tradingHouse': '排期洋行', 'country': '德国', 'brand': '品牌一',
        'so': '', 'shippingNote': '', 'remark': '', 'grossWeight': 7, 'netWeight': None, 'cbm': 0.5,
    }
    assert (second['source']['contract'], second['source']['country'], second['source']['brand']) == ('00013', '法国', '品牌二')


def test_workbook_is_a_non_empty_xls():
    header = {
        'shipper': '华兴玩具制品（河源）有限公司', 'consignee': '测试收货商', 'soNo': 'GGZ2947883',
        'vessel': 'CMA CGM TANYA', 'voyage': '0R104W1MA', 'containerType': '40HQ',
        'cutoff': '2026-04-24T06:00', 'sheetDate': '2026-04-13', 'number': 'W11',
        'originPort': '盐田', 'destinationCountry': '德国', 'preparer': '农建壮',
    }
    lines = [_line_from_item({'product_code': '203742018', 'product_name': '线控垃圾车',
                              'quantity': 600, 'cartons': 50, 'gross_weight': 201,
                              'net_weight': 138, 'cbm': 1.55}, {})]
    content = render_xls({'header': header, 'lines': lines})
    assert content[:4] == b'\xd0\xcf\x11\xe0'
    assert len(content) > 4000


@pytest.mark.parametrize('use_template', [True, False])
def test_loading_workbook_exports_whole_cartons_and_weights(use_template, monkeypatch, tmp_path):
    if not use_template:
        monkeypatch.setattr(shipping_loading, 'DK_TEMPLATE', tmp_path / 'missing.xls')
    lines = [
        {'quantity': 1200, 'coefficient': 26, 'cartons': 46.154, 'grossWeight': 3046.2,
         'netWeight': 2965.4, 'grossPerCarton': 66, 'netPerCarton': 64.25, 'cbm': 2.345},
        {'quantity': 5, 'coefficient': 2, 'grossWeight': 1.5, 'netWeight': 0.49, 'cbm': 0.125},
        {},
    ]
    content = render_xls({'header': {}, 'lines': lines})
    sheet = xlrd.open_workbook(file_contents=content).sheet_by_index(0)
    quantity_col = 5 if use_template else 4
    assert sheet.row_values(7, quantity_col, quantity_col + 5) == [1200, 46, 3036, 2956, 2.345]
    assert sheet.row_values(8, quantity_col, quantity_col + 5) == [5, 3, 2, 0, 0.125]
    assert sheet.row_values(9, quantity_col + 1, quantity_col + 4) == ['', '', '']
    total_row = 19 if use_template else 20
    assert sheet.row_values(total_row, quantity_col + 1, quantity_col + 4) == [49, 3038, 2956]


def test_pallet_count_is_not_written_into_exported_xls_or_hq():
    header = {
        'shipper': '华兴玩具制品（河源）有限公司', 'consignee': '测试收货商', 'soNo': 'GGZ2947883',
        'vessel': 'CMA CGM TANYA', 'voyage': '0R104W1MA', 'containerType': '40HQ',
        'cutoff': '2026-04-24T06:00', 'sheetDate': '2026-04-13', 'number': 'W11',
        'originPort': '盐田', 'destinationCountry': '德国', 'preparer': '农建壮',
    }
    line = _line_from_item({
        'product_code': '203742018', 'product_name': '线控垃圾车',
        'quantity': 600, 'cartons': 50, 'gross_weight': 201,
        'net_weight': 138, 'cbm': 1.55,
    }, {})
    assert line['pallet'] is None
    line['pallet'] = 987

    content = render_xls({'header': header, 'lines': [line]})
    book = xlrd.open_workbook(file_contents=content)
    for sheet in book.sheets():
        for r in range(sheet.nrows):
            for c in range(sheet.ncols):
                val = sheet.cell_value(r, c)
                text = str(val)
                assert '987' not in text
                assert '卡板' not in text

    hq_payload = _hq_payload(header, [line])
    assert 'pallet' not in hq_payload['lines'][0]
