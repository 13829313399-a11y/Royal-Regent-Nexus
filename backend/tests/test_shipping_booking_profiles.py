"""Synthetic versions of the carrier templates. No customer PDFs are required."""
from types import SimpleNamespace

import pytest

from app.services.shipping_loading import _line_from_item
from app.services.shipping_mail import pipeline
from app.services.shipping_mail.documents import DocumentText, _ocr_lines
from app.services.shipping_mail.fields import extract_fields
from app.services.shipping_mail.pipeline import parse_shipping_document, parse_shipping_email
from test_shipping_mail_pipeline import build_email


def test_one_service_contract_does_not_consume_adjacent_port_label():
    raw = """Booking Receipt Notice
From : Ocean Network Express (East Asia) Ltd.
Booking No : ABC00123456
BKG Date : 28Jul26
Bill of Lading #: ONEYABC00123456
Vessel Voyage Dir : SAMPLE SHIP 023E Latest ETA / ETD :
Port of Discharge : NEW YORK, NY Terminal : EXAMPLE
08Aug26 09:00 Service Contract No : ATL0123B26Port Cargo Cut-off :
Doc Cut-off : 07Aug26 17:00
VGM Cut-off : 08Aug26 08:00"""
    rows = raw.replace('08Aug26 09:00 Service Contract No : ATL0123B26Port Cargo Cut-off :',
                       'Port Cargo Cut-off : 08Aug26 09:00 Service Contract No : ATL0123B26')
    for layout in ('', raw, rows):
        fields = extract_fields(raw, layout=layout).fields
        assert fields['contract_no'] == 'ATL0123B26'
        assert fields['destination_country'] == '美国'
        assert fields['booking_no'] == fields['container_so'] == 'ABC00123456'
        assert fields['bill_of_lading'] == 'ONEYABC00123456'
        assert fields['voyage_no'] == '023E'
        assert fields['cutoff_date'] == '2026-08-08T09:00'
        assert fields['si_deadline'] == '2026-08-07T17:00'
        assert fields['vgm_deadline'] == '2026-08-08T08:00'
        assert fields['booking_date'] == '2026-07-28'
    partial = extract_fields(raw, layout=rows.split('BKG Date')[0]).fields
    assert extract_fields(rows, layout=rows.split('BKG Date')[0]).fields['cutoff_date'] == '2026-08-08T09:00'
    for key in ('contract_no', 'destination_country', 'si_deadline', 'vgm_deadline', 'bill_of_lading', 'booking_date'):
        assert partial[key] == fields[key]
    blank = rows.replace('ATL0123B26', '\n08Aug26 09:00')
    assert not extract_fields(blank).fields['contract_no']
    assert not extract_fields(rows.replace('ATL0123B26', '08Aug26 09:00')).fields['contract_no']
    assert extract_fields(raw.replace('Cut-off', 'Cut Off')).fields['contract_no'] == 'ATL0123B26'
    tbd = extract_fields(raw.replace('Booking No : ABC00123456', 'Booking No : TBD')).fields
    assert tbd['bill_of_lading'] == 'ONEYABC00123456' and not tbd.get('so_number') and not tbd.get('container_so')
    assert extract_fields(raw.replace('#: ONEY', '#:\nONEY')).fields['bill_of_lading'] == 'ONEYABC00123456'


