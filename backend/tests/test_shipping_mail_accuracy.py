"""Field boundaries in typed mail, mail-client tables and carrier notices."""
from email.message import EmailMessage

import pytest

from app.services.shipping_mail import pipeline
from app.services.shipping_mail.documents import DocumentText
from app.services.shipping_mail.fields import extract_fields
from app.services.shipping_mail.pipeline import parse_shipping_document, parse_shipping_email
from test_identity_changes import client  # noqa: F401 - isolated authenticated TestClient fixture
from test_shipping_mail_api import booking_email, upload
from test_shipping_mail_pipeline import build_email


@pytest.mark.parametrize('kind', ['plain', 'paste', 'html', 'columns'])
def test_same_booking_in_an_inline_note_or_mail_table(kind):
    cells = [
        ('订舱号', 'SZPM01234500'), ('柜S/0', 'CT000001'), ('运输公司', 'HMM'),
        ('码头', '盐田国际集装箱码头'), ('船名', 'ONE EXAMPLE'), ('航次', '0232E'),
        ('柜型', '40HQ'), ('品牌', 'EXAMPLE TOYS'), ('合同号', 'US123456'),
        ('目的国', '美国'), ('发货商', 'Example, Ltd.'), ('起运港', '盐田'),
        ('截柜时间', '2026-11-30 12:00'), ('截补料时间', '2026-11-29 10:00'), ('PO', '009999'),
    ]
    note = ' '.join(f'{k}：{v}' for k, v in cells)
    if kind == 'plain':
        result = parse_shipping_email(build_email(note, subject='订舱安排'))
    elif kind == 'paste':
        result = parse_shipping_document(note.encode(), 'mail.txt')
    else:
        if kind == 'html':
            rows = ''.join(f'<tr><td><p>{k}</p></td><td><b>{v}</b></td></tr>' for k, v in cells)
        else:
            rows = '<tr>' + ''.join(f'<th>{k}</th>' for k, v in cells) + '</tr>'
            rows += '<tr>' + ''.join(f'<td>{v}</td>' for k, v in cells) + '</tr>'
        message = EmailMessage()
        message['Subject'] = '订舱安排'
        message.set_content(' '.join(v for k, v in cells))
        message.add_alternative('<style>.hidden {}</style><table>' + rows +
                                '</table><blockquote>合同号：OLD00123<br>品牌：OLD</blockquote>', subtype='html')
        result = parse_shipping_email(bytes(message))
    fields = result['fields']
    assert fields['booking_no'] == 'SZPM01234500' and fields['container_so'] == 'CT000001'
    assert fields['transport_company'] == 'HMM' and fields['shipper'] == 'Example, Ltd.'
    assert fields['port'] == '盐田' and fields['terminal'] == '盐田国际集装箱码头'
    assert (fields['vessel_name'], fields['voyage_no']) == ('ONE EXAMPLE', '0232E')
    assert fields['container_type'] == '1*40HQ' and fields['brand'] == 'EXAMPLE TOYS'
    assert fields['contract_no'] == 'US123456' and fields['po_no'] == '009999'
    assert fields['destination_country'] == '美国'
    assert fields['cutoff_date'] == '2026-11-30T12:00'
    assert fields['si_deadline'] == '2026-11-29T10:00'


def test_blank_cells_and_html_replies_cannot_supply_current_fields():
    item = EmailMessage()
    item.set_content("""<table>
      <tr><td>Booking No.</td><td>AB<span>000098</span></td><td>Carrier</td><td></td></tr>
      <tr><td>Shipper</td><td>Example Ltd.</td><td>品牌</td><td>&nbsp;</td></tr>
      <tr><td>CY Cut Off</td><td></td><td>SI Cut Off</td><td>2026-12-29 10:00</td></tr>
      </table><div class="gmail_quote"><div>运输公司：旧公司</div>品牌：OLD</div>
      <blockquote>Booking No.: OLD00009<br>合同号：OLD10000<br>截柜：2026-11-10 12:00</blockquote>""", subtype='html')
    result = parse_shipping_email(bytes(item))
    f = result['fields']
    assert f['booking_no'] == 'AB000098' and f['shipper'] == 'Example Ltd.'
    assert f['si_deadline'] == '2026-12-29T10:00'
    assert not any(f.get(k) for k in ('brand', 'contract_no', 'transport_company', 'cutoff_date'))
    assert any('截关' in w for w in result['warnings'])


@pytest.mark.parametrize('next_field', ['VGM cut off', 'VGM Closing Date', 'ETD', '开仓时间', 'SI Cut Off'])
def test_empty_cargo_deadline_is_not_a_neighbouring_field(next_field):
    note = f'Booking No: BK123456\nCY Cut Off:\n{next_field}: 2026-12-19 16:00'
    assert not extract_fields(note).fields['cutoff_date']
    result = extract_fields(note + '\nCY Cut-Off: 2026-12-22 12:30')
    assert result.fields['cutoff_date'] == '2026-12-22T12:30'


