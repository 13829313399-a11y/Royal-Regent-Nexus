"""Shipping mail import and task creation: factory-scoped, server-computed, no silent guesses."""
import json
import re
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import and_, or_, select

from app.models.shipping_mail import ShippingMailBatch, ShippingMailItem, ShippingTask
from app.services import shipping_links
from app.services.auth import AuthContext, authorization_decision
from app.services.shipping_mail.bill_candidates import has_bill_marker, is_bill_attachment
from app.services.shipping_mail.fields import PARSER_VERSION, normalize_origin_port, terminal_detail
from app.services.shipping_mail.mail_rows import has_value
from app.services.shipping_mail.pipeline import parse_shipping_document, parse_shipping_email
from app.services.shipping_schedule import (
    ShippingRuleError,
    TruckCargo,
    TruckPlan,
    accepts_schedule_contract,
    inner_pack,
    product_name_pair,
    can_transition,
    resolve_planned_ship_date,
    truck_type_format_error,
    validate_warehouse_trips,
)
from app.services.shipping_sheet_numbers import shipping_number
from app.services.transaction_lock import lock_transaction
from app.services.shipping_factories import mail_suggestions, owner_key, schedule_evidence, schedule_owners

# 船务管理只对华兴、华登、华康 A/B/D 开放；华康 C 与集团不显示、也不允许直接写入。
SHIPPING_FACTORIES = ('huaxing', 'huadeng', 'huakang-a', 'huakang-b', 'huakang-d')
PERMISSION = {
    'read': 'shipping:read',
    'import': 'shipping:import',
    'confirm': 'shipping:confirm',
    'write': 'shipping:write',
}
_BILL_ATTACHMENT_RULE = 'SHIP-BL-001'
_IMAGE_PREVIEW_RULE = 'SHIP-IMAGE-PREVIEW'
_SCHEDULE_FILL_RULE = 'SHIP-SCHEDULE-FILL'
_SCHEDULE_FILL_FIELDS = ('product_name', 'country', 'standard', 'brand')
_PACKING_GROUP_PREFIX = 'packing-'


def authorize(user: AuthContext, factory_id: str, action: str = 'read') -> None:
    if factory_id not in SHIPPING_FACTORIES:
        raise HTTPException(422, '船务管理目前只对华兴、华登、华康 A、华康 B、华康 D 开放')
    if not authorization_decision(user, PERMISSION['read'], factory_id)[0]:
        raise HTTPException(403, '没有该厂区船务管理的查看权限')
    if action != 'read' and not authorization_decision(user, PERMISSION[action], factory_id)[0]:
        raise HTTPException(403, '没有该厂区船务管理的相应操作权限')


def _enrich_product_names(db, factory_id: str, items: list[dict]) -> dict[str, list[str]]:
    """Keep the existing import suggestions and record which values came from a code-only lookup."""
    wanted = {str(item.get('product_code') or '').strip() for item in items if not item.get('product_name')}
    wanted.discard('')
    if not wanted:
        return {}
    lookup: dict[str, dict] = {}
    tasks = db.scalars(select(ShippingTask).where(
        ShippingTask.factory_id == factory_id,
        ShippingTask.source == 'schedule',
    )).all()
    for task in tasks:
        for item in _loads(task.items_json):
            if not isinstance(item, dict):
                continue
            code = str(item.get('product_code') or '').strip()
            if code in wanted and item.get('product_name'):
                lookup.setdefault(code, item)
    filled: dict[str, list[str]] = {}
    for index, item in enumerate(items):
        if item.get('product_name'):
            continue
        match = lookup.get(str(item.get('product_code') or '').strip())
        if not match:
            continue
        for field in _SCHEDULE_FILL_FIELDS:
            if not item.get(field) and match.get(field):
                item[field] = match[field]
                filled.setdefault(str(index), []).append(field)
    return filled


def _contract_key(value) -> str:
    return re.sub(r'/\d+$', '', str(value or '').strip()).lower()


def lookup_contract_items(db, factory_id: str, contract: str, *, booking: str | None = None) -> tuple[list[dict], str]:
    """1) factory schedule first; 2) customer order ledger fallback."""
    key = _contract_key(contract)
    if not key:
        return [], ''
    items: list[dict] = []
    identify = owner_key(db, factory_id)
    seen = set()
    tasks = db.scalars(select(ShippingTask).where(
        ShippingTask.factory_id == factory_id,
        ShippingTask.source == 'schedule',
    )).all()
    if booking:
        # A schedule may use its contract as a placeholder until the booking arrives.
        tasks = [task for task in tasks if not task.so_number or _contract_key(task.so_number) == key
                 or task.so_number.strip().casefold() == booking.strip().casefold()]
    evidence = schedule_evidence(db, factory_id, tasks, booking=booking)
    for task in tasks:
        for item in evidence[task.id] if task.id in evidence else _loads(task.items_json):
            if not isinstance(item, dict):
                continue
            if _contract_key(item.get('contract_no')) != key:
                continue
            code = str(item.get('product_code') or '').strip()
            identity = (key, code, identify(item, task.customer), item.get('customer_po'), item.get('quantity'))
            if identity in seen:
                continue
            seen.add(identity)
            items.append({**item, 'customer': item.get('customer') or task.customer})
    if items:
        return items, 'factory_schedule'
    from app.models.customer_order_ledger import OrderLedgerLine
    lines = db.scalars(select(OrderLedgerLine).where(
        OrderLedgerLine.factory_id == factory_id,
        OrderLedgerLine.status == 'active',
    )).all()
    for line in lines:
        data = line.data if isinstance(line.data, dict) else {}
        if _contract_key(data.get('contract_no')) != key:
            continue
        code = str(line.product_no or '').strip()
        identity = (key, code, identify(data, line.customer_name))
        if identity in seen:
            continue
        seen.add(identity)
        items.append({
            'customer': line.customer_name,
            'factory': data.get('factory_name') or '',
            'trading_house': data.get('trading_house') or data.get('trading_company') or data.get('tradingHouse') or data.get('洋行') or '',
            'product_code': code,
            'product_name': data.get('product_name_zh') or data.get('product_name') or '',
            'quantity': line.quantity,
            'cartons': data.get('carton_count'),
            'coefficient': data.get('coefficient') or data.get('pack_qty'),
            **({'inner_pack': count} if (count := inner_pack(data)) else {}),
            'gross_weight': data.get('gross_weight'),
            'net_weight': data.get('net_weight'),
            'cbm': data.get('cbm'),
            'contract_no': data.get('contract_no') or line.reference_no,
            'customer_po': data.get('po_no'),
            'country': data.get('country'),
            'brand': data.get('brand') or data.get('brand_name') or '',
            'consignee': data.get('consignee'),
        })
    return items, ('customer_order_ledger' if items else '')


def preview(factory_id: str, filename: str, raw: bytes, user: AuthContext, db=None) -> dict:
    """Parse one uploaded file without persisting anything."""
    authorize(user, factory_id, 'import')
    filename = _decoded_filename(filename)
    if _is_email_message(raw, filename):
        parsed = parse_shipping_email(raw, filename, factory_id=factory_id)
    else:
        result = parse_shipping_document(raw, filename, factory_id=factory_id)
        parsed = {
            'filename': filename,
            'subject': '',
            'sender': '',
            'received_at': '',
            'fields': result['fields'],
            'items': result['items'],
            'attachments': [result],
            'warnings': result['warnings'],
            'rule_trace': [],
            'parser_version': result['parser_version'],
            'status': result['status'],
        }
    if db is not None and not parsed.get('items'):
        contract = str((parsed.get('fields') or {}).get('contract_no') or '').strip()
        if contract:
            found, source = lookup_contract_items(db, factory_id, contract, booking=parsed['fields'].get('so_number') or '')
            if found:
                parsed['items'] = found
                parsed.setdefault('warnings', []).append(
                    f'已按合同号 {contract} 从'
                    + ('工厂排期' if source == 'factory_schedule' else '厂区总排期')
                    + f'带出 {len(found)} 行货物明细'
                )
                parsed['cargo_source'] = source
    if db is not None and parsed.get('items'):
        _enrich_product_names(db, factory_id, parsed['items'])
        mail_suggestions(db, factory_id, [parsed])
    return parsed


