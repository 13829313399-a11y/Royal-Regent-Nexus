"""Auto-generate SO / truck / supplement sheets when an email task is confirmed."""
import json
from pathlib import Path
from unicodedata import normalize
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import literal, or_, select

from app.core.time import business_now
from app.models.shipping_mail import ShippingGeneratedDoc, ShippingLoadingSheet, ShippingMailItem, ShippingTask
from app.services.auth import AuthContext
from app.services.shipping_mail_service import task_fields
from app.services.shipping_links import confirmed_mail_sos
from app.services.transaction_lock import lock_transaction
from app.services.shipping_factories import capture
from app.services.shipping_sheet_layout import normalize_inner_packs
from app.services.shipping_exports import automatic_supplement_name, browser_filename, custom_supplement_name, supplement_storage_name
from app.services import shipping_bulk_truck, shipping_casdon, shipping_goliath, shipping_loading, shipping_supplement, shipping_truck, shipping_zuru
from app.services.shipping_w217 import MODULE as W217_MODULE
from app.services.shipping_w217 import SUPPORTED_FACTORIES as W217_FACTORIES


def _mail_header(db, module: str, header: dict, task: ShippingTask, fields: dict) -> None:
    """Repair only the editable mail view, never the stored document or a historical download."""
    if module not in ('so_dk', 'truck_bulk', 'truck_buzzbee') or not task.mail_item_id or not fields:
        return
    mail = db.get(ShippingMailItem, task.mail_item_id)
    if mail is None or mail.factory_id != task.factory_id or mail.status != 'confirmed':
        return
    booking = str(fields.get('so_number') or '').strip()
    if not booking or booking != task.so_number or (
        header.get('bookingNo') and header['bookingNo'] != booking
    ) or (header.get('soNo') and header['soNo'] not in (booking, fields.get('container_so'))):
        return
    if 'vessel' not in header and 'voyage' not in header:
        header['vessel'] = str(fields.get('vessel_name') or '').strip()
        header['voyage'] = str(fields.get('voyage_no') or '').strip()
    saved = any(key in header for key in ('transportCompanyName', 'carrierName', 'tableNameEdited', 'transportCompanyEdited'))
    # Automatic drafts may predate the detailed address recognized for this booking.
    # A user-saved empty address, like a manually entered address, is intentional.
    if module in ('so_dk', 'truck_bulk') and (
        'originPortDetail' not in header or (not saved and not str(header.get('originPortDetail') or '').strip())
    ):
        short = str(header.get('originPort') or '').strip()
        if not saved and (not short or 'FLAG:' in short.upper() or '码头' in short):
            short = shipping_loading.task_origin_port(task, fields)
        header['originPortDetail'] = shipping_loading.task_port_detail(task, fields, short)
    if saved:
        return  # A saved mail form can deliberately use the same company as the old default.
    # Older DK and Buzzbee drafts used Huaxing, while bulk trucks used the factory caption.
    previous_default = shipping_goliath.TITLES.get(task.factory_id) if module == 'truck_bulk' else shipping_loading.SHIPPER
    recognized = str(fields.get('shipper') or '').strip()
    if task.factory_id == 'huaxing':
        if recognized and module != 'truck_buzzbee':
            header['shipper'] = recognized
    elif not header.get('shipper') or header['shipper'] == previous_default:
        header['shipper'] = recognized
    key = 'transportCompany' if module == 'so_dk' else 'transport'
    if header.get('transport' if module == 'so_dk' else 'transportCompany'):
        return
    old = str(header.get(key) or '').strip()
    port = str(header.get('originPort') or '')
    title = str(header.get('tableName') or '').strip()
    auto_title = shipping_loading.format_table_name(old, port)
    if not port.strip() or 'FLAG:' in port.upper() or '码头' in port:
        header['originPort'] = shipping_loading.task_origin_port(task, fields)
    default = {'so_dk': '成隆达', 'truck_bulk': '建联派'}.get(module, '')
    if old and old == header.get('factoryCarrier') and fields.get('transport_company'):
        header[key] = shipping_loading.task_transport(task, fields)
        header.pop('factoryCarrier', None)
    elif not old or (old == default and title == auto_title):
        header[key] = shipping_loading.task_transport(task, fields)
    if not title or title == auto_title:
        header['tableName'] = shipping_loading.format_table_name(header.get(key), header.get('originPort'))