def test_si_and_mixed_equipment_do_not_borrow_values():
    result = extract_fields("""订仓编号：XY887712
船公司：HMM
柜型：1*40'HC + 2*20GP
SI Cut Off:
截重柜：2026年11月30日 12:00
VGM Cut Off: 2026-11-28 15:00""")
    assert result.fields['so_number'] == 'XY887712'
    assert result.fields['container_type'] == '1*40HC, 2*20GP'
    assert result.fields['transport_company'] == 'HMM'
    assert result.fields['cutoff_date'] == '2026-11-30T12:00'
    assert not result.fields['si_deadline']


def test_hapag_wrapped_destination_must_match_full_route_code():
    sample = """Booking Confirmation Update
HAPAG-LLOYD (CHINA) SHIPPING LTD
Booking Number: 00049999
To:
USLAX LOS
ANGELES, CA
From To Vessel
CNYTN YANTIAN
USLAX LOS ANGELES, CA
EXAMPLE VESSEL
DP Voyage: 900007
Voy. No: 003E"""
    fields = extract_fields(sample).fields
    assert fields['destination'] == fields['to_port'] == 'USLAX LOS ANGELES'
    assert fields['destination_country'] == '美国' and fields['voyage_no'] == '003E'


def test_current_booking_wins_over_previous_subject_and_quote(monkeypatch):
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(data.decode(), 1, False))
    attachment = ('fresh.pdf', b'Booking No.: BK777777\nCarrier: Original Line\nBrand: Example\nContract No: CT000998')
    note = '订舱号：BK777777 运输公司：本次指定 船名：NEW EXAMPLE 航次：008W\n> 品牌：旧品牌'
    result = parse_shipping_email(build_email(note, [attachment], subject='Re: Booking No.: BK111111 ROSS'))
    f = result['fields']
    assert f['so_number'] == 'BK777777' and f['brand'] == 'Example'
    assert f['vessel_name'] == 'NEW EXAMPLE' and f['voyage_no'] == '008W'
    assert f['transport_company'] == '本次指定' and f['contract_no'] == 'CT000998'
    assert any('主题' in w for w in result['warnings'])


def test_attachment_brand_label_beats_an_incidental_brand_in_subject(monkeypatch):
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(data.decode(), 1, False))
    attachment = ('named.pdf', b'Booking No.: BK777777\nBrand: Example Toys')
    result = parse_shipping_email(build_email('请查收', [attachment], subject='SIMBA update'))
    assert result['fields']['brand'] == 'Example Toys'
    explicit = parse_shipping_email(build_email('品牌：New Brand', [attachment], subject='更新'))
    assert explicit['fields']['brand'] == 'New Brand'


@pytest.mark.parametrize('html', [False, True])
def test_mixed_body_does_not_pair_another_orders_contract_or_cutoff(html):
    message = EmailMessage()
    message['Subject'] = 'Re: Booking No.: BK111111'
    if html:
        message.set_content("""<table><tr><td>订舱号</td><td>合同号</td><td>截柜时间</td></tr>
            <tr><td>BK111111</td><td></td><td>2026-12-22 12:00</td></tr>
            <tr><td>BK222222</td><td>CT222222</td><td>2026-12-15 14:00</td></tr></table>""", subtype='html')
    else:
        message.set_content('订舱号：BK111111 截柜时间：2026-12-22 12:00\n'
                            '订舱号：BK222222 合同号：CT222222 品牌：TOY 截柜时间：2026-12-15 14:00')
    result = parse_shipping_email(bytes(message))
    assert not any(result['fields'].get(k) for k in ('so_number', 'contract_no', 'brand', 'cutoff_date', 'planned_ship_date'))
    assert any('分票' in warning for warning in result['warnings'])


@pytest.mark.parametrize('body', [
    '订舱号：BK111111 截柜时间：2026-12-22 12:00\nSO No: BK222222 合同号：CT222222 截柜时间：2026-12-15 14:00',
    'Booking Notice\nThank you for booking with HMM, please review.\nBooking No.: BK111111\n'
    'CY Cut-off: 2026-12-22 12:00\nBooking No.: BK222222\nContract No: CT222222\nCY Cut-off: 2026-12-15 14:00',
])
def test_mixed_booking_labels_and_carrier_notices_are_checked(body):
    result = parse_shipping_email(build_email(body, subject='订舱安排'))
    assert result['fields']['ambiguous_booking']
    assert not any(result['fields'].get(key) for key in ('so_number', 'contract_no', 'cutoff_date', 'planned_ship_date'))
    assert any('分票' in warning for warning in result['warnings'])


