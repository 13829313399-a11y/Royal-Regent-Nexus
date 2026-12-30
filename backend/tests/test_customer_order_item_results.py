"""A generated workbook goes straight to the warehouse, without Excel opening it."""
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

from lxml import etree as ET
import openpyxl
import pytest

from app.services import customer_order_unified as unified
from app.services.customer_order_carton_schedule import parse_business_schedule
from app.services.customer_order_item_results import original_results, save_schedule
from app.services.order_workbook_compat import NS
from test_customer_order_unified import _parsed_row, _template_bytes


def _with_excel_results(book, results):
    """Simulate a workbook last saved by a calculating application."""
    raw, output = BytesIO(), BytesIO()
    book.save(raw)
    path = book['ITEM表'].path.lstrip('/')
    with ZipFile(raw) as source, ZipFile(output, 'w') as dest:
        for member in source.infolist():
            data = source.read(member)
            if member.filename == path:
                root = ET.fromstring(data)
                for point, value in results.items():
                    node = root.find(f'.//m:c[@r="{point}"]', NS)
                    node.set('t', 'str' if isinstance(value, str) else 'n')
                    node.find('m:v', NS).text = str(value)
                data = ET.tostring(root, encoding='UTF-8')
            dest.writestr(member, data)
    return output.getvalue()


@pytest.mark.parametrize('factory,customer', [
    ('huadeng', 'simba'), ('huadeng', 'casdon'), ('huakang-c', 'index'),
    ('huaxing', 'seasons'), ('huakang-a', 'headstart'), ('huakang-d', 'maxx'),
])
def test_consecutive_exports_retain_warehouse_identity_and_quantity(monkeypatch, factory, customer):
    template = openpyxl.load_workbook(BytesIO(_template_bytes()))
    item = template['ITEM表']
    for point, value in {
        'B4': '正单', 'D4': '00013/100', 'E4': '=$D$4', 'F4': 'P1', 'H4': 'ABC.01',
        'K4': '=L4*25', 'L4': 48, 'Z4': '2027-02-23', 'AD4': None,
    }.items():
        item[point] = value
    source = _with_excel_results(template, {'E4': '00013/100', 'K4': 1200})
    for n in range(1, 3):
        row = dict(_parsed_row(n), order_type='正单')
        monkeypatch.setattr(unified, '_create_customer_rows', lambda *_: ([deepcopy(row)], [], 'TEST'))
        output, filename, _ = unified.export_unified_customer_schedule(
            factory_id=factory, customer_code=customer, po_files=[('order.xlsx', b'sample')],
            received_date='2026-12-01', schedule_file_name='schedule.xlsx', schedule_content=source)
        parsed = parse_business_schedule(filename, output, factory)
        original, = [r for r in parsed['rows'] if r['item_no'] == 'ABC.01']
        assert original['source_reference'] == original['contract_no'] == '00013/100'
        assert original['quantity'] == 1200
        assert original['customer_due_date'] == '2027-02-23'
        assert sum(r['item_no'] == f'ITEM-{n}' for r in parsed['rows']) == 1
        new_item = openpyxl.load_workbook(BytesIO(output))['ITEM表']
        assert new_item['E4'].value == '=$D$4'
        assert new_item['K4'].value == '=L4*25'
        source = output


def test_only_stable_dependency_graphs_can_restore_cached_values():
    book = openpyxl.load_workbook(BytesIO(_template_bytes()))
    item = book['ITEM表']
    aux = book.create_sheet("数据 来源")
    aux['A1'], aux['A2'], aux['B1'] = 2, 3, '=A1+A2'
    item['K4'] = "=SUM('数据 来源'!$A$1:$A$2)"
    item['K5'] = "=IF('数据 来源'!B1>0,200,0)"
    item['K6'] = '=INDIRECT("K5")'
    item['F4'] = '=IF(LEN(D4)=0,"",D4)'
    item['E4'] = '=D4'
    item['E5'] = '=[external.xlsx]Sheet1!B2'
    item['E6'] = '=E6'
    item['L5'] = '=999/0'
    item['Z5'] = '=TODAY()'
    raw = _with_excel_results(book, {
        'K4': 5, 'K5': 200, 'K6': 200, 'E4': 'stale', 'E5': 'old', 'E6': 'old',
        'F4': 'CTR-DEMO-4', 'Z5': 46777,
    })
    book = openpyxl.load_workbook(BytesIO(raw))
    saved = original_results(book, raw)
    def only(data):
        return openpyxl.load_workbook(BytesIO(data), data_only=True)['ITEM表']

    warnings = []
    output = save_schedule(book, saved, warnings)
    assert len(warnings) == 1 and 'ITEM表!K6' in warnings[0] and 'ITEM表!K4' not in warnings[0]
    current = only(output)
    assert current['K4'].value == 5 and current['K5'].value == 200
    assert current['E4'].value == current['F4'].value == 'CTR-DEMO-4'
    for point in ('K6', 'E5', 'E6', 'L5', 'Z5'):
        assert current[point].value is None
    book['数据 来源']['A1'] = -8
    book['ITEM表']['D4'] = '001<&>'
    current = only(save_schedule(book, saved))
    assert current['K4'].value is None and current['K5'].value is None
    assert current['F4'].value is None
    assert current['E4'].value == '001<&>'