def _source_fields(db, task: ShippingTask) -> dict:
    """Legacy mail metadata can be missing, invalid JSON, or a non-object."""
    try:
        fields = task_fields(db, task)
    except (ValueError, TypeError, AttributeError):
        return {}
    return fields if isinstance(fields, dict) else {}


def _enrich_payload(db, row: ShippingGeneratedDoc, payload: dict, *, mail_source: bool = False) -> dict:
    """Fill legacy generated-doc headers from the linked mail task when fields are missing."""
    header = dict(payload.get('header') or {})
    if not mail_source and row.module in ('truck_export', 'truck_bulk') and shipping_goliath.current(header):
        # A later mail correction must not repopulate cleared fields on the saved sheet.
        return {**payload, 'header': {**header, 'cargoType': shipping_bulk_truck.cargo_type(header)}}
    task = db.get(ShippingTask, row.task_id) if row.task_id else None
    if task is not None and task.factory_id == row.factory_id:
        is_so = row.module in ('so_dk', 'so_zuru')
        if is_so and not header.get('plannedShipDate'):
            header['plannedShipDate'] = task.planned_ship_date
        fields = _source_fields(db, task)
        if mail_source:
            if row.module in ('truck_bulk', 'truck_buzzbee'):
                header['mailSoNumbers'] = list(confirmed_mail_sos(db, row.factory_id, [task]).values())
            if row.module == 'so_dk':
                for key, value in shipping_loading.cabinet_fields(task, fields).items():
                    header.setdefault(key, value)
                if fields.get('container_so') and not header.get('containerSo'):
                    header['containerSo'] = fields['container_so']
            _mail_header(db, row.module, header, task, fields)
            if row.module in ('so_dk', 'truck_bulk', 'truck_buzzbee') and row.factory_id != 'huaxing':
                shipper = str(fields.get('shipper') or '').strip()
                payload['shipperFromMail'] = bool(shipper and shipper == str(header.get('shipper') or '').strip())
        if not str(header.get('contractNo') or '').strip() and fields.get('contract_no'):
            header['contractNo'] = str(fields.get('contract_no'))
        if not str(header.get('poNo') or '').strip() and fields.get('po_no'):
            header['poNo'] = str(fields.get('po_no'))
        if not str(header.get('brandName') or '').strip():
            header['brandName'] = str(fields.get('brand') or ('' if fields.get('booking_format') else task.customer) or '')
        if not str(header.get('brandNote') or '').strip():
            header['brandNote'] = header['brandName']
        if not str(header.get('consignee') or '').strip():
            header['consignee'] = str(fields.get('consignee') or '')
        if str(header.get('consignee') or '').strip() and str(header.get('consignee')).strip() == str(task.customer or '').strip():
            header['consignee'] = ''
        country_key, legacy_key = ('destinationCountry', 'country') if is_so else ('country', 'destinationCountry')
        if not str(header.get(country_key) or '').strip():
            country = str(header.get(legacy_key) or fields.get('destination_country') or task.destination_country or '').strip()
            if country:
                header[country_key] = country
    if row.module == 'truck_export':
        header['cargoType'] = shipping_bulk_truck.cargo_type(header)
    payload = {**payload, 'header': header}
    return payload


def generation_time() -> str:
    return business_now().replace(tzinfo=None).isoformat(timespec='microseconds')


def _modules(task: ShippingTask) -> list[str]:
    modules = ['so_dk', 'supplement']
    port = (task.port or '').strip()
    customer = (task.customer or '').upper()
    if 'BUZZBEE' in customer:
        modules.append('truck_buzzbee')
    elif '盐田' in port or not port:
        modules.append('truck_bulk')
    else:
        modules.append('truck_bulk')
    return modules


def _draft(db, user: AuthContext, factory_id: str, task_id: str, module: str) -> dict:
    if module == 'so_dk':
        return shipping_loading.draft(db, user, factory_id, task_id, mail_source=True)
    if module == 'so_zuru':
        return shipping_zuru.draft_zuru(db, user, factory_id, task_id)
    if module == 'truck_buzzbee':
        return shipping_truck.draft_truck(db, user, factory_id, task_id)
    if module == 'truck_bulk':
        return shipping_bulk_truck.draft_bulk(db, user, factory_id, task_id)
    return shipping_supplement.draft_supplement(db, user, factory_id, task_id)