def create_batch(db, user: AuthContext, factory_id: str, files: list[tuple[str, bytes]], *,
                 duplicate_confirmation: str = '') -> dict:
    authorize(user, factory_id, 'import')
    can_recover_transport = all(authorization_decision(user, PERMISSION[action], factory_id)[0]
                                for action in ('confirm', 'write'))
    return create_batch_internal(db, factory_id, files, created_by=user.id, source='upload',
                                 recover_transport=can_recover_transport, duplicate_confirmation=duplicate_confirmation)


def _other_site_duplicates(db, factory_id: str, fingerprints: list[str]) -> list[int]:
    """Check presence only. Never load another factory's mail, filenames or identifiers."""
    unique = sorted(set(fingerprints))
    # Site lock already reserves SQLite's writer. PostgreSQL needs a common lock
    # for concurrent imports of the same content at two different factories.
    if db.get_bind().dialect.name == 'postgresql':
        for key in unique:
            lock_transaction(db, 'shipping-mail-original', key)
    local, elsewhere = set(), set()
    for key, is_local in db.execute(
        select(ShippingMailItem.fingerprint, ShippingMailItem.factory_id == factory_id)
        .where(ShippingMailItem.fingerprint.in_(unique)).distinct()
    ):
        (local if is_local else elsewhere).add(key)
    # A previously confirmed independent copy continues to use local deduplication.
    foreign_only = elsewhere - local
    return [index for index, key in enumerate(fingerprints) if key in foreign_only]


def create_batch_internal(
    db, factory_id: str, files: list[tuple[str, bytes]], *, created_by: str, source: str = 'upload',
    recover_transport: bool = False, commit: bool = True, duplicate_confirmation: str = '',
) -> dict:
    """Persist one batch without authorization; callers must authorize first or be a system worker."""
    if not files:
        raise HTTPException(422, '请至少上传一封邮件')
    now = _now()
    batch = ShippingMailBatch(
        id=_new_id('batch'), factory_id=factory_id, source=source,
        filename='', status='pending',
        total_count=0, parsed_count=0, failed_count=0, parser_version=PARSER_VERSION,
        created_by=created_by, created_at=now,
    )
    parsed_items = [_build_item(factory_id, batch.id, filename, raw, now) for filename, raw in files]
    lock_transaction(db, 'shipping-mail-records', factory_id)
    digests = [item.fingerprint for item in parsed_items]
    conflicts = _other_site_duplicates(db, factory_id, digests)
    if conflicts and source == 'upload':
        # Bind the acknowledgement to the selected factory, operator and exact
        # batch. A changed file, order or set of conflicts requires a new review.
        scope = [factory_id, created_by, [name for name, _ in files], digests, conflicts]
        confirmation = sha256(_dump(scope).encode()).hexdigest()
        if duplicate_confirmation != confirmation:
            raise HTTPException(409, {
                'code': 'shipping_duplicate_confirmation', 'indices': conflicts, 'confirmation': confirmation,
                'message': '其他厂区已收录相同原件，本批尚未保存。请核对当前厂区后再确认。',
            })
    skipped = set(conflicts) if source == 'imap' else set()
    db.add(batch)
    db.flush()
    items = []
    fingerprints = set()
    existing_items = {}
    seen = 0
    for index, (item, (filename, raw)) in enumerate(zip(parsed_items, files)):
        if index in skipped:
            continue
        if item.fingerprint:
            if item.fingerprint in fingerprints:
                seen += 1
                continue
            local_query = select(ShippingMailItem).where(
                ShippingMailItem.factory_id == factory_id,
                ShippingMailItem.fingerprint == item.fingerprint,
            )
            # An unsuccessful upload still counts as an original across sites.
            # Within its own site a standalone document can be retried after OCR
            # or parser failure. Do not recapture already imported EML attachments.
            if source == 'upload' and not _is_email_message(raw, item.filename):
                local_query = local_query.where(ShippingMailItem.status.not_in(('failed', 'needs_ocr')))
            duplicate = db.scalar(local_query)
            if duplicate:
                if source == 'imap':
                    _restore_bill_attachment(db, duplicate, item)
                elif source == 'upload':
                    if recover_transport:
                        _recover_transport(duplicate, item, created_by)
                    existing_items[duplicate.id] = duplicate
                seen += 1
                continue
            fingerprints.add(item.fingerprint)
        if not _loads(item.items_json):
            fields = _loads(item.fields_json)
            contract = str((fields or {}).get('contract_no') or '').strip()
            if contract:
                found, match_source = lookup_contract_items(db, factory_id, contract, booking=fields.get('so_number') or '')
                if found:
                    item.items_json = _dump(found)
                    warnings = _loads(item.warnings_json)
                    warnings.append(
                        f'已按合同号 {contract} 从'
                        + ('工厂排期' if match_source == 'factory_schedule' else '厂区总排期')
                        + f'带出 {len(found)} 行货物明细'
                    )
                    item.warnings_json = _dump(warnings)
        item_list = _loads(item.items_json)
        if item_list:
            filled = _enrich_product_names(db, factory_id, item_list)
            if filled:
                trace = _loads(item.trace_json)
                trace.append({'rule_id': _SCHEDULE_FILL_RULE, 'result': {'fields_by_index': filled}})
                item.trace_json = _dump(trace)
            item.items_json = _dump(item_list)
        db.add(item)
        items.append(item)
        if item.filename.lower().endswith('.eml') or _is_email_message(raw, item.filename):
            from app.services.shipping_customs import capture_from_eml
            capture_from_eml(db, factory_id, item.id, raw, _loads(item.fields_json))
        batch.total_count += 1
        if item.status == 'failed':
            batch.failed_count += 1
        else:
            batch.parsed_count += 1
    batch.filename = ', '.join(item.filename for item in items)[:500]
    if not items:
        db.delete(batch)
    elif batch.failed_count == batch.total_count:
        batch.status = 'failed'
    if commit:
        db.commit()
    else:
        db.flush()
    result = {'batch': _batch_dict(batch) if items else None, 'items': [_item_dict(item) for item in items], 'duplicates': seen}
    if skipped:
        result['skipped_cross_factory'] = len(skipped)
    if source == 'upload':
        mail_suggestions(db, factory_id, result['items'])
    if existing_items:
        result['existing_items'] = _verified_items(db, factory_id, list(existing_items.values()))
    return result


def _recover_transport(previous: ShippingMailItem, parsed: ShippingMailItem, actor: str) -> None:
    """Repair missing carrier data and legacy remark text only on an identical upload."""
    suffix = Path(previous.filename).suffix.lower()
    if (previous.status not in ('pending', 'confirmed') or parsed.status != 'pending'
            or suffix not in ('.pdf', '.eml') or suffix != Path(parsed.filename).suffix.lower()):
        return
    fields = _loads(previous.fields_json)
    fresh = _loads(parsed.fields_json)
    trace = _loads(previous.trace_json or '[]')
    if (not isinstance(fields, dict) or not isinstance(fresh, dict) or not isinstance(trace, list)
            or not fresh.get('so_number') or fresh['so_number'] != fields.get('so_number')):
        return
    changes = {}
    if not (fields.get('transport_company') or fields.get('transportCompany')) and fresh.get('transport_company'):
        changes['transport_company'] = fresh['transport_company']

    old = str(fields.get('terminal') or '').strip()
    terminal = str(fresh.get('terminal') or '').strip()
    # Older parsers treated “码头政策…” inside COSCO's SOC instructions as a field.
    if (fresh.get('booking_issuer') and fresh.get('terminal_source') == 'label' and terminal.endswith('码头')
            and (not old or re.match(r'^(?:政策(?:是|要求)|单票申请[，,]|批复后)', old))):
        changes['terminal'] = terminal
        changes['terminal_source'] = 'label'
        if fields.get('table_name') in (None, '', f'{old or fields.get("port") or "待定码头"}SO排期表'):
            changes['table_name'] = fresh['table_name']
    if not changes:
        return
    if fresh.get('booking_issuer') and not fields.get('booking_issuer'):
        changes['booking_issuer'] = fresh['booking_issuer']
    fields.update(changes)
    previous.fields_json = _dump(fields)
    previous.updated_at = parsed.created_at
    recovered = {**changes, 'parser_version': PARSER_VERSION, 'updated_at': previous.updated_at, 'updated_by': actor}
    if 'terminal' in changes:
        recovered['previous_terminal'] = old
    trace.append({'rule_id': 'SHIP-TRANSPORT-RECOVER', 'result': recovered})
    previous.trace_json = _dump(trace)


