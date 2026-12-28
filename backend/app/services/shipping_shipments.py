"""Huaxing shipment register and manual dispatch receipts for individual document versions."""
import hashlib
import json
from typing import NamedTuple

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import inspect, literal, select, union_all

from app.core.planning_migration_history import SHIPMENT_CONFIRM_REVISION, SHIPMENT_EXCLUSIONS_REVISION
from app.core.time import business_now
from app.models.shipping_mail import (
    ShippingGeneratedDoc, ShippingLoadingSheet, ShippingMailItem, ShippingShipmentConfirmation,
    ShippingShipmentExclusion, ShippingTask,
)
from app.services import shipping_goliath, shipping_loading, shipping_truck, shipping_w217
from app.services.auth import AuthContext
from app.services.shipping_mail_service import authorize
from app.services.shipping_sheet_numbers import manual_shipment_cbm, normalize_shipment_volume, shipment_line_cbm, shipping_number
from app.services.transaction_lock import lock_transaction


TRUCK_MODULES = ('truck_bulk', 'truck_buzzbee', 'truck_export')
GENERATED_MODULES = ('so_dk', 'so_zuru', shipping_w217.MODULE, 'supplement', *TRUCK_MODULES)


class Shipment(NamedTuple):
    header: dict
    so: str
    raw_lines: list[dict]
    lines: list[dict]


def _check_access(user: AuthContext, factory_id: str, action: str = 'read') -> None:
    authorize(user, factory_id, action)
    if factory_id != 'huaxing':
        raise HTTPException(422, '出货单管理仅在华兴开放')


def _first(*values) -> str:
    return next((str(value).strip() for value in values if value and str(value).strip()), '')


def _json(raw, default):
    try:
        value = json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def sheet_revision(row, *, so: str | None = None) -> str:
    fields = (row.id, row.created_at, row.header_json, row.lines_json, getattr(row, 'totals_json', ''))
    if getattr(row, 'module', 'loading') != 'loading':
        fields += (row.module,)
    if so is not None:
        # The register may resolve an SO from a linked record. Keep the separate loading history unchanged.
        fields += (row.task_id, so)
    return hashlib.sha256('\0'.join(fields).encode()).hexdigest()


def check_revision(row, revision: str | None, *, so: str | None = None) -> None:
    if revision is not None and revision != sheet_revision(row, so=so):
        raise HTTPException(409, '出货单已更新，请刷新列表后重新核对')


def export_origins(db, factory_id: str) -> dict[str, str]:
    """W sheets use their own IDs. Their supplements point to a W or truck export."""
    doc = ShippingGeneratedDoc
    origins = {}
    for row in db.execute(select(doc.id, doc.module, doc.task_id, doc.header_json).where(
        doc.factory_id == factory_id, doc.module.in_((shipping_w217.MODULE, 'truck_export')),
    )):
        origin = _json(row.header_json, {}).get('sourceTaskId') if row.module == shipping_w217.MODULE else row.task_id
        if isinstance(origin, str) and origin:
            origins[row.id] = origin
    return origins


def _cancelled_sources(db, factory_id: str) -> set[str]:
    task = ShippingTask
    cancelled = db.execute(select(task.id, task.mail_item_id, task.source, task.source_group_key).where(
        task.factory_id == factory_id, task.status == 'cancelled',
    )).all()
    ids = {row.id for row in cancelled}
    owners = {row.mail_item_id for row in cancelled if row.mail_item_id
              and row.source in ('mail', 'schedule') and not row.source_group_key.startswith('packing-')}
    if owners:
        ids.update(db.scalars(select(task.id).where(
            task.factory_id == factory_id, task.mail_item_id.in_(owners),
            task.source.in_(('mail', 'schedule')), ~task.source_group_key.startswith('packing-'),
        )))
    if ids:
        ids.update(key for key, source in export_origins(db, factory_id).items() if source in ids)
    return ids


