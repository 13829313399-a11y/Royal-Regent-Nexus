import io
import json
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.shipping_mail import documents
from app.services.shipping_mail.documents import DocumentText
from app.services.shipping_mail.fields import extract_fields, terminal_detail
from app.services.shipping_mail.pipeline import parse_shipping_document, parse_shipping_email
from app.services.shipping_mail_service import _build_item

@pytest.mark.parametrize('extra, expected', [
    ('', '妈湾集装箱码头，深圳市前海深港合作区临海大道'),
    ('提空柜：深圳蛇口', '妈湾集装箱码头，深圳市前海深港合作区临海大道 提空柜：深圳蛇口'),
    ('码头地址：深圳市指定地点 提空柜：指定堆场', '妈湾集装箱码头，深圳市指定地点 提空柜：指定堆场'),
    ('提空柜：甲堆场\n提空柜：乙堆场', '妈湾集装箱码头，深圳市前海深港合作区临海大道'),
])
def test_optional_terminal_detail_only_uses_current_booking(monkeypatch, extra, expected):
    from app.services.shipping_mail import pipeline
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(data.decode(), 1, False))
    mail = build_email(f'订舱号：BK1234567\n出港口：蛇口\n码头：妈湾集装箱码头\n{extra}\n> 提空柜：旧地点',
                       [('old.pdf', '订舱号：OLD1234567\n码头：旧码头\n提空柜：旧堆场'.encode()),
                        ('current.pdf', '订舱号：BK1234567\n出港口：蛇口'.encode())], subject='本次订舱')
    fields = parse_shipping_email(mail)['fields']
    assert fields['port'] == '蛇口'
    assert terminal_detail(fields, '蛇口') == expected


def test_optional_terminal_detail_conflicts_are_not_resolved_by_attachment_order(monkeypatch):
    from app.services.shipping_mail import pipeline
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(data.decode(), 1, False))
    booking = '订舱号：BK1234567'
    files = [(f'{i}.pdf', f'{booking}\n出港口：蛇口\n码头：妈湾集装箱码头\n提空柜：堆场{i}\n码头地址：地址{i}'.encode())
             for i in (1, 2)]
    for attachments in (files, files[::-1]):
        result = parse_shipping_email(build_email(booking, attachments))
        assert terminal_detail(result['fields'], '蛇口') == '妈湾集装箱码头'
        assert any('提空柜地点' in w for w in result['warnings'])
    conflict = parse_shipping_email(build_email(booking + '\n提空柜：甲堆场\n提空柜：乙堆场', files[:1]))
    assert '提空柜' not in terminal_detail(conflict['fields'], '蛇口')
    same = parse_shipping_email(build_email(booking + '\n出港口：蛇口\n码头：妈湾集装箱码头', files[:1]))
    assert terminal_detail(same['fields'], '蛇口') == '妈湾集装箱码头，地址1 提空柜：堆场1'


def test_optional_terminal_detail_excludes_placeholders_and_mismatches():
    fields = extract_fields('POL: SHEKOU\n码头：MCT（海星港口）\n提空柜：待通知').fields
    assert terminal_detail(fields, '蛇口') == 'MCT（海星港口），位于深圳蛇口'
    assert terminal_detail(fields, '盐田') == ''
    assert terminal_detail({'terminal': 'MCT (海星港口)'}, '蛇口') == 'MCT（海星港口），位于深圳蛇口'
    assert not extract_fields('提空柜：深圳蛇口').fields['port']
    assert not extract_fields('提空柜：2026-12-26').fields.get('empty_pickup')


BOOKING_BODY = """\
Booking Amendment
ROSS 700149016
16 OCT 2026

From: Yantian, Guangdong, China
To: Houston, Texas, US
Customer: BuShipping (Shenzhen)
Commodity: Toys (With Non-Lithium Batteries)

SI Cut Off(截补料时间): 10 月 26, 2026 20:30
CY Cut Off: 10/28/2026 12:00
"""

REAL_SAMPLE = Path(
    r'C:\Users\Administrator\xwechat_files\wxid_xoqqshfub67c22_1c96\msg\file\2026-11\2622_001.pdf'
)


def build_email(body: str, attachments: list[tuple[str, bytes]] | None = None,
                subject: str = 'BN Amendment - ROSS 700149016') -> bytes:
    message = EmailMessage()
    message['Subject'] = subject
    message['From'] = 'booking@maersk.example'
    message['To'] = 'shipping@royalregent.example'
    message['Date'] = 'Thu, 16 Oct 2026 09:05:18 +0800'
    message.set_content(body)
    for filename, data in attachments or []:
        maintype, subtype = ('application', 'pdf') if filename.endswith('.pdf') else (
            'application', 'vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        message.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return bytes(message)


@pytest.mark.parametrize(('body', 'country'), [
    ('出口国家：中国\n出港口：盐田', '中国'),
    ('Destination Country:\nFrance\nFrom: Yantian, China', '法国'),
    ('Destination Country: India', '印度'),
    ('目的港：东莞\n发货商：示例运输', '中国'),
    ('目的港：上海', '中国'),
    ('Destination Country | France | Origin Country | China', '法国'),
    ('Destination Country: Germany  Port of Loading: Long Beach, USA', '德国'),
    ('Destination: Hamburg\n-----Original Message-----\nDestination Country: USA', '德国'),
    ('From: Yantian, China\nTo: DEHAM (Hamburg)', '德国'),
    ('From: Yantian, China\nPlease let us know when ready', ''),
    ('From: HAMBURG, Germany\nPlease confirm receipt', ''),
    ('Booking Confirmation\nPort of Loading: USLAX (Los Angeles)', ''),
    ('Destination Country:\nPort of Loading: Yantian\nDestination: Hamburg', '德国'),
    ('Discharge Port: Hamburg', '德国'),
    ('Delivery Place: Toronto, Canada', '加拿大'),
    ('Export Country: China\nPort of Discharge: Hamburg', '德国'),
])
def test_email_country_uses_destination_fields(body, country):
    result = parse_shipping_email(build_email(body))
    assert result['fields']['destination_country'] == country


def test_explicit_mail_country_takes_precedence_over_booking_attachment(monkeypatch):
    from app.services.shipping_mail import pipeline

    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(
        text='Booking confirmation\nTo: DEHAM (Hamburg)\nDestination Country: France',
        pages=1, scanned=False,
    ))
    booking = [('country-correction.pdf', b'booking-pdf-country-correction')]
    attachment = parse_shipping_email(build_email('请查收订舱资料', booking))
    assert attachment['fields']['destination_country'] == '法国'
    corrected = parse_shipping_email(build_email('出口国家：中国', booking))
    assert corrected['fields']['destination_country'] == '中国'
    quoted = parse_shipping_email(build_email('请查收订舱资料\n> Destination Country: China', booking))
    assert quoted['fields']['destination_country'] == '法国'
    forwarded = parse_shipping_email(build_email('请查收订舱资料\n-----Original Message-----\n出口国家：中国', booking))
    assert forwarded['fields']['destination_country'] == '法国'


