"""Synthetic booking forms. The PDF filename does not supply the carrier or the order."""
import pytest

from app.services.shipping_mail import pipeline
from app.services.shipping_mail.booking_profiles import booking_layout_pages
from app.services.shipping_mail.documents import DocumentText
from app.services.shipping_mail.fields import extract_fields
from test_shipping_mail_pipeline import build_email


YANG = """Shipping Order
阳明深圳
S/O.NO. W123456789012
Shipper: SAMPLE CO LTD
Vessel/Voyage(大船*): ONE TEST - 003E
Port Of Loading: CNYTN
Final Discharge Port: USTIW
截关日: 2026.08.25 17:00
VSL VGM Date(大船VGM截数日):
2026.08.19 00:00 2026.08.25 18:00 2026.08.25 11:00 2026.08.25 12:00
Size(*) Quantity(*) SOC
40DC 2
Remark SPC2: TARGET STORE
还重柜点 YICT
ContraceNo./CaseID:
MILK RUN
Carrier SO#"""

WAN = """萬海航運指定代理
SCAC CODE : WHLC
出口碼頭 提柜地點 Book No 001ABC9876
CNSKU *
托運人 JAKKS PACIFIC (HONG KONG) LIMITED
航名/航次 ONE FUTURE/ 032E CLOSE DATE 20261102 12:00
POD LOS ANGELES, CA Bill No.
S/I CUTOFF DATE 20261102 10:00
VGM CUT OFF DATE 20261102 14:00
使用鹽田國際碼頭"""

GREEN = """BOOKING
CONFIRMATION
CARRIER(承运人): EVERGREEN LINE
BOOKING NUMBER(订舱号码): 001234567899 APPLICATION NO.:999888888
VESSEL/VOYAGE(船名/航次): EVER TEST 0001-003W
SHIPPER (发货人) :EXAMPLE LTD
PORT OF LOADING(装货港): YANTIAN, CHINA
PORT OF DISCHARGE(卸货港): HAMBURG,GERMANY
重箱返还处 :盐田国际集装箱码头有限公司
协约号 :AB223344
2 /40' HI-CUBE
截关时间 :2026/11/21 09:00 AM
提单补料截止时间 :2026/11/19 12:00 PM
VGM CUT OFF via EDI/WEB/APP :2026/11/21 17:00"""


def test_yang_ming_cargo_appendix_only_matches_own_order(monkeypatch):
    tables = [
        [['ContraceNo./CaseID:\n000123']],
        [['3PL SO#', 'Cust PO\nNbr', 'Carrier SO#'],
         ['SBK1', '01-1', 'W123456789012'], ['SBK1', '01-1', 'W123456789012'],
         ['SBK2', '02-\n1', 'W12345678\n9012'], ['SBK2', '03-1', 'W123456789012'],
         ['SBK3', '04-1', 'W987654321098']],
    ]
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(YANG, 2, False, YANG))
    monkeypatch.setattr(pipeline, 'read_pdf_tables', lambda _: tables)
    pdf = ('generic.pdf', b'carrier-with-truck-appendix')
    for result in (pipeline.parse_shipping_document(pdf[1], pdf[0]),
                   pipeline.parse_shipping_email(build_email('请查收', [pdf], subject='Booking'))):
        f = result['fields']
        assert (f['transport_company'], f['container_so'], f['contract_no']) == ('Yang Ming', 'W123456789012', '000123')
        assert (f['vessel_name'], f['voyage_no'], f['brand']) == ('ONE TEST', '003E', 'TARGET STORE')
        assert (f['container_type'], f['destination_country'], f['shipper']) == ('2*40GP', '美国', 'SAMPLE CO LTD')
        assert f['po_numbers'] == ['01-1', '02-1', '03-1']
        assert f['logistics_references'] == ['SBK1', 'SBK2']
        assert not f.get('si_deadline')
        assert f['vgm_deadline'] == '2026-08-25T12:00'
        assert f['cutoff_date'] == '2026-08-25T17:00'
        assert not result['items']