def _shipment_query(factory_id: str):
    # Prefer a saved export over its automatic counterpart. Do this BEFORE applying
    # exclusions so removing the final copy cannot bring the draft back into view.
    generated, cabinet = ShippingGeneratedDoc, ShippingLoadingSheet
    excluded, task, mail = ShippingShipmentExclusion, ShippingTask, ShippingMailItem
    # /zuru/export also persists a formal cabinet, in the generated-doc storage.
    cabinet_tasks = union_all(
        select(cabinet.task_id).where(cabinet.factory_id == factory_id, cabinet.task_id != ''),
        select(generated.task_id).where(
            generated.factory_id == factory_id, generated.module == 'so_zuru', generated.task_id != '',
        ),
    )
    truck_tasks = select(generated.task_id).where(
        generated.factory_id == factory_id, generated.module == 'truck_export', generated.task_id != '',
    )
    sources = union_all(
        select(generated.id, generated.module, generated.factory_id, generated.task_id, generated.header_json,
               generated.lines_json, generated.created_at, literal('').label('totals_json')).where(
            generated.factory_id == factory_id, generated.module.in_(GENERATED_MODULES),
            ~((generated.module == 'so_dk') & generated.task_id.in_(cabinet_tasks)),
            ~(generated.module.in_(('truck_bulk', 'truck_buzzbee')) & generated.task_id.in_(truck_tasks)),
        ),
        select(cabinet.id, literal('loading'), cabinet.factory_id, cabinet.task_id, cabinet.header_json,
               cabinet.lines_json, cabinet.created_at, cabinet.totals_json).where(cabinet.factory_id == factory_id),
    ).subquery()
    doc = sources.c
    return (
        select(doc.id, doc.module, doc.task_id, doc.header_json, doc.lines_json, doc.created_at, doc.totals_json,
               task.source, task.so_number, task.container_type, task.planned_ship_date, task.si_deadline,
               task.cutoff_date, task.port, task.destination_country, task.status, mail.fields_json)
        .select_from(sources)
        .outerjoin(task, (task.id == doc.task_id) & (task.factory_id == doc.factory_id))
        .outerjoin(mail, (task.source == 'schedule') & (mail.id == task.mail_item_id)
                   & (mail.factory_id == doc.factory_id) & (mail.status == 'confirmed'))
        .where(~select(excluded.doc_id).where(
            excluded.factory_id == factory_id, excluded.module == doc.module, excluded.doc_id == doc.id,
        ).exists())
    )


def _valid_so(value) -> str:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return ''
    so = str(value).strip()
    compact = ''.join(so.upper().split())
    if not compact.strip('-—–/／－') or compact in {'N/A', 'NA', '无', '未填', '未填SO号', '无SO号', '待定', '待补', 'NULL', 'NONE'}:
        return ''
    return so


def _shipment_so(row, header: dict, lines: list[dict]) -> str:
    # Schedule drafts can copy a contract/PO reference to an SO field. Only a
    # confirmed same-factory mail can corroborate that reference as a real SO.
    reference = _valid_so(row.so_number)
    linked = reference if row.source in ('mail', 'manual') else ''
    if row.source == 'schedule':
        linked = _valid_so(_json(row.fields_json, {}).get('so_number'))
    # W217 and mixed loads may have no task, or a different task per line.
    # Ignore identifiers copied into SO from the contract or carton mark.
    other_ids = {
        str(record[key]).strip().casefold()
        for record in (header, *lines)
        for key in ('contractNo', 'contract', 'salesConf', 'poNo', 'po', 'cartonMark')
        if record.get(key)
    }
    if row.source == 'schedule':
        other_ids.add(reference.casefold())
    candidates = [header.get('soNo')]
    if row.module in TRUCK_MODULES:
        if isinstance(header.get('mailSoNumbers'), list):
            candidates.extend(header['mailSoNumbers'])
        candidates.append(header.get('bookingNo'))
    if row.module in (*TRUCK_MODULES, shipping_w217.MODULE):
        candidates.extend(line.get('so') for line in lines)
    elif row.module == 'supplement':
        candidates.extend(line.get('booking') for line in lines)
    numbers = {}
    for value in candidates:
        so = _valid_so(value)
        if not so or (so.casefold() in other_ids and so.casefold() != linked.casefold()):
            continue
        numbers.setdefault(so.casefold(), so)
    return ' / '.join(numbers.values()) or linked


def _template(module: str, header: dict) -> str:
    if module == 'loading':
        return 'so_zuru' if shipping_loading._sheet_variant(header) == 'hq' else 'so_dk'
    return module