def _filename(module: str, so_number: str, header: dict | None = None) -> str:
    if module == 'so_dk':
        return shipping_loading.sheet_filename(header or {})
    if module == 'so_zuru' and header:
        return shipping_loading.sheet_xlsx_filename(header)
    suffix = {
        'so_dk': ('SO出货表_DK', '.xls'),
        'so_zuru': ('SO出货表_ZURU', '.xlsx'),
        'truck_buzzbee': ('车的排出货表_客上车', '.xls'),
        'truck_bulk': ('车的排出货表_盐田散货', '.xlsx'),
        'supplement': ('补料单', '.xlsx'),
    }[module]
    return f'{suffix[0]}_{so_number or "未命名"}{suffix[1]}'


def filing_code_filename(
    header: dict, lines: list, ext: str = '.xlsx', *,
    db=None, factory_id: str = '', task_id: str = '', index: dict | None = None,
) -> str:
    """Build a filename solely from resolved unique filing/product codes."""
    codes = shipping_loading.resolve_filing_codes(
        db, factory_id, header or {}, lines or [], task_id=task_id, index=index,
    )
    return f"{'_'.join(codes)}{ext}" if codes else ''


def _resolved_doc_filename(
    module: str, raw_filename: str, header: dict, lines: list, *,
    db=None, factory_id: str = '', task_id: str = '', index: dict | None = None, created_at: str = '',
) -> str:
    if module == 'supplement':
        if custom := custom_supplement_name(raw_filename):
            return custom
        name = shipping_supplement.advice_filename(header, lines)
        if not name and db is not None and factory_id and task_id and header.get('portOfDischarge'):
            # Legacy DK advice used the country for both Customer / Market and Port of Discharge.
            # Only the original task in the same factory can supply the missing customer.
            task = index['task_by_id'].get(task_id) if index is not None else db.get(ShippingTask, task_id)
            if task is not None and task.factory_id == factory_id:
                fields = _source_fields(db, task)
                name = shipping_supplement.advice_filename(
                    header, lines, source_customer=fields.get('brand') or task.customer or fields.get('customer'),
                )
        if name:
            return name
    ext = Path(raw_filename or '').suffix or (
        '.xls' if module in {'so_dk', 'truck_buzzbee', 'truck_export'} else '.xlsx'
    )
    if module in ('truck_export', 'truck_bulk'):
        filename = shipping_bulk_truck.goliath_filename(header, lines, ext)
        if module == 'truck_export' and not filename:
            filename = shipping_bulk_truck.export_filename(header, created_at, ext)
        if filename or header.get('filenameOverride'):
            return shipping_bulk_truck.apply_filename_override(filename or raw_filename, header)
    resolved = filing_code_filename(
        header, lines, ext, db=db, factory_id=factory_id, task_id=task_id, index=index,
    ) or raw_filename
    return automatic_supplement_name(resolved) if module == 'supplement' else resolved


def _supplement_export(header: dict, automatic: str, existing: ShippingGeneratedDoc | None) -> tuple[dict, str]:
    # Omission retains the latest saved name. Only an explicit empty input resets it.
    header = dict(header)
    automatic = automatic_supplement_name(automatic)
    if 'filenameOverride' in header:
        name = header.pop('filenameOverride')
        return header, supplement_storage_name(name, automatic=automatic)
    if existing and custom_supplement_name(existing.filename):
        return header, existing.filename
    return header, automatic


def _render_content(module: str, draft: dict) -> bytes:
    if module == 'so_dk':
        header = draft.get('header') or {}
        if not header.get('number'):
            draft = {**draft, 'header': {**header, 'number': '待制单'}}
        return shipping_loading.render_xls(draft)
    if module == 'so_zuru':
        return shipping_zuru.render_zuru_xlsx(draft)
    if shipping_truck.is_buzzbee_sheet(module, draft.get('header') or {}):
        return shipping_truck.render_truck_xls(draft)
    if module == 'truck_bulk' or module == 'truck_export':
        return shipping_bulk_truck.render_bulk_xlsx(draft)
    if module == 'supplement':
        return shipping_supplement.render_supplement_xlsx(draft)
    return b''


def _check_document_keys(db, factory_id: str, task_id: str, modules: list[str]) -> None:
    # The legacy unique key spans sites. Serialize competing writers of the
    # same source, and never replace or reassign a historical document.
    lock_transaction(db, 'shipping-generated-source', task_id)
    if db.scalar(select(select(ShippingGeneratedDoc.id).where(
        ShippingGeneratedDoc.task_id == task_id,
        ShippingGeneratedDoc.module.in_(modules),
        ShippingGeneratedDoc.factory_id != factory_id,
    ).exists())):
        raise HTTPException(409, '单据来源与历史记录冲突，请核对厂区和原单据')