def test_yang_missing_case_id_or_clock_does_not_shift():
    result = extract_fields(YANG.replace('2026.08.25 11:00 ', ''), tables=[
        [['ContraceNo./CaseID:\n123456'], ['ContraceNo./CaseID:\n123457']],
    ])
    assert not result.fields.get('contract_no')
    assert not result.fields.get('vgm_deadline')
    assert any('合同号' in note for note in result.warnings)


@pytest.mark.parametrize('source,suffix', [
    (WAN, 'Book No 001ABC9877'), (YANG, 'S/O.NO. W876543210'),
    (GREEN, 'BOOKING NUMBER(订舱号码): 001234567898'),
])
def test_later_page_of_another_booking_does_not_mix(source, suffix):
    result = extract_fields(source + '\n' + suffix, layout=source)
    assert result.fields['ambiguous_booking']
    for key in ('booking_no', 'brand', 'contract_no', 'container_type', 'vessel_name'):
        assert not result.fields.get(key)


@pytest.mark.parametrize('source', [
    YANG, WAN, GREEN,
    'BOOKING CONFIRMATION\nZIM INTEGRATED SHIPPING SERVICES\n[USSAV]-ZIMUSHH12345678Shipping Order No.:',
    'MEDITERRANEAN SHIPPING COMPANY S.A.\nBOOKING NOTE\n123AB123456789X',
    'Booking Confirmation\nCMA CGM (CHINA) SHIPPING CO. LTD\nShipping Order No.: SHZ1234567',
])
def test_different_issuers_in_same_document_do_not_share_fields(source):
    other = 'BOOKING AMENDMENT\nBooking No.: 777666555\nbooking with Maersk A/S as Carrier\nContract: AB45678'
    for first, second in ((source, other), (other, source)):
        f = extract_fields(first + '\n' + second, layout=first).fields
        assert f['ambiguous_booking']
        for key in ('so_number', 'container_so', 'transport_company', 'contract_no', 'brand', 'cutoff_date'):
            assert not f.get(key)


def test_whlc_only_reads_equipment_in_aligned_columns():
    table = [['開倉日期', "20'", "40'", "45'", "HQ'", 'TYPE'], ['20261028', '1', '', '', '2', 'SD']]
    result = extract_fields(WAN, tables=[table])
    f = result.fields
    assert (f['transport_company'], f['so_number'], f['container_so']) == ('WAN HAI', '001ABC9876', '001ABC9876')
    assert (f['port'], f['container_type'], f['brand']) == ('蛇口', '1*20GP, 2*40HQ', 'JAKKS PACIFIC')
    assert f['vessel_name'] == 'ONE FUTURE'
    assert any('盐田' in note for note in result.warnings)
    assert not extract_fields(WAN).fields.get('container_type')
    assert not extract_fields(WAN.replace('托運人', '聯絡人')).fields.get('brand')


def test_evergreen_leading_zero_and_midday():
    for sep in (' ', '/', ' / ', '／'):
        pair = f'EVER EON{sep}0841-004W'
        for body in (GREEN.replace('EVER TEST 0001-003W', pair), f'Booking No.: 0012345678\nVessel/Voyage: {pair}'):
            sailing = extract_fields(body).fields
            assert (sailing['vessel_name'], sailing['voyage_no']) == ('EVER EON', '0841-004W')
    f = extract_fields(GREEN).fields
    assert (f['transport_company'], f['so_number'], f['voyage_no']) == ('EVERGREEN LINE', '001234567899', '0001-003W')
    assert (f['contract_no'], f['container_type'], f['shipper']) == ('AB223344', '2*40HQ', 'EXAMPLE LTD')
    assert f['cutoff_date'] == '2026-11-21T09:00'
    assert f['si_deadline'] == '2026-11-19T12:00'
    assert f['vgm_deadline'] == '2026-11-21T17:00'
    assert not f.get('brand')