def _pl_lines(module: str, header: dict, lines: list[dict]) -> list[dict]:
    module = _template(module, header)
    supplement = module == 'supplement'
    buzzbee = shipping_truck.is_buzzbee_sheet(module, header)
    result = []
    for line in lines:
        # Spacers can carry default SO, country, brand and category values.
        if supplement:
            line = {**line, 'contract': line.get('salesConf'), 'filingCode': line.get('itemNo'),
                    'quantity': line.get('qty'), 'cartons': line.get('ctns')}
        elif buzzbee:
            line = {**line, 'cartons': line.get('pieces')}
        contract = _first(line.get('contract'))
        code = _first(line.get('filingCode'), line.get('declareCode'))
        description = _first(line.get('description'), line.get('name'), line.get('productName'))
        numeric = ('quantity', 'cartons', 'cbm', 'cbmOverride')
        if not (contract or code or description or any(shipping_number(line.get(key)) is not None for key in numeric)):
            continue
        if module == 'so_dk':
            line = shipping_loading.normalize_export_line(line)
        elif module in TRUCK_MODULES and not buzzbee:
            line = normalize_shipment_volume(line)
        qty, cartons = shipping_number(line.get('quantity')), shipping_number(line.get('cartons'))
        if module == shipping_w217.MODULE:
            saved = shipping_w217.W217Line.model_validate(line)
            qty, _, cbm = saved.shipment_values(shipping_w217.saved_cbm_divisor(header))
            cartons = saved.cartons
        elif supplement or buzzbee or module == 'so_zuru':
            cbm = shipping_number(line.get('cbm'))
        else:
            cbm = shipment_line_cbm(line)
        result.append({
            **({'factorySnapshot': line['factorySnapshot']} if isinstance(line.get('factorySnapshot'), dict) else {}),
            'contract': contract, 'filingCode': code, 'description': description,
            'quantity': qty, 'cartons': cartons, 'cbm': cbm,
        })
    return result


def _document(row) -> Shipment | None:
    header = _json(row.header_json, {})
    raw_lines = [line for line in _json(row.lines_json, []) if isinstance(line, dict)]
    so = _shipment_so(row, header, raw_lines)
    try:
        lines = _pl_lines(row.module, header, raw_lines)
    except ValidationError:
        # A legacy W217 that cannot be rendered must not break all other histories.
        return None
    return Shipment(header, so, raw_lines, lines)


def _volume(row, header: dict, lines: list[dict]) -> float | None:
    volumes = [line['cbm'] for line in lines if line['cbm'] is not None]
    if not volumes:
        return None
    total = sum(volumes)
    if _template(row.module, header) in ('so_zuru', 'supplement') or shipping_truck.is_buzzbee_sheet(row.module, header):
        return round(total, 3)
    return total


def _confirmed_status(receipt: ShippingShipmentConfirmation) -> dict:
    return {'status': 'shipped', 'confirmedBy': receipt.confirmed_by_name, 'confirmedAt': receipt.confirmed_at}


def _require_register(db) -> None:
    schema = inspect(db.connection())
    if not schema.has_table(ShippingShipmentConfirmation.__tablename__):
        raise HTTPException(503, f'出货确认表尚未建立，请联系管理员执行迁移 {SHIPMENT_CONFIRM_REVISION}')
    if not schema.has_table(ShippingShipmentExclusion.__tablename__):
        raise HTTPException(503, f'出货单移除记录表尚未建立，请联系管理员执行迁移 {SHIPMENT_EXCLUSIONS_REVISION}')


def list_shipments(db, user: AuthContext, factory_id: str) -> list[dict]:
    _check_access(user, factory_id)
    _require_register(db)
    receipts = {
        (item.doc_id, item.module, item.revision): item
        for item in db.scalars(select(ShippingShipmentConfirmation).where(
            ShippingShipmentConfirmation.factory_id == factory_id,
        ))
    }
    query = _shipment_query(factory_id)
    columns = query.selected_columns
    result = []
    cancelled = _cancelled_sources(db, factory_id)
    for row in db.execute(query.order_by(columns.created_at.desc(), columns.id.desc(), columns.module)):
        document = _document(row)
        if not document:
            continue
        header, so, raw_lines, lines = document
        revision = sheet_revision(row, so=so)
        receipt = receipts.get((row.id, row.module, revision))
        has_dispatch_date = row.module == shipping_w217.MODULE or (
            row.module in TRUCK_MODULES and not shipping_truck.is_buzzbee_sheet(row.module, header)
        )
        supplement = row.module == 'supplement'
        sizes = (line.get('size') for line in raw_lines) if supplement else ()
        result.append({
            'id': row.id, 'module': row.module,
            'revision': revision,
            'soNo': so,
            'containerType': _first(header.get('containerType'), *sizes, row.container_type),
            'shipDate': _first(header.get('shipDate'), header.get('plannedShipDate'),
                               header.get('sheetDate') if has_dispatch_date else '',
                               header.get('etd') if supplement else '', row.planned_ship_date),
            'siDeadline': _first(header.get('siDeadline'), row.si_deadline),
            'cutoff': _first(header.get('cutoff'), header.get('customsCutoff'), row.cutoff_date),
            'port': _first(header.get('originPort'), header.get('portOfLoading'), row.port),
            'destination': _first(header.get('destination'), header.get('destinationCountry'), header.get('receipt'),
                                  header.get('country'), row.destination_country, *(line.get('country') for line in raw_lines)),
            'plCount': len(lines),
            'cbm': _volume(row, header, lines),
            'special': _first(header.get('specialRequirements'), header.get('remark'), header.get('photoNote'),
                              header.get('loadingNote')),
            **(_confirmed_status(receipt) if receipt else {
                'status': 'cancelled' if row.task_id in cancelled else row.status or 'created',
            }),
            'contractNo': _first(header.get('contractNo'), *(line.get('contract') for line in lines)),
            'createdAt': row.created_at,
        })
    return result