def _mail_received_time(value: str) -> str:
    # A batch shares one import timestamp. Compare mail dates only when a time zone is known.
    if not value:
        return ''
    try:
        received = parsedate_to_datetime(value)
        return received.astimezone(timezone.utc).isoformat() if received.tzinfo else ''
    except (TypeError, ValueError, OverflowError):
        return ''


def list_mail_carriers(db, user: AuthContext, factory_id: str) -> list[str]:
    """Use the saved mail field, never a ship name, a dispatch company or a sheet default."""
    authorize(user, factory_id, 'read')
    query = (
        select(ShippingMailItem.fields_json, ShippingMailItem.created_at, ShippingMailItem.received_at)
        .join(ShippingMailBatch, ShippingMailBatch.id == ShippingMailItem.batch_id)
        .where(
            ShippingMailItem.factory_id == factory_id, ShippingMailBatch.factory_id == factory_id,
            # The body can explicitly name a carrier while a separate attachment still needs OCR.
            ShippingMailItem.status.in_(('pending', 'confirmed', 'needs_review', 'needs_ocr')),
        )
    )
    names: dict[str, tuple[str, str, str]] = {}
    for raw, created, received in db.execute(query).yield_per(200):
        fields = _loads(raw)
        if not isinstance(fields, dict):
            continue
        value = fields.get('transport_company')
        if not value or (isinstance(value, str) and not value.strip()):
            value = fields.get('transportCompany')
        if not isinstance(value, str) or len(value) > 200 or re.search(r'[;；\r\n]', value):
            continue
        name = ' '.join(value.split())
        normalized = unicodedata.normalize('NFKC', name)
        if (not has_value(normalized) or not any(c.isalpha() for c in normalized)
                or normalized.lower() in ('unknown', 'null', '未识别', '未知', '未填写', '未指定')):
            continue
        # Keep the most recent spelling, including slashes such as in Maersk A/S.
        key = re.sub(r'[\s.,，。]+', '', normalized).lower()
        candidate = (created, _mail_received_time(received), name)
        if key not in names or candidate > names[key]:
            names[key] = candidate
    return [name for _, _, name in sorted(names.values(), reverse=True)]


def _mail_match_key(value) -> str:
    value = unicodedata.normalize('NFKC', str(value or ''))
    value = re.sub(r'[\s\u200b\ufeff]+', '', value).upper()
    return re.sub(r'[‐‑‒–—−]', '-', value)


def _mail_identifier(value) -> str:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return ''
    number = str(value).strip()
    key = _mail_match_key(number)
    if (not has_value(key) or not shipping_links._key(key) or not any(c.isalnum() for c in key)
            or key in ('UNKNOWN', '未识别', '未知', '未填写', '未指定', '未填SO', '无SO', '看右侧')
            or re.search(r'[\r\n,，;；、|@]', number)):
        return ''
    return number


def _exclude_schedule_fills(item, fields: dict, rows: list[dict]) -> None:
    """Work on freshly decoded rows, before any SO filtering changes their original positions."""
    trace = next((entry.get('result') for entry in shipping_links._rows(item.trace_json)
                  if entry.get('rule_id') == _SCHEDULE_FILL_RULE), None)
    filled = trace.get('fields_by_index') if isinstance(trace, dict) else None
    for index, row in enumerate(rows):
        if isinstance(filled, dict):
            names = filled.get(str(index), [])
            if not isinstance(names, list):
                continue
        elif (row.get('source_file') and item.parser_version in ('2026-11-23.p8', '2026-11-23.p9')
              and (row.get('country') or row.get('brand') or row.get('standard'))):
            # These packing parsers did not read country or brand. The lookup
            # only ever ran on an empty name, and always supplied a name first.
            names = _SCHEDULE_FILL_FIELDS
        elif (fields.get('booking_format') == 'Delivery Order' and 'remark' in row
              and 'source_file' not in row and 'factory' not in row):
            # Delivery notices extract identifiers and amounts, never row names or brands.
            names = _SCHEDULE_FILL_FIELDS
        elif row.get('source_file') and row.get('standard'):
            # Later packing sheets can have a genuine country/brand but never a standard.
            names = ('product_name',)
        else:
            continue
        for name in _SCHEDULE_FILL_FIELDS:
            if name in names:
                row.pop(name, None)


def _mail_so_pairs(item, *, detail: bool = False) -> dict[tuple[str, str], tuple[dict, list[dict]]]:
    """Keep each packing line with its own booking. Ignore cargo copied from schedules or ledgers."""
    fields = _loads(item.fields_json)
    if not isinstance(fields, dict) or (fields.get('ambiguous_booking') and item.status != 'confirmed'):
        return {}
    booking = (_mail_identifier(fields.get('so_number')) or _mail_identifier(fields.get('booking_no'))
               or _mail_identifier(fields.get('container_so')))
    contract = _mail_identifier(fields.get('contract_no'))
    contract_key = _mail_match_key(contract)
    rows = shipping_links._mail_rows(item)
    if detail and rows:
        _exclude_schedule_fills(item, fields, rows)
    lines = [
        (_mail_identifier(row.get('booking_no')) or _mail_identifier(row.get('so_number')),
         _mail_identifier(row.get('contract_no')), row)
        for row in rows
    ]
    numbers = {number.casefold() for number, _, _ in lines if number}
    pairs = [(booking, contract, None)] if booking else []
    single_ticket = numbers <= {booking.casefold()}
    corrected = booking and item.status == 'confirmed' and len(numbers) == 1
    for number, reference, row in lines:
        # Keep the SO choice but never assign ambiguous cargo through a header fallback.
        if ((not number and (row.get('booking_no') or row.get('so_number')))
                or (not reference and row.get('contract_no'))):
            row = None
        # A manual correction can leave the original booking in the attachment.
        if corrected or single_ticket:
            number = booking
        if not booking and len(numbers) == 1:
            reference = reference or contract
        if number:
            pairs.append((number, reference, row))

    # Only a single explicit header contract can fill an unlabelled line. A sibling
    # line's contract is not evidence for that row, even on the same booking.
    identified: dict[str, set[str]] = {}
    for number, reference, _ in pairs:
        if reference:
            identified.setdefault(number.casefold(), set()).add(_mail_match_key(reference))
    unique = {}
    grouped: dict[tuple[str, str], list[dict]] = {}
    for number, reference, row in pairs:
        key = number.casefold()
        if not reference and key in identified:
            if key != booking.casefold() or identified[key] != {contract_key}:
                continue
            reference = contract
        pair = unique.setdefault((key, _mail_match_key(reference)), (number, reference))
        cargo = grouped.setdefault(pair, [])
        if row is not None:
            cargo.append(row)

    # A packing-only message may have no booking or contract on its header.
    # Never supply another candidate's PO, customer or cargo through that header.
    header = (booking, contract)
    if len(grouped) == 1:
        number, reference = next(iter(grouped))
        if (not booking or number == booking) and (not contract or _mail_match_key(reference) == contract_key):
            header = (number, reference)
    return {pair: (fields if pair == header else {}, rows) for pair, rows in grouped.items()}


def _mail_so_query(user: AuthContext, factory_id: str):
    authorize(user, factory_id, 'read')
    item, batch = ShippingMailItem, ShippingMailBatch
    return (
        select(item.id, item.batch_id, batch.source, item.filename, item.subject, item.received_at,
               item.created_at, item.status, item.fields_json, item.items_json, item.warnings_json)
        .join(batch, batch.id == item.batch_id)
        .where(item.factory_id == factory_id, batch.factory_id == factory_id,
               batch.source.in_(('imap', 'upload')),
               item.status.in_(('pending', 'confirmed', 'needs_ocr', 'needs_review')))
    )