def test_msc_single_detail_does_not_replace_cover_totals():
    base = """BOOKING NOTE
MEDITERRANEAN SHIPPING COMPANY S.A.
123AB123456789X
MSC TEST / 034W"""
    layout = r"""01/23: 20' DRY VAN (DE-FGH)
6+5: BREMERHAVEN;GERMANY
789: Budapest;HUNGARY / SubLocation
*+,: SHIPPER LTD PROFORMA ETA:10-Jun-2026
BOS(QR: 03-Jun-2026 03:00 hr
BOP2QR: 09-Jun-2026 16:00 hr
(Shipping Instruction) P2QR : 08-Jun-2026 01:00 hr
Service Contract no.\VIP Code: 11-12345-ST"""
    f = extract_fields(base, layout=layout).fields
    assert f['container_type'] == '20GP'
    assert (f['destination_country'], f['to_port'], f['shipper']) == ('匈牙利', 'BREMERHAVEN', 'SHIPPER LTD')
    assert f['contract_no'] == '11-12345-ST'
    assert (f['cutoff_date'], f['si_deadline']) == ('2026-06-09T16:00', '2026-06-08T01:00')
    totals = extract_fields(base + "\n40' DRY VAN 40' HIGH CUBE\n1 4", layout=layout).fields
    assert totals['container_type'] == '1*40GP, 4*40HQ'


def test_oocl_other_vessel_and_no_oolu():
    text = """BOOKING ACKNOWLEDGEMENT
BOOKING NO: 0012345678
INTENDED VESSEL/VOYAGE: EVER TEST 0002-001W
INTENDED FCL CONTAINER DELIVERY CUT-OFF: 08 Dec 2026 12:00
INTENDED VGM CUT-OFF: 08 Dec 2026 13:00
我的OOCL中心"""
    f = extract_fields(text).fields
    assert (f['transport_company'], f['voyage_no'], f['vgm_deadline']) == ('OOCL', '0002-001W', '2026-12-08T13:00')
    assert not extract_fields(text.replace('我的OOCL中心', '')).fields.get('booking_format')


@pytest.mark.parametrize('source,brand', [
    ('BOOKING CONFIRMATION\nbooking with Maersk A/S as Carrier\nPrice Owner: AMAZON.COM SERVICES LLC', 'AMAZON'),
    ('Thank you for booking with HMM.\nN/Cust : SMYTHS TOYS', 'SMYTHS TOYS'),
    ('BOOKING CONFIRMATION\nZIM INTEGRATED SHIPPING SERVICES\nShipping Order No.: [USSAV]-ZIMUSHH12345678\n'
     'Consignee: AMAZON.COM SERVICES LLC', 'AMAZON'),
])
def test_brand_requires_printed_role_and_honours_explicit_brand(source, brand):
    f = extract_fields(source).fields
    if 'ZIM' in source:
        assert f['so_number'] == 'ZIMUSHH12345678'
    assert f['brand'] == brand
    assert extract_fields(source + '\nBrand: OTHER').fields['brand'] == 'OTHER'
    assert not extract_fields('Vessel: ' + brand).fields.get('brand')


PANDA = """Booking Confirmation 盐田订舱确认单
Booking No / 订舱号 (打单用) SZVVOAB123456
Panda MBL / 提单号 PELSZVVOAB123456
Shipper / 托运人
Frist Load Vessel / 头程船 LOCAL FEEDER / 00001
First Load Vessel CY Open /开仓时间 2026-11-01 10:00
First Load Vessel CY Closing /截重时间 2026-11-11 12:00
First Load Vessel VGM Closing /截VGM时间 2026-11-11 11:00
First Load Vessel SI Closing /截补料时间 2026-11-09 17:00
First Load Vessel CV Closing /截放行时间 2026-11-11 17:00
First Load Vessel ETD date / 预计船开日期 2026-11-12 00:00
Main Line Vessel & Voyage / 班轮& 航次 EXAMPLE MAIN / 003E
Port of Loading ETD date / 班轮预计船开日期 2026-11-18 00:00
Place of Receipt / 收货地 CNYTN
Port of Loading / 装货港 CNNSA
Port of Discharge / 卸货港 RUVVO
Final Destination / 目的地 RUVVO
Container Details / 货柜详情
1 X 40HC COC
代理：示例代理公司"""