@pytest.mark.parametrize('quote', ['> Destination: Hamburg', '-----Original Message-----\nDestination Country: Germany'])
def test_current_word_attachment_country_precedes_quoted_country(monkeypatch, quote):
    from app.services.shipping_mail import pipeline

    monkeypatch.setattr(pipeline, 'read_docx_text', lambda _: 'Destination Country | France')
    body = f'请查收更新后的资料。\n{quote}'
    attachment = [('current-country.docx', b'word-destination-country-' + quote.encode())]
    result = parse_shipping_email(build_email(body, attachment))
    assert result['fields']['destination_country'] == '法国'
    forwarded = parse_shipping_email(build_email(body))
    assert forwarded['fields']['destination_country'] == '德国'


def text_pdf(lines: list[str]) -> bytes:
    canvas = pytest.importorskip('reportlab.pdfgen.canvas')
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    y = 780
    for line in lines:
        pdf.drawString(40, y, line)
        y -= 18
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def packing_workbook(rows: list[list]) -> bytes:
    openpyxl = pytest.importorskip('openpyxl')
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_booking_email_fields():
    result = parse_shipping_email(build_email(BOOKING_BODY), 'booking.eml')
    fields = result['fields']
    assert fields['so_number'] == '700149016'
    assert fields['si_deadline'] == '2026-10-26T20:30'
    assert fields['cutoff_date'] == '2026-10-28T12:00'
    assert fields['port'] == '盐田'
    assert fields['destination_country'] == '美国'
    assert fields['customer'] == 'BuShipping (Shenzhen)'
    # 截关 10-28 前一天
    assert fields['planned_ship_date'] == '2026-10-27'
    assert result['rule_trace'], '规则执行必须有轨迹'


@pytest.mark.parametrize(('label', 'expected'), [
    ('出港口：南沙', '南沙'),
    ('出港口改为赤湾', '赤湾'),
    ('装货港：蛇口 卸货港：盐田', '蛇口'),
    ('起运港: CNSHK', '蛇口'),
    ('出口港：青岛', '青岛'),
    ('Loading Port: Port Klang', 'Port Klang'),
    ('Loading Port: Hong Kong  Discharge Port: Shanghai', 'Hong Kong'),
    ('Port of Loading: Hong Kong  Place of Delivery: Yantian', 'Hong Kong'),
    ('POL: CNNSA (NANSHA) POD: CNYTN (YANTIAN)', '南沙'),
    ('Port of Loading:\nNINGBO, China', '宁波'),
    ('POD: YANTIAN', ''),
    ('Port of Discharge:\nCNYTN (YANTIAN)', ''),
    ('Booking Confirmation\nPOD: CNYTN (YANTIAN)', ''),
    ('出港口：待定', ''),
    ('起运港：待定', ''),
    ('起运港：TBA', ''),
    ('目的港：上海', ''),
])
def test_mail_origin_is_the_loading_port_only(label, expected):
    fields = parse_shipping_email(build_email(label, subject='SO# 281773830'))['fields']
    assert (fields['from_port'], fields['port']) == (expected, expected)


def test_origin_uses_the_current_booking_and_excludes_quoted_instructions(monkeypatch):
    from app.services.shipping_mail import pipeline

    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(
        text=data.decode(), pages=1, scanned=False,
    ))
    pdf = ('new-port.pdf', b'Booking Confirmation\nBooking No.: 281773830\nPOL: CNNSA (NANSHA)\nPOD: YANTIAN')
    old = ('old-port.pdf', b'Booking No.: 99999111\nPort of Loading: YANTIAN')
    assert parse_shipping_document(pdf[1], pdf[0])['fields']['port'] == '南沙'
    for body, expected in [
        ('见附件\n> 出港口：蛇口', '南沙'),
        ('起运港：待定', '南沙'),
        ('起运港：TBA', '南沙'),
        ('见附件\n-----Original Message-----\nPOL: Shekou', '南沙'),
        ('出港口：黄埔\n> 出港口：盐田', '黄埔'),
        ('装货港：蛇口 卸货港：盐田', '蛇口'),
        ('Booking No.: 99999111\n出港口：黄埔', '南沙'),
        ('Booking No.: 281773830\n出港口：东莞冠宏仓', '东莞冠宏仓'),
    ]:
        result = parse_shipping_email(build_email(body, [old, pdf], subject='Shipping update'))
        assert (result['fields']['from_port'], result['fields']['port']) == (expected, expected)
    no_port = ('unknown.pdf', b'Booking No.: 281773830\nPort of Discharge: YANTIAN')
    empty = parse_shipping_email(build_email('见附件\n> 出港口：蛇口', [old, no_port], subject='Shipping update'))
    assert empty['fields']['port'] == empty['fields']['from_port'] == ''
    conflicting = ('conflict.pdf', b'Booking No.: 281773830\nLoading Port: SHEKOU')
    result = parse_shipping_email(build_email('见附件', [pdf, conflicting], subject='Shipping update'))
    assert result['fields']['port'] == result['fields']['from_port'] == ''
    assert any('不同的出港口' in warning for warning in result['warnings'])