def list_mail_so_candidates(db, user: AuthContext, factory_id: str) -> list[dict]:
    query = _mail_so_query(user, factory_id)
    rows = []
    for mail in db.execute(query).yield_per(200):
        for number, contract in _mail_so_pairs(mail):
            rows.append({
                'id': mail.id, 'batch_id': mail.batch_id, 'source': mail.source, 'filename': mail.filename,
                'subject': mail.subject, 'received_at': mail.received_at, 'created_at': mail.created_at,
                'status': mail.status, 'contract_no': contract, 'so_number': number,
            })
    return sorted(rows, key=lambda r: (r['created_at'], _mail_received_time(r['received_at']), r['id']), reverse=True)


def _mail_cargo_fields(row: dict) -> dict:
    """Project only shipment values. Keep totals, per-carton rates and dimensions in their original units."""
    result = {}
    for key in ('trading_house', 'client', 'customer', 'customer_po', 'po_no', 'product_code', 'declare_code',
                'product_name', 'product_name_zh', 'product_name_en', 'country', 'destination_country', 'brand'):
        value = row.get(key)
        if type(value) in (str, int) and value != '':
            result[key] = str(value)
    for key in ('quantity', 'coefficient', 'inner_pack', 'cartons', 'gross_weight', 'net_weight', 'cbm',
                'gross_per_carton', 'net_per_carton', 'carton_volume', 'cbm_per_carton',
                'carton_length', 'carton_width', 'carton_height'):
        value = row.get(key)
        if key == 'coefficient' and value in (None, ''):
            value = next((row[k] for k in ('packing', 'pack_qty', 'pieces_per_carton')
                          if row.get(k) not in (None, '')), None)
        if not isinstance(value, bool) and (number := shipping_number(value)) is not None:
            result[key] = number
    return result


def mail_so_candidate_detail(db, user: AuthContext, factory_id: str, item_id: str, batch_id: str,
                             so_number: str, contract_no: str) -> dict:
    query = _mail_so_query(user, factory_id).add_columns(ShippingMailItem.trace_json, ShippingMailBatch.parser_version)
    query = query.where(ShippingMailItem.id == item_id, ShippingMailItem.batch_id == batch_id)
    mail = db.execute(query).one_or_none()
    if mail is None:
        raise HTTPException(404, '邮件记录不存在，请重新选择本厂邮件')
    selection = _mail_so_pairs(mail, detail=True).get((so_number, contract_no))
    if selection is None:
        raise HTTPException(409, '邮件的合同号或 SO 已变更，请重新选择邮件')
    fields, rows = selection
    return {
        'sourceFactoryId': factory_id, 'id': mail.id, 'batch_id': mail.batch_id,
        'so_number': so_number, 'contract_no': contract_no,
        'fields': {**_mail_cargo_fields(fields), 'contract_no': contract_no, 'so_number': so_number},
        'items': [{**_mail_cargo_fields(row), 'contract_no': contract_no, 'booking_no': so_number} for row in rows],
    }


def list_synced_mail_summaries(db, user: AuthContext, factory_id: str) -> list[dict]:
    """Only a task's direct source can be represented by its generated sheet.

    A forwarded email that reused the task still needs its own entry.
    """
    authorize(user, factory_id, 'read')
    query = (
        select(ShippingMailItem.id, ShippingMailItem.batch_id, ShippingMailItem.filename,
               ShippingMailItem.subject, ShippingMailItem.status, ShippingMailItem.created_at,
               ShippingMailItem.received_at, ShippingTask.id.label('task_id'))
        .join(ShippingMailBatch, ShippingMailBatch.id == ShippingMailItem.batch_id)
        .outerjoin(ShippingTask, and_(ShippingTask.factory_id == factory_id,
                                     ShippingTask.mail_item_id == ShippingMailItem.id))
        .where(ShippingMailItem.factory_id == factory_id, ShippingMailBatch.factory_id == factory_id,
               ShippingMailBatch.source == 'imap')
    )
    items: dict[tuple[str, str, str], dict] = {}
    for row in db.execute(query).yield_per(200):
        key = (row.created_at, _mail_received_time(row.received_at), row.id)
        if key not in items:
            items[key] = {
                'factory_id': factory_id, 'id': row.id, 'batch_id': row.batch_id, 'filename': row.filename,
                'subject': row.subject, 'status': row.status, 'created_at': row.created_at, 'task_ids': [],
            }
        if row.task_id:
            items[key]['task_ids'].append(row.task_id)
    return [items[key] for key in sorted(items, reverse=True)]


def list_batches(db, user: AuthContext, factory_id: str) -> list[dict]:
    authorize(user, factory_id, 'read')
    rows = db.scalars(
        select(ShippingMailBatch)
        .where(ShippingMailBatch.factory_id == factory_id)
        .order_by(ShippingMailBatch.created_at.desc())
        .limit(50)
    ).all()
    labels: dict[str, tuple[str, str]] = {}
    if rows:
        for item in db.execute(
            select(ShippingMailItem.batch_id, ShippingMailItem.subject, ShippingMailItem.sender)
            .where(ShippingMailItem.factory_id == factory_id, ShippingMailItem.batch_id.in_([row.id for row in rows]))
            .order_by(ShippingMailItem.created_at)
        ).all():
            labels.setdefault(item.batch_id, (item.subject, item.sender))
    return [_batch_dict(row, *labels.get(row.id, ('', ''))) for row in rows]


def _bill_attachment_trace(item: ShippingMailItem) -> dict:
    return next(
        (entry for entry in _loads(item.trace_json) or [] if entry.get('rule_id') == _BILL_ATTACHMENT_RULE),
        {},
    )


def _restore_bill_attachment(db, previous: ShippingMailItem, parsed: ShippingMailItem) -> None:
    trace = _bill_attachment_trace(parsed)
    if not trace or _bill_attachment_trace(previous):
        return
    batch = db.get(ShippingMailBatch, previous.batch_id)
    if batch is not None and batch.source == 'imap' and batch.factory_id == previous.factory_id:
        previous.trace_json = _dump([*(_loads(previous.trace_json) or []), trace])


def list_bill_mail_candidates(db, user: AuthContext, factory_id: str) -> dict:
    authorize(user, factory_id, 'read')
    limit = 200
    query = (
        select(ShippingMailItem)
        .join(ShippingMailBatch, ShippingMailBatch.id == ShippingMailItem.batch_id)
        .where(
            ShippingMailItem.factory_id == factory_id,
            ShippingMailBatch.factory_id == factory_id,
            ShippingMailBatch.source == 'imap',
            ShippingMailItem.status != 'failed',
        )
        .order_by(ShippingMailItem.created_at.desc(), ShippingMailItem.received_at.desc(), ShippingMailItem.id.desc())
        .execution_options(yield_per=100)
    )
    rows = []
    with db.scalars(query) as items:
        for item in items:
            fields = _loads(item.fields_json) or {}
            details = _bill_attachment_trace(item).get('result', {})
            attachment = details.get('attachment', '')
            if not attachment and fields.get('cargo_source') == 'attachment':
                attachment_names = (str(line.get('source_file') or '') for line in _loads(item.items_json) or [])
                attachment = next((name for name in attachment_names if is_bill_attachment(name)), '')
            if not attachment and not has_bill_marker(item.subject):
                continue
            if len(rows) == limit:
                return {'rows': rows, 'truncated': True}
            rows.append({
                'id': item.id, 'subject': item.subject, 'sender': item.sender,
                'customer': str(fields.get('customer') or ''),
                'contract_no': str(fields.get('contract_no') or ''),
                'attachment': attachment,
                'cartons': details.get('cartons'),
                'cbm': details.get('cbm'),
            })
    return {'rows': rows, 'truncated': False}


def _bill_cargo_total(cargo: list[dict], key: str) -> int | float | None:
    if not cargo:
        return None
    total = 0.0
    for line in cargo:
        amount = shipping_number(line.get(key))
        if amount is None or amount < 0 or (key == 'cartons' and not amount.is_integer()):
            return None
        total += amount
    if shipping_number(total) is None:
        return None
    return int(total) if key == 'cartons' else round(total, 2)