def record_export(db, user: AuthContext, factory_id: str, task_id: str, module: str,
                  filename: str, header: dict, lines: list[dict], *, created_at: str | None = None) -> str:
    lock_transaction(db, 'shipping-mail-records', factory_id)
    task_id = task_id.strip()
    created_at = created_at or generation_time()
    # A newly composed sheet has no task to overwrite. Keep a distinct history
    # key like W217, which the history editor can reuse for later corrections.
    if not task_id:
        task_id = f'export-{uuid4().hex}'
    elif not task_id.startswith('legacy:'):
        shipping_loading.export_source_task(db, factory_id, task_id)
        _check_document_keys(db, factory_id, task_id, [module])
    if module == 'truck_export':
        header = shipping_bulk_truck.normalize_export_naming(header)
        filename = _resolved_doc_filename(
            module, filename, {**header, 'filenameOverride': ''}, lines,
            db=db, factory_id=factory_id, task_id=task_id, created_at=created_at,
        )
    query = select(ShippingGeneratedDoc).where(
        ShippingGeneratedDoc.factory_id == factory_id,
        ShippingGeneratedDoc.module == module,
    )
    if task_id.startswith('legacy:'):
        row = db.scalar(query.where(ShippingGeneratedDoc.id == task_id.removeprefix('legacy:'),
                                    ShippingGeneratedDoc.task_id == ''))
        if row is None:
            raise HTTPException(409, '原单据已变更或删除，请刷新后重新选择')
    else:
        row = db.scalar(query.where(ShippingGeneratedDoc.task_id == task_id))
    if module == 'so_dk':
        header, lines = shipping_loading.dk_factory_history(header, lines, row)
    else:
        capture(db, factory_id, lines)
    if module == 'supplement':
        filename = _resolved_doc_filename(
            module, filename, header, lines, db=db, factory_id=factory_id, task_id=task_id,
        )
        header, filename = _supplement_export(header, filename, row)
    if row is None:
        row = ShippingGeneratedDoc(
            id=f'gen-{uuid4().hex}', factory_id=factory_id, task_id=task_id, module=module,
            filename=filename, header_json='{}', lines_json='[]',
            created_at=created_at, created_by=user.id,
        )
        db.add(row)
    row.filename = filename
    row.header_json = json.dumps(header, ensure_ascii=False)
    row.lines_json = json.dumps(lines, ensure_ascii=False)
    row.created_at = created_at
    row.created_by = user.id
    db.commit()
    if module == 'supplement':
        return custom_supplement_name(filename) or filename
    return shipping_bulk_truck.apply_filename_override(filename, header) if module == 'truck_export' else filename


def generate_for_task(db, user: AuthContext, factory_id: str, task_id: str,
                      modules: set[str] | None = None, replace: bool = False) -> list[dict]:
    from app.services.shipping_mail_service import authorize
    authorize(user, factory_id, 'write')

    lock_transaction(db, 'shipping-mail-records', factory_id)
    task = db.scalar(select(ShippingTask).where(
        ShippingTask.id == task_id, ShippingTask.factory_id == factory_id,
    ))
    if task is None:
        return []
    requested = [module for module in _modules(task) if not modules or module in modules]
    _check_document_keys(db, factory_id, task_id, requested)
    created = []
    for module in requested:
        existing = db.scalar(select(ShippingGeneratedDoc).where(
            ShippingGeneratedDoc.factory_id == factory_id,
            ShippingGeneratedDoc.task_id == task_id, ShippingGeneratedDoc.module == module,
        ))
        if existing is not None and not replace:
            continue
        try:
            draft = _draft(db, user, factory_id, task_id, module)
        except Exception:  # noqa: BLE001 - one template must not block the others
            continue
        header = draft.get('header') or {}
        created_at = generation_time()
        if module == 'so_dk':
            shipping_casdon.stamp_creation(header, created_at)
            draft['header'] = header
        elif module == 'truck_bulk':
            header = draft['header'] = shipping_bulk_truck.new_sheet_header(factory_id, header, created_at=created_at)
        if existing is not None and module == 'so_dk':
            header['number'] = json.loads(existing.header_json or '{}').get('number', '')
            draft['header'] = header
        lines = draft.get('lines') or []
        if module == 'so_dk' and existing is not None:
            header, lines = shipping_loading.dk_factory_history(header, lines, existing, regenerate=True)
            draft.update(header=header, lines=lines)
        elif module != 'so_dk':
            capture(db, factory_id, lines or [header], generated=True)
        filename = _resolved_doc_filename(
            module, _filename(module, task.so_number, header), header, lines,
            db=db, factory_id=factory_id, task_id=task_id,
        )
        if module == 'supplement':
            draft['header'], filename = _supplement_export(header, filename, existing)
        if existing is not None:
            existing.filename = filename
            existing.header_json = json.dumps(draft.get('header') or {}, ensure_ascii=False)
            existing.lines_json = json.dumps(draft.get('lines') or [], ensure_ascii=False)
            existing.created_at = created_at
            existing.created_by = user.id
            doc = existing
        else:
            doc = ShippingGeneratedDoc(
                id=f'gen-{uuid4().hex}', factory_id=factory_id, task_id=task_id, module=module,
                filename=filename, header_json=json.dumps(draft.get('header') or {}, ensure_ascii=False),
                lines_json=json.dumps(draft.get('lines') or [], ensure_ascii=False),
                created_at=created_at, created_by=user.id,
            )
            db.add(doc)
        display_name = custom_supplement_name(filename) if module == 'supplement' else ''
        created.append({'module': module, 'filename': display_name or filename, 'id': doc.id})
    db.commit()
    return created