def test_cma_customer_note_is_separate_from_carrier_and_po_from_contract(monkeypatch):
    raw = """Booking Confirmation
CMA CGM(CHINA) SHIPPING CO.LTD SHENZHEN BRANCH
Booking No : SHZ0123456
Booking Date: 04-Dec-2026
Shipper/Forwarder: ANOTHER LINE
Port Cut-Off Date/Time: 23-Dec-2026 20:00
SI Cut-Off Date/Time: 23-Dec-2026 16:00
VGM Cut-Off Date/Time: 23-Dec-2026 22:00
FM : JUST PLAY / KENT
POHK-26-12345-001
POHK-26-12345-002
POHK-26-12345-001
SI & VGM : 12/21 (10:00)AM"""
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(raw, 1, False, raw))
    pdf = ('SHZ0123456 royal 26-12345.pdf', b'cma-customer-note')
    for parsed in (parse_shipping_document(pdf[1], pdf[0]),
                   parse_shipping_email(build_email('请查收', [pdf], subject='Booking'))):
        fields = parsed['fields']
        assert fields['brand'] == 'JUST PLAY'
        assert fields['transport_company'] == 'CMA CGM'
        assert not fields.get('shipper') and not fields.get('contract_no')
        assert fields['po_numbers'] == ['POHK-26-12345-001', 'POHK-26-12345-002']
        assert fields['po_no'] == ' / '.join(fields['po_numbers'])
        assert fields['customer_si_vgm_deadline'] == '2026-12-21T10:00'
        assert any('12-21 10:00' in warning for warning in parsed['warnings'])
        assert fields['cutoff_date'] == '2026-12-23T20:00'
        assert fields['si_deadline'] == '2026-12-23T16:00'
        assert fields['vgm_deadline'] == '2026-12-23T22:00'
    assert not extract_fields(raw.replace('JUST PLAY / KENT', 'OTHER / KENT')).fields.get('brand')
    assert extract_fields(raw + '\nBrand: Explicit Brand').fields['brand'] == 'Explicit Brand'
    assert not extract_fields(raw.replace('12/21', '01/01')).fields.get('customer_si_vgm_deadline')
    for heading in ('Service Contract No :', 'S/C No :'):
        blank = raw.replace('POHK-', heading + '\nPOHK-', 1)
        fields = extract_fields(blank).fields
        assert not fields['contract_no'] and not fields['contract_tails']
    assert extract_fields(raw.replace('\n', '\r\n')).fields['po_numbers'] == fields['po_numbers']
    dated = raw.replace('FM :', 'EXAMPLE VESSEL 22-DEC-2026\nFM :')
    assert extract_fields(dated).fields['customer_si_vgm_deadline'] == '2026-12-21T10:00'


