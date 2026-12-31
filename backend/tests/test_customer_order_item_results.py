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


@pytest.mark.parametrize('factory,customer', [
    ('huadeng', 'simba'), ('huaxing', 'seasons'), ('huakang-a', 'headstart'),
    ('huakang-c', 'index'), ('huakang-d', 'maxx'),
])
def test_conditional_warehouse_fields_with_absolute_dependencies_survive_consecutive_exports(
        monkeypatch, factory, customer):
    """The first new PO changes SUMIF; notes start with an empty Excel cache."""
    book = openpyxl.load_workbook(BytesIO(_template_bytes()))
    flags = book.create_sheet('Flags')
    flags['A1'] = flags['A2'] = flags['A3'] = 'A'
    item = book['ITEM表']
    formulas = {
        'B4': '=IF($K$4>0,AJ4,"")',
        'D4': '=IF($K$4>0,AK4,"")',
        'E4': '=_xlfn.CONCAT("S",D4)',
        'H4': '=IF($K$4>0,AL4,"")',
        'K4': '=SUMIF(Flags!A1:A3,"A",K6)',
        'AD4': '=IF(K4>=300,AF4,"")',
        'AE4': '=IF(K4>=300,AG4,"")',
    }
    facts = {
        'AJ4': '正单', 'AK4': '00013', 'AL4': '00009.01',
        'AF4': '虚构客户通知暂停，母单 A-011 拆单', 'AG4': 'A-011',
        'AE3': '拆单来源', 'K6': 100, 'L4': 10, 'Z4': '2027-02-23',
        'F4': None,
    }
    for address, value in {**formulas, **facts}.items():
        item[address] = value
    # AD4/AE4 are intentionally empty cached results, not stale text.
    # The conditional identity caches previously existed; the dependency
    # changes after append, so they cannot just be copied from row 4.
    source = _with_excel_results(book, {'B4': '正单', 'D4': '00013',
                                         'E4': 'S00013', 'H4': '00009.01', 'K4': 100})
    assert openpyxl.load_workbook(BytesIO(source), data_only=True)['ITEM表']['AD4'].value is None
    for n in (1, 2):
        row = dict(_parsed_row(n), order_type='正单')
        monkeypatch.setattr(unified, '_create_customer_rows',
                            lambda *_: ([deepcopy(row)], [], 'TEST'))
        output, filename, preview = unified.export_unified_customer_schedule(
            factory_id=factory, customer_code=customer, po_files=[('order.xlsx', b'sample')],
            received_date='2026-12-01', schedule_file_name='schedule.xlsx', schedule_content=source)
        expected_quantity = 100 + n * 240
        values = openpyxl.load_workbook(BytesIO(output), data_only=True)['ITEM表']
        assert {p: values[p].value for p in formulas} == {
            'B4': '正单', 'D4': '00013', 'E4': 'S00013', 'H4': '00009.01', 'K4': expected_quantity,
            'AD4': facts['AF4'], 'AE4': 'A-011',
        }
        written = openpyxl.load_workbook(BytesIO(output))['ITEM表']
        assert {p: written[p].value for p in formulas} == formulas
        assert values['K7'].value == values[f'K{6+n}'].value == 240
        parsed = parse_business_schedule(filename, output, factory)
        original, = [r for r in parsed['rows'] if r['item_no'] == '00009.01']
        assert original['order_type'] == '正单'
        assert original['contract_no'] == '00013'
        assert original['source_reference'] == 'S00013'
        assert original['quantity'] == expected_quantity and original['customer_due_date'] == '2027-02-23'
        assert original['note'] == facts['AF4'] and original['split_source'] == 'A-011'
        assert original.get('match_status') != 'REVIEW_REQUIRED'
        for prior in range(1, n + 1):
            assert sum(r['item_no'] == f'ITEM-{prior}' for r in parsed['rows']) == 1
        for p in formulas:
            assert not any(f'ITEM表!{p}' in msg for msg in preview['warnings'])
        source = output