def test_subject_deadline_does_not_replace_explicit_ship_date():
    result = parse_shipping_email(build_email(
        '订舱号：BK111111\n出货日期：2026-12-18',
        subject='Re: 订舱号：BK111111 截柜时间：2026-12-22 12:00',
    ))
    assert result['fields']['cutoff_date'] == '2026-12-22T12:00'
    fields = result['fields']
    assert fields['planned_ship_date'] == fields['ship_date'] == '2026-12-18'
    assert pipeline.resolve_planned_ship_date(
        ship_date=fields.get('ship_date'), cutoff_date=fields['cutoff_date'],
        si_deadline=fields['si_deadline'], received_at=result['received_at'],
    ).isoformat() == '2026-12-18'


def test_explicit_ship_date_survives_merged_booking_and_delivery_order_has_no_ocean_warnings(monkeypatch):
    def parse_one(filename, data, **kwargs):
        is_do = filename == 'warehouse.pdf'
        fields = {'so_number': 'BK12345', 'booking_format': 'Delivery Order' if is_do else 'HMM',
                  'planned_ship_date': '2026-12-21'}
        if not is_do:
            fields['cutoff_date'] = '2026-12-22T12:00'
        return {'kind': 'delivery_order' if is_do else 'booking', 'fields': fields, 'items': [], 'warnings': []}

    monkeypatch.setattr(pipeline, '_parse_attachment', parse_one)
    result = parse_shipping_email(build_email('订舱号：BK12345 出货日：2026年12月18日', [('book.pdf', b'')], subject=''))
    assert result['fields']['planned_ship_date'] == result['fields']['ship_date'] == '2026-12-18'
    delivery = parse_shipping_email(build_email('请查收', [('warehouse.pdf', b'')], subject=''))
    assert not any('截止' in w or '截关' in w for w in delivery['warnings'])


def test_explicit_body_ship_date_beats_same_booking_attachment_then_subject(monkeypatch):
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda data: DocumentText(data.decode(), 1, False))
    attachment = [('prior.pdf', 'Booking No.: BK111111\n出货日：2026-12-15\nCY Cut-off: 2026-12-22 12:00'.encode())]
    subject = '订舱号：BK111111 出货日：2026-12-12'
    result = parse_shipping_email(build_email('订舱号：BK111111\n出货日：2026-12-18', attachment, subject))
    assert result['fields']['planned_ship_date'] == result['fields']['ship_date'] == '2026-12-18'
    assert any('出货日不同' in w for w in result['warnings'])
    assert parse_shipping_email(build_email('请查收', attachment, subject))['fields']['ship_date'] == '2026-12-15'
    title_only = parse_shipping_email(build_email('请查收', subject=subject))['fields']
    assert title_only['planned_ship_date'] == title_only['ship_date'] == '2026-12-12'
    changed = parse_shipping_email(build_email('订舱号：BK000222 出货日：2026-12-18', attachment, subject))
    assert changed['fields']['ship_date'] == '2026-12-15'


def test_empty_html_layout_does_not_replace_plain_text():
    mail = EmailMessage()
    mail.set_content('订舱号：BK123456')
    mail.add_alternative('<table><tr><td>&nbsp;</td></tr></table>', subtype='html')
    assert parse_shipping_email(bytes(mail))['fields']['so_number'] == 'BK123456'