def _email_name(db, factory_id: str, task_id: str) -> str:
    task = db.get(ShippingTask, task_id) if task_id else None
    if task is None or task.factory_id != factory_id or not task.mail_item_id:
        return ''
    item = db.get(ShippingMailItem, task.mail_item_id)
    if item is None or item.factory_id != factory_id:
        return ''
    return str(item.subject or item.filename or '').strip()


def list_saved_brands(db, user: AuthContext, factory_id: str) -> list[str]:
    from app.services.shipping_mail_service import authorize

    authorize(user, factory_id, 'read')
    loading_headers = select(
        ShippingLoadingSheet.header_json, ShippingLoadingSheet.created_at, ShippingLoadingSheet.id,
        literal(False).label('is_generated'),
    ).where(ShippingLoadingSheet.factory_id == factory_id)
    modules = ('truck_export', W217_MODULE) if factory_id in W217_FACTORIES else ('truck_export',)
    generated_headers = select(
        ShippingGeneratedDoc.header_json, ShippingGeneratedDoc.created_at, ShippingGeneratedDoc.id,
        literal(True).label('is_generated'),
    ).where(ShippingGeneratedDoc.factory_id == factory_id, ShippingGeneratedDoc.module.in_(modules))
    saved = loading_headers.union_all(generated_headers).subquery()
    query = select(saved.c.header_json, saved.c.is_generated).order_by(saved.c.created_at.desc(), saved.c.id.desc())

    brands: dict[str, str] = {}
    for raw_header, is_generated in db.execute(query).yield_per(200):
        try:
            header = json.loads(raw_header)
        except (TypeError, ValueError):
            continue
        if not isinstance(header, dict) or (not is_generated and shipping_loading._sheet_variant(header) != 'dk'):
            continue
        fields = ('brandName', 'brandNote', 'brand') if is_generated else ('brandNote', 'brandName', 'brand')
        for field in fields:
            value = header.get(field)
            if isinstance(value, str) and (name := ' '.join(value.split())):
                key = ' '.join(normalize('NFKC', name).split()).casefold()
                brands.setdefault(key, name)
                break
    return list(brands.values())


def _generated_docs(factory_id: str):
    return select(ShippingGeneratedDoc).where(
        ShippingGeneratedDoc.factory_id == factory_id,
        ShippingGeneratedDoc.module != W217_MODULE,
    )


def _generated_doc(db, factory_id: str, doc_id: str):
    return db.scalar(_generated_docs(factory_id).where(ShippingGeneratedDoc.id == doc_id))