def _small_item_book():
    book = openpyxl.Workbook()
    item = book.active
    item.title = 'ITEM表'
    for address, heading in {'B3': '订单类型', 'D3': 'Contract No.',
                             'E3': 'SO#/Reference', 'H3': '产品编号',
                             'K3': '数量', 'M3': '箱数', 'AD3': '备注',
                             'AE3': '拆单来源'}.items():
        item[address] = heading
    for address, value in {'B4': '正单', 'D4': '00073', 'H4': 'TEST.01', 'K4': 100}.items():
        item[address] = value
    return book


def _save_with_warnings(book, saved):
    warnings = []
    content = save_schedule(book, saved, warnings)
    values = openpyxl.load_workbook(BytesIO(content), data_only=True)['ITEM表']
    written = openpyxl.load_workbook(BytesIO(content))['ITEM表']
    return content, values, written, warnings


def test_known_conditional_blank_is_not_unknown_and_cross_sheet_scalar_keeps_text():
    book = _small_item_book()
    item = book['ITEM表']
    aux = book.create_sheet('虚构 来源')
    aux['A1'] = 299
    aux['B1'] = '00042<&>'
    item['E4'] = '=_xlfn.CONCAT("S",D4)'
    item['AD4'] = "=IF('虚构 来源'!$A$1>=300,'虚构 来源'!$B$1,\"\")"
    item['AE4'] = '=IF(K4>=300,"",D4)'
    raw = _with_excel_results(book, {})
    book = openpyxl.load_workbook(BytesIO(raw))
    saved = original_results(book, raw)
    _, values, formulas, warnings = _save_with_warnings(book, saved)
    assert values['E4'].value == 'S00073'
    assert values['AD4'].value in (None, '')
    assert values['AE4'].value == '00073'
    assert not warnings
    assert formulas['AD4'].value == item['AD4'].value
    book['虚构 来源']['A1'] = 300
    book['ITEM表']['K4'] = 300
    _, values, formulas, warnings = _save_with_warnings(book, saved)
    assert values['AD4'].value == '00042<&>'
    assert values['AE4'].value in (None, '')
    assert not warnings


def test_unsupported_formula_warning_persists_without_cache_on_effective_row():
    book = _small_item_book()
    item = book['ITEM表']
    item['E4'] = '=INDIRECT("D4")'
    item['AD4'] = '=IF(K4>0,INDIRECT("AF4"),"")'
    item['AE4'] = '=IF(K4<0,AF4,"")'
    item['AF4'] = '虚构暂停'
    # An unused template row's unsupported formula must not turn into a
    # bogus active row or a persistent warning for a valid business row.
    item['AD9'] = '=INDIRECT("AF9")'
    content = _with_excel_results(book, {'E4': 'stale-reference', 'AD4': 'stale-note'})
    for quantity in (340, 580, 820):
        book = openpyxl.load_workbook(BytesIO(content))
        saved = original_results(book, content)
        book['ITEM表']['K4'] = quantity
        content, values, formulas, warnings = _save_with_warnings(book, saved)
        assert values['E4'].value is None and values['AD4'].value is None
        assert values['AE4'].value in (None, '')
        assert formulas['E4'].value == item['E4'].value
        assert formulas['AD4'].value == item['AD4'].value
        assert len(warnings) == 1 and 'ITEM表!E4' in warnings[0] and 'ITEM表!AD4' in warnings[0]
        assert 'ITEM表!AE4' not in warnings[0] and 'ITEM表!AD9' not in warnings[0]