def test_contract_route_voyage_booking_date_and_terminal_fields():
    body = """\
Booking Confirmation
Booking No: SHZ8265013
Booking Date: 11/13/2026
Terminal: YICT
Contract No: CT-100/200/300
Voyage No: 123E
From: Shekou, China
To: Manila, Philippines
SI Cut Off: 11/20/2026 18:00
CY Cut Off: 11/21/2026 12:00
"""
    result = parse_shipping_email(build_email(body, subject='Booking confirmation'), 'booking.eml')
    fields = result['fields']
    assert fields['booking_no'] == 'SHZ8265013'
    assert fields['contract_no'] == 'CT-100/200/300'
    assert fields['contract_tails'] == ['100', '200', '300']
    assert fields['from_port'] == 'Shekou, China'
    assert fields['to_port'] == 'Manila, Philippines'
    assert fields['destination_country'] == '菲律宾'
    assert fields['voyage_no'] == '123E'
    assert fields['booking_date'] == '2026-11-13'
    assert fields['terminal'] == '盐田国际码头'
    assert fields['table_name'] == '盐田国际码头SO排期表'


def test_email_without_so_or_deadlines_warns_instead_of_guessing():
    result = parse_shipping_email(build_email('请查收附件，谢谢。', subject='请查收'), 'plain.eml')
    assert result['fields']['so_number'] == ''
    assert result['fields']['planned_ship_date'] == ''
    assert any('SO/BN' in warning for warning in result['warnings'])
    assert any('SI' in warning for warning in result['warnings'])


def test_multiple_si_candidates_take_earliest_and_warn():
    text = (
        'SI Cut Off: 10/30/2026 18:00\n'
        'SI Cut Off(截补料时间): 10/26/2026 20:30\n'
    )
    extraction = extract_fields(text, received_at='2026-10-16')
    assert extraction.fields['si_deadline'] == '2026-10-26T20:30'
    assert any('多个 SI' in warning for warning in extraction.warnings)


def test_text_pdf_booking_is_parsed():
    data = text_pdf([
        'BOOKING CONFIRMATION',
        'SO# 4501234567',
        '1*40HQ',
        'From: Shekou, China',
        'To: Los Angeles, CA, US',
        'CY Cut Off: 11/05/2026 17:00',
    ])
    result = parse_shipping_document(data, 'booking.pdf')
    assert result['status'] == 'parsed'
    assert result['fields']['so_number'] == '4501234567'
    assert result['fields']['container_type'] == '1*40HQ'
    assert result['fields']['port'] == '蛇口'
    assert result['fields']['planned_ship_date'] == '2026-11-04'


def test_direct_shipping_image_is_ocr_parsed_and_can_be_saved_as_a_pending_item():
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default(size=28)
    image = Image.new('RGB', (820, 280), 'white')
    ImageDraw.Draw(image).multiline_text((45, 35), '\n'.join([
        'Booking No: TEST926431', 'Contract No: CT-700120', 'Vessel: OCEAN STAR',
        'Voyage No: 123E', 'Terminal: YICT',
    ]), fill='black', font=font, spacing=12)
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    data = buffer.getvalue()
    result = parse_shipping_document(data, 'pasted-booking.png')
    assert result['kind'] == 'image'
    assert result['status'] == 'parsed'
    assert 'TEST926431' in result['text']
    assert result['fields']['so_number'] == 'TEST926431'
    assert result['fields']['contract_no'] == 'CT-700120'
    assert result['fields']['vessel_name'] == 'OCEAN STAR'
    assert result['fields']['voyage_no'] == '123E'
    assert result['fields']['terminal'] == '盐田国际码头'

    item = _build_item('huaxing', 'test-batch', 'pasted-booking.png', data, '2026-12-08T15:00:00')
    assert item.status == 'pending'
    assert json.loads(item.fields_json)['so_number'] == 'TEST926431'
    assert parse_shipping_email(build_email(BOOKING_BODY, [('pasted-booking.png', data)]))['attachments'][0]['status'] == 'ignored'


def test_unreadable_or_empty_ocr_images_provide_file_specific_feedback(monkeypatch):
    from PIL import Image

    corrupt = parse_shipping_document(b'invalid raster data', 'broken-shot.png')
    assert corrupt['status'] == 'failed'
    assert corrupt['items'] == []
    assert any('无法读取图片' in warning for warning in corrupt['warnings'])

    buffer = io.BytesIO()
    Image.new('RGB', (70, 50), 'white').save(buffer, format='WEBP')
    data = buffer.getvalue()
    with monkeypatch.context() as limit:
        limit.setattr(documents, 'MAX_IMAGE_PIXELS', 3000)
        limited = parse_shipping_document(data, 'too-large.webp')
    assert limited['status'] == 'failed'
    assert any('像素' in warning for warning in limited['warnings'])

    def engine_unavailable(_image):
        raise RuntimeError('engine unavailable')

    monkeypatch.setattr(documents, '_OCR_ENGINE', engine_unavailable)
    error = parse_shipping_document(data, 'clipboard-shot.webp')
    assert error['status'] == 'needs_ocr'
    assert any('请重试' in warning for warning in error['warnings'])
    monkeypatch.setattr(documents, '_OCR_ENGINE', lambda _image: SimpleNamespace(txts=[]))
    blank = parse_shipping_document(data, 'clipboard-shot.webp')
    assert blank['status'] == 'needs_ocr'
    assert any('未识别到文字' in warning for warning in blank['warnings'])


def test_pasted_document_text_uses_shipping_field_rules():
    result = parse_shipping_document('SO# 5012345678\n合同号：0001208\n船名：OCEAN STAR'.encode(), '粘贴文档.txt')
    assert result['status'] == 'parsed'
    assert result['fields']['so_number'] == '5012345678'
    assert result['fields']['contract_no'] == '0001208'
    assert result['fields']['vessel_name'] == 'OCEAN STAR'