def test_panda_keeps_booking_bill_feeder_and_main_line_separate(monkeypatch):
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(PANDA, 1, False, PANDA))
    pdf = ('PELSZVVOAB123456.pdf', b'panda-form-test')
    for result in (pipeline.parse_shipping_document(pdf[1], pdf[0]),
                   pipeline.parse_shipping_email(build_email('请查收', [pdf], subject='Booking'))):
        f = result['fields']
        assert f['transport_company'] == 'PANDA EXPRESS LINE'
        assert f['booking_no'] == f['container_so'] == f['so_number'] == 'SZVVOAB123456'
        assert f['bill_of_lading'] == 'PELSZVVOAB123456'
        assert (f['port'], f['from_port'], f['terminal']) == ('盐田', '盐田', '盐田码头')
        assert (f['loading_port'], f['place_of_receipt']) == ('CNNSA', 'CNYTN')
        assert (f['vessel_name'], f['voyage_no']) == ('EXAMPLE MAIN', '003E')
        assert (f['feeder_vessel_name'], f['feeder_voyage_no']) == ('LOCAL FEEDER', '00001')
        assert (f['to_port'], f['destination_country'], f['container_type']) == ('RUVVO', '俄罗斯', '1*40HC')
        assert (f['feeder_etd'], f['main_line_etd']) == ('2026-11-12T00:00', '2026-11-18T00:00')
        assert f['cutoff_date'] == '2026-11-11T12:00'
        assert f['vgm_deadline'] == '2026-11-11T11:00'
        assert f['si_deadline'] == '2026-11-09T17:00'
        assert f['release_deadline'] == '2026-11-11T17:00'
        assert not any(f.get(k) for k in ('contract_no', 'shipper', 'brand', 'ship_date'))


def test_panda_empty_cells_never_take_adjacent_values():
    text = PANDA.replace(' SZVVOAB123456', '').replace(' EXAMPLE MAIN / 003E', '').replace('2026-11-11 12:00', '')
    f = extract_fields(text).fields
    assert f['bill_of_lading'] and f['feeder_vessel_name'] and f['release_deadline']
    assert not any(f.get(k) for k in ('booking_no', 'container_so', 'so_number', 'vessel_name', 'cutoff_date'))
    assert extract_fields(PANDA.replace('托运人\n', '托运人 EXAMPLE LTD\n')).fields['shipper'] == 'EXAMPLE LTD'
    assert not extract_fields('Panda MBL / 提单号 PEL123456').fields.get('transport_company')


@pytest.mark.parametrize('other', [GREEN, WAN, YANG, 'Booking No: ZZ9876543'])
def test_panda_detects_other_booking_on_later_page(other):
    for first, second in ((PANDA, other), (other, PANDA)):
        f = extract_fields(first + '\n' + second, layout=first).fields
        assert f['ambiguous_booking']
        assert not f.get('so_number') and not f.get('contract_no')


def test_evergreen_second_page_contract_and_manifest_are_independent():
    header = GREEN.replace('协约号 :AB223344', 'B/L NO. 08888888').replace(
        '提单补料截止时间 :2026/11/19 12:00 PM', '舱单截止时间 :2026/11/19 15:00 PM')
    layout = header + '\nITEMP.O. NO.: 0012345PO TYPE: 0040\n协约号 :SC0001\nFF :FF OTHER2222'
    assert booking_layout_pages(header) >= 2
    f = extract_fields(header, layout=layout).fields
    assert (f['po_no'], f['contract_no']) == ('0012345', 'SC0001')
    assert f['manifest_deadline'] == '2026-11-19T15:00'
    assert not f['si_deadline']
    assert not extract_fields(header, layout=layout + '\n协约号 :SC0002').fields.get('contract_no')


def test_one_mixed_equipment_and_booking_reference():
    text = """Booking Receipt Notice
From : Ocean Network Express (China) Ltd.
Booking No : SZPAB123456
BKG Ref. No : 0011122233 BKG Date : 26Nov26
EQ Type/Q'ty : 40'DRY HC.-1, 45'DRY HC.-2 (Block Stowage : 6 ) MOT: GD999
Port Cargo Cut-off : 22Dec26 09:00 Service Contract No : GCM000123"""
    for source in (text, text.replace(', 45', ',\n45')):
        f = extract_fields(source).fields
        assert (f['container_type'], f['booking_reference']) == ('1*40HQ, 2*45HQ', '0011122233')
        assert f['so_number'] == 'SZPAB123456'