@pytest.mark.parametrize('formula,prepare', [
    ('=AF4', lambda ws: (setattr(ws['AF4'], 'value', '=AG4'),
                          setattr(ws['AG4'], 'value', '=AF4'))),
    ('=AF4', lambda ws: [
        setattr(ws.cell(4, column), 'value', '=' + ws.cell(4, column + 1).coordinate)
        for column in range(32, 47)]),
    ('=SUM(AF4:AF260)', lambda ws: setattr(ws['AF4'], 'value', 100)),
    ('=1E308*1E308', lambda ws: None),
    ('=1E309', lambda ws: None),
    ('=IF(1E309>0,D4,"")', lambda ws: None),
    ('=1/0', lambda ws: None),
    ('=[external.xlsx]Sheet1!B2', lambda ws: None),
    ('=WEBSERVICE("https://example.invalid/")', lambda ws: None),
])
def test_unresolved_bad_or_over_budget_formula_never_reuses_old_cache(formula, prepare):
    book = _small_item_book()
    item = book['ITEM表']
    item['AD4'] = formula
    prepare(item)
    # Complete the long acyclic chain with a real value; it still exceeds
    # the supported traversal depth and must not be guessed.
    if item['AT4'].data_type == 'f':
        item['AU4'] = 'real'
    raw = _with_excel_results(book, {'AD4': 'obsolete'})
    book = openpyxl.load_workbook(BytesIO(raw))
    saved = original_results(book, raw)
    _, values, formulas, warnings = _save_with_warnings(book, saved)
    assert values['AD4'].value is None
    assert formulas['AD4'].value == formula
    assert len(warnings) == 1 and 'ITEM表!AD4' in warnings[0]


def test_concat_uses_actual_text_or_safe_integer_not_display_format():
    book = _small_item_book()
    item = book['ITEM表']
    item['D4'] = 73
    item['D4'].number_format = '00000'
    item['E4'] = '=_xlfn.CONCAT("S",D4)'
    raw = _with_excel_results(book, {})
    book = openpyxl.load_workbook(BytesIO(raw))
    saved = original_results(book, raw)
    _, values, formulas, warnings = _save_with_warnings(book, saved)
    assert values['E4'].value == 'S73'
    assert formulas['E4'].value == '=_xlfn.CONCAT("S",D4)' and not warnings
    book['ITEM表']['D4'] = '00073'
    _, values, formulas, warnings = _save_with_warnings(book, saved)
    assert values['E4'].value == 'S00073' and not warnings


def test_changed_non_numeric_comparison_and_fractional_concat_do_not_guess():
    book = _small_item_book()
    item = book['ITEM表']
    item['D4'] = 73
    item['E4'] = '=_xlfn.CONCAT("S",D4)'
    item['AD4'] = '=IF(K4>0,AF4,"")'
    item['AF4'] = '虚构暂停'
    raw = _with_excel_results(book, {'E4': 'S73', 'AD4': '虚构暂停'})
    book = openpyxl.load_workbook(BytesIO(raw))
    saved = original_results(book, raw)
    item = book['ITEM表']
    item['K4'] = '0'  # Do not approximate Excel's mixed-type comparison by float coercion.
    item['D4'] = 73.5  # General-format fractional conversion is outside the restricted subset.
    _, values, formulas, warnings = _save_with_warnings(book, saved)
    assert values['E4'].value is None and values['AD4'].value is None
    assert formulas['E4'].value == '=_xlfn.CONCAT("S",D4)'
    assert formulas['AD4'].value == '=IF(K4>0,AF4,"")'
    assert len(warnings) == 1 and 'ITEM表!E4' in warnings[0] and 'ITEM表!AD4' in warnings[0]


def test_global_work_limit_leaves_known_business_formula_pending(monkeypatch):
    from app.services import customer_order_item_results as results

    book = _small_item_book()
    item = book['ITEM表']
    item['E4'] = '=_xlfn.CONCAT("S",D4)'
    item['AD4'] = '=AF4'
    item['AF4'] = 'new'
    item['AD9'] = '=INDIRECT("AF9")'
    raw = _with_excel_results(book, {'AD4': 'old'})
    book = openpyxl.load_workbook(BytesIO(raw))
    monkeypatch.setattr(results, 'MAX_WORK', 1)
    saved = original_results(book, raw)
    _, values, formulas, warnings = _save_with_warnings(book, saved)
    assert values['E4'].value is None and values['AD4'].value is None
    assert formulas['E4'].value == '=_xlfn.CONCAT("S",D4)'
    assert formulas['AD4'].value == '=AF4'
    assert len(warnings) == 1 and 'ITEM表!E4' in warnings[0] and 'ITEM表!AD4' in warnings[0]
    assert 'ITEM表!AD9' not in warnings[0]