def test_vendor_booking_keeps_reference_only_and_never_fills_from_other_ticket(monkeypatch):
    raw = """Vendor Booking Request Ref Number
Powered by Infor Nexus
LSP Reference Number Place of Delivery
SBK0001234567 USLS
Status Carrier Booking Number BL / Waybill #
Accepted TBD
PO # Item Quantity Package Count Weight
10002000123-0581 1500 150 1000 Kilograms
Equipment Type Count
High Cube 40 foot 1"""
    layout = """Shipper Name                         Shipper Address
    EXAMPLE CO., LTD. O/B TEST INC.     10TH FL.
LSP Reference Number     Place of Delivery
    SBK0001234567              USLS
placeofReceipt           Estimated Cargo Ready Date
    CNYTN                      2026-10-30T00:00:00Z
Status          Carrier Booking Number    BL / Waybill #
 Accepted            TBD                      FAKE012345
Method/Mode     Shipment Load Type        Vessel
 Ocean                    CY: FCL
Voyage Number   Incoterm                  Freight Pay Method
                     FCA                      Collect
Dispatch Date    Arrival Date                           Entry Date
 / YANTIAN         / LISLE, ILLINOIS, UNITED STATES       / LISLE"""
    vendor = DocumentText(raw, 4, False, layout.replace('Place of Delivery\n', 'Place of Delivery\n\n'))
    other = DocumentText('Booking No: XX0001234\nPort of Loading: SHEKOU', 1, False)
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: vendor if data == b'vendor-layout' else other)
    pdf = ('PO10002000123_ SBK0001234567.pdf', b'vendor-layout')
    mail = build_email('请查收\n> Booking No: OLD999999', [pdf], subject='SO: SBK0001234567')
    for parsed in (parse_shipping_document(pdf[1], pdf[0]), parse_shipping_email(mail)):
        fields = parsed['fields']
        assert fields['logistics_reference'] == 'SBK0001234567'
        assert not any(entry['result'].get('so_number') for entry in parsed.get('rule_trace', []))
        assert any('物流参考号 SBK0001234567' in w for w in parsed['warnings'])
        assert fields['shipper'] == 'EXAMPLE CO., LTD. O/B TEST INC.'
        assert fields['po_no'] == '10002000123-0581'
        assert (fields['port'], fields['destination_country'], fields['container_type']) == ('盐田', '美国', '1*40HC')
        for field in ('so_number', 'booking_no', 'container_so', 'contract_no', 'brand', 'voyage_no',
                      'transport_company', 'vessel_name', 'cutoff_date', 'si_deadline', 'terminal'):
            assert not fields.get(field)
    separate = parse_shipping_email(build_email('请查收', [pdf, ('other.pdf', b'other-order')], subject='Bookings'))
    assert separate['fields']['so_number'] == 'XX0001234'
    assert len(separate['attachments']) == 2
    assert not any(separate['fields'].get(k) for k in ('logistics_reference', 'po_no', 'shipper', 'container_type'))
    assert any('分票' in w for w in separate['warnings'])
    confirmed = extract_fields(raw, layout=layout.replace('TBD', 'AC00012345')).fields
    assert confirmed['booking_no'] == confirmed['container_so'] == 'AC00012345'
    other_body = 'Booking No: XX0001234'
    other_mail = parse_shipping_email(build_email(other_body, [pdf], subject='Booking'))
    assert other_mail['fields']['so_number'] == 'XX0001234' and not other_mail['fields'].get('po_no')
    wrong = 'Booking No: SBK0001234567\nPort of Loading: YANTIAN\nBrand: OLD BRAND'
    mixed = parse_shipping_email(build_email(wrong, [pdf, ('other.pdf', b'other-order')], subject='Booking'))
    assert mixed['fields']['port'] == '蛇口' and not mixed['fields'].get('brand')
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(raw, 4, False, layout.replace('TBD', 'AC00012345')))
    correct = 'Booking No: AC00012345\n柜 S/O: SBK0001234567'
    accepted = parse_shipping_email(build_email(correct, [('accepted.pdf', b'confirmed-vendor')], subject='Booking'))
    assert accepted['fields']['container_so'] == 'AC00012345'
    traced = parse_shipping_email(build_email('柜 S/O: SBK0001234567', [('accepted.pdf', b'confirmed-vendor')],
                                               subject='Booking No: AC00012345'))
    assert all(entry['result'].get('so_number') != 'SBK0001234567' for entry in traced['rule_trace'])
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: vendor)
    monkeypatch.setattr(pipeline, 'read_xlsx_rows', lambda _: [['Booking No', 'Item', 'Qty'], ['XZ00123', 'ABC123', 12]])
    packing = parse_shipping_email(build_email('', [pdf, ('cargo.xlsx', b'numbered-cargo')], subject='Packing'))
    assert packing['items'][0]['booking_no'] == 'XZ00123'
    assert not packing['fields'].get('po_no') and not packing['fields'].get('shipper')


@pytest.mark.parametrize(('title', 'issuer', 'company'), [
    ('Booking Confirmation Update (1)', 'HAPAG-LLOYD (CHINA) SHIPPING LTD', 'Hapag-Lloyd'),
    ('Booking Confirmation Update (9)', 'HAPAG-LLOYD (CHINA) LTD', 'Hapag-Lloyd'),
    ('BOOKING ACKNOWLEDGEMENT', 'USA CARRIER CODE : OOLU', 'OOCL'),
    ('BOOKING NOTE', 'MEDITERRANEAN SHIPPING COMPANY S.A.', 'MSC'),
    ('Booking Confirmation', 'CMA CGM(CHINA) SHIPPING CO.LTD SHENZHEN BRANCH', 'CMA CGM'),
    ('Booking Receipt Notice', 'From : Ocean Network Express (China) Ltd. - Shenzhen', 'ONE'),
    ('BOOKING CONFIRMATION', 'ZIM INTEGRATED SHIPPING SERVICES\nZIMUSXX00123000', 'ZIM'),
])
def test_issuer_and_form_are_both_required(title, issuer, company):
    sample = f'{title}\n{issuer}\nBooking No.: BC00123\nVessel: OTHER LINE'
    assert extract_fields(sample).fields['transport_company'] == company
    assert extract_fields('运输公司：指定运输行\n' + sample).fields['transport_company'] == '指定运输行'
    assert not extract_fields(f'{title}\nVessel: {company} EXPRESS\nBooking No.: BC00123').fields.get('transport_company')
    assert not extract_fields(issuer).fields.get('transport_company')