def delete_batch(db, user: AuthContext, batch_id: str, factory_id: str) -> dict:
    authorize(user, factory_id, 'write')
    lock_transaction(db, 'shipping-mail-records', factory_id)
    batch = _load_batch(db, batch_id, factory_id)
    items = db.scalars(select(ShippingMailItem).where(
        ShippingMailItem.batch_id == batch.id, ShippingMailItem.factory_id == factory_id,
    )).all()
    item_ids = [item.id for item in items]
    if item_ids:
        tasks = db.scalars(select(ShippingTask).where(
            ShippingTask.factory_id == factory_id, ShippingTask.mail_item_id.in_(item_ids),
        )).all()
        schedules = {t.mail_item_id: t.id for t in tasks if t.source == 'schedule'}
        for task in tasks:
            if task.source == 'mail' and task.mail_item_id in schedules and not shipping_links._packing(task):
                # Retain the original task for its saved sheets, not as a second active schedule.
                task.source_group_key = schedules[task.mail_item_id]
            task.mail_item_id = None
        for item in items:
            db.delete(item)
    db.delete(batch)
    db.commit()
    return {'deleted': True, 'items': len(items)}


def batch_detail(db, user: AuthContext, batch_id: str, factory_id: str) -> dict:
    authorize(user, factory_id, 'read')
    batch = _load_batch(db, batch_id, factory_id)
    items = db.scalars(
        select(ShippingMailItem).where(ShippingMailItem.batch_id == batch.id,
                                       ShippingMailItem.factory_id == factory_id).order_by(ShippingMailItem.created_at)
    ).all()
    return {'batch': _batch_dict(batch), 'items': _verified_items(db, factory_id, items)}


def _verified_items(db, factory_id, items):
    links = shipping_links.verified_item_links(db, factory_id, items)
    return mail_suggestions(db, factory_id, [{**_item_dict(item), 'task_ids': links.get(item.id, [])} for item in items])


def task_fields(db, task) -> dict:
    """Only a stored association supplies mail fields. An SO alone may name several bookings."""
    item = db.get(ShippingMailItem, task.mail_item_id) if task.mail_item_id else None
    if item is None or item.factory_id != task.factory_id:
        return {}
    fields = json.loads(item.fields_json or '{}')
    if task.mail_item_id == item.id and task.source_group_key.startswith(_PACKING_GROUP_PREFIX):
        fields.update(so_number=task.so_number, booking_no=task.so_number)
    if item.received_at:
        fields['received_at'] = item.received_at
    return fields


def confirm_batch(db, user: AuthContext, batch_id: str, factory_id: str, item_ids: list[str],
                  overrides: dict | None = None, modules: list[str] | None = None) -> dict:
    authorize(user, factory_id, 'confirm')
    if modules:
        # The optional document generation can replace existing documents.
        # Check it before confirming any items or mutating a schedule.
        authorize(user, factory_id, 'write')
    lock_transaction(db, 'shipping-mail-records', factory_id)
    batch = _load_batch(db, batch_id, factory_id)
    if not item_ids:
        raise HTTPException(422, '请选择要确认的邮件')
    items = db.scalars(
        select(ShippingMailItem).where(
            ShippingMailItem.factory_id == factory_id, ShippingMailItem.batch_id == batch.id,
            ShippingMailItem.id.in_(item_ids),
        )
    ).all()
    if len(items) != len(set(item_ids)):
        raise HTTPException(404, '部分邮件不存在或不属于该批次')
    linker = shipping_links.Linker(db, factory_id)
    pending = []
    for item in items:
        if item.status != 'pending':
            raise HTTPException(409, f'{item.filename} 当前状态为 {item.status}，不能建任务')
        fields = _loads(item.fields_json)
        if overrides:
            original_port = normalize_origin_port(str(fields.get('from_port') or fields.get('port') or ''))
            old_booking = str(fields.get('so_number') or '').strip()
            old_terminal = str(fields.get('terminal') or '').strip()
            has_mail_booking = batch.source == 'imap' and 'booking_no' in fields
            changed = False
            for key, value in overrides.items():
                if value not in (None, ''):
                    fields[key] = value
                    changed = True
            if changed:
                # The DK header reads booking_no first. A separately labelled container S/O is independent.
                corrected = str(overrides.get('so_number') or '').strip()
                if has_mail_booking and corrected and corrected != fields['booking_no']:
                    fields['booking_no'] = corrected
                if (old_booking and old_booking != fields.get('so_number')) or old_terminal != str(fields.get('terminal') or '').strip():
                    fields.pop('terminal_address', None)
                    fields.pop('empty_pickup', None)
                    if old_booking and old_booking != fields.get('so_number'):
                        fields['origin_port_edited'] = True
                if str(overrides.get('from_port') or '').strip():
                    fields['port'] = normalize_origin_port(str(fields['from_port']))[:64]
                    if fields['port'] != original_port:
                        fields['origin_port_edited'] = True
                item.fields_json = json.dumps(fields, ensure_ascii=False)
        if not str(fields.get('so_number') or '').strip():
            raise HTTPException(422, f'{item.filename} 缺少 SO/BN 订舱号，请人工补充后再确认')
        planned = resolve_planned_ship_date(
            ship_date=fields.get('ship_date', ''),
            cutoff_date=fields.get('cutoff_date', ''),
            si_deadline=fields.get('si_deadline', ''),
            received_at=item.received_at,
        )
        if planned is None and overrides:
            planned = date.today()
        if planned is None:
            raise HTTPException(422, f'{item.filename} 缺少可用日期：需要明确出货日或截关/SI 截止时间')
        pending.append((item, planned))
    tasks = list(dict.fromkeys(task for task, _ in linker.confirm_all(pending, user.id)))
    _update_batch_confirmation(db, batch)
    db.commit()
    if modules:
        try:
            from app.services.shipping_autogen import generate_for_task
            module_map = {'so': {'so_dk'}, 'truck': {'truck_buzzbee', 'truck_bulk'}, 'supplement': {'supplement'}}
            selected: set[str] = set()
            for module in modules:
                selected.update(module_map.get(module, set()))
            for task in tasks:
                generate_for_task(db, user, factory_id, task.id, selected)
        except Exception:  # noqa: BLE001 - generation must not fail the confirmation
            pass
    return {'batch': _batch_dict(batch), 'tasks': [_task_dict(task) for task in tasks]}


def import_packing_schedule(db, user: AuthContext, batch_id: str, factory_id: str, item_id: str) -> dict:
    authorize(user, factory_id, 'confirm')
    lock_transaction(db, 'shipping-mail-records', factory_id)
    batch = _load_batch(db, batch_id, factory_id)
    item = db.scalar(select(ShippingMailItem).where(
        ShippingMailItem.id == item_id, ShippingMailItem.batch_id == batch.id,
        ShippingMailItem.factory_id == factory_id,
    ))
    if item is None:
        raise HTTPException(404, '解析记录不存在或不属于该批次')
    if item.status == 'confirmed':
        task_ids = shipping_links.verified_item_links(db, factory_id, [item]).get(item.id, [])
        existing = {task.id: task for task in db.scalars(select(ShippingTask).where(
            ShippingTask.factory_id == factory_id, ShippingTask.id.in_(task_ids),
            ShippingTask.source.in_(('mail', 'schedule')),
        ))}
        if not task_ids or len(existing) != len(task_ids):
            raise HTTPException(409, '此记录关联的排期已缺失，请核对工厂排期')
        return {'batch': _batch_dict(batch), 'tasks': [_task_dict(existing[task_id]) for task_id in task_ids]}
    if item.status not in ('pending', 'needs_review'):
        raise HTTPException(409, '此解析记录暂时无法导入工厂排期')

    rows = _packing_schedule_rows(item, _loads(item.items_json) or [], _loads(item.trace_json) or [])
    if not rows:
        if factory_id == 'huakang-a':
            raise HTTPException(422, '没有可导入的装箱明细，请核对每行的合同号、订舱号和货号')
        raise HTTPException(422, '此解析记录没有可整表导入的装箱明细，请核对每行的订舱号和货号')
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(str(row['booking_no']).strip(), []).append(row)

    tasks = []
    warnings = _loads(item.warnings_json) or []
    for booking, lines in groups.items():
        clients = {str(line.get('client') or '').strip() for line in lines} - {''}
        task = _new_task(
            factory_id=factory_id, fields={'so_number': booking, 'customer': next(iter(clients)) if len(clients) == 1 else ''},
            items=lines, source='mail', mail_item_id=item.id, warnings=warnings, planned=None,
        )
        task.source_group_key = f'{_PACKING_GROUP_PREFIX}{sha256(booking.encode()).hexdigest()[:40]}'
        tasks.append(task)
    db.add_all(tasks)
    item.status = 'confirmed'
    item.task_ids_json = _dump([task.id for task in tasks])
    item.updated_at = _now()
    _update_batch_confirmation(db, batch)
    db.commit()
    return {'batch': _batch_dict(batch), 'tasks': [_task_dict(task) for task in tasks]}


