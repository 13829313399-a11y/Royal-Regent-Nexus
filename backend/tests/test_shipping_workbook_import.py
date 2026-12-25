import pytest
from fastapi import HTTPException
from io import BytesIO
from openpyxl import load_workbook

from app.services import shipping_bulk_truck, shipping_loading, shipping_w217
from app.services.shipping_workbook_import import read_shipment_workbook


@pytest.mark.parametrize('kind', ['dk', 'truck'])
@pytest.mark.parametrize('use_template', [True, False])
def test_export_workbook_restores_printed_data(kind, use_template, monkeypatch, tmp_path):
    if kind == 'dk':
        render = shipping_loading.render_xls
        module, template_name = shipping_loading, 'DK_TEMPLATE'
    else:
        render = shipping_bulk_truck.render_bulk_xlsx
        module, template_name = shipping_bulk_truck, 'BULK_TEMPLATE'
    if not use_template:
        monkeypatch.setattr(module, template_name, tmp_path / 'missing.xls')

    first = {
        'contract': '00123', 'filingCode': '00456', 'declareCode': '00789', 'cartons': 3, 'quantity': 14,
        'tradingCompany': 'DK', 'tradingHouse': 'DK', 'brand': '品牌一', 'grossWeight': 6, 'grossPerCarton': 2,
        'netWeight': 0, 'netPerCarton': 0, 'cartonVolume': 35.34, 'blankAfter': True,
    }
    lines = [first, {'declareCode': '00001', 'quantity': 7, 'brand': '品牌二'}]
    lines.extend({'filingCode': str(index)} for index in range(13))
    header = {
        'vehicle': 'W123', 'tableName': '示例运输，出盐田', 'transport': '示例', 'transportCompany': '示例',
        'originPort': '盐田', 'sheetDate': '2026-12-08', 'cutoff': '2026-12-09T06:00',
        'number': 'W11', 'photoNote': '注:PHOTO', 'brandNote': '客户备注', 'preparer': '谢小美',
        'shipper': '示例发货企业', 'consignee': '示例收货企业',
        'toNames': ['收件甲', '收件乙'], 'fromName': '谢小美', 'truckType': '5T',
        'warehouseNo': '8', 'truckCount': '2', 'consolidator': '拼仓', 'scheduleText': '船期', 'exceptionNote': '备注',
    }
    raw = render({'header': header, 'lines': lines})
    result = read_shipment_workbook(raw, kind)
    assert len(result['lines']) == len(lines)
    restored, continuation = result['lines'][:2]
    for key in ('contract', 'filingCode', 'declareCode', 'cartons', 'quantity', 'brand', 'grossWeight', 'grossPerCarton',
                'netWeight', 'netPerCarton', 'cartonVolume', 'blankAfter'):
        assert restored[key] == first[key], key
    assert restored['cbm'] == pytest.approx(3)
    assert restored['coefficient'] is None
    assert (continuation['declareCode'], continuation['quantity'], continuation['brand']) == ('00001', 7, '品牌二')
    assert continuation['grossWeight'] is None and continuation['netWeight'] is None
    restored_header = result['header']
    assert restored_header['shipper'] == header['shipper']
    assert restored_header['consignee'] == header['consignee']
    assert restored_header['sheetDate'] == '2026-12-08'
    if kind == 'dk':
        assert restored_header['preparer'] == '谢小美'
        assert restored_header['photoNote'] == '注:PHOTO'
        assert restored_header['brandNote'] == '客户备注'
        assert restored_header['cutoff'] == '2026-12-09T06:00'
        assert restored_header['vehicle'] == ('W123' if use_template else '')
    else:
        assert restored_header['fromName'] == '谢小美'
        assert restored_header['tableName'] == header['tableName']
        assert restored_header['vehicle'] == 'W123'
        assert restored_header['truckType'] == '5T'
        assert restored_header['toNames'] == (['收件甲'] if use_template else header['toNames'])
        assert result['taskId'] != read_shipment_workbook(raw, kind)['taskId']
        if use_template:
            for key in ('consolidator', 'scheduleText', 'exceptionNote'):
                assert restored_header[key] == header[key]

    with pytest.raises(HTTPException, match='所选文件不是') as mismatch:
        read_shipment_workbook(raw, 'truck' if kind == 'dk' else 'dk')
    assert mismatch.value.status_code == 422