def test_distinct_booking_so_and_shipper_are_preserved():
    values = extract_fields("""Booking Number: ABC000100
柜S/0：CT0000007
提单号：BL99888
Shipper : Toy Industries Ltd. Forwarder : Shipping Agent Ltd.
实际工厂：示例工厂
品牌名称：Example Toys""").fields
    assert (values['booking_no'], values['container_so']) == ('ABC000100', 'CT0000007')
    assert values['shipper'] == 'Toy Industries Ltd.'
    assert values['factory_name'] == '示例工厂'
    assert values['brand'] == 'Example Toys'
    assert not extract_fields('Shipper:\nPlace of Receipt : YANTIAN\nBooked by Party: Agent').fields.get('shipper')


def test_one_layout_and_blank_document_deadline_match_in_mail_and_upload(monkeypatch):
    plain = """From : Ocean Network Express (China) Ltd. - Shenzhen
Booking Receipt Notice
Booking No :
SZPGBQ111110
BKG Ref. No : SZPGBQ111109
Bill of Lading # : ONEYSZPGBQ111110
Vessel Voy ag e Di r : ONE EXAMPLE 005E Latest ETA / ETD :
Po rt o f L oadi ng : YANTIAN, GUANGDONG Term in al : YICT
Po rt o f D is ch ar ge : LONG BEACH, CA Term in al : ITS
EQ Type/ Q' ty : 40'DRY HC.-2
VGM Cut-off : 17Dec26 12:00 Full Return CY Cut-off :
CY Acceptance Date (For Dry Box Only): 01Dec26
Service Contract No : SZP2200N26
Doc Cut-off :
Port Cargo Cut-off : 18Dec26 09:00"""
    layout = """Vessel Voyage Dir : ONE EXAMPLE 005E Latest ETA / ETD :
Port of Loading : YANTIAN, GUANGDONG Terminal : YICT
Port of Discharge : LONG BEACH, CA Terminal : ITS
EQ Type/Q'ty : 40'DRY HC.-2
Doc Cut-off : CY Acceptance Date (For Dry Box Only): 01Dec26
Port Cargo Cut-off : 18Dec26 09:00"""
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(plain, 1, False, layout))
    pdf = ('notice.pdf', b'one-layout-pdf')
    solo = parse_shipping_document(pdf[1], pdf[0])['fields']
    mail = parse_shipping_email(build_email('请查收\n> 发货商：旧抬头\n> 品牌：旧品牌', [pdf], subject='订舱'))['fields']
    for fields in (solo, mail, extract_fields(plain).fields):
        assert fields['booking_no'] == fields['container_so'] == 'SZPGBQ111110'
        assert fields['contract_no'] == 'SZP2200N26'
        assert (fields['vessel_name'], fields['voyage_no']) == ('ONE EXAMPLE', '005E')
        assert (fields['port'], fields['destination_country']) == ('盐田', '美国')
        assert fields['transport_company'] == 'ONE'
        assert fields['container_type'] == '2*40HQ'
        assert fields['cutoff_date'] == '2026-12-18T09:00'
        assert not fields.get('si_deadline')
        assert not fields.get('shipper') and not fields.get('brand')


