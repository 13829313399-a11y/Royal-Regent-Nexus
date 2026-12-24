"""Anonymized regional forms covering carrier, booking, date and cargo boundaries."""
import pytest

from app.services.shipping_mail import pipeline
from app.services.shipping_mail.documents import DocumentText
from app.services.shipping_mail.fields import extract_fields
from test_shipping_mail_pipeline import build_email


CUL = """CULINES INTERNATIONAL SHIPPING AGENCY CO., LTD.
Booking No : CULVTEST123456 Booking Ref. No. : E100022
Trunk Vessel : DEMO SHIP 001E ETA/ETD : 2026-11-04
Place of Receipt : 蛇口 Port of Loading : 蛇口
Port of Discharging : JEDDAH ETA : 2026-12-05
Terminal : A DISCHARGE TERMINAL
Equipment Type/Q’ty : 20'DRY ST.-2
Full Return CY : 妈湾集装箱码头 Full Return Date : 2026-11-03 09:00
Doc Cut-off : 2026-11-01 12:00 Customs Cut-off : 2026-11-03 12:00
Port Cargo Cut-off : 2026-11-03 09:00"""

MOHILL = """Booking Confirmation
客户编号: ABC12345
B/L NUMBER VSLNS00001
Loading Port NANSHA
Discharging Port RUVOS
Place of Delivery VRANGEL BAY
CY Cut off time 2026-10-06 18:00:00
SI Cut off time 2026-10-05 10:00:00
Container Count: 1X40'HQ
ALPHA V.001N NANSHA 2026-10-08 南沙一期 RUVOS
MOHILL LINE所有的SI提交"""

RELEASE = """放箱单NO：LGYT-REL202606010001
B L NO : PELTEST123456
Validity/Срок 2026-06-01-2026-06-10
箱量/箱型：6x4 0H C (U S ED )
Please present the redelivery order"""


def test_culines_cy_is_not_the_discharge_terminal_and_customs_is_not_cargo():
    f = extract_fields(CUL).fields
    assert (f['terminal'], f['destination_country']) == ('妈湾集装箱码头', '沙特阿拉伯')
    assert (f['container_type'], f['cutoff_date']) == ('2*20GP', '2026-11-03T09:00')
    assert f['customs_deadline'] == '2026-11-03T12:00'
    assert (f['vessel_name'], f['voyage_no']) == ('DEMO SHIP', '001E')
    assert not extract_fields('Vessel: CULINES SAMPLE\nBooking No : CULVTEST123456').fields.get('transport_company')


def test_only_authorized_confirmation_formats_copy_bill_to_so():
    f = extract_fields(MOHILL).fields
    assert f['booking_no'] == f['container_so'] == f['bill_of_lading'] == 'VSLNS00001'
    assert f['transport_company'] == 'MOHILL LINE' and f['terminal'] == '南沙一期'
    assert f['voyage_no'] == '001N' and f['customer_reference'] == 'ABC12345'
    other = MOHILL.replace('ABC12345', 'VSLNS00001').replace('B/L NUMBER VSLNS00001', 'B/L NUMBER OTHER12345')
    assert not extract_fields(other).fields.get('booking_number_source')
    assert not extract_fields(other).fields.get('so_number')
    nnl = """提单号 B/L No.：NNLNSA260000111
Estimated Shipping Schedule
NANSHA,CHINA VRANGEL,RUSSIA CY-CY SAMPLE MOON 021N 2026-06-16
截港时间(CY-CUTOFF): 2026-06-14 (参考)
VGM截止时间(VGM Deadline):待定
www.newnewship.com"""
    f = extract_fields(nnl).fields
    assert f['booking_no'] == f['container_so'] == f['bill_of_lading'] == 'NNLNSA260000111'
    assert f['cutoff_date'] == '2026-06-14' and not f['vgm_deadline']
    assert extract_fields(nnl.replace('0000111', '0000111-1')).fields['booking_no'] == 'NNLNSA260000111-1'
    assert not extract_fields(nnl.replace('NNLNSA260000111', 'NNLTBD')).fields.get('so_number')
    assert not extract_fields(CUL.replace('CULVTEST123456', 'CULTBD')).fields.get('so_number')
    assert not extract_fields('SINOKOR MERCHANT MARINE\n客户编号: SNKO12345').fields.get('booking_format')