@pytest.mark.parametrize('kind', ['dk', 'truck'])
@pytest.mark.parametrize('use_template', [True, False])
def test_manual_cbm_survives_reimport_and_reexport(kind, use_template, monkeypatch, tmp_path):
    if kind == 'dk':
        render = shipping_loading.render_xls
        module, template_name = shipping_loading, 'DK_TEMPLATE'
    else:
        render = shipping_bulk_truck.render_bulk_xlsx
        module, template_name = shipping_bulk_truck, 'BULK_TEMPLATE'
    if not use_template:
        monkeypatch.setattr(module, template_name, tmp_path / 'missing.xls')

    lines = [
        {'filingCode': 'A001', 'cartons': 10, 'cartonVolume': 3.534, 'cbmOverride': 1.25},
        {'filingCode': 'A002', 'cartons': 10, 'cartonVolume': 3.534, 'cbmOverride': 0},
        {'filingCode': 'A003', 'cartons': 10, 'cartonVolume': 3.534},
        {'filingCode': 'A004', 'cbmOverride': 0.75},
    ]
    draft = {'header': {}, 'lines': lines}
    for _ in range(2):
        draft = read_shipment_workbook(render(draft), kind)
        assert [line['cbm'] for line in draft['lines']] == pytest.approx([1.25, 0, 1, 0.75])
        assert [line.get('cbmOverride') for line in draft['lines']] == [1.25, 0, None, 0.75]
        assert [line['cartonVolume'] for line in draft['lines'][:3]] == pytest.approx([3.534] * 3)


@pytest.mark.parametrize('table_name', ['客户:早班', ''])
def test_truck_fallback_can_reexport_a_restored_table_after_changing_vehicle_type(table_name, monkeypatch, tmp_path):
    monkeypatch.setattr(shipping_bulk_truck, 'BULK_TEMPLATE', tmp_path / 'missing.xls')
    raw = shipping_bulk_truck.render_bulk_xlsx({
        'header': {'tableName': table_name, 'truckType': '5T'},
        'lines': [{'filingCode': '00456', 'blankAfter': True}],
    })
    restored = read_shipment_workbook(raw, 'truck')
    assert restored['header']['tableName'] == table_name
    assert restored['lines'][0]['blankAfter'] is True
    restored['header']['truckType'] = '8T'
    with BytesIO(shipping_bulk_truck.render_bulk_xlsx(restored)) as content:
        book = load_workbook(content)
        try:
            assert book.active['E4'].value == f'{table_name}  8T车如下:各'.lstrip()
        finally:
            book.close()


def test_w217_workbook_restore_keeps_legacy_volume_and_removes_template_padding():
    line = shipping_w217.W217Line(
        filingCode='00456', cartons=1000, grossPerCarton=0, cartonVolume=1.77, brand='品牌一', blankAfter=True,
    )
    header = shipping_w217.W217Header(truckHead='W217', recipient='第一收件人', secondRecipient='第二收件人', preparer='测试制表人')
    draft = shipping_w217.W217Draft(header=header, lines=[line])
    restored = shipping_w217.parse_workbook(shipping_w217.render_workbook(draft, divisor=35.4), restore_export=True)
    assert restored.header.recipient == header.recipient
    assert restored.header.secondRecipient == header.secondRecipient
    assert restored.header.preparer == header.preparer
    assert restored.cbmDivisor == 35.4
    assert restored.lines == [line]


@pytest.mark.parametrize('kind', ['dk', 'truck'])
@pytest.mark.parametrize('port', ['蛇口', '南沙', 'Port Klang', ''])
def test_origin_is_preserved_in_the_workbook_and_on_reimport(kind, port):
    import xlrd

    title = shipping_loading.format_table_name('示例', port)
    render = shipping_loading.render_xls if kind == 'dk' else shipping_bulk_truck.render_bulk_xlsx
    raw = render({
        'header': {'originPort': port, 'tableName': title, 'vehicle': 'W218', 'truckType': '5T'},
        'lines': [{'filingCode': '00456', 'quantity': 1}],
    })
    sheet = xlrd.open_workbook(file_contents=raw).sheet_by_index(0)
    assert sheet.cell_value(3, 4).startswith(title)
    if kind == 'truck':
        mark = '蛇' if port == '蛇口' else port
        assert sheet.cell_value(2, 13) == f'{mark}客上车W218车'
    restored = read_shipment_workbook(raw, kind)['header']
    assert restored['originPort'] == port
    if kind == 'truck':
        assert restored['vehicle'] == 'W218'


def test_truck_fallback_recovers_port_from_warehouse_dispatch(monkeypatch, tmp_path):
    monkeypatch.setattr(shipping_bulk_truck, 'BULK_TEMPLATE', tmp_path / 'missing.xls')
    raw = shipping_bulk_truck.render_bulk_xlsx({
        'header': {'originPort': '盐田', 'warehouseNo': '8', 'truckType': '5T'},
        'lines': [{'filingCode': '00456'}],
    })
    header = read_shipment_workbook(raw, 'truck')['header']
    assert (header['originPort'], header['warehouseNo'], header['truckType']) == ('盐田', '8', '5T')