def _packing_schedule_rows(item: ShippingMailItem, rows: list, trace: list) -> list[dict]:
    if not rows or not all(
        isinstance(row, dict)
        and 0 < len(str(row.get('booking_no') or '').strip()) <= 64
        and str(row.get('product_code') or '').strip()
        for row in rows
    ):
        return []
    rows = [row for row in rows if accepts_schedule_contract(item.factory_id, row.get('contract_no'))]
    if any(entry.get('rule_id') == _IMAGE_PREVIEW_RULE
           and entry.get('result', {}).get('layout') == 'cfs_packing_list' for entry in trace):
        return rows
    if not all(re.search(r'\.xls[xm]?$', str(row.get('source_file') or ''), re.I) for row in rows):
        return []
    fields = _loads(item.fields_json) or {}
    declared_booking = str(fields.get('so_number') or fields.get('booking_no') or '').strip()
    return [] if declared_booking else rows


def _update_batch_confirmation(db, batch: ShippingMailBatch) -> None:
    db.flush()
    unfinished = db.scalar(select(ShippingMailItem.id).where(
        ShippingMailItem.batch_id == batch.id, ShippingMailItem.factory_id == batch.factory_id,
        ShippingMailItem.status.not_in(('confirmed', 'failed')),
    ).limit(1))
    batch.status = 'pending' if unfinished else 'confirmed'


def _factory_schedule_tasks(factory_id: str):
    return select(ShippingTask).where(
        ShippingTask.factory_id == factory_id, ShippingTask.source.in_(('schedule', 'mail')),
    )


def _schedule_pair(contract_no, product_code) -> tuple[str, str]:
    return (str(contract_no or '').strip().lower(), str(product_code or '').strip().lower())


def schedule_rows(
    db, user: AuthContext, factory_id: str, *, contract_no: str | None = None, product_code: str | None = None,
) -> dict:
    """工厂排期单按 合同号 × 备案货号 拆行，供页面直接展示两个编号。"""
    authorize(user, factory_id, 'read')
    pair = None
    contract_only = contract_no is not None and product_code is None
    if contract_no is not None or product_code is not None:
        pair = _schedule_pair(contract_no, product_code)
        if not pair[0] or (not contract_only and not pair[1]):
            raise HTTPException(422, '请填写合同号和备案货号')
    # Large imports can spill SQLite's sort of rows containing items_json to a temporary file.
    # This endpoint already reads every matching task, so sort the loaded references instead.
    tasks = sorted(
        db.scalars(_factory_schedule_tasks(factory_id)),
        key=lambda task: (task.planned_ship_date, task.created_at),
        reverse=True,
    )
    evidence = schedule_evidence(db, factory_id, tasks) if pair else {}
    rows = expand_schedule_rows(
        shipping_links.visible_tasks(tasks), {pair} if pair and not contract_only else None,
        evidence=evidence, contract=pair[0] if contract_only else None,
    )
    if pair:
        matched = {row['task_id'] for row in rows}
        mail_sos = shipping_links.confirmed_mail_sos(db, factory_id, (t for t in tasks if t.id in matched))
        for row in rows:
            if number := mail_sos.get(row['task_id']):
                row['mail_so'] = number
        schedule_owners(db, factory_id, rows)
    if not pair:
        origins = {t.mail_item_id: t.id for t in tasks if t.source == 'mail' and t.mail_item_id
                   and not shipping_links._packing(t)}
        aliases = {t.id: origins[t.mail_item_id] for t in tasks
                   if t.source == 'schedule' and t.mail_item_id in origins}
        for row in rows:
            if row['task_id'] in aliases:
                row['mail_task_id'] = aliases[row['task_id']]
    return {'rows': rows, 'tasks': len({row['task_id'] for row in rows})}