def test_confirmed_regional_bill_limits_cargo_to_its_own_ticket(monkeypatch):
    rows = [{'booking_no': 'VSLNS00001'}, {'booking_no': 'OTHER123456'}]
    monkeypatch.setattr(pipeline, '_parse_attachment', lambda *a, **kw: {
        'kind': 'packing_list', 'fields': {}, 'items': rows, 'warnings': [],
    })
    msg = build_email(MOHILL, [('items.xlsx', b'items')], subject='订舱确认')
    parsed = pipeline.parse_shipping_email(msg)
    assert parsed['items'] == rows[:1]
    assert any('分票' in warning for warning in parsed['warnings'])


def test_depot_release_does_not_create_booking_or_contaminate_an_attachment(monkeypatch):
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(data.decode(), 1, False))
    doc = pipeline.parse_shipping_document(RELEASE.encode(), 'depot.pdf')
    f = doc['fields']
    assert f['booking_format'] == 'Container Release' and f['bill_of_lading'] == 'PELTEST123456'
    assert f['container_type'] == '6*40HC' and f['pickup_validity'].endswith('2026-06-10')
    assert not any(f.get(k) for k in ('so_number', 'booking_no', 'container_so', 'cutoff_date', 'transport_company'))
    files = [('confirm.pdf', CUL.encode()), ('release.pdf', RELEASE.encode())]
    body = pipeline.parse_shipping_email(build_email(MOHILL, files[1:], subject='提箱'))
    assert body['fields']['so_number'] == 'VSLNS00001'
    assert not body['fields'].get('logistics_reference') and body['fields']['container_type'] == '1*40HQ'
    for attachments in [files, files[::-1]]:
        mail = pipeline.parse_shipping_email(build_email('请查收', attachments, subject='放箱单'))
        assert mail['fields']['container_type'] == '2*20GP'
        assert not mail['fields'].get('logistics_reference') and len(mail['attachments']) == 2
    pickup = 'Release point*\n堆场名称 A堆场\n提箱点*\n3*40HQ'
    f = pipeline.parse_shipping_document(pickup.encode(), '提箱单TSTYT1234567.pdf')['fields']
    assert f['reference_source'] == 'filename' and f['logistics_reference'] == 'TSTYT1234567'
    assert not f.get('booking_no') and not f.get('container_so')


def test_percheron_booking_followed_by_issue_date():
    text = ('Thank you for placing your booking with PERCHERON LLC\nBooking No. Issue Date\n'
            'TSTYT1234567 2026-08-10\nCONTAINERS DETAILS\n14 x 40HC')
    f = extract_fields(text).fields
    assert f['booking_no'] == 'TSTYT1234567' and f['container_type'] == '14*40HC'
    assert extract_fields(text + '\n' + CUL).fields['ambiguous_booking']


@pytest.mark.parametrize('source', [MOHILL, 'Our Reference: 91234567\nBooking Confirmation\nHAPAG-LLOYD (CHINA) SHIPPING LTD',
                                    'Booking Confirmation\nCMA CGM SHENZHEN\n达飞轮船\nShipping Order No.: ALK0123456'])
def test_new_identifiers_are_checked_before_merging_pages(source):
    for first, second in [(CUL, source), (source, CUL)]:
        f = extract_fields(first + '\n' + second, layout=first).fields
        assert f['ambiguous_booking'] and not f['so_number'] and not f['contract_no']


def test_regional_customers_and_po_boundary():
    zim = """BOOKING CONFIRMATION
ZIM INTEGRATED SHIPPING SERVICES
Shipping Order No.: [USLAX]-ZIMUSHH12345678
Consignee: WALMART INC
P.O. NO.: 00123456PO TYPE: 0123"""
    f = extract_fields(zim).fields
    assert (f['po_no'], f['brand']) == ('00123456', 'WALMART')
    assert f['brand_party'] == 'WALMART INC'
    cma = 'Booking Confirmation\nCMA CGM SHENZHEN\n达飞轮船\nShipping Order No.: ALK0123456'
    assert extract_fields(cma, layout='Deciding Party: KMART AUSTRALIA LIMTED').fields['brand'] == 'KMART'
    assert extract_fields(cma, layout='Deciding Party: WALMART INC').fields['brand'] == 'WALMART'
    details = 'Deciding Party: KMART AUSTRALIA LIMTED\nVessel/Voyage: TEST / 001E B/L ALK0123456'
    f = extract_fields(cma, layout=details).fields
    assert (f['bill_of_lading'], f['brand_party']) == ('ALK0123456', 'KMART AUSTRALIA LIMTED')
    assert not extract_fields(cma + '\n运输编号: SKTOPKL201126ZURU').fields['brand']


