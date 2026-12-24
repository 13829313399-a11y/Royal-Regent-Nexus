"""Build a shipment advice from the selected saved truck sheet."""
import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.models.shipping_mail import ShippingGeneratedDoc
from app.services import shipping_w217
from app.services.shipping_loading import document_task_id
from app.services.shipping_mail_service import authorize
from app.services.shipping_sheet_numbers import CUBIC_FEET_PER_CBM, carton_cbm_from_specification, manual_shipment_cbm, shipment_line_cbm, shipping_number
from app.services.shipping_supplement import compute_totals


def _sources(user, factory_id):
    authorize(user, factory_id, 'read')
    modules = ['truck_export']
    if factory_id in shipping_w217.SUPPORTED_FACTORIES:
        modules.append(shipping_w217.MODULE)
    return select(ShippingGeneratedDoc).where(
        ShippingGeneratedDoc.factory_id == factory_id, ShippingGeneratedDoc.module.in_(modules),
    )


def _kind(record, header):
    if record.module == shipping_w217.MODULE:
        return 'w217'
    # Yantian bulk and Buzzbee exports share a legacy module identifier.
    if 'truckType' in header or 'toNames' in header:
        return 'bulk'
    return None


def _values(lines, key, fallback=''):
    values = (str(line.get(key) or line.get(fallback) or '').strip() for line in lines)
    return list(dict.fromkeys(value for value in values if value))


def _selection_id(record, kind):
    if kind == 'w217':
        return record.id
    # The bulk export writer updates the same record when its task is exported again.
    revision = sha256(json.dumps([record.created_at, record.filename, record.header_json, record.lines_json]).encode()).hexdigest()
    return f'{record.id}@{revision}'


def list_truck_sources(db, user, factory_id):
    records = []
    query = _sources(user, factory_id).order_by(ShippingGeneratedDoc.created_at.desc(), ShippingGeneratedDoc.id.desc())
    for record in db.scalars(query):
        header = json.loads(record.header_json)
        kind = _kind(record, header)
        if kind:
            lines = json.loads(record.lines_json)
            records.append({
                'id': _selection_id(record, kind), 'kind': kind, 'createdAt': record.created_at,
                'filename': shipping_w217.saved_filename(record, header) if kind == 'w217' else record.filename,
                'vehicle': header.get('truckHead') or header.get('vehicle') or '',
                'contractNos': _values(lines, 'contract'), 'filingCodes': _values(lines, 'filingCode', 'declareCode'),
                'soNos': _values(lines, 'so'),
            })
    return records


def _line(line, kind, sheet_date, divisor):
    cartons = shipping_number(line.get('cartons'))
    spec_rate = carton_cbm_from_specification(line.get('cartonDimensions'))
    qty = shipping_number(line.get('quantity'))
    gross_rate = shipping_number(line.get('grossPerCarton'))
    if kind == 'w217':
        pack = line.get('piecesPerCarton')
        if pack is not None:
            qty = cartons * pack if cartons is not None else None
        gross = None
        if cartons is not None and gross_rate is not None:
            product = Decimal(str(cartons)) * Decimal(str(gross_rate))
            gross = int(round(product, 12).to_integral_value(rounding=ROUND_HALF_UP))
        volume = shipping_number(line.get('cartonVolume'))
        cbm_rate = spec_rate if spec_rate is not None else (volume / divisor if volume is not None else None)
        cbm = cartons * cbm_rate if cartons is not None and cbm_rate is not None else None
    else:
        pack = line.get('coefficient')
        gross = shipping_number(line.get('grossWeight'))
        cbm = shipment_line_cbm(line)
        cbm_rate = shipping_number(line.get('cbmPerCarton'))
        cubic_feet = shipping_number(line.get('cartonVolume'))
        if cbm_rate is None and cubic_feet is not None:
            cbm_rate = cubic_feet / CUBIC_FEET_PER_CBM
        if spec_rate is not None:
            cbm_rate = spec_rate
    manual_cbm = manual_shipment_cbm(line)
    if manual_cbm is not None:
        cbm = manual_cbm
        cbm_rate = cbm / cartons if cartons else None
    boards = line.get('boards')
    return {
        **{key: line[key] for key in ('actualFactoryId', 'factoryVersion', 'factorySnapshot') if key in line},
        'id': uuid4().hex, 'blankAfter': line.get('blankAfter') is True,
        'mixNo': '', 'containerNo': '', 'sealNo': '', 'size': '',
        'itemNo': line.get('filingCode') or line.get('declareCode') or '',
        'description': line.get('name') or line.get('productName') or '',
        'salesConf': line.get('contract') or '', 'po': line.get('po') or '',
        'ctns': cartons, 'pallet': str(boards) if boards is not None else '', 'qty': qty,
        'booking': line.get('so') or '', 'deliveryDate': sheet_date,
        'cbmPerCarton': cbm_rate, 'cbm': cbm, 'gwPerCarton': gross_rate, 'gw': gross,
        'pack': str(pack) if pack is not None else '', 'tare': None, 'vgm': None,
    }


def draft_from_truck(db, user, factory_id, export_id):
    record_id = export_id.partition('@')[0]
    record = db.scalar(_sources(user, factory_id).where(ShippingGeneratedDoc.id == record_id))
    header = json.loads(record.header_json) if record else {}
    kind = _kind(record, header) if record else None
    if not kind:
        raise HTTPException(404, 'W 车出货单不存在')
    if export_id != _selection_id(record, kind):
        raise HTTPException(409, '这份 W 车出货单已重新导出，请从列表重新选择')
    document_task_id(db, record, header)
    source = json.loads(record.lines_json)
    sheet_date = header.get('sheetDate') or ''
    lines = []
    purchase_order_pairs = []
    divisor = shipping_w217.saved_cbm_divisor(header)
    for item in source:
        line = _line(item, kind, sheet_date, divisor)
        if any(line[key] not in (None, '') for key in (
            'itemNo', 'description', 'salesConf', 'po', 'qty', 'ctns', 'pallet', 'gw', 'cbm', 'pack',
        )):
            lines.append(line)
            purchase_order_pairs.append((str(item.get('contract') or ''), str(item.get('filingCode') or '')))
        elif lines and line['blankAfter']:
            lines[-1]['blankAfter'] = True
    if not lines:
        raise HTTPException(422, '所选 W 车出货单没有可导入的货物明细')
    countries = _values(source, 'country')
    advice_header = {
        'to': header.get('consignee') or 'PLAYMATE', 'from': 'ROYAL REGENT', 'subject': 'SHIPMENT ADVICE', 'ref': '',
        'date': sheet_date or date.today().isoformat(),
        'customerMarket': header.get('brand') or header.get('brandName') or ' / '.join(_values(source, 'brand')),
        'bookingNo': header.get('bookingNo') or header.get('soNo') or '',
        'sourceSoNo': header.get('soNo') or '',
        'vessel': '', 'portOfLoading': header.get('originPort') or '',
        'portOfDischarge': ' / '.join(countries) or header.get('country') or '',
        'etd': '', 'invoice': ' / '.join(_values(source, 'contract')), 'origin': 'CHINA', 'receipt': '',
    }
    return {'taskId': record.id, 'header': advice_header, 'lines': lines,
            'purchaseOrderPairs': purchase_order_pairs, 'totals': compute_totals(lines)}