def test_inserted_rows_and_changed_formulas_do_not_inherit_old_results():
    book = openpyxl.load_workbook(BytesIO(_template_bytes()))
    item = book['ITEM表']
    item['K4'], item['K5'] = '=SUM(L4:L5)', '=SUM(L4:L5)'
    item['L4'], item['L5'] = 1, 6
    raw = _with_excel_results(book, {'K4': 7, 'K5': 7})
    book = openpyxl.load_workbook(BytesIO(raw))
    saved = original_results(book, raw)
    book['ITEM表']['K4'] = '=SUM(L4:L6)'
    book['ITEM表'].insert_rows(5)
    values = openpyxl.load_workbook(BytesIO(save_schedule(book, saved)), data_only=True)['ITEM表']
    assert all(values[p].value is None for p in ('K4', 'K5', 'K6'))


@pytest.mark.parametrize('factory,customer', [
    ('huadeng', 'simba'), ('huaxing', 'seasons'), ('huakang-a', 'headstart'),
    ('huakang-c', 'index'), ('huakang-d', 'maxx'),
])
def test_generated_item_warehouse_formulas_after_append(monkeypatch, factory, customer):
    book = openpyxl.load_workbook(BytesIO(_template_bytes()))
    flags = book.create_sheet('Flags')
    flags['A1'] = flags['A2'] = 'A'
    sheet = book['ITEM表']
    for address, value in {
        'B4': '正单', 'D4': '12345', 'E4': '=TEXT(D4,"00000")', 'F4': None,
        'H4': 'ABC.01', 'K4': '=SUMIF(Flags!A1:A2,"A",K6)', 'K6': 100,
        'L4': 10, 'Z4': '2027-02-23', 'AD4': '=AF4', 'AE3': '拆单来源', 'AE4': '=AG4',
        'I4': '=AH4', 'G4': '=AI4', 'AF4': '客户通知暂停，母单 A-011 拆单',
        'AG4': 'A-011', 'AH4': '产品甲', 'AI4': 'ABC',
    }.items():
        sheet[address] = value
    source = _with_excel_results(book, {'E4': '12345', 'K4': 100, 'AD4': sheet['AF4'].value,
                                        'AE4': 'A-011', 'I4': '产品甲', 'G4': 'ABC'})
    monkeypatch.setattr(unified, '_create_customer_rows',
                        lambda *_: ([dict(_parsed_row(), order_type='正单')], [], 'TEST'))
    output, filename, _ = unified.export_unified_customer_schedule(
        factory_id=factory, customer_code=customer, po_files=[('order.xlsx', b'sample')],
        received_date='2026-12-01', schedule_file_name='schedule.xlsx', schedule_content=source)
    parsed = parse_business_schedule(filename, output, factory)
    original, = [r for r in parsed['rows'] if r['item_no'] == 'ABC.01']
    assert original['source_reference'] == '12345'
    assert openpyxl.load_workbook(BytesIO(output), data_only=True)['ITEM表']['K7'].value == 240
    assert original['quantity'] == 340
    assert original['note'] == sheet['AF4'].value and original['split_source'] == 'A-011'
    assert original['customer_name'] == 'ABC' and original['product_name'] == '产品甲'


def test_zero_padded_reference_and_implicit_sum_range_never_reuse_stale_values():
    book = openpyxl.load_workbook(BytesIO(_template_bytes()))
    sheet = book['ITEM表']
    sheet['D4'], sheet['E4'] = '123', '=TEXT(D4,"00000")'
    sheet['K4'] = '=SUMIF(A5:B5,"A",K6)'
    sheet['K5'] = '=IF(SUMIF(A5:B5,"A",K6)>0,100,0)'
    sheet['A5'] = sheet['B5'] = 'A'
    sheet['K6'], sheet['L6'] = 100, 0
    raw = _with_excel_results(book, {'E4': '00123', 'K4': 100, 'K5': 100})
    book = openpyxl.load_workbook(BytesIO(raw))
    saved = original_results(book, raw)
    book['ITEM表']['D4'], book['ITEM表']['L6'] = 42, 240
    warnings = []
    values = openpyxl.load_workbook(BytesIO(save_schedule(book, saved, warnings)), data_only=True)['ITEM表']
    assert values['E4'].value == '00042'
    assert values['K4'].value == 340
    assert values['K5'].value is None and 'ITEM表!K5' in warnings[0]


def test_sumif_checks_actual_cells_and_does_not_guess_complex_criteria():
    book = openpyxl.load_workbook(BytesIO(_template_bytes()))
    sheet = book['ITEM表']
    sheet['A5'], sheet['B5'] = '正单', '补充合同'
    sheet['K4'] = '=SUMIF(A5:B5,"正单",K6)'
    sheet['K5'] = '=SUMIF(A5:B5,"*单",K6)'
    sheet['K6'], sheet['L6'] = 100, 0
    raw = _with_excel_results(book, {'K4': 100, 'K5': 100})
    book = openpyxl.load_workbook(BytesIO(raw))
    saved = original_results(book, raw)
    unchanged = openpyxl.load_workbook(BytesIO(save_schedule(book, saved)), data_only=True)['ITEM表']
    assert unchanged['K5'].value == 100
    book['ITEM表']['L6'] = 240
    warnings = []
    values = openpyxl.load_workbook(BytesIO(save_schedule(book, saved, warnings)), data_only=True)['ITEM表']
    assert values['K4'].value == 100
    assert values['K5'].value is None and 'ITEM表!K5' in warnings[0]
    book['ITEM表']['B5'] = '正单'
    values = openpyxl.load_workbook(BytesIO(save_schedule(book, saved)), data_only=True)['ITEM表']
    assert values['K4'].value == 340