def test_hapag_uses_export_terminal_and_external_voyage():
    fields = extract_fields("""Booking Confirmation Update (3)
HAPAG-LLOYD (CHINA) SHIPPING LTD
Booking Number: 00442211
CNYTN YANTIAN
USLAX LOS ANGELES
MAERSK SAMPLE
DP Voyage: 000900
Voy. No: 003E
Export terminal delivery
YANTIAN INTERNATIONAL CONTAINER
TERMINALS LIMITED
FCL delivery date CNYTN 22-DEC-2026 12:00
VGM cut off CNYTN 21-DEC-2026 09:00""").fields
    assert (fields['vessel_name'], fields['voyage_no']) == ('MAERSK SAMPLE', '003E')
    assert fields['terminal'] == '盐田国际集装箱码头'
    assert fields['cutoff_date'] == '2026-12-22T12:00'


def test_hapag_hong_kong_scan_keeps_adjacent_columns_separate(monkeypatch):
    # Physical row order is left to right. Booking and contract are stacked
    # in the right column alongside the agent and its customer reference.
    cells = [
        (10, 10, 'Booking Confirmation Update (2)'), (800, 10, 'Hapag-Lloyd'),
        (10, 30, 'HAPAG-LLOYD (CHINA) LTD'), (10, 50, 'HONG KONG (AS AGENT)'),
        (10, 80, 'Received from'), (780, 80, 'Booking Number:'),
        (10, 99, 'OTHER PARTY LTD.'), (360, 99, 'Name: Contact'), (781, 99, '00112345'),
        (780, 120, 'Quotation/Contract No.:'), (10, 140, '852, HONG KONG'),
        (360, 140, 'Customer Reference: 1000222333'), (780, 140, '00876543'),
        (10, 170, 'From'), (350, 170, 'To'), (590, 170, 'Vessel'),
        (780, 170, 'Request Booking Date:'), (780, 190, '12-NOV-2026'),
        (591, 190, 'SAMPLE EXPRESS'), (10, 210, 'CNYTN YANTIAN'), (350, 210, 'DEHAM HAMBURG'),
        (590, 210, 'DP Voyage: 123456'), (780, 210, 'Equipment(s):'),
        (590, 230, 'Voy. No: 007W'), (780, 230, '3x45GP'),
        (420, 270, 'Export Terminal Delivery'), (810, 270, 'CNYTN YANTIAN'),
        (10, 290, 'OTHER DEPOT'), (420, 290, 'YANTIAN INTERNATIONAL CONTAINER'),
        (10, 320, 'Shipping instruction closing'), (310, 320, 'CNYTN'), (460, 320, '21-DEC-2026 10:00'),
        (10, 340, 'FCL delivery date'), (310, 340, 'CNYTN'), (460, 340, '22-DEC-2026 12:00'),
    ]
    ocr = SimpleNamespace(txts=[t for _, _, t in cells],
                          boxes=[[(x, y), (x + 80, y), (x + 80, y + 10), (x, y + 10)] for x, y, _ in cells])
    lines = _ocr_lines(ocr)
    assert sorted(lines) == sorted(ocr.txts)
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText('', 3, True))
    monkeypatch.setattr(pipeline, 'read_pdf_ocr_text', lambda _: DocumentText('\n'.join(lines), 3, False))
    pdf = ('update-scan.pdf', b'hapag-hk-scan')
    for result in (parse_shipping_document(pdf[1], pdf[0]),
                   parse_shipping_email(build_email('请查收', [pdf], subject='Booking Confirmation Update'))):
        f = result['fields']
        assert f['transport_company'] == 'Hapag-Lloyd'
        assert f['booking_no'] == f['container_so'] == '00112345'
        assert f['contract_no'] == '00876543' and f['contract_tails'] == ['6543']
        assert (f['vessel_name'], f['voyage_no']) == ('SAMPLE EXPRESS', '007W')
        assert f['terminal'] == '盐田国际集装箱码头' and f['destination_country'] == '德国'
        assert f['container_type'] == '3*45GP'
        assert f['si_deadline'] == '2026-12-21T10:00' and f['cutoff_date'] == '2026-12-22T12:00'
        assert not f.get('shipper')
    assigned = parse_shipping_email(build_email('运输公司：本次指定', [pdf], subject='订舱'))
    assert assigned['fields']['transport_company'] == '本次指定'


