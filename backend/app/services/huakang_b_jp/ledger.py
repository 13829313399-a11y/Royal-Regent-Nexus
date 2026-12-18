"""Read confirmed JP enquiries alongside orders, without converting them into orders."""
from sqlalchemy import JSON, Integer, String, cast, func, literal, or_, select, true, type_coerce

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
    result = select(c.id, c.pos, c.stamp).where(c.rank == 1)
    if q.strip():
        number = cast(c.first_no + c.pos, String)
        padded = (func.lpad(number, func.greatest(4, func.length(number)), '0') if dialect == 'postgresql'
                  else func.printf('%04d', c.first_no + c.pos))
        search = q.strip()
        result = result.where(or_(
            *((c[k].icontains(search, autoescape=True)) for k in fields),
            (c.first_no > 0) & (c.prefix + '-' + padded).icontains(search, autoescape=True),
            literal('JP 问单').icontains(search, autoescape=True)))
    return result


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


def page(db, orders, *, only, q, page_number, page_size):
    keys = _enquiries(db.get_bind().dialect.name, q)
    if not only:
        keys = keys.union_all(orders.with_only_columns(Line.id, literal(-1), Line.updated_at))
    keys = keys.subquery()
    total = db.scalar(select(func.count()).select_from(keys))
    selected = db.execute(select(keys).order_by(keys.c.stamp.desc(), keys.c.id, keys.c.pos)
                          .offset((page_number - 1) * page_size).limit(page_size)).all()
    line_ids = {i for i, pos, _ in selected if pos == -1}
    export_ids = {i for i, pos, _ in selected if pos != -1}
    lines = {o.id: o for o in db.scalars(select(Line).where(
        Line.factory_id == FACTORY, Line.id.in_(line_ids)))} if line_ids else {}
    exports = {e.id: e for e in db.scalars(select(JPExport).where(
        JPExport.factory_id == FACTORY, JPExport.id.in_(export_ids)))} if export_ids else {}
    return total, [customer_order_ledger.line_out(db, lines[i]) if pos == -1 else _line(exports[i], pos)
                   for i, pos, _ in selected]
