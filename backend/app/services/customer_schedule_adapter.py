"""Private PO parser input for a registered workbook whose columns moved.

The user's envelope is used for delivery. The normalized sheets exist only while
running the existing PO rules and are never installed as the customer's template.
"""
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

from openpyxl import Workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from . import buzzbee_schedule_excel as excel
from . import customer_order_unified as unified
from . import buzzbee_schedule as schedule
from .buzzbee_schedule_po import sync_confirmed
from .customer_order_buzzbee import schedule_max_mb
from app.models.buzzbee_schedule import BuzzBeeScheduleBook as Book, BuzzBeeScheduleRow as Row, BuzzBeeScheduleEdit as Edit


def parser_input(layout, records):
    if not {"order","review"}.issubset(layout) or len(layout) < 3:
        raise unified.CustomerOrderUnifiedError("请先补齐接单、正单评审及 ITEM 三类工作表")
    wb = Workbook()
    wb.remove(wb.active)
    # The generic parser reads a single ITEM history. The online workbook retains
    # its individual classifications and routes confirmed rows to their real tabs.
    groups = {"接单表":["order"], "正单评审表":["review"],
              "ITEM表":[s for s in layout if s not in ("order","review")]}
    by_sheet = defaultdict(list)
    for r in records:
        by_sheet[r["sheet"]].append(r)
    for name, keys in groups.items():
        ws = wb.create_sheet(name)
        item = name == "ITEM表"
        headers = list(unified.ITEM_HEADERS if item else unified.ORDER_HEADERS)
        fields = list(excel.ITEM_FIELDS if item else [*excel.ORDER_FIELDS,keys[0]+"_note"])
        standard = dict(zip(fields,range(1,len(fields)+1)))
        column_maps = {}
        for key in keys:
            mapping = {}
            for col in layout[key]["columns"]:
                n = standard.get(col["key"])
                if n is None:
                    if col["label"] not in headers:
                        headers.append(col["label"])
                    n = headers.index(col["label"])+1
                mapping[col["key"]] = n
            column_maps[key] = mapping
        for n,label in enumerate(headers,1):
            ws.cell(3,n,label)
        sections = [[],[]]
        for key in keys:
            area = 0
            for r in by_sheet[key]:
                if not r["identity"]:
                    if any(v["v"].strip() in {"取消单","已走货","已走货订单","备料单","总计","合计"} for v in r["cells"].values()):
                        area = 1
                    continue
                sections[area].append((key,r))
        for group, rows in enumerate(sections):
            if group:
                ws.append(["取消单"])
            for key,r in rows:
                position = ws.max_row+1
                for field,v in r["cells"].items():
                    value = v.get("c") if v["t"] == "f" else v["v"]
                    if v["t"] == "protected" or value in (None,""):
                        continue
                    cell = ws.cell(position,column_maps[key][field],value)
                    if v["t"] == "s":
                        cell.data_type = "s"
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def process(kwargs, exporting):
    source = kwargs["schedule_content"]
    max_mb = schedule_max_mb(kwargs["factory_id"], kwargs["customer_code"], default=excel.DEFAULT_WORKBOOK_MAX_MB)
    parsed = excel.parse(source, max_mb=max_mb)
    data = {**kwargs,"schedule_content": parser_input(*parsed)}
    if not exporting:
        result = unified.create_unified_customer_preview(**data)
        result["source_schedule_sha256"] = sha256(source).hexdigest()
        return result
    native, name, preview = unified.export_unified_customer_schedule(**data)
    preview["source_schedule_sha256"] = sha256(source).hexdigest()
    # Only a transient SQLite connection is used. Neither the ledger nor the
    # live schedule may change during preview or a standalone Excel download.
    engine = create_engine("sqlite://")
    try:
        for table in (Book,Row,Edit):
            table.__table__.create(engine)
        with Session(engine) as db:
            book_id = schedule.book_scope(kwargs["factory_id"],kwargs["customer_code"])
            schedule.apply_workbook(db,parsed,source,kwargs["schedule_file_name"],"文件输出",book_id=book_id)
            pairs = []
            for record in preview["rows"]:
                if record.get("document_kind") == "cancellation":
                    continue
                if record.get("row_role") == "parent":
                    if kwargs["customer_code"] != "caixing":
                        continue
                    # Headings exist only in the Excel projection, never as ledger lines.
                    record = {**record, **dict.fromkeys(excel.NUMERIC, ""), "order_type":"混装组头",
                              "_native_mix_heading":True}
                pairs.append((SimpleNamespace(id=record["id"],status="active"),record))
            report = sync_confirmed(db,pairs,"文件输出",book_id,native)
            preview["warnings"].extend(report["warnings"])
            result = excel.export(db.get(Book,book_id),db.scalars(select(Row)))
            if any(r.get("_native_mix_heading") for _,r in pairs):
                from .customer_schedule_native import format_mix_headings
                result = format_mix_headings(result, db.get(Book,book_id).layout, db.scalars(select(Row)))
            return result, name, preview
    finally:
        engine.dispose()