def test_hapag_amz_reference_and_bl_are_not_brand_or_contract():
    text = """Booking Confirmation
HAPAG-LLOYD (CHINA) SHIPPING LTD
Customer Reference:AMZ-000000012345 Booking Number:12345678
Quotation/Contract No.:
T1234567
To:
 USBAL BALTIMORE,
MD
VGM cut off CNYTN 25-DEC-2026 13:00
BL/SWB (No)s.:
HLCU123456XYZ"""
    result = extract_fields(text + '\n' + text)
    f = result.fields
    assert f['customer_reference'] == 'AMZ-000000012345'
    assert (f['bill_of_lading'], f['contract_no']) == ('HLCU123456XYZ', 'T1234567')
    assert (f['to_port'], f['destination_country']) == ('USBAL BALTIMORE', '美国')
    assert not f.get('brand')
    assert any('客户参考号' in note for note in result.warnings)


def test_maersk_late_closing_keeps_original_dates_and_warns():
    source = """BOOKING AMENDMENT
Booking No.: 123450001
Thank you for placing your booking with Maersk A/S, as Carrier
Price Owner: AMAZON COM SERVICES INC
MVS GREEN OCEAN 007W 2026-12-21 2027-01-30
CY Closing - Latest Return Container Date(截重柜时间-最晚还柜时间):Monday, Jan 04, 2027 17:00
SI Cut Off(截补料时间):Monday, Jan 04, 2027 03:45"""
    r = extract_fields(source)
    assert r.fields['maersk_etd'] == '2026-12-21'
    assert r.fields['cutoff_date'] == '2027-01-04T17:00'
    assert r.fields['si_deadline'] == '2027-01-04T03:45'
    assert r.fields['brand'] == 'AMAZON'
    assert any('晚于' in note for note in r.warnings)
    normal = extract_fields(source.replace('2026-12-21', '2027-01-05'))
    assert not any('晚于' in note for note in normal.warnings)


@pytest.mark.parametrize('other', [PANDA, GREEN, 'Booking Confirmation\nHAPAG-LLOYD (CHINA) SHIPPING LTD\n'
                                  'Booking Number: 87654321\nQuotation/Contract No.:\nAB001234'])
def test_raw_maersk_text_runs_cannot_leak_contract_into_combined_pdf(other):
    raw = ('BOOKING AMENDMENT\nB\nooking No\n.:\n721123456\nService Contract: 300123456\n'
           'Thank you for placing your booking with Maersk A/S, as Carrier')
    assert extract_fields(raw).fields['so_number'] == '721123456'
    for first, second in ((other, raw), (raw, other)):
        f = extract_fields(first + '\n' + second, layout=first).fields
        assert f['ambiguous_booking']
        assert not f.get('contract_no') and not f.get('so_number')


def test_msc_shipment_id_is_not_a_po_and_edi_cutoff_is_separate():
    raw = """MEDITERRANEAN SHIPPING COMPANY S.A.
BOOKING NOTE
123AA12345678S1
Ref.:
1234567890
Shipper Ref. : Shipment ID"""
    layout = """交重截数时间: 09-Jul-2026 12:00 hr
载货集装箱重量验证 VGM (Verified Gross Mass) 截止时间
1)通过电子方式提交的截止时间: 09-Jul-2026 10:00
Shipper Ref. : Shipment ID 1234567890 Requested by : Response"""
    f = extract_fields(raw, layout=layout).fields
    assert f['shipment_id'] == '1234567890'
    assert not f.get('po_no')
    assert f['vgm_deadline'] == '2026-07-09T10:00'
    assert f['cutoff_date'] == '2026-07-09T12:00'
    assert not extract_fields(raw).fields.get('shipment_id')
    assert extract_fields(raw + '\nPO #: PO-11111', layout=layout).fields['po_no'] == 'PO-11111'
    runs = raw.replace('1234567890', 'PONO123456\nPONO123456 ')
    rendered = layout.replace('1234567890', 'PONO123456')
    assert not extract_fields(runs, layout=rendered).fields.get('po_no')
    corrected = extract_fields(runs + '\nPO Number: 009999', layout=rendered).fields
    assert (corrected['shipment_id'], corrected['po_no']) == ('PONO123456', '009999')


