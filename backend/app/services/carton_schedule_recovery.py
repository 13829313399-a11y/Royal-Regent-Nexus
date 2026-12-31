"""Proven display values only. Never mutate a receipt or an order identity."""
from collections import Counter, OrderedDict, defaultdict
import re
from threading import Lock
from datetime import date, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from sqlalchemy import func

from app.services.carton_item_formulas import quantity_value
from app.models.customer_order_ledger import OrderLedgerSource
from app.services.carton_schedule_display_evidence import source_kind, summary_object
from app.services.carton_schedule_original import KIND, scoped_source


def _point(row):
    name, number = row.get("source_sheet"), row.get("source_row")
    if isinstance(name, str) and name.strip() and type(number) is int and number > 0:
        return name, number


def _missing(value):
    return value is None or value == ""


def from_upload(data, rows, owner, fields):
    """The caller already proved a unique direct export of these exact input bytes."""
    if source_kind(data) != "UPLOADED" or summary_object(data, "schedule_customer").get("customer_code") != owner:
        return {}
    previous = [r for r in data.get("rows", ()) if isinstance(r, dict)]
    counts = Counter(_point(r) for r in previous)
    present = Counter(_point(r) for _, r in rows)
    originals = {_point(r): r for r in previous}
    same = set(fields) - {"source_reference", "quantity", "carton_count", "split_source"}
    result = {}
    for _, row in rows:
        key = _point(row)
        if not key or counts[key] != 1 or present[key] != 1:
            continue
        old = originals[key]
        if (not row.get("contract_no") or not row.get("item_no")
                or row.get("schedule_section") not in ("PENDING", "SHIPPED")
                or any(r.get("template") != "unified-item" or r.get("schedule_customer_code") != owner
                       or r.get("split_source") or r.get("huakang_b") for r in (old, row))
                or any(old.get(k) != row.get(k) for k in same)
                or any(not _missing(row.get(k)) and row[k] != old.get(k) for k in ("quantity", "carton_count"))):
            continue
        proof = {}
        so = old.get("source_reference")
        if not isinstance(so, str) or not so.strip():
            continue
        if _missing(row.get("source_reference")) and so == old["contract_no"]:
            proof["source_reference"] = so
        elif so != row.get("source_reference"):
            continue
        quantity = old.get("quantity")
        if (_missing(row.get("quantity")) and type(quantity) in (int, float)
                and 0 < quantity < 1e15):
            proof["quantity"] = quantity
        if proof:
            result[key] = proof
    return result


MAX_BYTES = 40 * 1024 * 1024
_CACHE = OrderedDict()
_LOCK = Lock()


def _want_date(row):
    return (not row.get("inspection_window") and not row.get("source_inspection_window")
            and row.get("customer_due_date"))


def _read_sheet(sheet, header, last, work):
    if not 1 <= header <= 30 or not header < last <= 6000:
        return {}
    rows = sheet.iter_rows(min_row=header, max_row=last, max_col=96)
    names = [str(cell.value).strip() for cell in next(rows)]
    quantities = [col for col, label in enumerate(names) if label in ("数量", "數量")]
    dates = names.count("验货日期") == names.count("客要求走货期") == 1
    if dates:
        check, due = names.index("验货日期"), names.index("客要求走货期")
    cells, results = {}, defaultdict(dict)
    for number, row in enumerate(rows, header + 1):
        if len(quantities) == 1:
            cells[number] = row[quantities[0]]
        if not dates or row[check].data_type != "f" or not isinstance(row[check].value, str):
            continue
        match = re.fullmatch(rf"={get_column_letter(due + 1)}{number}-([1-9]|[12][0-9]|3[01])", row[check].value)
        value = row[due].value
        if match and isinstance(value, date):
            day = value.date() if isinstance(value, datetime) else value
            results[number]["due"] = day.isoformat()
            results[number]["inspection_window"] = (day - timedelta(days=int(match[1]))).isoformat()
    for number, cell in cells.items():
        if cell.data_type == "f" and work[0] > 0:
            qty = quantity_value(quantities[0] + 1, number, cells.get, work)
            if qty is not None:
                results[number]["quantity"] = qty
    return results


def _layout(data):
    ends = Counter()
    for row in data.get("rows", ()):
        if isinstance(row, dict) and (key := _point(row)):
            ends[key[0]] = max(ends[key[0]], key[1])
    return tuple((m["sheet"], m["header_row"], ends[m["sheet"]]) for m in data.get("field_mappings") or ()
                 if isinstance(m, dict) and isinstance(m.get("sheet"), str) and m["sheet"] in ends
                 and type(m.get("header_row")) is int and "item" in m["sheet"].lower())