def _mail_addresses(db, factory_id: str, rows: list, tasks: dict) -> dict[str, str]:
    """Use the recognized mail, even if someone edited the sheet header afterwards."""
    linked = {row.task_id: tasks[row.task_id] for row in rows
              if row.module in ('so_dk', 'truck_bulk') and row.task_id in tasks
              and tasks[row.task_id].mail_item_id}
    if not linked:
        return {}
    sources = dict(db.execute(select(ShippingMailItem.id, ShippingMailItem.fields_json).where(
        ShippingMailItem.factory_id == factory_id, ShippingMailItem.status == 'confirmed',
        ShippingMailItem.id.in_({task.mail_item_id for task in linked.values()}),
    )).all())
    addresses = {}
    for task_id, task in linked.items():
        try:
            fields = json.loads(sources.get(task.mail_item_id) or '{}')
        except (TypeError, ValueError):
            continue
        if not isinstance(fields, dict) or not fields.get('so_number'):
            continue
        port = shipping_loading.task_origin_port(task, fields)
        address = shipping_loading.task_port_detail(task, fields, port)
        if address:
            addresses[task_id] = address
    return addresses


def list_docs(db, user: AuthContext, factory_id: str, module_prefix: str = '', *,
              include_task_id: str = '') -> list[dict]:
    from app.services.shipping_mail_service import authorize
    authorize(user, factory_id, 'read')
    query = _generated_docs(factory_id)
    if module_prefix == 'so':
        query = query.where(ShippingGeneratedDoc.module.in_(('so_dk', 'so_zuru')))
    elif module_prefix == 'truck':
        query = query.where(ShippingGeneratedDoc.module.in_(('truck_buzzbee', 'truck_bulk')))
    elif module_prefix:
        query = query.where(ShippingGeneratedDoc.module == module_prefix)
    recent = query.order_by(ShippingGeneratedDoc.created_at.desc()).limit(100)
    if task_id := include_task_id.strip():
        # Reopening a synced message can reuse a document older than the recent list.
        recent_ids = recent.with_only_columns(ShippingGeneratedDoc.id)
        recent = query.where(or_(
            ShippingGeneratedDoc.id.in_(recent_ids), ShippingGeneratedDoc.task_id == task_id,
        )).order_by(ShippingGeneratedDoc.created_at.desc())
    rows = db.scalars(recent).all()
    if not rows:
        return []
    index = shipping_loading.build_filing_code_index(db, factory_id)
    addresses = _mail_addresses(db, factory_id, rows, index['task_by_id'])
    result = []
    for row in rows:
        try:
            header = json.loads(row.header_json or '{}')
            lines = json.loads(row.lines_json or '[]')
        except (TypeError, ValueError):
            header, lines = {}, []
        brand = str(header.get('brandName') or header.get('brandNote') or header.get('brand') or '')
        if not brand and isinstance(lines, list):
            brand = next((str((line or {}).get('brand') or '') for line in lines if (line or {}).get('brand')), '')
        if not brand and row.task_id and not header.get('booking_format'):
            task = index['task_by_id'].get(row.task_id)
            brand = str(task.customer or '') if task is not None else ''
        filename = _resolved_doc_filename(
            row.module, row.filename, header, lines,
            db=db, factory_id=factory_id, task_id=row.task_id, index=index, created_at=row.created_at,
        )
        result.append({
            'id': row.id, 'module': row.module, 'filename': filename,
            **({'filename_override': custom_supplement_name(row.filename).removesuffix('.xlsx')}
               if row.module == 'supplement' else {}),
            'email_name': _email_name(db, factory_id, row.task_id),
            'brand_name': brand,
            **({'origin_port_detail': addresses[row.task_id]}
               if row.module in ('so_dk', 'truck_bulk') and row.task_id in addresses else {}),
            'task_id': row.task_id, 'created_at': row.created_at,
        })
    return result