@pytest.mark.parametrize(('label', 'key'), [
    ('Booking Number:', 'booking_no'),
    ('Quotation/Contract No.:', 'contract_no'),
    ('Quotation / Contract No.:', 'contract_no'),
    ('Quotation/Contract No :', 'contract_no'),
    ('Quotation / Contract No. :', 'contract_no'),
])
@pytest.mark.parametrize('has_value', [False, True])
def test_hapag_identifier_never_borrows_adjacent_reference(label, key, has_value):
    cells = [
        (10, 10, 'Booking Confirmation Update (2)'), (10, 28, 'HAPAG-LLOYD (CHINA) LTD'),
        (360, 80, 'Customer Reference:'), (780, 80, label), (250, 85, ' '), (360, 99, '1000222333'),
    ]
    if has_value:
        cells.append((781, 99, '00876543'))
    cells.append((780, 120, 'Request Booking Date:'))
    ocr = SimpleNamespace(txts=[t for _, _, t in cells],
                          boxes=[[(x, y), (x + 80, y), (x + 80, y + 10), (x, y + 10)] for x, y, _ in cells])
    f = extract_fields('\n'.join(_ocr_lines(ocr))).fields
    assert f[key] == ('00876543' if has_value else '')


def test_hapag_no_carrier_from_contact_or_contract_and_times_from_other_cells():
    contact = 'Booking Confirmation\nHL Booking Contact:\nHAPAG-LLOYD (CHINA) LTD\nBooking Number: 12345678'
    assert not extract_fields(contact).fields.get('transport_company')
    scan = """Booking Confirmation Update (1)
Hapag-Lloyd
HAPAG-LLOYD (CHINA) LTD
Booking Number: 11223344
Quotation/Contract No.:
Customer Reference: 1000222333
Shipping instruction closing
CNYTN
FCL delivery date
CNYTN
VGM cut off
CNYTN
22-DEC-2026 10:00"""
    fields = extract_fields(scan).fields
    assert fields['transport_company'] == 'Hapag-Lloyd'
    assert not any(fields.get(k) for k in ('contract_no', 'si_deadline', 'cutoff_date'))


def test_mixed_maersk_containers_and_ocr_annotation(monkeypatch):
    sample = """BOOKING AMENDMENT
Booking No.: 123450001
Named Account Customer: Commodity Description: Products
Thank you for placing your booking with Maersk A/S, as Carrier
SI:Oct 23(1000)
1 20 DRY 8 6 123.0 KGS
3 40 DRY 9 6 456.0 KGS
MVS GREEN OCEAN 007W 2026-10-29 2026-12-02
SI Cut Off(截补料时间):星期一，10月 26,2026 20:30"""
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(sample, 1, False))
    result = parse_shipping_document(b'maersk-test', 'amendment.pdf')
    fields = result['fields']
    assert fields['container_type'] == '1*20GP, 3*40HQ'
    assert not fields['customer'] and not fields['brand']
    assert fields['maersk_etd'] == '2026-10-29'
    assert fields['si_deadline'] == '2026-10-26T20:30'
    assert any('批注' in warning for warning in result['warnings'])


def test_msc_rows_do_not_take_vgm_or_gate_opening():
    fields = extract_fields("""MEDITERRANEAN SHIPPING COMPANY S.A.
BOOKING NOTE
40' DRY VAN 40' HIGH CUBE
1 3""", layout="""发货人: Example LTD PROFORMA ETA:10-Jul-2026
交重开舱时间: 03-Jul-2026 00:00 hr
交重截数时间: 09-Jul-2026 12:00 hr
提单补料 (Shipping Instruction) 截数时间 : 08-Jul-2026 00:00 hr""").fields
    assert fields['shipper'] == 'Example LTD'
    assert fields['container_type'] == '1*40GP, 3*40HQ'
    assert fields['cutoff_date'] == '2026-07-09T12:00'
    assert fields['si_deadline'] == '2026-07-08T00:00'


