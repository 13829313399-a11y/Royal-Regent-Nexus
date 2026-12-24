"""Read confirmed JP enquiries alongside orders, without converting them into orders."""
import json
from collections import defaultdict
from unicodedata import normalize

from sqlalchemy import (
    JSON, Integer, String, and_, case, cast, false, func, inspect, literal, or_, select, true, type_coerce,
)

from app.models.carton_procurement import CartonAuditEvent as Event, CartonImportBatch as Batch
from app.models.customer_order_ledger import OrderLedgerLine as Line
from app.models.huakang_b_jp import JPExport
from app.services import customer_order_ledger
from .intake import CUSTOMER, FACTORY


def _enquiries(dialect, q):
    # Page by physical line, not export batch. Only the selected page needs the
    # export metadata, and no workbook or original email is loaded.
    if dialect == 'postgresql':
        rows = func.json_array_elements(JPExport.data['rows']).table_valued(
            'value', with_ordinality='ordinality')
        index = rows.c.ordinality - 1
    else:
        rows = func.json_each(JPExport.data, '$.rows').table_valued('key', 'value')
        index = cast(rows.c.key, Integer)
    row = type_coerce(rows.c.value, JSON)
    # Re-generating an unnumbered line with references should show its latest
    # confirmed data. Never group different source rows by a blank PO or SKU.
    physical = JPExport.id + ':' + cast(index, String)
    # Source IDs include filenames. A renamed email is still the same source
    # when its customer, PO, long code and selected quantity also match. Rows
    # without a long code must stay distinct even if all their cells are blank.
    source = func.coalesce(func.nullif(row['source_hash'].as_string(), ''),
                           func.nullif(row['id'].as_string(), ''), physical)
    identity = (source, func.lower(row['customer'].as_string()), row['customer_po'].as_string(),
                func.coalesce(func.nullif(row['long_code'].as_string(), ''), physical),
                row['qty'].as_string())
    rank = func.row_number().over(partition_by=identity, order_by=(
        (JPExport.first_number > 0).desc(), JPExport.created_at.desc(), JPExport.id, index))
    fields = ('customer', 'customer_po', 'item_t', 'sub_item_t', 'baby_item', 'long_code', 'product_t', 'description')
    # JP stores Shanghai ISO strings, the order ledger uses local SQL timestamps.
    stamp = func.replace(func.substr(JPExport.created_at, 1, 19), 'T', ' ')
    query = select(JPExport.id.label('id'), index.label('pos'), stamp.label('stamp'),
                   rank.label('rank'), JPExport.data['prefix'].as_string().label('prefix'),
                   JPExport.first_number.label('first_no'),
                   *(row[k].as_string().label(k) for k in fields)).select_from(JPExport).join(
                       rows, true()).where(JPExport.factory_id == FACTORY).subquery()
    c = query.c
    number = cast(c.first_no + c.pos, String)
    padded = (func.lpad(number, func.greatest(4, func.length(number)), '0') if dialect == 'postgresql'
              else func.printf('%04d', c.first_no + c.pos))
    # An unnumbered enquiry may display a PO as its reference. It must never
    # participate in a join on the permanent JP order number.
    so = case((and_(c.first_no > 0, c.prefix != ''), c.prefix + '-' + padded))
    match = true()
    if search := q.strip():
        match = or_(
            *(c[k].icontains(search, autoescape=True) for k in fields),
            so.icontains(search, autoescape=True),
            literal('JP 问单').icontains(search, autoescape=True))
    # Suppress superseded unnumbered retries only. Distinct assigned numbers
    # must survive even if the source cells are otherwise identical.
    return select(c.id, c.pos, c.stamp, so.label('so'), match.label('matched'),
                  func.count().over(partition_by=so).label('copies')).where(or_(c.rank == 1, so.is_not(None)))


def _receipts(db):
    """Only committed JP business reports, including those predating this view.

    Never infer JP from a customer nickname or from a warehouse backfill.
    The receipt fixes the actual customer code chosen at confirmation time.
    """
    if not inspect(db.connection()).has_table(Event.__tablename__):
        return None
    raw = Event.detail_json
    if db.get_bind().dialect.name == 'postgresql':
        data = cast(case((func.pg_input_is_valid(raw, 'json'), raw), else_='{}'), JSON)
    else:
        data = type_coerce(case((func.json_valid(raw), raw), else_='{}'), JSON)
    batch = data['batches'][0]
    return select(Event.entity_id.label('digest'), batch['customer_code'].as_string().label('customer'),
                  batch['batch_id'].as_string().label('batch_id'), data['as_of_date'].as_string().label('day'),
                  Event.sequence.label('sequence')).where(
        Event.factory_id == FACTORY, Event.entity_type == 'huakang_b_schedule',
        Event.event_type == 'HUAKANG_B_SCHEDULE_IMPORTED', data['origin'].as_string() == 'business',
        data['jp_customer'].as_string() != '', batch['batch_id'].as_string() != '',
        data['ledger']['created'].as_string().is_not(None),
        data['batches'][1]['batch_id'].as_string().is_(None)).cte()