def _lookup_sheet(db, factory_id: str, sheet_id: str, module: str | None, revision: str | None):
    query = _shipment_query(factory_id)
    columns = query.selected_columns
    sheet = db.execute(query.where(columns.id == sheet_id, columns.module == module)).one_or_none()
    document = _document(sheet) if sheet is not None else None
    if not document:
        raise HTTPException(404, '出货单不存在，请刷新列表')
    check_revision(sheet, revision, so=document.so)
    return sheet, document


def shipment_lines(db, user: AuthContext, factory_id: str, sheet_id: str,
                   revision: str | None = None, module: str | None = None) -> list[dict]:
    _check_access(user, factory_id)
    _require_register(db)
    _, document = _lookup_sheet(db, factory_id, sheet_id, module, revision)
    return document.lines


def _match_key(*values) -> tuple[str, ...]:
    # The four displayed fields must agree. Keep case, leading zeroes and internal separators.
    return tuple(_first(value) for value in values)


def _matching_values(module: str, header: dict, line: dict, wanted: tuple[str, ...]) -> dict | None:
    if module == 'supplement':
        line = {**line, 'contract': line.get('salesConf'), 'filingCode': line.get('itemNo'),
                'quantity': line.get('qty'), 'cartons': line.get('ctns'), 'coefficient': line.get('pack'),
                'grossWeight': line.get('gw')}
    truck = module in TRUCK_MODULES
    customer = line.get('tradingHouse' if truck else 'tradingCompany',
                        line.get('tradingCompany' if truck else 'tradingHouse', line.get('customer')))
    name = line.get('name' if truck else 'description',
                    line.get('description' if truck else 'name', line.get('productName')))
    if _match_key(customer, line.get('contract'), line.get('filingCode'), name) != wanted:
        return None

    template = _template(module, header)
    buzzbee = shipping_truck.is_buzzbee_sheet(module, header)
    if template == 'so_dk':
        line = shipping_loading.normalize_export_line(line)
    elif buzzbee:
        line = {**line, 'cartons': line.get('pieces')}
    elif truck:
        line = normalize_shipment_volume(line)
    has_override = template == 'so_dk' or (truck and not buzzbee)
    volume = shipment_line_cbm(line) if has_override else shipping_number(line.get('cbm'))
    dims = line.get('cartonDimensions')
    source = line.get('source')
    if truck and not buzzbee:
        fallback = None if line.get('mailCargo') else header.get('country')
        country = _first(shipping_goliath._detail_value(line, 'country', fallback))
    else:
        country = _first(line.get('country'), source.get('country') if isinstance(source, dict) else '',
                         header.get('destinationCountry') if template == 'so_dk' and not line.get('mailCargo') else '')
    return {
        **{key: shipping_number(line.get(key))
           for key in ('quantity', 'coefficient', 'cartons', 'grossWeight', 'netWeight')},
        'cbm': volume, 'manualCbm': has_override and manual_shipment_cbm(line) is not None, 'country': country,
        'cartonDimensions': {key: shipping_number(dims.get(key))
                             for key in ('cartonLength', 'cartonWidth', 'cartonHeight')} if isinstance(dims, dict) else None,
    }