def expand_schedule_rows(tasks, pairs: set[tuple[str, str]] | None = None, *, evidence=None,
                         contract: str | None = None) -> list[dict]:
    """One row per item so a 备案货号 with several 合同号 appears as several rows."""
    rows: list[dict] = []
    listing = pairs is None and contract is None
    for task in tasks:
        if contract is not None and task.status in ('cancelled', 'completed'):
            continue
        items = evidence[task.id] if evidence and task.id in evidence else _loads(task.items_json)
        exportable = [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
        # Mail tasks can own generated documents with no order lines. Keep the
        # task intact and apply the factory's contract rule to any fallback row.
        if not exportable and listing:
            exportable = [{}]
        for item in exportable:
            if not accepts_schedule_contract(task.factory_id, item.get('contract_no')):
                continue
            if not listing:
                identifiers = _schedule_pair(item.get('contract_no'), item.get('product_code'))
                if contract is not None and (identifiers[0] != contract or not identifiers[1]):
                    continue
                if pairs is not None and identifiers not in pairs:
                    continue
            row = _schedule_row(task, item)
            if names := product_name_pair(item):
                row['schedule_product_names'] = names
            # Paired contract/code lookups feed shipment forms. Keep their original
            # customer, even if blank, so a display name never becomes a trading house.
            if (listing and task.id.startswith('task-file-')
                    and task.factory_id == 'huakang-a' and task.source == 'schedule'):
                if item.get('schedule_file_customer'):
                    row['customer'] = item['schedule_file_customer']
                if item.get('dickie_section') in ('MO', '验货合格区'):
                    row['remark'] = ' · '.join(filter(None, (item['dickie_section'], row['remark'])))
                names = item.get('schedule_product_names')
                if isinstance(names, dict):
                    row['product_name'] = names.get('zh') or names.get('en') or row['product_name']
                    if names.get('en'):
                        row['product_name_en'] = names['en']
            rows.append(row)
    return rows


def mail_schedule_candidates(db, user: AuthContext, factory_id: str, *, contract_no: str, bookings: list[str],
                             purchase_orders: list[str], product_codes: list[str], truck: bool = False) -> dict:
    """Read the factory schedule for a draft. A mail task must never corroborate itself."""
    authorize(user, factory_id, 'read')

    key = _mail_match_key
    contract = key(contract_no)
    references = set(map(key, bookings)) - {''}
    pos = set(map(key, purchase_orders)) - {''}
    codes = set(map(key, product_codes)) - {''}
    result = {'sourceFactoryId': factory_id, 'rows': []}
    if not (contract or references or pos or codes):
        return result

    # Preserve split shipments and the complete identifiers shown in 工厂货期排单.
    # The general product search also includes mail/ledger lines and caps results at 200.
    tasks = db.scalars(select(ShippingTask).where(
        ShippingTask.factory_id == factory_id, ShippingTask.source == 'schedule',
        ShippingTask.status.not_in(('cancelled', 'completed')),
    ))
    for row in expand_schedule_rows(tasks):
        if ((contract and key(row['contract_no']) == contract)
                or (references and (key(row['so_number']) in references or key(row['sales_order_no']) in references))
                or (pos and key(row['customer_po']) in pos)
                or (codes and key(row['product_code']) in codes)):
            result['rows'].append(row)
    if truck:
        schedule_owners(db, factory_id, result['rows'])
    return result


def schedule_purchase_orders(db, user: AuthContext, factory_id: str, pairs: list[tuple[str, str]]) -> list[str | None]:
    authorize(user, factory_id, 'read')
    requested = [_schedule_pair(contract, filing_code) for contract, filing_code in pairs]
    candidates = {pair: set() for pair in requested if all(pair)}
    if candidates:
        tasks = db.scalars(_factory_schedule_tasks(factory_id))
        for row in expand_schedule_rows(shipping_links.visible_tasks(tasks), set(candidates)):
            po = row['customer_po'].strip()
            if po:
                candidates[_schedule_pair(row['contract_no'], row['product_code'])].add(po)
    return [next(iter(candidates[pair])) if len(candidates.get(pair, ())) == 1 else None for pair in requested]


def _schedule_row(task: ShippingTask, item: dict) -> dict:
    return {
        **({'factory': item['factory']} if item.get('factory') else {}),
        **({'factory_ambiguous': '1'} if item.get('factory_ambiguous') else {}),
        'task_id': task.id,
        'so_number': task.so_number,
        'customer': task.customer or str(item.get('client') or ''),
        'container_type': task.container_type,
        'port': task.port,
        'destination_country': task.destination_country,
        'planned_ship_date': task.planned_ship_date,
        'si_deadline': task.si_deadline,
        'cutoff_date': task.cutoff_date,
        'status': task.status,
        'contract_no': str(item.get('contract_no') or ''),
        'product_code': str(item.get('product_code') or ''),
        'declare_code': str(item.get('declare_code') or item.get('declareCode') or item.get('product_code') or ''),
        'product_name': str(item.get('product_name') or ''),
        'customer_po': str(item.get('customer_po') or ''),
        'trading_house': str(item.get('trading_house') or item.get('trading_company') or item.get('client') or task.customer or ''),
        'country': str(item.get('country') or item.get('destination_country') or task.destination_country or ''),
        'brand': str(item.get('brand') or item.get('brand_name') or item.get('brandName') or ''),
        'quantity': item.get('quantity'),
        'cartons': item.get('cartons'),
        'gross_weight': item.get('gross_weight'),
        'net_weight': item.get('net_weight'),
        'cbm': item.get('cbm'),
        'order_date': str(item.get('order_date') or ''),
        'inspection_date': str(item.get('inspection_date') or ''),
        'requested_ship_date': str(item.get('requested_ship_date') or task.planned_ship_date or ''),
        'sales_order_no': str(item.get('sales_order_no') or task.so_number or ''),
        'packing': item.get('coefficient'),
        **({'inner_pack': count} if (count := inner_pack(item)) else {}),
        'standard': str(item.get('standard') or item.get('country') or task.destination_country or ''),
        'shipping_note': str(item.get('shipping_note') or item.get('shippingNote') or item.get('closing') or ''),
        'remark': str(item.get('remark') or item.get('factory') or ''),
    }


def create_manual_task(db, user: AuthContext, payload: dict) -> dict:
    """Create a task from manually entered fields (used for scanned documents)."""
    factory_id = payload.get('factory_id', '')
    authorize(user, factory_id, 'write')
    fields = payload.get('fields') or {}
    so_number = str(fields.get('so_number') or '').strip()
    if not so_number:
        raise HTTPException(422, '请填写 SO/BN 订舱号')
    planned = resolve_planned_ship_date(
        ship_date=fields.get('ship_date', ''),
        cutoff_date=fields.get('cutoff_date', ''),
        si_deadline=fields.get('si_deadline', ''),
        received_at=payload.get('received_at', ''),
    )
    if planned is None:
        raise HTTPException(422, '缺少可用日期：请填写出货日，或截关/SI 截止时间用于推导')
    items = payload.get('items') or []
    warnings = list(payload.get('warnings') or [])
    trips = payload.get('warehouse_trips')
    if trips:
        warnings.extend(_validate_trips(items, trips))
        fields['shipment_mode'] = 'warehouse'
    task = _new_task(
        factory_id=factory_id, fields=fields, items=items, source='manual',
        warnings=warnings, planned=planned,
    )
    db.add(task)
    db.commit()
    return {'task': _task_dict(task)}


def list_tasks(db, user: AuthContext, factory_id: str, status: str | None = None, q: str = '') -> list[dict]:
    authorize(user, factory_id, 'read')
    query = select(ShippingTask).where(ShippingTask.factory_id == factory_id)
    if status:
        query = query.where(ShippingTask.status == status)
    if q.strip():
        needle = q.strip()
        query = query.where(or_(
            ShippingTask.so_number.contains(needle),
            ShippingTask.customer.contains(needle),
            ShippingTask.port.contains(needle),
        ))
    rows = db.scalars(query.order_by(ShippingTask.planned_ship_date.desc(), ShippingTask.created_at.desc()).limit(2000)).all()
    return [_task_dict(row) for row in shipping_links.visible_tasks(rows)]


def update_task_status(db, user: AuthContext, task_id: str, factory_id: str, status: str) -> dict:
    authorize(user, factory_id, 'write')
    lock_transaction(db, 'shipping-mail-records', factory_id)
    task = db.scalar(select(ShippingTask).where(ShippingTask.id == task_id, ShippingTask.factory_id == factory_id))
    if task is None:
        raise HTTPException(404, '船务任务不存在')
    if not can_transition(task.status, status):
        raise HTTPException(409, f'不允许从 {task.status} 变更为 {status}')
    if status == 'shipment' and not task.planned_ship_date:
        raise HTTPException(422, '缺少计划出货日，不能进入待出货')
    task.status = status
    task.updated_at = _now()
    db.commit()
    return {'task': _task_dict(task)}


def _decoded_filename(filename: str) -> str:
    from email.header import decode_header
    parts = []
    for value, charset in decode_header(filename or ''):
        if isinstance(value, bytes):
            parts.append(value.decode(charset or 'utf-8', errors='replace'))
        else:
            parts.append(value)
    return ''.join(parts) or 'upload.bin'


def _is_email_message(raw: bytes, filename: str) -> bool:
    if filename.lower().endswith('.eml'):
        return True
    head = raw[:4000].lstrip()
    return head.startswith(b'Subject:') and b'Content-Type:' in raw[:8000]


def _build_item(factory_id: str, batch_id: str, filename: str, raw: bytes, now: str) -> ShippingMailItem:
    filename = _decoded_filename(filename)
    try:
        if _is_email_message(raw, filename):
            parsed = parse_shipping_email(raw, filename, factory_id=factory_id)
            status = 'pending'
            if any(attachment['status'] == 'needs_ocr' for attachment in parsed['attachments']):
                status = 'needs_ocr'
            fields, items, warnings = parsed['fields'], parsed['items'], parsed['warnings']
            trace = parsed['rule_trace']
            bill_attachments = [
                attachment for attachment in parsed['attachments'] if is_bill_attachment(attachment['filename'])
            ]
            if bill_attachments:
                attachment = bill_attachments[0]
                cargo = attachment['items'] if len(bill_attachments) == 1 else []
                trace.append({
                    'rule_id': _BILL_ATTACHMENT_RULE,
                    'result': {
                        'attachment': attachment['filename'][:500],
                        'cartons': _bill_cargo_total(cargo, 'cartons'),
                        'cbm': _bill_cargo_total(cargo, 'cbm'),
                    },
                })
            subject, sender, received_at = parsed['subject'], parsed['sender'], parsed['received_at']
            fingerprint = parsed['fingerprint']
        else:
            parsed = parse_shipping_document(raw, filename, factory_id=factory_id)
            status = parsed['status'] if parsed['status'] in ('needs_ocr', 'failed') else 'pending'
            if parsed.get('review_only'):
                status = 'needs_review'
            fields, items, warnings, trace = parsed['fields'], parsed['items'], parsed['warnings'], []
            if parsed.get('kind') == 'image':
                attachment = {key: parsed[key] for key in ('filename', 'kind', 'status', 'text', 'layout', 'review_only') if key in parsed}
                trace.append({'rule_id': _IMAGE_PREVIEW_RULE, 'result': attachment})
            subject = sender = received_at = ''
            fingerprint = sha256(raw).hexdigest()
    except Exception as error:  # noqa: BLE001 - 单封失败只影响该封邮件
        return ShippingMailItem(
            id=_new_id('mail'), batch_id=batch_id, factory_id=factory_id, filename=filename[:500],
            fingerprint=sha256(raw).hexdigest(), subject='', sender='', received_at='', status='failed',
            fields_json='{}', items_json='[]', warnings_json=_dump([f'解析失败：{type(error).__name__}']),
            trace_json='[]', task_ids_json='[]', created_at=now, updated_at=now,
        )
    return ShippingMailItem(
        id=_new_id('mail'), batch_id=batch_id, factory_id=factory_id, filename=filename[:500],
        fingerprint=fingerprint[:64], subject=str(subject)[:500], sender=str(sender)[:500],
        received_at=str(received_at)[:80], status=status,
        fields_json=_dump(fields), items_json=_dump(items), warnings_json=_dump(warnings),
        trace_json=_dump(trace), task_ids_json='[]', created_at=now, updated_at=now,
    )


def _validate_trips(items: list[dict], trips: list[dict]) -> list[str]:
    cargo: list[TruckCargo] = []
    for index, item in enumerate(items):
        key = str(item.get('key') or index)
        try:
            cbm = Decimal(str(item.get('cbm') or '0'))
        except (InvalidOperation, ValueError):
            raise HTTPException(422, f'货物 {key} 的 CBM 无效') from None
        cargo.append(TruckCargo(key=key, cbm=cbm, packing_group=str(item.get('packing_group') or '')))
    plans: list[TruckPlan] = []
    for index, trip in enumerate(trips):
        vehicle = str(trip.get('vehicle_type') or '')
        error = truck_type_format_error(vehicle) if vehicle else None
        if error:
            raise HTTPException(422, f'第{index + 1}车{error}')
        cargo_keys = tuple(str(key) for key in (trip.get('cargo_keys') or []))
        total = sum((item.cbm for item in cargo if item.key in cargo_keys), Decimal('0'))
        plans.append(TruckPlan(
            key=str(index + 1), warehouse=str(trip.get('warehouse') or ''), cargo_keys=cargo_keys,
            cbm=total, vehicle_type=vehicle,
        ))
    try:
        validate_warehouse_trips(cargo, plans)
    except ShippingRuleError as error:
        raise HTTPException(422, str(error)) from None
    return []


def _match_schedule_task(db, factory_id: str, items: list[dict]):
    """Legacy caller without an SO. Use the same exact, unambiguous cargo matching."""
    tasks = db.scalars(select(ShippingTask).where(
        ShippingTask.factory_id == factory_id, ShippingTask.source == 'schedule',
    ))
    index = shipping_links.ScheduleIndex(factory_id, tasks)
    return index.find('', {shipping_links._cargo(row) for row in items}).target


def _merge_task_items(task, incoming: list[dict]) -> None:
    current = [row for row in _loads(task.items_json) if isinstance(row, dict)]
    for item in incoming:
        contract = str(item.get('contract_no') or '').strip()
        if not accepts_schedule_contract(task.factory_id, contract):
            continue
        code = str(item.get('product_code') or '').strip()
        po = str(item.get('customer_po') or '').strip()
        if not contract:
            same_code = next((row for row in current
                              if str(row.get('product_code') or '').strip() == code
                              and str(row.get('customer_po') or '').strip() == po
                              and str(row.get('contract_no') or '').strip()), None)
            if same_code:
                contract = str(same_code.get('contract_no') or '').strip()
                item['contract_no'] = contract
        match = next((row for row in current if str(row.get('contract_no') or '').strip() == contract
                      and str(row.get('product_code') or '').strip() == code), None)
        if match is None:
            current.append(item)
            continue
        for key, value in item.items():
            if value not in (None, '') and match.get(key) in (None, ''):
                match[key] = value
    task.items_json = _dump(current)


def _new_task(*, factory_id: str, fields: dict, items: list, source: str, planned: date | None,
              mail_item_id: str | None = None, warnings: list | None = None) -> ShippingTask:
    now = _now()
    return ShippingTask(
        id=_new_id('task'), factory_id=factory_id, mail_item_id=mail_item_id, source_group_key='',
        source=source, so_number=str(fields.get('so_number') or '')[:64],
        customer=str(fields.get('customer') or '')[:200],
        container_type=str(fields.get('container_type') or '')[:64],
        port=str(fields.get('port') or fields.get('from_port') or '')[:64],
        destination_country=str(fields.get('destination_country') or '')[:64],
        shipment_mode=str(fields.get('shipment_mode') or 'unknown')[:24],
        status='review', planned_ship_date=planned.isoformat() if planned else '',
        si_deadline=str(fields.get('si_deadline') or '')[:20],
        cutoff_date=str(fields.get('cutoff_date') or '')[:20],
        items_json=_dump(items), warnings_json=_dump(list(warnings or [])),
        created_at=now, updated_at=now,
    )


def _load_batch(db, batch_id: str, factory_id: str) -> ShippingMailBatch:
    batch = db.scalar(
        select(ShippingMailBatch).where(
            ShippingMailBatch.id == batch_id, ShippingMailBatch.factory_id == factory_id,
        )
    )
    if batch is None:
        raise HTTPException(404, '邮件批次不存在')
    return batch


def _batch_dict(batch: ShippingMailBatch, subject: str = '', sender: str = '') -> dict:
    return {
        'id': batch.id, 'factory_id': batch.factory_id, 'source': batch.source,
        'filename': batch.filename, 'subject': subject, 'sender': sender,
        'status': batch.status, 'total_count': batch.total_count,
        'parsed_count': batch.parsed_count, 'failed_count': batch.failed_count,
        'parser_version': batch.parser_version, 'created_at': batch.created_at,
    }


def _item_dict(item: ShippingMailItem) -> dict:
    trace = _loads(item.trace_json) or []
    rows = _loads(item.items_json)
    fields = _loads(item.fields_json)
    address = ''
    if item.status in ('pending', 'confirmed') and isinstance(fields, dict):
        port = normalize_origin_port(str(fields.get('from_port') or fields.get('port') or ''))
        if port and '码头' not in port and 'FLAG:' not in port.upper() and '@' not in port:
            address = terminal_detail(fields, port)
    return {
        'id': item.id, 'batch_id': item.batch_id, 'factory_id': item.factory_id, 'filename': item.filename, 'status': item.status,
        'subject': item.subject, 'sender': item.sender, 'received_at': item.received_at,
        'fields': fields, 'items': rows,
        **({'origin_port_detail': address} if address else {}),
        'warnings': _loads(item.warnings_json),
        'rule_trace': [entry for entry in trace if entry.get('rule_id') != _IMAGE_PREVIEW_RULE],
        'attachments': [entry['result'] for entry in trace if entry.get('rule_id') == _IMAGE_PREVIEW_RULE],
        'task_ids': _loads(item.task_ids_json), 'created_at': item.created_at,
        'packing_schedule_rows': len(_packing_schedule_rows(item, rows, trace)) if item.status in ('pending', 'needs_review') else 0,
    }


def _task_dict(task: ShippingTask) -> dict:
    items = _loads(task.items_json)
    for item in items or []:
        if isinstance(item, dict):
            item.pop('_schedule_file', None)
    return {
        'id': task.id, 'factory_id': task.factory_id, 'mail_item_id': task.mail_item_id,
        'source': task.source, 'so_number': task.so_number, 'customer': task.customer,
        'container_type': task.container_type, 'port': task.port,
        'destination_country': task.destination_country, 'shipment_mode': task.shipment_mode,
        'status': task.status, 'planned_ship_date': task.planned_ship_date,
        'si_deadline': task.si_deadline, 'cutoff_date': task.cutoff_date,
        'items': items, 'warnings': _loads(task.warnings_json),
        'created_at': task.created_at, 'updated_at': task.updated_at,
    }


def _new_id(prefix: str) -> str:
    return f'{prefix}-{uuid4().hex}'


def _now() -> str:
    return datetime.now().isoformat(timespec='seconds')


def _json_default(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=_json_default)


def _loads(text: str):
    try:
        return json.loads(text or 'null')
    except json.JSONDecodeError:
        return None