@pytest.mark.parametrize('second_booking', ['SBK0000123456', 'SBK0000123457'])
def test_gridded_cfs_image_assigns_ocr_words_to_the_source_rows_and_columns(monkeypatch, second_booking):
    from PIL import Image, ImageDraw

    headers = ['CFS SO NO', 'Po#', 'CLIENT', 'Item #', '箱', '卡板', '毛重', 'CBM', '廠名', 'CLOSING']
    values = [headers,
              ['SBK0000123456', '00057', 'WMU', '00420', '10', '', '12.35', '0.6', 'WH', '12/14-16'],
              [second_booking, '00057', 'WMC', '00019', '6', '2', '3.8', '0.25', 'NA', '12/15-17'],
              ['', '', '', 'Total', '16', '2', '16.15', '0.85', '', '']]
    xs = list(range(10, 961, 95))
    ys = list(range(15, 216, 40))
    image = Image.new('RGB', (990, 245), 'white')
    draw = ImageDraw.Draw(image)
    for x in xs:
        draw.line((x, ys[0], x, ys[-1]), fill='black')
    for y in ys:
        draw.line((xs[0], y, xs[-1], y), fill='black')
    words = [(value, [[x + 6, y + 7], [x + 61, y + 7], [x + 61, y + 22], [x + 6, y + 22]])
             for row, y in zip(values, ys) for value, x in zip(row, xs) if value]
    monkeypatch.setattr(documents, '_OCR_ENGINE', lambda _image: SimpleNamespace(
        txts=[value for value, _ in words], boxes=[box for _, box in words],
    ))
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    filename = f'{second_booking}.png'
    result = parse_shipping_document(buffer.getvalue(), filename)
    assert result['layout'] == 'cfs_packing_list'
    assert len(result['items']) == 2
    first, second = result['items']
    assert (first['booking_no'], first['customer_po'], first['product_code']) == ('SBK0000123456', '00057', '00420')
    assert (first['cartons'], first['boards'], first['gross_weight'], first['cbm']) == (10, None, 12.35, .6)
    assert (second['booking_no'], second['client'], second['factory'], second['closing']) == (second_booking, 'WMC', 'NA', '12/15-17')
    item = _build_item('huaxing', 'test-batch', filename, buffer.getvalue(), '2026-12-08T15:00:00')
    strict = parse_shipping_document(buffer.getvalue(), filename, factory_id='huakang-a')
    assert 'contract_no' not in strict['fields']
    assert [(r['contract_no'], r['customer_po']) for r in strict['items']] == [('', '00057'), ('', '00057')]
    if second_booking == first['booking_no']:
        assert result['review_only'] is False
        assert item.status == 'pending'
        assert result['fields']['so_number'] == first['booking_no']
        assert 'cutoff_date' not in result['fields']
    else:
        assert result['review_only'] is True
        assert item.status == 'needs_review'
        assert result['fields'] == {}


def test_scanned_pdf_requires_manual_entry(monkeypatch):
    monkeypatch.setattr('app.services.shipping_mail.pipeline.read_pdf_ocr_text', lambda data: DocumentText('', 1, False))
    canvas = pytest.importorskip('reportlab.pdfgen.canvas')
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.rect(40, 40, 400, 400, fill=1)
    pdf.showPage()
    pdf.save()
    result = parse_shipping_document(buffer.getvalue(), 'scan.pdf')
    assert result['status'] == 'needs_ocr'
    assert result['kind'] == 'scanned_document'
    assert any('扫描件' in warning for warning in result['warnings'])


def test_email_attachment_scan_warns_and_body_fields_survive(monkeypatch):
    monkeypatch.setattr('app.services.shipping_mail.pipeline.read_pdf_ocr_text', lambda data: DocumentText('', 1, False))
    canvas = pytest.importorskip('reportlab.pdfgen.canvas')
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.rect(40, 40, 400, 400, fill=1)
    pdf.showPage()
    pdf.save()
    result = parse_shipping_email(
        build_email(BOOKING_BODY, [('booking-amendment.pdf', buffer.getvalue())]),
        'with-scan.eml',
    )
    attachment = result['attachments'][0]
    assert attachment['status'] == 'needs_ocr'
    assert result['fields']['so_number'] == '700149016'
    assert any('扫描件' in warning for warning in result['warnings'])


def test_packing_list_workbook_becomes_items():
    data = packing_workbook([
        ['货号', '品名', '客户PO', '数量', '箱数', 'CBM', '毛重', '净重'],
        ['A-1001', '遥控车', 'PO-77', 1200, 100, 6.5, 850, 780],
        ['A-1002', '积木', 'PO-77', 600, 50, 3.25, 420, 380],
        ['合计', '', '', 1800, 150, 9.75, 1270, 1160],
    ])
    result = parse_shipping_document(data, 'packing-list.xlsx')
    assert result['kind'] == 'packing_list'
    assert [item['product_code'] for item in result['items']] == ['A-1001', 'A-1002']
    first = result['items'][0]
    assert first['quantity'] == 1200 and first['cartons'] == 100 and first['cbm'] == 6.5
    assert first['customer_po'] == 'PO-77'
    assert first['source_file'] == 'packing-list.xlsx'


def test_cfs_packing_list_maps_booking_po_and_item_number():
    data = packing_workbook([
        ['', 'CFS SO NO', 'Po#', 'CLIENT', 'Item #', '箱', '卡板', '毛重', 'CBM', '廠名', 'CLOSING'],
        ['', 'SBK0005312632', '53629', 'WMC', '42661', 600, '', 2544, 22.8, 'NA', '12/11-12'],
    ])
    result = parse_shipping_document(data, '裝箱表 CFS WMU.xlsx')
    assert result['kind'] == 'packing_list'
    item = result['items'][0]
    assert item['booking_no'] == 'SBK0005312632'
    assert item['contract_no'] == '53629'
    assert item['customer_po'] == '53629'
    assert item['client'] == 'WMC'
    assert item['product_code'] == '42661'
    assert item['cartons'] == 600
    assert item['boards'] is None
    assert item['gross_weight'] == 2544
    assert item['cbm'] == 22.8
    assert item['factory'] == 'NA'
    assert item['closing'] == '12/11-12'