def test_zim_ocean_discharge_and_inland_destination_do_not_share_a_field():
    text = """BOOKING CONFIRMATION
ZIM INTEGRATED SHIPPING SERVICES
Shipping Order No.: [USCVG]-ZIMUSHH12345678
Other Reference 2: SAMPLE-01234
Port of Discharge: LOS ANGELES (CA)
Final Destination: CINCINNATI (OH)"""
    f = extract_fields(text).fields
    assert (f['to_port'], f['destination']) == ('LOS ANGELES (CA)', 'CINCINNATI (OH)')
    assert f['other_reference_2'] == 'SAMPLE-01234'
    assert not f.get('po_no')
    f = extract_fields(text + '\nPO Number: 0012345').fields
    assert f['other_reference_2'] == 'SAMPLE-01234' and f['po_no'] == '0012345'


@pytest.mark.parametrize('line', ['Other Reference 2: PONO123456', 'PONO123456 Other Reference 2:',
                                  'Shipper Ref. : Shipment ID PONO123456'])
def test_reference_containing_po_prefix_cannot_steal_a_real_purchase_order(line):
    assert not extract_fields(line).fields.get('po_no')
    assert extract_fields(line + '\nPO Number: 009999').fields['po_no'] == '009999'


def test_simba_delivery_customer_and_copies(monkeypatch):
    def read(data):
        body = """Customer Simba Dickie Toys HK Ltd.
Delivery order No.送货单号 DO00-1111
**Delivery order 入仓通知**
Customer TJX\u00a0UK Our\u00a0reference\u00a0no. CQ00-1111
Factory Name TEST FACTORY Port of Destination:
Delivery Date: 10 December 2026"""
        return DocumentText(body.replace('1111', '2222') if data == b'other-pdf' else body, 1, False)

    monkeypatch.setattr(pipeline, 'read_pdf_text', read)
    monkeypatch.setattr(pipeline, 'read_pdf_tables', lambda _: [])
    monkeypatch.setattr(pipeline, '_delivery_order_items', lambda *a, **kw: [
        {'contract_no': 'CT-1', 'customer_po': 'PO-1'}, {'contract_no': 'CT-2', 'customer_po': 'PO-2'},
    ])
    first = ('notice.pdf', b'first-pdf')
    copy = ('copy.pdf', b'first-pdf')
    other = ('other.pdf', b'other-pdf')
    r = pipeline.parse_shipping_email(build_email('请查收', [first, other, copy], subject='DICKIE'))
    f = r['fields']
    assert len(r['attachments']) == 3 and len(r['items']) == 2
    assert [row['customer_po'] for row in r['items']] == ['PO-1', 'PO-2']
    assert f['so_number'] == 'DO00-1111' and not f.get('contract_no')
    assert f['customer'] == 'Simba Dickie Toys HK Ltd.' and f['brand'] == 'SIMBA'
    assert (f['delivery_customer'], f['delivery_reference']) == ('TJX UK', 'CQ00-1111')
    assert any('重复入仓通知' in w for w in r['warnings'])
    r = pipeline.parse_shipping_email(build_email('请查收', [first, ('copy.pdf', b'changed-pdf')], subject='入仓单'))
    assert len(r['items']) == 4
    assert not any('重复入仓通知' in w for w in r['warnings'])


@pytest.mark.parametrize('other', ['送货单号 DO00-2222', 'Booking No: XYZ123456'])
def test_combined_delivery_orders_are_not_attributed_to_first_factory(monkeypatch, other):
    text = 'Customer Simba Dickie Toys HK Ltd.\nDelivery order No.送货单号 DO00-1111\n' + other
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(text, 2, False))
    doc = pipeline.parse_shipping_document(text.encode(), 'mixed-orders.pdf')
    assert doc['fields']['ambiguous_booking'] and not doc['items']
    assert not doc['fields'].get('so_number') and any('分票' in w for w in doc['warnings'])