def get_doc(db, user: AuthContext, factory_id: str, doc_id: str, *, mail_source: bool = False) -> dict:
    from app.services.shipping_mail_service import authorize
    authorize(user, factory_id, 'read')
    row = _generated_doc(db, factory_id, doc_id)
    if row is None:
        raise HTTPException(404, '生成文件不存在')
    header = json.loads(row.header_json or '{}')
    source_task_id = shipping_loading.document_task_id(db, row, header) if mail_source else ''
    payload = _enrich_payload(db, row, {
        'header': header,
        'lines': json.loads(row.lines_json or '[]'),
    }, mail_source=mail_source)
    # Reopening an old export creates a new draft. Its stored download remains unchanged.
    if row.module == 'truck_export' and 'mailSoNumbers' not in header and row.task_id:
        task = db.get(ShippingTask, row.task_id)
        if task is not None and task.factory_id == factory_id:
            payload['header']['mailSoNumbers'] = list(confirmed_mail_sos(db, factory_id, [task]).values())
    raw_filename = row.filename
    if row.module == 'supplement' and (custom := custom_supplement_name(raw_filename)):
        payload['header']['filenameOverride'] = custom.removesuffix('.xlsx')
    if mail_source and row.module == 'so_dk' and raw_filename == shipping_loading.sheet_filename(header):
        raw_filename = shipping_loading.sheet_filename(payload['header'])
    filename = _resolved_doc_filename(
        row.module, raw_filename, header if row.module in ('truck_export', 'supplement') else payload['header'], payload['lines'],
        db=db, factory_id=factory_id, task_id=row.task_id, created_at=row.created_at,
    )
    task_id = row.task_id
    if mail_source and row.module == 'so_zuru':
        # Conversion to DK/W can carry the original task, never a key which
        # exists only to reopen a standalone ZURU export in its own editor.
        task_id = source_task_id
    elif not task_id and row.module in ('truck_export', 'supplement', 'so_zuru'):
        task_id = f'legacy:{row.id}'
    return {
        'id': row.id, 'module': row.module, 'filename': filename,
        'sourceFactoryId': row.factory_id, 'task_id': task_id or '',
        'email_name': _email_name(db, factory_id, row.task_id),
        'created_at': row.created_at,
        **({'shipperFromMail': payload['shipperFromMail']} if 'shipperFromMail' in payload else {}),
        'header': payload['header'],
        'lines': payload['lines'],
    }


def update_doc(db, user: AuthContext, factory_id: str, doc_id: str, header: dict, lines: list[dict]) -> dict:
    from app.services.shipping_mail_service import authorize
    authorize(user, factory_id, 'write')
    lock_transaction(db, 'shipping-mail-records', factory_id)
    row = _generated_doc(db, factory_id, doc_id)
    if row is None:
        raise HTTPException(404, '生成文件不存在')
    if row.module == 'so_dk':
        original = json.loads(row.header_json or '{}')
        header = {**(header or {}), 'number': original.get('number', '')}
        header.pop('_cabinetLayout', None)
        if shipping_casdon.current(original):
            header['_cabinetLayout'] = original['_cabinetLayout']
        header, lines = shipping_loading.dk_factory_history(header, lines, row)
    else:
        capture(db, factory_id, lines or [])
    if row.module in ('truck_bulk', 'truck_export'):
        original = json.loads(row.header_json or '{}')
        header = dict(header or {})
        header.pop('_truckLayout', None)
        if shipping_goliath.current(original):
            if original['_truckLayout'] == shipping_goliath.LAYOUT:
                normalize_inner_packs(lines, 'tradingHouse')
            header.setdefault('preparedDate', original.get('preparedDate'))
            header = shipping_goliath.stamp(header)
            header['_truckLayout'] = original['_truckLayout']
    if row.module in ('so_dk', 'truck_bulk', 'truck_buzzbee') and header:
        header = {**header, 'transportCompanyEdited': True}
    if shipping_truck.is_buzzbee_sheet(row.module, header or {}):
        header = shipping_truck.sheet_header(factory_id, header or {})
    filename_header = header
    if row.module == 'truck_export':
        header = shipping_bulk_truck.normalize_export_naming(header)
        filename_header = {**header, 'filenameOverride': ''}
    fallback = row.filename
    if row.module == 'supplement':
        fallback = f"{header.get('to') or 'PLAYMATE'}补料单.xlsx"
    filename = _resolved_doc_filename(
        row.module, fallback, filename_header or {}, lines or [],
        db=db, factory_id=factory_id, task_id=row.task_id, created_at=row.created_at,
    )
    if row.module == 'supplement':
        header, filename = _supplement_export(header, filename, row)
    row.header_json = json.dumps(header or {}, ensure_ascii=False)
    row.lines_json = json.dumps(lines or [], ensure_ascii=False)
    row.filename = filename
    db.commit()
    return get_doc(db, user, factory_id, doc_id)