@pytest.mark.parametrize('column', ['合同号', 'Contract No.', 'ZURU PO NO#'])
def test_huakang_a_attachment_contract_is_taken_only_from_its_own_column(column):
    data = packing_workbook([
        ['订舱号', '货号', '数量', 'PO NO', column],
        ['B1', 'A', 10, '0001', ''],
        ['B1', 'B', 20, '0002', 'CT-123'],
        ['B1', 'C', 30, '0003', '0003'],
    ])
    filename = 'mix.xlsx'
    raw = build_email(BOOKING_BODY, [(filename, data)])
    for factory in ('huaxing', 'huakang-a', 'huaxing'):
        expected = ['', 'CT-123', '0003'] if factory == 'huakang-a' else ['0001', '0002', '0003']
        attachment = parse_shipping_document(data, filename, factory_id=factory)
        assert [row['contract_no'] for row in attachment['items']] == expected
        mail = _build_item(factory, 'batch', 'mixed.eml', raw, '2026-12-14T10:00:00')
        assert [row['contract_no'] for row in json.loads(mail.items_json)] == expected


def test_email_with_packing_list_attachment_collects_items():
    data = packing_workbook([
        ['货号', '数量', '箱数'],
        ['B-2001', 300, 25],
    ])
    result = parse_shipping_email(
        build_email(BOOKING_BODY, [('packing-list.xlsx', data)]), 'with-pl.eml',
    )
    assert len(result['items']) == 1
    assert result['items'][0]['product_code'] == 'B-2001'
    assert result['fields']['cargo_source'] == 'attachment'


def test_unsupported_attachment_is_reported_not_fatal():
    result = parse_shipping_email(
        build_email(BOOKING_BODY, [('note.txt', b'hello')]), 'with-txt.eml',
    )
    assert result['attachments'][0]['status'] == 'ignored'
    assert any('未解析附件类型' in warning for warning in result['warnings'])
    assert result['fields']['so_number'] == '700149016'


@pytest.mark.skipif(not REAL_SAMPLE.is_file(), reason='本机真实扫描样本不存在')
def test_real_scanned_booking_sample_is_ocr_parsed():
    result = parse_shipping_document(REAL_SAMPLE.read_bytes(), REAL_SAMPLE.name)
    assert result['status'] == 'parsed'
    assert result['fields']['so_number']
    assert result['fields']['port']


def test_booking_confirmation_carrier_layout_fields():
    text = """Booking Confirmation Update (2)
Booking Number:
48420550
Quotation/Contract No.:
AND INSURANCE BUILDING NO.5013 Customer Reference:CCN4047078-V1
166636625
Request Booking Date:
From To Vessel
21-NOV-2026 00:01 29-DEC-2026 23:00 MANILA EXPRESS 19-OCT-2026
CNYTN YANTIAN DEHAM HAMBURG DP Voyage: 207677
Voy. No: 646W
1 x 42GP, 1 x 45GP
Shipping instruction closing CNYTN 18-NOV-2026 12:00
VGM cut off CNYTN 18-NOV-2026 15:00
FCL delivery date CNYTN 19-NOV-2026 10:00
GERMANY HAMBURG"""
    fields = extract_fields(text, received_at='2026-11-16').fields
    assert fields['so_number'] == '48420550'
    assert fields['contract_no'] == '166636625'
    assert fields['vessel_name'] == 'MANILA EXPRESS'
    assert fields['voyage_no'] == '646W'
    assert fields['container_type'] == '1*42GP, 1*45GP'
    assert fields['from_port'] == '盐田'
    assert fields['to_port'] == 'DEHAM HAMBURG'
    assert fields['destination_country'] == '德国'
    assert fields['si_deadline'] == '2026-11-18T12:00'
    assert fields['cutoff_date'] == '2026-11-19T10:00'
    assert fields['booking_date'] == '2026-10-19'


@pytest.mark.parametrize(('text', 'expected'), [
    ('Thank you for placing your booking with Maersk A/S, as Carrier', 'Maersk A/S'),
    ('Your booking with\nMaersk A/S,\nas Carrier', 'Maersk A/S'),
    ('承运人：安达航运  船名：SAMPLE', '安达航运'),
    ('Carrier Name: Example Shipping Co., Ltd.  Booking No.: ABC9876', 'Example Shipping Co., Ltd.'),
    ('Ocean Carrier:\nExample A/S | Service Mode: CY/CY', 'Example A/S'),
    ('运输公司：成隆达\nCarrier: 海运公司', '成隆达'),
    ('Carrier Booking No.: B123456\nVessel: MAERSK LAVRAS', ''),
    ('Carrier: \nBooking No.: 281773830\nBooked by Party: Services Co.', ''),
    ('Business Unit: Maersk China Shipping (Shenzhen)\nBooked by Party: Example Co.', ''),
    ('Carrier: N/A', ''),
    ('Thank you for booking with\nhmm，please review the booking details.', 'HMM'),
    ('Thank you for booking with HMM.\n运输公司：指定公司', '指定公司'),
    ('Thank you for booking with HMM, please review.\nCarrier: Named Carrier', 'Named Carrier'),
    ('Booking Notice\n1st Vessel/Voyage : HMM EXAMPLE 0232E\nHMM Sales Person : Example', ''),
    ('Booking Notice\n1st Vessel/Voyage : ONE HONOLULU 0232E(PS3/ONE)\nHMM’s Standard Bill', ''),
    ('Thank you for booking with HMM Logistics, please review the booking details.', ''),
    ('Thank you for booking with Example Forwarder, please review the booking details.', ''),
])
def test_only_an_identified_transport_company_supplies_the_mail_header(text, expected):
    assert extract_fields(text).fields.get('transport_company', '') == expected