def _report_rows(raw, *, include_history=False):
    try:
        report = json.loads(raw)
    except (ValueError, TypeError):
        return
    if not isinstance(report, dict):
        return
    groups = ('rows', 'huakang_b_terminal_rows') if include_history else ('rows',)
    for group in groups:
        rows = report.get(group)
        if isinstance(rows, list):
            yield from (row for row in rows if isinstance(row, dict))


def _reference(row):
    return normalize('NFKC', str(row.get('source_reference') or '')).strip()


def _verified_item_ids(db, receipts, candidates):
    """The unified ITEM import can fall back to PO/contract when SO is empty.

    Check the actual reference in the saved batch, not equality with a PO.
    Fetch only batches with candidate lines, once each, even for old imports.
    """
    r = receipts.c
    by_batch = defaultdict(dict)
    sheet = Line.data['item_sheet_name'].as_string()
    query = select(Line.id, sheet, Line.data['id'].as_string(), Line.reference_no,
                   r.batch_id, r.digest).join_from(Line, receipts, and_(
        Line.customer_code == r.customer,
        Line.data['import_controls']['huakang_b_archive'].as_string() == r.digest
    )).where(*candidates, sheet != '华康B')
    for line_id, name, source_id, so, batch_id, digest in db.execute(query):
        by_batch[batch_id, digest].setdefault((name, source_id, so), set()).add(line_id)
    if not by_batch or not inspect(db.connection()).has_table(Batch.__tablename__):
        return []
    verified = set()
    reports = select(Batch.id, Batch.source_sha256, Batch.parse_summary_json).where(
        Batch.factory_id == FACTORY, Batch.import_type == 'WEEKLY_SCHEDULE',
        Batch.id.in_({key[0] for key in by_batch}))
    for batch_id, digest, raw in db.execute(reports.execution_options(yield_per=1)):
        source = by_batch.get((batch_id, digest), {})
        for row in _report_rows(raw):
            if row.get('schedule_section') != 'PENDING' or row.get('order_type') != '正单':
                continue
            key = (str(row.get('source_sheet')), f"ITEM-{row.get('source_row')}", _reference(row))
            if key in source:
                verified.update(source[key])
    return sorted(verified)


def _links(db, receipts, q='', *, reference=None):
    # Determine uniqueness over the full factory before searching or paging.
    # Distinct SO children are still separate production lines. Do not attach
    # one enquiry to an arbitrary child, even if a filter matches just one.
    e = _enquiries(db.get_bind().dialect.name, q).cte().c
    candidates = (Line.factory_id == FACTORY, Line.data['source_kind'].as_string() == 'formal',
                  Line.reference_no.in_(select(e.so).where(e.so.is_not(None))))
    if reference is not None:
        candidates += (Line.reference_no == reference,)
    eligible = false()
    if receipts is not None:
        # Native JP reports require 订单编号 on every line. Converted reports
        # need row-level proof to distinguish a real SO from a fallback.
        proof = select(receipts.c.customer, receipts.c.digest).distinct().subquery().c
        native = and_(Line.data['item_sheet_name'].as_string() == '华康B',
                      select(1).where(proof.customer == Line.customer_code,
                          proof.digest == Line.data['import_controls']['huakang_b_archive'].as_string()).exists())
        verified = _verified_item_ids(db, receipts, candidates)
        eligible = or_(native, Line.id.in_(verified)) if verified else native
    orders = select(Line.reference_no.label('so'), func.min(Line.id).label('id'),
                    func.count().label('n')).where(*candidates, eligible).group_by(Line.reference_no).subquery()
    unambiguous = and_(e.copies == 1, orders.c.n == 1)
    return select(e.id, e.pos, e.stamp, e.so, e.matched,
                  case((unambiguous, orders.c.id)).label('line_id'),
                  and_(e.so.is_not(None), or_(e.copies > 1, func.coalesce(orders.c.n, 0) > 1)).label('conflict')
                  ).outerjoin(orders, orders.c.so == e.so).cte()


def _stages(db, receipts, numbers):
    """Source status is advisory. Absence cannot prove shipment or cancellation."""
    if not numbers or receipts is None or not inspect(db.connection()).has_table(Batch.__tablename__):
        return {}
    r = receipts.c
    saved = db.execute(select(Batch.parse_summary_json, r.day).join_from(
        receipts, Batch, and_(Batch.id == r.batch_id, Batch.source_sha256 == r.digest)
    ).where(Batch.factory_id == FACTORY, Batch.import_type == 'WEEKLY_SCHEDULE', Batch.status != 'REJECTED')
        .order_by(r.day.desc(), Batch.created_at.desc(), r.sequence.desc()).limit(1)).first()
    if not saved:
        return {}
    stages = {}
    for row in _report_rows(saved[0], include_history=True):
        so = _reference(row)
        if so not in numbers:
            continue
        stage = '已验货' if row.get('schedule_section') == 'INSPECTED' else row.get('order_type')
        if stage in ('问单', '确认单', '正单', '已验货', '取消单'):
            stages[so] = dict(stage=stage if so not in stages else '编号待核对', as_of=saved[1])
    return stages