def test_zim_complete_grid_required_and_forwarder_is_not_a_brand(monkeypatch):
    raw = """[USCVG]-ZIMUSHH12345678Shipping Order No.:
AGENCY LIMITEDClient / Forwarder:
BOOKING CONFIRMATION
Vessel Code:BLUE SEA  18EVessel/Voyage:
Final Destination: CINCINNATI (OH)
ZIMUSHH12345678/A1 (HC40)
VGM Closing Date: 20/07/2026 06:00
https://www.zim.com/help/booking-confirmation-clauses"""
    grid = """ZIMUSHH12345678/A1 (HC40)
19/07/2026 18:00
15/07/2026 00:01 21/07/2026 12:00
21/07/2026 14:00
VGM Closing Date: 20/07/2026 06:00"""
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(raw, 1, False, grid))
    fields = parse_shipping_document(b'zim-template-test', 'SO#ZIMUSHH12345678-REF-4000000-40HC.pdf')['fields']
    assert fields['transport_company'] == 'ZIM'
    assert fields['destination_country'] == '美国'
    assert fields['cutoff_date'] == '2026-07-21T12:00'
    assert fields['si_deadline'] == '2026-07-19T18:00'
    assert not fields.get('contract_no') and not fields.get('brand') and not fields.get('shipper')
    assert not extract_fields(raw, layout=grid.replace('21/07/2026 14:00', '')).fields['cutoff_date']


def test_no_mixing_across_booking_attachments(monkeypatch):
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(data.decode(), 1, False))
    old = ('old-doc.pdf', b'Booking Number: OLD12345\nShipper: Old Company\nBrand: OLD\nContract No: CT12345\nVessel: GREEN SHIP')
    new = ('new-doc.pdf', b'Booking Number: NEW12345')
    result = parse_shipping_email(build_email('见附件', [old, new], subject='通知'))
    assert result['fields']['so_number'] == 'NEW12345'
    assert not any(result['fields'].get(key) for key in ('shipper', 'brand', 'contract_no', 'vessel_name'))
    assert any('多个订舱号' in warning for warning in result['warnings'])


def test_delivery_order_warehouse_is_not_factory_and_contracts_stay_per_line(monkeypatch):
    text = """Customer Simba Dickie Toys HK Ltd.
Delivery order No.送货单号 DO00-9999
Factory Name Factory ABC Port of Destination:
Delivery Date: 12 December 2026
Factory Name：收货仓库
入仓"""
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(text, 1, False))
    monkeypatch.setattr(pipeline, 'read_pdf_tables', lambda _: [])
    monkeypatch.setattr(pipeline, '_delivery_order_items', lambda *a, **kw: [{'contract_no': 'A1'}, {'contract_no': 'A2'}])
    doc = parse_shipping_document(b'delivery-order-test', 'DO00-9999.pdf')
    fields = doc['fields']
    assert fields['shipper'] == 'Factory ABC' and fields['terminal'] == '收货仓库'
    assert fields['delivery_date'] == '2026-12-12' and fields['brand'] == 'SIMBA'
    assert not fields['contract_no'] and not fields.get('transport_company')
    assert [line['contract_no'] for line in doc['items']] == ['A1', 'A2']
    msg = build_email('Contract No: CTA1111', [('DO00-9999.pdf', b'delivery-order-test')], subject='入仓通知')
    assert not parse_shipping_email(msg)['fields']['contract_no']
    edited = {**fields, 'contract_no': 'CTA1111'}
    assert [_line_from_item(row, edited)['contract'] for row in doc['items']] == ['A1', 'A2']