def test_hmm_booking_notice_recognizes_the_carrier_separately_from_the_vessel(monkeypatch):
    from app.services.shipping_mail import pipeline

    notice = """Booking Notice
Thank you for booking with HMM, please review the booking details below and advise us of any discrepancies.
Booking Number : SZPM01984400
HMM Sales Person : SZPBR / Example
Shipper : PLAYMATES INTERNATIONAL CO LTD Forwarder :
S/C : US2624028
1st Vessel/Voyage : ONE HONOLULU 0232E(PS3/ONE) T/S Port :
Port of Loading : YANTIAN, SHENZHEN, CHINA
Port of Discharge : USLAX"""
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(data.decode(), 1, False))
    pdf = ('SZPM01984400.pdf', notice.encode())
    standalone = parse_shipping_document(pdf[1], pdf[0], factory_id='huaxing')['fields']
    assert standalone['so_number'] == 'SZPM01984400'
    assert (standalone['vessel_name'], standalone['voyage_no']) == ('ONE HONOLULU', '0232E')
    assert standalone['transport_company'] == 'HMM'

    def parse(body, attachments=None):
        return parse_shipping_email(build_email(body, attachments, subject='Booking Notice'), factory_id='huaxing')['fields']

    assert parse(notice)['transport_company'] == 'HMM'
    assert parse('见附件\n> 运输公司：旧公司', [pdf])['transport_company'] == 'HMM'
    assert parse('运输公司：本次指定公司', [pdf])['transport_company'] == '本次指定公司'
    assert 'transport_company' not in parse('本次待定\n-----Original Message-----\n' + notice)
    other = ('other.pdf', b'Booking Notice\nBooking Number : SZPM01984401')
    selected = parse('见附件', [pdf, other])
    assert selected['so_number'] == 'SZPM01984401' and 'transport_company' not in selected


COSCO_CONFIRMATION = """DATE: 06 Jul 2026 15:03(CST)Booking Confirmation
订舱确认书
FROM: COSCO SHIPPING Lines South-China Co., Ltd.
BOOKING REMARK
所有SOC箱现行码头政策是要求case by case向
码头单票申请，码头批复后才能还场
订舱号: COSU9508290536
订舱方: CARGO SERVICES (CHINA) LIMITED SHENZHEN BRANCH
船名/航次: OOCL DENMARK 009W
接货地: Yantian,Shenzhen, Guangdong, China
装港(挂靠码头): 盐田国际集装箱码头YANTIAN ETA: 20 Jul 2026 20:00(CST)
卸港: Felixstowe / Landguard Terminal Port"""


def test_cosco_confirmation_uses_loading_facility_and_issuing_office_for_pdf_and_email(monkeypatch):
    from app.services.shipping_mail import pipeline

    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(data.decode(), 1, False))
    pdf = ('cosco.pdf', COSCO_CONFIRMATION.encode())
    fields = parse_shipping_document(pdf[1], pdf[0])['fields']
    mail = parse_shipping_email(build_email('见附件\n> 码头：旧码头\n> 运输公司：旧公司', [pdf], subject='订舱确认'))
    for source in (fields, mail['fields']):
        assert source['so_number'] == 'COSU9508290536'
        assert source['terminal'] == '盐田国际集装箱码头'
        assert source['table_name'] == '盐田国际集装箱码头SO排期表'
        assert source['port'] == source['from_port'] == '盐田'
        assert source['transport_company'] == 'COSCO SHIPPING Lines'
        assert source['booking_issuer'] == 'COSCO SHIPPING Lines South-China Co., Ltd.'
        assert source['destination_country'] == '英国'
    terminal_trace, = [entry['result'] for entry in mail['rule_trace'] if entry['rule_id'] == 'SHIP-TERM-001']
    assert terminal_trace['terminal'] == fields['terminal']
    update = parse_shipping_email(build_email('运输公司：指定车队\n码头：蛇口集装箱码头', [pdf], subject='订舱确认'))
    assert update['fields']['transport_company'] == '指定车队'
    assert update['fields']['terminal'] == '蛇口集装箱码头'
    changed = parse_shipping_email(build_email('POL: SHEKOU', [pdf], subject='订舱确认'))
    assert changed['fields']['port'] == '蛇口' and not changed['fields']['terminal']
    assert 'terminal_source' not in changed['fields']
    assert any('已忽略附件码头' in warning for warning in changed['warnings'])
    same = ('summary.pdf', b'Booking No.: COSU9508290536\nPOL: YANTIAN')
    same_mail = parse_shipping_email(build_email('见附件', [pdf, same], subject='订舱确认'))
    assert same_mail['fields']['terminal'] == fields['terminal']
    assert same_mail['fields']['terminal_source'] == 'label'
    conflicting = ('conflict.pdf', '订舱号: COSU9508290536\n码头：另一座码头'.encode())
    conflict = parse_shipping_email(build_email('见附件', [pdf, conflicting], subject='订舱确认'))
    assert conflict['fields']['terminal'] == ''
    assert any('不同的码头' in warning for warning in conflict['warnings'])
    other = ('other.pdf', b'Booking Confirmation\nBooking No.: 281773830')
    result = parse_shipping_email(build_email('见附件', [pdf, other], subject='订舱确认'))
    assert result['fields']['so_number'] == '281773830'
    assert result['fields']['terminal'] == ''
    assert 'transport_company' not in result['fields'] and 'booking_issuer' not in result['fields']


def test_cosco_issuer_is_not_an_origin_or_a_substitute_for_an_explicit_carrier():
    text = '订舱确认书\nFrom：COSCO SHIPPING LINES South China Co., Ltd.\n承运人：指定承运人'
    fields = extract_fields(text).fields
    assert fields['transport_company'] == '指定承运人'
    assert fields['from_port'] == fields['port'] == ''
    assert fields['terminal'] == ''
    assert extract_fields(text.split('\n承运人')[0]).fields['transport_company'] == 'COSCO SHIPPING Lines'