def _line(export, pos):
    row = export.data['rows'][pos]
    def value(field):
        v = row.get(field)
        return str(v).strip() if v is not None else ''
    def day(field):
        return value(field).replace('/', '-')
    prefix = export.data.get('prefix')
    number = f'{prefix}-{export.first_number + pos:04d}' if prefix and export.first_number else ''
    # Whitelist the fields visible in the ledger. Do not expose the export JSON,
    # email body, source IDs, price matching internals or unrelated selected lines.
    data = dict(document_kind='jp_enquiry', order_number=number, po_no=value('customer_po'),
                received_date=day('order_date'), requested_ship_date=day('cutoff_date'),
                planned_inspection_date=day('ship_date'), parent_product_no=value('item_t'),
                child_product_no=value('sub_item_t'), customs_item=value('baby_item'),
                long_code=value('long_code'), product_name=value('product_t') or value('description'),
                product_version=value('pkg'), quantity=value('qty'), units_per_carton=value('carton_t'),
                country=value('country'), unit_price_hkd=value('price_t'), note=value('note'),
                merchandiser=(export.data.get('inputs') or {}).get('merchandiser', ''))
    return dict(id=f'jp-enquiry-{export.id}-{pos}', factory_id=FACTORY, customer_code=CUSTOMER,
                customer_name=value('customer'), reference_no=number or value('customer_po'),
                product_no=value('sub_item_t') or value('item_t') or value('baby_item') or value('long_code'),
                quantity=value('qty'), status='enquiry', data=data, created_at=export.created_at,
                updated_at=export.created_at)


def ledger_keys(db, orders, receipts, *, only, q):
    links = _links(db, receipts, q)
    c = links.c
    keys = select(c.id, c.pos, c.stamp, c.so, c.conflict).where(c.line_id.is_(None), c.matched)
    if not only:
        # A hit on the original PO, customer or long code should return the
        # converted order, even when its formal fields have since changed.
        matches = orders.with_only_columns(Line.id)
        visible = Line.id.in_(matches)
        if q.strip():
            visible = or_(visible, c.matched)
        formal = select(Line.id, literal(-1), Line.updated_at, c.so, false()).outerjoin(
            links, Line.id == c.line_id).where(Line.factory_id == FACTORY, visible)
        keys = keys.union_all(formal)
    return keys.subquery()


def page(db, orders, *, only, q, page_number, page_size):
    receipts = _receipts(db)
    keys = ledger_keys(db, orders, receipts, only=only, q=q)
    total = db.scalar(select(func.count()).select_from(keys))
    selected = db.execute(select(keys).order_by(keys.c.stamp.desc(), keys.c.id, keys.c.pos)
                          .offset((page_number - 1) * page_size).limit(page_size)).all()
    lines = {o.id: o for o in db.scalars(select(Line).where(
        Line.factory_id == FACTORY, Line.id.in_([x.id for x in selected if x.pos == -1])))}
    exports = {e.id: e for e in db.scalars(select(JPExport).where(
        JPExport.factory_id == FACTORY, JPExport.id.in_([x.id for x in selected if x.pos != -1])))}
    stages = _stages(db, receipts, {x.so for x in selected if x.so and not x.conflict})
    items = []
    for x in selected:
        if x.pos == -1:
            item = customer_order_ledger.line_out(db, lines[x.id])
            if x.so:
                item['jp_converted'] = True
        else:
            item = _line(exports[x.id], x.pos)
        if x.conflict:
            item['jp_conflict'] = True
        elif x.so in stages:
            item['jp_schedule'] = stages[x.so]
        items.append(item)
    return total, items


def original_enquiry(db, line):
    """The immutable export remains the source; never copy it into order versions."""
    if line.factory_id != FACTORY or not (line.data.get('import_controls') or {}).get('huakang_b_archive'):
        return None
    receipts = _receipts(db)
    if receipts is None:
        return None
    links = _links(db, receipts, reference=line.reference_no)
    result = db.execute(select(JPExport, links.c.pos).join(
        links, JPExport.id == links.c.id).where(
        JPExport.factory_id == FACTORY, links.c.line_id == line.id)).one_or_none()
    if result is None:
        return None
    original = _line(*result)
    stage = _stages(db, receipts, {line.reference_no}).get(line.reference_no)
    if stage:
        original['jp_schedule'] = stage
    return original