def _formula_values(content, layout):
    if not content or not layout or len(content) > MAX_BYTES or sum(last for _, _, last in layout) > 20000:
        return {}
    try:
        if not content.startswith(b"PK"):
            from app.services.customer_order_buzzbee import _decrypt_schedule
            content, _ = _decrypt_schedule(content)
        with ZipFile(BytesIO(content)) as archive:
            if sum(z.file_size for z in archive.infolist()) > 64 * 1024 * 1024:
                return {}
        book = load_workbook(BytesIO(content), read_only=True, keep_links=False, data_only=False)
        try:
            work = [100000]
            return {(name, n): proof for name, header, last in layout if name in book.sheetnames
                    for n, proof in _read_sheet(book[name], header, last, work).items()}
        finally:
            book.close()
    except Exception:
        # Unreadable, truncated or unsupported workbook. Never block the summary.
        return {}


def inspection_dates(content, data):
    if (not any(_want_date(row) for row in data["rows"])
            or not any("inspection_window" in m["fields"] for m in data["field_mappings"])):
        return {}
    values = _formula_values(content, _layout(data))
    return {key: values[key]["inspection_window"] for row in data["rows"]
            if _want_date(row) and (key := _point(row)) in values
            and values[key].get("due") == row["customer_due_date"]}


def _archived(read, batch, data, owner):
    digest = getattr(batch, "source_sha256", "")
    layout = _layout(data)
    if (not owner or read.factory != batch.factory_id or not digest or not layout
            or source_kind(data) != "GENERATED"
            or summary_object(data, "schedule_customer").get("customer_code") != owner):
        return {}
    # Immutable archive scoped to this receipt. Retain numeric results only,
    # never the original bytes, a workbook or a session.
    query = scoped_source(read.factory, owner, digest).where(
        OrderLedgerSource.kind == KIND, func.length(OrderLedgerSource.content) <= MAX_BYTES)
    identifier = read.db.scalar(query.with_only_columns(OrderLedgerSource.id))
    if not identifier:
        return {}
    key = read.factory, owner, identifier, digest, layout
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    content = read.db.scalar(query.where(OrderLedgerSource.id == identifier).with_only_columns(OrderLedgerSource.content))
    if not content or sha256(content).hexdigest() != digest:
        return {}
    result = _formula_values(content, layout)
    with _LOCK:
        _CACHE[key] = result
        while len(_CACHE) > 24:
            _CACHE.popitem(last=False)
    return result


def attach(items, read, recovered):
    from app.services.carton_procurement_imports import _is_360_schedule_customer, _schedule_360_item_no

    batches, projections = {}, {}
    for item in items:
        source = item.source
        row, batch = source.row, source.batch
        key = _point(row)
        if not key or row.get("template") != "unified-item" or row.get("huakang_b"):
            continue
        proof = {}
        if not item.can_order and (item.queue == "DATA_ISSUE" or row.get("schedule_section") == "SHIPPED"):
            proof.update(recovered.get((batch.id, *key), {}))
        if read is not None and (_want_date(row) or row.get("quantity") is None or not row.get("item_no")):
            if batch.id not in projections:
                projections[batch.id] = read.projection(batch)
            data = projections[batch.id]
            owner = row.get("schedule_customer_code")
            master = summary_object(data, "schedule_customer")
            if owner and owner == master.get("customer_code") and batch.factory_id == read.factory:
                business = summary_object(data, "business_source").get("customer_code")
                options = {**master, "business_customer_code": business or master.get("business_customer_code")}
                if not item.can_order and not row.get("item_no") and _is_360_schedule_customer(options):
                    if number := _schedule_360_item_no(row):
                        proof["item_no"] = number
                if _want_date(row) or row.get("quantity") is None:
                    if batch.id not in batches:
                        batches[batch.id] = _archived(read, batch, data, owner)
                    values = batches[batch.id].get(key, {})
                    if _want_date(row) and values.get("due") == row.get("customer_due_date"):
                        proof["inspection_window"] = values["inspection_window"]
                    if not item.can_order and row.get("quantity") is None and "quantity" in values:
                        proof["quantity"] = values["quantity"]
                        item.quantity_formula = True
        item.recovered = proof or None