@pytest.mark.parametrize('unrelated', [
    '现行码头政策是要求case by case向\n码头单票申请，码头批复后才能还场',
    '订舱号: COSU9508290536\n请查看中远海运集运官网\nVessel: OOCL DENMARK',
    'FROM: COSCO SHIPPING Lines South-China Co., Ltd.',
    'Booking Confirmation\n订舱方: COSCO SHIPPING Lines South-China Co., Ltd.',
    'Booking Confirmation\nFROM: Another forwarder\n卸港(挂靠码头): 盐田国际集装箱码头',
    'Port of Discharge: YICT',
    'Discharge Terminal: YICT',
    '卸货码头: 盐田国际集装箱码头',
    '装港(挂靠码头): \n卸港(挂靠码头): 上海码头',
    '装港(挂靠码头):\n码头政策是要求case by case向',
    '装港(挂靠码头):\nETA: 20 Jul 2026',
    'YICT 码头单票申请，码头批复后才能还场',
])
def test_remarks_discharge_and_company_mentions_are_not_booking_fields(unrelated):
    fields = extract_fields(unrelated).fields
    assert not fields.get('transport_company')
    assert not fields['terminal']
    assert not fields['port'] and not fields['from_port']


def test_named_loading_terminal_precedes_codes_and_policy_text():
    text = '有关 YICT 码头政策的说明\n装货港（挂靠码头）：\n蛇口集装箱码头 SHEKOU ETD: 12:30\n卸港: YICT'
    fields = extract_fields(text).fields
    assert fields['terminal'] == '蛇口集装箱码头'
    assert fields['from_port'] == fields['port'] == '蛇口'


def test_booking_pdf_transport_survives_direct_upload_and_latest_mail_instruction(monkeypatch):
    from app.services.shipping_mail import pipeline

    text = """BOOKING AMENDMENT
Booking No.: 281773830 Print Date: 2026-12-08 03:09 UTC
Booked by Party: CARGO SERVICES (CHINA) LTD SHENZHEN Service Mode: CY/CY
Business Unit: Maersk China Shipping (Shenzhen)
Thank you for placing your booking with Maersk A/S, as Carrier
MVS MAERSK LAVRAS 651E 2026-12-24 2027-01-27"""
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(text=text, pages=1, scanned=False))
    name, data = 'booking-amendment.pdf', b'booking-amendment-with-carrier'
    fields = parse_shipping_document(data, name)['fields']
    assert (fields['so_number'], fields['transport_company']) == ('281773830', 'Maersk A/S')
    for body, expected in [
        ('请查收附件', 'Maersk A/S'),
        ('请查收附件\n> 运输公司：旧车队', 'Maersk A/S'),
        ('请查收附件\n-----Original Message-----\nCarrier: Old Company', 'Maersk A/S'),
        ('请查收附件\nFrom: A\nSent: Today\nTo: B\nSubject: Previous booking\nCarrier: Old Company', 'Maersk A/S'),
        ('请查收附件\n发件人：甲\n发送时间：昨天\n收件人：乙\n主题：上次订舱\n运输公司：旧车队', 'Maersk A/S'),
        ('运输公司：改派车队\n> 运输公司：旧车队', '改派车队'),
        ('Booking No.: 281773830\nCarrier: New Carrier', 'New Carrier'),
    ]:
        result = parse_shipping_email(build_email(body, [(name, data)], subject='Booking amendment'))
        assert result['fields']['transport_company'] == expected


def test_other_booking_cannot_lend_its_carrier_to_the_selected_booking(monkeypatch):
    from app.services.shipping_mail import pipeline

    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(
        text=data.decode(), pages=1, scanned=False,
    ))
    attachments = [('old.pdf', b'Booking No.: 12345678\nCarrier: Old Company'),
                   ('new.pdf', b'Booking No.: 87654321\nBooked by Party: New Party')]
    fields = parse_shipping_email(build_email('See attached', attachments))['fields']
    assert fields['so_number'] == '87654321'
    assert 'transport_company' not in fields
    body = 'Booking No.: 12345678\nCarrier: Old Company'
    result = parse_shipping_email(build_email(body, attachments, subject='Booking amendment'))
    assert 'transport_company' not in result['fields']
    assert any('订舱号不同' in warning for warning in result['warnings'])

    attachments = [
        ('booking.pdf', b'Booking No.: 281773830\nThank you for placing your booking with Maersk A/S, as Carrier'),
        ('no-booking.pdf', b'Carrier: Unrelated Company'),
    ]
    result = parse_shipping_email(build_email(body, attachments, subject='Booking amendment'))
    assert (result['fields']['so_number'], result['fields']['transport_company']) == ('281773830', 'Maersk A/S')
    attachments.append(('different.pdf', b'Booking No.: 281773830\nCarrier: Different Company'))
    result = parse_shipping_email(build_email('See attached', attachments))
    assert 'transport_company' not in result['fields']
    assert any('不同的运输公司' in warning for warning in result['warnings'])


def test_maersk_booking_amendment_scanned_layout():
    text = """BOOKING AMENDMENT
Booking No.: 279188253
From:
Yantian,Guangdong,China
To:
Houston,Texas,United States
Service Contract:
298379137
SI Cut Off(截补料时间):星期一，10月 26,2026 20:30
CY Closing - Latest Return Container Date(截重柜时间-最晚还柜时间):星期二， 10月 27, 2026 17:00
Vessel
Voy No.
MVS
MAERSK SALTORO
643E
2026-10-29
40 DRY
1"""
    fields = extract_fields(text, received_at='2026-10-16').fields
    assert fields['so_number'] == '279188253'
    assert fields['contract_no'] == '298379137'
    assert fields['vessel_name'] == 'MAERSK SALTORO'
    assert fields['voyage_no'] == '643E'
    assert fields['container_type'] == '1*40GP'
    assert fields['from_port'] == '盐田'
    assert fields['destination_country'] == '美国'
    assert fields['si_deadline'] == '2026-10-26T20:30'
    assert fields['cutoff_date'] == '2026-10-27T17:00'