def test_foreign_booking_and_quote_cannot_supply_po_country_or_date(monkeypatch):
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(data.decode(), 1, False))
    doc = ('new-iso.pdf', b'Booking Number: NEW22345\nDestination Country: Germany\nCY Cut Off: 12/18/2026 08:00')
    old = 'Booking No.: OLD12345\nPO No: OLD11111\nDestination Country: USA\nCY Cut Off: 10/08/2026 12:00'
    undated = ('no-number.pdf', b'CY Cut Off: 12/25/2026 08:00')
    for body in (old, '最新资料\n-----Original Message-----\n' + old):
        fields = parse_shipping_email(build_email(body, [doc, undated], subject='通知'))['fields']
        assert fields['so_number'] == 'NEW22345' and fields['destination_country'] == '德国'
        assert fields['cutoff_date'] == '2026-12-18T08:00'
        assert not fields.get('po_no') and not fields['planned_ship_date'].startswith('2026-10')
    reply = 'Booking No.: NEW22345\n-----Original Message-----\n' + old
    assert not parse_shipping_email(build_email(reply, subject='通知'))['fields'].get('destination_country')


def test_separate_numbered_orders_cannot_contribute_each_others_cargo(monkeypatch):
    attachments = {
        'order.pdf': ('delivery_order', 'DO0001'),
        'next.pdf': ('delivery_order', 'DO0002'),
        'booking.pdf': ('booking', 'BN0001'),
        'mixed.xlsx': ('packing_list', ''),
    }

    def parse(name, data, **kw):
        kind, number = attachments[name]
        fields = {'so_number': number}
        if kind == 'delivery_order':
            fields.update(booking_format='Delivery Order', shipment_mode='warehouse', contract_no=number + 'CT')
        rows = [{'booking_no': number}] if kind == 'delivery_order' else []
        if kind == 'packing_list':
            rows = [{'booking_no': 'BN0001'}, {'booking_no': 'OTHER'}]
        return {'kind': kind, 'fields': fields, 'items': rows, 'warnings': []}

    monkeypatch.setattr(pipeline, '_parse_attachment', parse)
    pdfs = [(name, b'part') for name in attachments]
    two = parse_shipping_email(build_email('请查收', pdfs[:2], subject='送仓'))
    assert two['fields']['shipment_mode'] == 'warehouse'
    assert two['fields']['contract_no'] == 'DO0002CT' and two['items'] == [{'booking_no': 'DO0002'}]
    mixed = parse_shipping_email(build_email('请查收', pdfs, subject='送仓'))
    assert mixed['fields']['so_number'] == 'BN0001' and not mixed['fields'].get('contract_no')
    assert mixed['items'] == [{'booking_no': 'BN0001'}]


@pytest.mark.parametrize('heading', [
    'BOOKING AMENDMENT\nThank you for placing your booking with Maersk A/S, as Carrier',
    'Booking Notice\nThank you for booking with HMM, please check',
    'Booking Confirmation\nFROM: COSCO SHIPPING Lines South-China Co., Ltd.',
])
def test_missing_cargo_time_cannot_take_vgm_or_si(heading):
    body = heading + '\nBooking No. AA13243\nVGM Cut Off: 2026-12-10 10:30\nCY Cut Off:\nSI Cut Off: 2026-12-11 17:00'
    assert not extract_fields(body).fields['cutoff_date']
    assert extract_fields(body + '\nCY Cut Off: 2026-12-12 19:00').fields['cutoff_date'] == '2026-12-12T19:00'


def test_customer_cannot_override_explicit_brand_or_blank_label(monkeypatch):
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(data.decode(), 1, False))
    doc = ('branded.pdf', b'Booking Number\nNEW12000\nB/L No: BL111111\nS/O No.: SO00222\nBrand: MATTEL')
    fields = parse_shipping_email(build_email('Customer: Shipping Agent Ltd.', [doc], subject='更新'))['fields']
    assert (fields['booking_no'], fields['container_so'], fields['brand']) == ('NEW12000', 'SO00222', 'MATTEL')
    assert not extract_fields('Brand:\nPort of Discharge: Hamburg').fields['brand']
