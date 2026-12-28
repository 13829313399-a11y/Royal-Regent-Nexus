"""Post and reconcile whole spool loans without reading or changing stock."""
from hashlib import sha256
from io import BytesIO
from unicodedata import normalize

from fastapi import HTTPException
from sqlalchemy import inspect, select, update
from sqlalchemy.exc import OperationalError

from app.core.time import business_now
from app.models.fabric_spools import FabricSpoolEntry, FabricSpoolFlow, FabricSpoolLedgerState

FACTORY = 'huakang-c'
PARTY_LABELS = {'SUPPLIER': '供应商', 'WORKSHOP': '车间'}


def ensure_schema(db):
    tables = inspect(db.connection()).get_table_names()
    if FabricSpoolLedgerState.__tablename__ not in tables or FabricSpoolEntry.__tablename__ not in tables:
        raise HTTPException(503, '线筒借还小本数据库尚未升级，请执行迁移 20261207_fabric_spools')


def _lock_ledger(db):
    dialect = db.get_bind().dialect.name
    if dialect == 'sqlite':
        from sqlalchemy.dialects.sqlite import insert
    elif dialect == 'postgresql':
        from sqlalchemy.dialects.postgresql import insert
    else:
        raise HTTPException(503, '线筒借还登记仅支持 SQLite / PostgreSQL')
    db.execute(insert(FabricSpoolLedgerState).values(factory_id=FACTORY, revision=0).on_conflict_do_nothing())
    # Updating the singleton takes a transaction lock even on SQLite.
    db.execute(update(FabricSpoolLedgerState).where(FabricSpoolLedgerState.factory_id == FACTORY)
               .values(revision=FabricSpoolLedgerState.revision))
    return db.get(FabricSpoolLedgerState, FACTORY, populate_existing=True)


def _entry_query():
    return (select(FabricSpoolEntry).where(FabricSpoolEntry.factory_id == FACTORY)
            .order_by(FabricSpoolEntry.business_date, FabricSpoolEntry.sequence))


def _entry_view(row):
    return dict(request_id=row.request_id, business_date=row.business_date.isoformat(), party_key=row.party_key,
                party_type=row.party_type, party_name=row.party_name, quantity=row.quantity, direction=row.direction,
                lent=row.quantity if row.direction == 'LEND' else 0,
                returned=row.quantity if row.direction == 'RETURN' else 0,
                actor_name=row.actor_name, note=row.note, occurred_at=row.occurred_at)


def ledger(db):
    ensure_schema(db)
    entries, parties, revision = [], {}, 0
    # The revision, running balances, entries and totals all use one ordered read.
    for row in db.scalars(_entry_query()):
        entry = _entry_view(row)
        revision = max(revision, row.sequence)
        party = parties.setdefault(row.party_key, dict(party_key=row.party_key, party_type=row.party_type,
            party_name=row.party_name, lent=0, returned=0, outstanding=0))
        party['lent'] += entry['lent']
        party['returned'] += entry['returned']
        party['outstanding'] = party['lent'] - party['returned']
        entries.append({**entry, 'outstanding': party['outstanding']})
    return dict(factory_id=FACTORY, revision=revision, business_date=business_now().date().isoformat(),
        outstanding=sum(party['outstanding'] for party in parties.values()),
        parties=sorted(parties.values(), key=lambda party: (-party['outstanding'], party['party_name'], party['party_type'])),
        entries=list(reversed(entries)))


def _check_balance(db, candidate):
    rows = db.scalars(_entry_query().where(FabricSpoolEntry.party_key == candidate.party_key)).all()
    balance = 0
    for row in sorted([*rows, candidate], key=lambda item: (item.business_date, item.sequence)):
        if row.direction == 'RETURN' and row.quantity > balance:
            raise HTTPException(409, f'{row.business_date} 归还 {row.quantity} 筒时仅欠 {balance} 筒，请核对业务日期和数量')
        balance += row.quantity if row.direction == 'LEND' else -row.quantity


def post(db, actor, payload):
    ensure_schema(db)
    now = business_now()
    request_id = str(payload.request_id)
    signature = sha256((actor.id + '\0' + payload.model_dump_json()).encode()).hexdigest()
    label = ' '.join(payload.party_name.split())
    canonical_name = ' '.join(normalize('NFKC', label).casefold().split())
    party_key = sha256((payload.party_type + '\0' + canonical_name).encode()).hexdigest()
    try:
        state = _lock_ledger(db)
        existing = db.get(FabricSpoolEntry, request_id)
        if existing:
            if existing.request_hash != signature:
                raise HTTPException(409, '该请求编号已有记录，请刷新线筒小本核对原记录')
            result = _entry_view(existing)
            db.rollback()
            return result
        # The first automatic movement cuts over the factory. A lost legacy
        # acknowledgement can still be replayed above without adding a row.
        if inspect(db.connection()).has_table(FabricSpoolFlow.__tablename__) and db.scalar(
                select(FabricSpoolFlow.id).where(FabricSpoolFlow.factory_id == FACTORY).limit(1)):
            raise HTTPException(409, '已启用随单记筒，旧账只供查询。请刷新后在新账登记空筒交接。')
        if payload.business_date > now.date():
            raise HTTPException(422, '业务日期不能晚于今天')
        candidate = FabricSpoolEntry(request_id=request_id, factory_id=FACTORY, sequence=state.revision + 1,
            request_hash=signature, business_date=payload.business_date, party_key=party_key, party_type=payload.party_type,
            party_name=label, direction=payload.direction, quantity=payload.quantity, actor_id=actor.id,
            actor_name=actor.display_name, note=payload.note, occurred_at=now.isoformat())
        _check_balance(db, candidate)
        db.add(candidate)
        state.revision = candidate.sequence
        result = _entry_view(candidate)
        db.commit()
        return result
    except OperationalError as exc:
        db.rollback()
        if db.get_bind().dialect.name == 'sqlite' and any(word in str(exc.orig).lower() for word in ('locked', 'busy')):
            raise HTTPException(409, '另一笔记录正在保存，请刷新线筒小本后重试') from exc
        raise
    except Exception:
        db.rollback()
        raise


def export_xlsx(report):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    book = Workbook()
    book.active.title = '往来余额'
    detail = book.create_sheet('借还明细')
    columns = [('party_type', '类别', 12), ('party_name', '往来对象', 30), ('lent', '发出（筒）', 14),
               ('returned', '归还（筒）', 14), ('outstanding', '欠筒数', 12)]
    for sheet, rows, fields in (
        (book.active, report['parties'], columns),
        (detail, report['entries'], [('business_date', '日期', 14), *columns,
                                   ('actor_name', '经办人', 18), ('note', '备注', 42)]),
    ):
        sheet.append([header for _, header, _ in fields])
        for row in rows:
            sheet.append([PARTY_LABELS[row[field]] if field == 'party_type' else row[field] for field, _, _ in fields])
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = 's'
        for column, (_, _, width) in enumerate(fields, 1):
            sheet.cell(1, column).font = Font(bold=True)
            sheet.column_dimensions[get_column_letter(column)].width = width
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    book.save(output)
    return output.getvalue()