def test_business_facts_warn_even_if_identity_formulas_have_empty_cache():
    book = _small_item_book()
    item = book['ITEM表']
    item['I3'] = '产品中文名称'
    item['I5'] = '虚构产品甲'
    item['D5'] = '=INDIRECT("AF5")'
    raw = _with_excel_results(book, {})
    book = openpyxl.load_workbook(BytesIO(raw))
    _, values, formulas, warnings = _save_with_warnings(book, original_results(book, raw))
    assert values['D5'].value is None and formulas['D5'].value == '=INDIRECT("AF5")'
    assert len(warnings) == 1 and 'ITEM表!D5' in warnings[0]


@pytest.mark.parametrize('formula,other', [
    ('=IF(K4>0,D4,[external.xlsx]Sheet!A1)', None),
    ('=IF(K4>0,D4,AF4)', '=AD4'),
])
def test_if_never_treats_external_or_cyclic_other_branch_as_safe(formula, other):
    book = _small_item_book()
    item = book['ITEM表']
    item['AD4'] = formula
    if other:
        item['AF4'] = other
    raw = _with_excel_results(book, {'AD4': 'old'})
    book = openpyxl.load_workbook(BytesIO(raw))
    _, values, formulas, warnings = _save_with_warnings(book, original_results(book, raw))
    assert values['AD4'].value is None and formulas['AD4'].value == formula
    assert len(warnings) == 1 and 'ITEM表!AD4' in warnings[0]


@pytest.mark.parametrize('formula,dependency_error', [
    ('=SUM(#REF!)', None),
    ('=SUM(AF4:AF5)', '#DIV/0!'),
])
def test_unchanged_known_error_graph_cannot_restore_original_cache(formula, dependency_error):
    book = _small_item_book()
    item = book['ITEM表']
    item['K4'] = formula
    if dependency_error:
        item['AF4'], item['AF5'] = dependency_error, 1
        assert item['AF4'].data_type == 'e'
    # Even an unchanged graph cannot prove that this old numeric cache is
    # valid when a literal or actual dependency is already an Excel error.
    content = _with_excel_results(book, {'K4': 123})
    assert openpyxl.load_workbook(BytesIO(content), data_only=True)['ITEM表']['K4'].value == 123
    for _ in range(2):
        book = openpyxl.load_workbook(BytesIO(content))
        content, values, formulas, warnings = _save_with_warnings(book, original_results(book, content))
        assert values['K4'].value is None and formulas['K4'].value == formula
        assert len(warnings) == 1 and 'ITEM表!K4' in warnings[0]


def test_array_formula_remains_unsupported_and_warns_only_for_effective_row():
    from openpyxl.worksheet.formula import ArrayFormula

    book = _small_item_book()
    item = book['ITEM表']
    item['K4'] = ArrayFormula(ref='K4:K5', text='=SUM(AF4:AF5)')
    item['AD9'] = ArrayFormula(ref='AD9:AD10', text='=SUM(AF9:AF10)')
    content = _with_excel_results(book, {'K4': 123})
    for _ in range(2):
        book = openpyxl.load_workbook(BytesIO(content))
        content, values, formulas, warnings = _save_with_warnings(book, original_results(book, content))
        assert values['K4'].value is None
        assert (formulas['K4'].value.ref, formulas['K4'].value.text) == ('K4:K5', '=SUM(AF4:AF5)')
        assert (formulas['AD9'].value.ref, formulas['AD9'].value.text) == ('AD9:AD10', '=SUM(AF9:AF10)')
        assert len(warnings) == 1 and 'ITEM表!K4' in warnings[0] and 'ITEM表!AD9' not in warnings[0]