def download(db, user: AuthContext, factory_id: str, doc_id: str, *, browser_download: bool = False) -> tuple[str, bytes]:
    from app.services.shipping_mail_service import authorize
    authorize(user, factory_id, 'read')
    doc = _generated_doc(db, factory_id, doc_id)
    if doc is None:
        from fastapi import HTTPException
        raise HTTPException(404, '文件不存在')
    header = json.loads(doc.header_json or '{}')
    payload = {
        'factory_id': factory_id, 'taskId': doc.task_id,
        'header': header, 'lines': json.loads(doc.lines_json or '[]'),
    }
    payload = _enrich_payload(db, doc, payload)
    content = _render_content(doc.module, payload)
    filename = _resolved_doc_filename(
        doc.module, doc.filename, header if doc.module in ('truck_export', 'supplement') else payload['header'], payload['lines'],
        db=db, factory_id=factory_id, task_id=doc.task_id, created_at=doc.created_at,
    )
    if doc.module in {'truck_bulk', 'truck_export'}:
        filename = str(Path(filename or '车的出货单').with_suffix(shipping_bulk_truck.bulk_workbook_extension(content)))
    if browser_download:
        keep_name = (doc.module in ('truck_bulk', 'truck_export') and shipping_goliath.current(header)
                     and shipping_goliath.d_truck_number(header.get('vehicle')) and not header.get('filenameOverride'))
        if not keep_name:
            filename = browser_filename(factory_id, filename, shipment=doc.module in ('truck_bulk', 'truck_export'))
    return filename, content


def open_doc(db, user: AuthContext, factory_id: str, doc_id: str) -> dict:
    from app.services import file_open
    filename, content = download(db, user, factory_id, doc_id)
    sheets = file_open.workbook_preview(filename, content)
    path = file_open.open_bytes(filename, content)
    return {'opened': True, 'path': path, 'filename': filename, 'sheets': sheets}


def preview_doc(db, user: AuthContext, factory_id: str, doc_id: str) -> dict:
    from app.services.file_open import workbook_preview
    filename, content = download(db, user, factory_id, doc_id)
    return {'opened': False, 'path': '', 'filename': filename, 'sheets': workbook_preview(filename, content)}


def update_doc_header(db, user: AuthContext, factory_id: str, doc_id: str, payload: dict) -> dict:
    from fastapi import HTTPException
    from app.services.shipping_mail_service import authorize
    authorize(user, factory_id, 'write')
    lock_transaction(db, 'shipping-mail-records', factory_id)
    doc = _generated_doc(db, factory_id, doc_id)
    if doc is None:
        raise HTTPException(404, '文件不存在')
    if doc.module == 'supplement' and 'filenameOverride' in payload:
        # Do not reserialize even a legacy header: confirmations hash the original bytes.
        doc.filename = supplement_storage_name(payload['filenameOverride'])
        filename = custom_supplement_name(doc.filename)
        db.commit()
        return {'updated': True, 'filename': filename}
    header = json.loads(doc.header_json or '{}')
    for key in ('contractNo', 'plate'):
        if key in payload:
            header[key] = str(payload.get(key) or '')
    if doc.module == 'truck_export':
        header.update({key: payload[key] for key in ('filenameOverride', 'cargoType') if key in payload})
        header = shipping_bulk_truck.normalize_export_naming(header)
    doc.header_json = json.dumps(header, ensure_ascii=False)
    remark = str(payload.get('remark') or '').strip()
    if remark and not (doc.module in ('truck_bulk', 'truck_export') and shipping_goliath.current(header)):
        previous = str(header.get('exceptionNote') or '').strip()
        lines = json.loads(doc.lines_json or '[]')
        for line in lines:
            if not isinstance(line, dict):
                continue
            text = str(line.get('remark') or '')
            for token in (previous, remark):
                if token:
                    text = text.replace(token, '')
            line['remark'] = ' '.join(text.split())
        doc.lines_json = json.dumps(lines, ensure_ascii=False)
    if remark:
        header['exceptionNote'] = remark
        doc.header_json = json.dumps(header, ensure_ascii=False)
    db.commit()
    return {'updated': True, 'filename': get_doc(db, user, factory_id, doc_id)['filename']}


def delete_doc(db, user: AuthContext, factory_id: str, doc_id: str) -> dict:
    from app.services.shipping_mail_service import authorize
    authorize(user, factory_id, 'write')
    doc = _generated_doc(db, factory_id, doc_id)
    if doc is None:
        from fastapi import HTTPException
        raise HTTPException(404, '文件不存在')
    db.delete(doc)
    db.commit()
    return {'deleted': True}


def save_doc(db, user: AuthContext, factory_id: str, doc_id: str) -> dict:
    from app.services.shipping_exports import save_shipping_download
    filename, content = download(db, user, factory_id, doc_id)
    path = save_shipping_download(factory_id, filename, content)
    return {'saved': True, 'path': path}