def matching_lines(db, user: AuthContext, factory_id: str, customer: str, contract: str, filing_code: str,
                   description: str, source: dict | None = None) -> list[dict]:
    """Read only visible register rows. On acceptance recheck the selected document and version."""
    _check_access(user, factory_id)
    _require_register(db)
    wanted = _match_key(customer, contract, filing_code, description)
    if not all(wanted):
        raise HTTPException(422, '请先填齐洋行/客名、合同号、备案号和货物名称')
    if source:
        documents = [_lookup_sheet(db, factory_id, source['id'], source['module'], source['revision'])]
    else:
        query = _shipment_query(factory_id)
        columns = query.selected_columns
        rows = db.execute(query.order_by(columns.created_at.desc(), columns.id.desc(), columns.module))
        documents = ((row, _document(row)) for row in rows)
    result = []
    for row, document in documents:
        if not document:
            continue
        revision = None
        for number, line in enumerate(document.raw_lines, 1):
            values = _matching_values(row.module, document.header, line, wanted)
            if values is not None:
                revision = revision or sheet_revision(row, so=document.so)
                result.append({
                    'id': row.id, 'module': row.module, 'revision': revision,
                    'lineNumber': number, 'soNo': document.so, 'createdAt': row.created_at,
                    'customerPickup': document.header.get('customerPickup') is True, 'values': values,
                })
    return result


def _lock_sources(db, factory_id: str, keys: set[tuple[str, str]]) -> None:
    # Same transaction lock as schedule cancellation and late mail binding.
    lock_transaction(db, 'shipping-mail-records', factory_id)
    # SQLite already reserved the writer. PostgreSQL cannot lock the nullable
    # sides of a LEFT JOIN, so lock document → task → SO source before re-reading.
    if db.get_bind().dialect.name != 'postgresql':
        return
    task, mail = ShippingTask, ShippingMailItem
    task_ids = set()
    for doc in (ShippingGeneratedDoc, ShippingLoadingSheet):
        ids = [key for module, key in keys if (module == 'loading') == (doc is ShippingLoadingSheet)]
        if ids:
            task_ids.update(db.scalars(select(doc.task_id).where(
                doc.factory_id == factory_id, doc.id.in_(ids),
            ).order_by(doc.id).with_for_update()))
    linked = db.execute(select(task.source, task.mail_item_id).where(
        task.factory_id == factory_id, task.id.in_(task_ids),
    ).order_by(task.id).with_for_update(read=True))
    mail_ids = {item for source, item in linked if source == 'schedule' and item}
    if mail_ids:
        db.execute(select(mail.id).where(
            mail.factory_id == factory_id, mail.id.in_(mail_ids),
        ).order_by(mail.id).with_for_update(read=True)).all()


def confirm_shipment(db, user: AuthContext, factory_id: str, sheet_id: str, module: str, revision: str) -> dict:
    _check_access(user, factory_id, 'write')
    _require_register(db)
    _lock_sources(db, factory_id, {(module, sheet_id)})
    sheet, document = _lookup_sheet(db, factory_id, sheet_id, module, revision)
    receipt = db.get(ShippingShipmentConfirmation, (factory_id, sheet.id, sheet.module, revision))
    if receipt is not None:
        return _confirmed_status(receipt)
    if sheet.status == 'cancelled' or sheet.task_id in _cancelled_sources(db, factory_id):
        raise HTTPException(409, '关联任务已取消，不能确认出货')
    receipt = ShippingShipmentConfirmation(
        factory_id=factory_id, doc_id=sheet.id, module=sheet.module, revision=revision, so_number=document.so,
        confirmed_by=user.id, confirmed_by_name=user.display_name or user.username,
        confirmed_at=business_now().isoformat(timespec='seconds'),
    )
    db.add(receipt)
    result = _confirmed_status(receipt)
    db.commit()
    return result


def exclude_shipments(db, user: AuthContext, factory_id: str, items: list[dict]) -> dict:
    _check_access(user, factory_id, 'write')
    _require_register(db)
    versions = {(item['module'], item['id']): item['revision'] for item in items}
    if not versions or len(versions) != len(items):
        raise HTTPException(422, '请选择出货单且不要重复选择')
    _lock_sources(db, factory_id, set(versions))
    query = _shipment_query(factory_id)
    ids = sorted({key for _, key in versions})
    checked = set()
    for start in range(0, len(ids), 500):
        for row in db.execute(query.where(query.selected_columns.id.in_(ids[start:start + 500]))):
            key = (row.module, row.id)
            if key not in versions:
                continue
            document = _document(row)
            if document:
                check_revision(row, versions[key], so=document.so)
                checked.add(key)
    if checked != set(versions):
        raise HTTPException(409, '出货单已变化或移除，请刷新列表后重新核对')
    now = business_now().isoformat(timespec='seconds')
    db.add_all(ShippingShipmentExclusion(
        factory_id=factory_id, module=module, doc_id=key, revision=revision, excluded_by=user.id, excluded_at=now,
    ) for (module, key), revision in versions.items())
    db.commit()
    return {'removed': len(versions)}