def test_first_leg_and_shipper_on_sinokor():
    text = """SINOKOR MERCHANT MARINE CO.,LTD
Booking Notice
BOOKING NO. SNKO03C260000123
Shipper :Sample Logistics P.I.C :Demo
ORG Shipper :ZURU INC
VSL / VYG :FIRST VESSEL // 001N
D.O.C Cut :2026-08-23 17:00 CNTR Cut :2026-08-23 06:00
CNTR Q'ty :40Hx9
VSL/VYG :SECOND VESSEL / 002N"""
    f = extract_fields(text).fields
    assert (f['shipper'], f['original_shipper'], f['brand']) == ('Sample Logistics', 'ZURU INC', 'ZURU')
    assert (f['vessel_name'], f['voyage_no'], f['container_type']) == ('FIRST VESSEL', '001N', '9*40HQ')
    assert f['cutoff_date'] == '2026-08-23T06:00' and f['si_deadline'] == '2026-08-23T17:00'


def test_hapag_reference_and_multiline_closing():
    text = """HAPAG-LLOYD (CHINA) SHIPPING LTD
Booking Confirmation
Our Reference: 91234567
BL/SWB No(s).: HLCUZZZ123456
FCL delivery cut-off YANTIAN
(CNYTN)
29-Oct-2026
16:00"""
    f = extract_fields(text).fields
    assert f['booking_no'] == '91234567' and f['bill_of_lading'] == 'HLCUZZZ123456'
    assert f['cutoff_date'] == '2026-10-29T16:00' and not f['si_deadline']


def test_oocl_paired_columns_with_inland_delivery():
    f = extract_fields("""BOOKING ACKNOWLEDGEMENT
USA CARRIER CODE : OOLU
BOOKING NUMBER : 2123456789
PORT OF DISCHARGE : Vancouver / Vanterm
FINAL DESTINATION : Minneapolis, Minnesota, United
States
INTENDED FCL CONTAINER DELIVERY CUT-OFF
INTENDED VGM CUT-OFF
INTENDED SHIPPING INSTRUCTION CUT-OFF
CUSTOMS RELEASE VOUCHER SUBMISSION CUTOFF
)
26 Aug 2026 12:00 :
25 Aug 2026 10:00 :
25 Aug 2026 13:00 :
26 Aug 2026 17:00""").fields
    assert f['destination_country'] == '美国' and f['to_port'] == 'Vancouver'
    assert f['cutoff_date'] == '2026-08-26T12:00'
    assert f['si_deadline'] == '2026-08-25T13:00' and f['vgm_deadline'] == '2026-08-25T10:00'
    assert f['customs_deadline'] == '2026-08-26T17:00'


def test_depot_before_identical_delivery_notices_preserves_deduplication(monkeypatch):
    def parse(name, data, **kw):
        if name == 'release.pdf':
            return {'kind': 'depot_document', 'fields': {}, 'items': [], 'warnings': []}
        return {'kind': 'delivery_order', 'fields': {'so_number': 'DO0001', 'booking_format': 'Delivery Order',
                                                     'shipment_mode': 'warehouse'},
                'items': [{'booking_no': 'DO0001'}], 'warnings': []}

    monkeypatch.setattr(pipeline, '_parse_attachment', parse)
    files = [('release.pdf', b'release'), ('delivery.pdf', b'order'), ('copy.pdf', b'order')]
    mail = pipeline.parse_shipping_email(build_email('送仓', files, subject='送仓'))
    assert len(mail['attachments']) == 3 and mail['items'] == [{'booking_no': 'DO0001'}]
    files.append(('second.pdf', b'different'))
    mail = pipeline.parse_shipping_email(build_email('送仓', files, subject='送仓'))
    assert len(mail['items']) == 2