def test_explicit_dates_and_multiple_bookings_reach_upload_and_sync_safely(client, monkeypatch):  # noqa: F811
    from app.services import shipping_mail_account_service as accounts

    def booking(number):
        return booking_email(f'订舱号：{number} 出货日：2026-12-18',
                             subject=f'Re: 订舱号：{number} 截柜时间：2026-12-22 12:00')

    uploaded = upload(client, 'huaxing', 'order.eml', booking('BK123456')).json()
    assert uploaded['items'][0]['fields']['ship_date'] == '2026-12-18'
    confirmed = client.post(
        f"/api/shipping/mail/batches/{uploaded['batch']['id']}/confirm",
        json={'factory_id': 'huaxing', 'item_ids': [uploaded['items'][0]['id']]},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()['tasks'][0]['planned_ship_date'] == '2026-12-18'

    mixed = booking_email('订舱号：BK111111\nSO No: BK222222 合同号：CT222222 截柜时间：2026-12-15 14:00')
    monkeypatch.setattr(accounts, 'test_connection', lambda *args, **kwargs: None)
    monkeypatch.setattr(accounts, 'encrypt_password', lambda value: 'test')
    monkeypatch.setattr(accounts, 'decrypt_password', lambda value: 'test')
    monkeypatch.setattr(accounts, 'fetch_recent', lambda *args, **kwargs: [
        ('10', 'sync.eml', booking('BK654321')), ('11', 'mixed.eml', mixed),
    ])
    saved = client.put('/api/shipping/mail/account', json={
        'factory_id': 'huaxing', 'host': 'imap.example.com', 'username': 'shipping@example.com',
        'password': 'test-password', 'enabled': False,
    })
    assert saved.status_code == 200, saved.text
    synced = client.post('/api/shipping/mail/account/sync', json={'factory_id': 'huaxing'})
    assert synced.status_code == 200, synced.text
    run = synced.json()['run']
    assert (run['imported'], run['confirmed']) == (2, 1)
    tasks = client.get('/api/shipping/tasks', params={'factory_id': 'huaxing'}).json()['tasks']
    assert {t['so_number']: t['planned_ship_date'] for t in tasks} == {
        'BK123456': '2026-12-18', 'BK654321': '2026-12-18',
    }
    assert client.get('/api/shipping/tasks', params={'factory_id': 'huadeng'}).json()['tasks'] == []


def test_updated_fields_win_over_same_booking_subject():
    result = parse_shipping_email(build_email(
        '订舱号：BK111111 合同号：CT111111 品牌：NEW TOY 截柜时间：2026-12-22 12:00',
        subject='Re: 订舱号：BK111111 合同号：CT222222 品牌：OLD TOY 截柜时间：2026-12-15 12:00',
    ))
    fields = result['fields']
    assert (fields['contract_no'], fields['brand']) == ('CT111111', 'NEW TOY')
    assert (fields['cutoff_date'], fields['planned_ship_date']) == ('2026-12-22T12:00', '2026-12-21')
    subject = 'Re: Booking No.: OLD12345'
    assert parse_shipping_email(build_email('S/O: NEW00005', subject=subject))['fields']['so_number'] == 'NEW00005'
    separate = parse_shipping_email(build_email('柜S/O: CT44444', subject=subject))['fields']
    assert (separate['so_number'], separate['container_so']) == ('OLD12345', 'CT44444')


@pytest.mark.parametrize('site', ['huaxing', 'huadeng', 'huakang-a'])
def test_explicit_body_booking_filters_packing_rows_but_preserves_unassigned_groups(site, monkeypatch):
    rows = [['订舱号', '合同号', '货号', '箱数'], ['BK111111', 'AAA001', 'X1', 1], ['BK222222', 'BBB002', 'X2', 2]]
    monkeypatch.setattr(pipeline, 'read_xlsx_rows', lambda _: rows)
    attachment = [('mixed-rows.xlsx', b'booking-rows')]
    for body in ('订舱号：BK111111', '请查收'):
        parsed = parse_shipping_email(build_email(body, attachment, subject='装箱清单'), factory_id=site)
        if body == '请查收':
            assert [item['product_code'] for item in parsed['items']] == ['X1', 'X2']
        else:
            assert [item['product_code'] for item in parsed['items']] == ['X1']
            assert any('其他订舱号' in warning for warning in parsed['warnings'])


@pytest.mark.parametrize('label', ['补料截止', 'S/I Cut-off', '提单补料截数时间', '开船时间', '截VGM'])
def test_adjacent_time_never_fills_an_empty_cargo_cell(label):
    assert not extract_fields(f'截柜时间：\n{label}：2026-12-22 12:00').fields['cutoff_date']
    assert extract_fields(f'截柜：2026-12-22 {label}：2026-12-15 11:00').fields['cutoff_date'] == '2026-12-22T00:00'


def test_skip_incidental_brand_and_discharge_terminal():
    for note in ('品牌：N/A 船名：SIMBA', '客户：MATTEL', '收货人：ROSS STORES INC', '船名：SIMBA', '发货商：MOose toys'):
        assert not extract_fields(note).fields.get('brand')
    f = extract_fields('Booking No.: AB012345  Port of Discharge: Hamburg  Discharge Terminal: YICT').fields
    assert not f.get('terminal') and not f.get('port')
    assert extract_fields('Carrier: Maersk A/S  Pre Carrier: HMM').fields['transport_company'] == 'Maersk A/S'
    assert not extract_fields('船名： 航次：0023E').fields['vessel_name']
    empty = extract_fields('工厂名称\t-\t洋行\t-').fields
    assert not empty.get('factory_name') and not empty.get('trading_house')


def test_hmm_equipment_size_uses_its_quantity():
    note = ('Booking Notice\nThank you for booking with HMM, please review.\n'
            'Equipment Type : Dry Container Equipment Size : 4H Equipment Qty : 3 SOC Qty : 0')
    assert extract_fields(note).fields['container_type'] == '3*40HQ'