def test_cma_cgm_email_cover_page_does_not_override_p2_p3_pol_pod_and_country():
    padding = ('Terms and conditions notice line for CMA CGM cover page.\n' * 85)
    text = f"""From: no-reply.bkgdesk@cma-cgm.com
To: idun.zheng@fms-logistics.com
Subject: Booking Confirmation SHZ8356199

{padding}
BOOKING CONFIRMATION
Booking Reference: SHZ8356199
Service Contract: YFRMS0000003
Vessel: CMA CGM TANYA
Voyage: 0R10UW1MA
2*40HQ
Terminal: YICT
POL = CNYTN (YANTIAN)
POD = DEHAM (HAMBURG)
SI Cut Off: 2026-07-17 07:00
CY Cut Off: 2026-07-17 16:00
"""
    fields = extract_fields(text, received_at='2026-07-10').fields
    assert fields['so_number'] == 'SHZ8356199'
    assert '@' not in fields['from_port']
    assert '@' not in fields['to_port']
    assert '@' not in fields['destination']
    assert fields['from_port'] == '盐田'
    assert fields['port'] == '盐田'
    assert 'DEHAM' in fields['to_port'] and 'HAMBURG' in fields['to_port']
    assert fields['destination_country'] == '德国'


def test_cma_cgm_port_of_loading_and_discharge_with_email_headers():
    text = """From: no-reply.bkgdesk@cma-cgm.com
To: idun.zheng@fms-logistics.com
CMA CGM
Booking No.: SHZ8356199
Port of Loading:
CNYTN (YANTIAN)
Port of Discharge:
DEHAM (HAMBURG)
CY Cut Off: 2026-07-17 16:00
"""
    fields = extract_fields(text, received_at='2026-07-10').fields
    assert fields['from_port'] == '盐田'
    assert fields['to_port'] == 'DEHAM (HAMBURG)'
    assert fields['destination_country'] == '德国'


def test_chinese_so_fullwidth_colons_no_vessel_slash_or_shipper_contract():
    text = """订舱确认书
S/O No.：HLCUSZX26070901
Contract No.:
Shipper
服务合同号/运价协议号：SC-2026-9988
船名/航次：
EVER GIVEN / 088E
装货港：盐田 YICT
卸货港：HAMBURG 汉堡
客户PO：PO-88210
1*40HQ
截补料时间：2026-07-08 12:00
截关时间：2026-07-09 17:00
"""
    fields = extract_fields(text, received_at='2026-07-01').fields
    assert fields['so_number'] == 'HLCUSZX26070901'
    assert fields['booking_no'] == 'HLCUSZX26070901'
    assert fields['contract_no'] == 'SC-2026-9988'
    assert fields['vessel_name'] == 'EVER GIVEN'
    assert fields['voyage_no'] == '088E'
    assert fields['po_no'] == 'PO-88210'
    assert fields['from_port'] == '盐田'
    assert fields['destination_country'] == '德国'
    assert fields['container_type'] == '1*40HQ'
    assert fields['si_deadline'] == '2026-07-08T12:00'
    assert fields['cutoff_date'] == '2026-07-09T17:00'


def test_gbk_chinese_email_and_legacy_xls_attachment_are_parsed():
    xlwt = pytest.importorskip('xlwt')
    book = xlwt.Workbook(encoding='utf-8')
    sheet = book.add_sheet('Packing')
    for col, title in enumerate(['货号', '品名', '数量', '箱数', 'CBM']):
        sheet.write(0, col, title)
    for col, val in enumerate(['SKU-901', '积木套装', 600, 50, 2.5]):
        sheet.write(1, col, val)
    buf = io.BytesIO()
    book.save(buf)

    msg = EmailMessage()
    msg['Subject'] = '订舱通知 S/O：OOLU26071188'
    msg['From'] = 'ops@forwarder.example'
    msg['To'] = 'shipping@huaxing.example'
    msg['Date'] = 'Thu, 02 Jul 2026 10:00:00 +0800'
    body_gbk = (
        '订仓号：OOLU26071188\n'
        '合同号：CT-2026-0711\n'
        '船名/航次：OOCL HONG KONG / 112E\n'
        '装货港：盐田\n'
        '目的港：HAMBURG\n'
        '1*40HQ\n'
        '截补料时间：2026-07-09 12:00\n'
        '截关时间：2026-07-10 17:00\n'
    ).encode('gb18030')
    msg.set_content(body_gbk, maintype='text', subtype='plain', params={'charset': 'gb2312'})
    msg.add_attachment(buf.getvalue(), maintype='application', subtype='vnd.ms-excel', filename='packing.xls')

    result = parse_shipping_email(bytes(msg), 'gbk-so.eml')
    fields = result['fields']
    assert fields['so_number'] == 'OOLU26071188'
    assert fields['contract_no'] == 'CT-2026-0711'
    assert fields['vessel_name'] == 'OOCL HONG KONG'
    assert fields['voyage_no'] == '112E'
    assert fields['destination_country'] == '德国'
    assert len(result['items']) == 1
    assert result['items'][0]['product_code'] == 'SKU-901'
    assert result['items'][0]['cartons'] == 50.0


def test_zim_and_cma_preserve_email_container_type_codes():
    zim_text = """Shipping Order No.:
FLEXPORT INTERNATIONAL (SHANGHAI)Client / Forwarder:
Vessel Code:COLORADO  18EVessel/Voyage:
Final Destination: CINCINNATI (OH)
Port of Loading : YANTIAN (GD)
FLXFLXCB-1718961Other Reference 2:
Booking details:
1 X HC40
VGM Closing Date: 20/07/2026 06:00
ZIMUSHH32234677/A1 (HC40)"""
    zim_fields = extract_fields(zim_text, received_at='2026-07-10').fields
    assert zim_fields['container_type'] == '1*40HC'
    assert zim_fields['other_reference_2'] == 'FLXFLXCB-1718961'
    assert not zim_fields.get('po_no')
    assert zim_fields['customer'] == 'FLEXPORT INTERNATIONAL (SHANGHAI)'
    assert not zim_fields['brand']

    cma_text = """Booking Confirmation
Shipping Order No.: SHZ8356199
Contract No(SQ/SC): YFRMS0000003
Port Of Loading: CNYTN (YANTIAN)
Port Of Discharge: DEHAM (HAMBURG)
2 x 40'HC
1 x 40'ST
SI Cut-Off Date/Time: 16-Jul-2026 16:00"""
    cma_fields = extract_fields(cma_text, received_at='2026-07-10').fields
    assert cma_fields['container_type'] == '2*40HC, 1*40ST'


