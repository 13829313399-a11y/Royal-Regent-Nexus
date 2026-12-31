"""Historical display repairs must never unlock orders or rewrite original evidence."""
from datetime import date
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

import pytest
from openpyxl import Workbook, load_workbook

from app.models.customer_order_ledger import OrderLedgerSource
from app.services.carton_procurement_imports import parse_carton_file
from app.services.carton_schedule_original import archive
from app.services.carton_schedule_recovery import attach
from app.services.carton_schedule_summary import classified, ScheduleSummaryFilters
from app.services.carton_schedule_summary_export import export_values
from app.services.customer_order_item_results import save_schedule
from test_carton_schedule_export_fold import audited, ctx, receipt, versions
from test_carton_schedule_summary import batch, row


@pytest.mark.parametrize("section", ["PENDING", "SHIPPED"])
@pytest.mark.parametrize("remain", ["", "CT-1"])
def test_display_only_proven_gaps(ctx, section, remain):
    receipt(ctx)
    old, new = versions(source_reference=remain)
    for b in (old, new):
        b.data["rows"][0]["schedule_section"] = section
    current = audited(ctx, old, new)
    item = next(i for i in classified(current, ctx) if i.source.batch == new)
    assert item.response()["source_reference"] == "CT-1"
    assert export_values(item)[8:10] == ("CT-1", 100)
    assert export_values(item, member=True)[8:10] == (remain, None)
    assert not item.can_order and item.source.row["quantity"] is None
    assert "生成前原表" in item.response()["label"]


@pytest.mark.parametrize("change", [
    dict(source_row=8), dict(customer_po="P2"), dict(quantity=0), dict(note="暂停"), dict(split_source="other"),
    dict(source_reference="SO2"), dict(schedule_customer_code="OTHER"), dict(order_type="加单"),
])
def test_never_borrow_on_an_edit(ctx, change):
    receipt(ctx)
    assert not audited(ctx, *versions(**change)).recovered


def test_no_ambiguous_evidence(ctx):
    old, new = versions()
    receipt(ctx, factory="other")
    receipt(ctx, code="other")
    assert not audited(ctx, old, new).recovered
    receipt(ctx)
    old.data["rows"] *= 2
    assert not audited(ctx, old, new).recovered
    old.data["rows"].pop()
    receipt(ctx, digest="f"*64)
    assert not audited(ctx, old, new).recovered


def example():
    book = Workbook()
    sheet = book.active
    sheet.title = "ITEM"
    sheet.append(["合同号", "产品编号", "数量", "验货日期", "客要求走货期", "订单类型"])
    for i, (qty, check) in enumerate([
        ("=1200-120-80", "=E2-7"), ("=C2/10*2", "=E3-1"), ("=SUM(C2:C3)", "TBD"),
        ("=100-100", "=E4-7"), ("=-40-8", "=E6-99"), ("=C7", "=E7-NOW()"),
        ("=C8+2", "=E8-7"), ("=1/0", "=E9-7"), ("=X1+4", "=E10-7"),
    ], 2):
        sheet.append([f"CT-{i}", "I-1", qty, check, date(2027, 1, 9), "正单"])
    return book


def test_uncached_date_and_generated_quantities():
    book = example()
    buf = BytesIO()
    book.save(buf)
    data = parse_carton_file("WEEKLY_SCHEDULE", "example.xlsx", buf.getvalue(), "huakang-a")
    assert [r["inspection_window"] for r in data["rows"][:6]] == ["2027-01-02", "2027-01-08", "", "", "", ""]
    assert data["rows"][2]["source_inspection_window"] == "TBD"
    generated = load_workbook(BytesIO(save_schedule(book, {})), data_only=True)
    assert [cell.value for cell in generated.active["C"][1:]] == [1000, 200, 1200, 0, -48, None, None, None, None]
    generated.close()


def test_archived_dates_bind_factory_owner_digest_coordinate_and_due(ctx):
    OrderLedgerSource.__table__.create(ctx.db.get_bind())
    output = BytesIO()
    example().save(output)
    content = output.getvalue()
    entry = batch("receipt", [row(1, physical=2, quantity=None, customer_due_date="2027-01-09")])
    entry.source_sha256 = sha256(content).hexdigest()
    entry.data.update(field_mappings=[dict(sheet="ITEM", header_row=1)],
                      business_source=dict(system="CUSTOMER_ORDER_CENTER", customer_code="360", source_kind="GENERATED"))
    read = SimpleNamespace(db=ctx.db, factory=ctx.factory, projection=lambda b: b.data)
    def display():
        items = classified(audited(ctx, entry), ctx)
        attach(items, read, {})
        return items[0]
    for factory, owner, buf in [("other", "C1", content), (ctx.factory, "other", content)]:
        archive(ctx.db, factory, owner, "example.xlsx", entry.source_sha256, buf)
        ctx.db.flush()
        assert not display().recovered
    archive(ctx.db, ctx.factory, "C1", "example.xlsx", entry.source_sha256, content)
    ctx.db.flush()
    item = display()
    assert item.response()["inspection_window"] == export_values(item)[11] == "2027-01-02"
    assert item.response()["quantity"] == 1000 and not item.can_order
    assert item.filter_date(ScheduleSummaryFilters(date_field="INSPECTION")) == "2027-01-02"
    assert not item.source.row.get("inspection_window") and item.source.row["quantity"] is None
    entry.data["rows"][0]["customer_due_date"] = "2027-01-10"
    assert not display().response()["inspection_window"]
    entry.source_sha256 = "a"*64
    archive(ctx.db, ctx.factory, "C1", "wrong.xlsx", entry.source_sha256, content)
    ctx.db.flush()
    assert not display().recovered


def test_summary_and_download_use_same_archive_version(monkeypatch, tmp_path):
    import json
    import test_molding_sample_api as auth
    from test_rr_schedule_six_factory_acceptance import BASE, SITE, CUSTOMER, _ensure_dickie_customer, login_as
    monkeypatch.setattr(auth, "TEST_TMP_DIR", tmp_path)
    with auth.make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonImportBatch
        from app.services import carton_file_jobs
        from app.services.carton_schedule_original import archive as keep
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        login_as(client, "admin")
        _ensure_dickie_customer(client)
        login_as(client, "warehouse_keeper")
        buf = BytesIO()
        example().save(buf)
        params = {"factory_id": SITE}
        upload = client.post(BASE + "/weekly-imports", params=params, data={"customer_code": CUSTOMER},
                             files={"file": ("archive.xlsx", buf.getvalue())})
        assert upload.status_code == 201, upload.text
        with SessionLocal() as db:
            batch = db.get(CartonImportBatch, upload.json()["id"])
            data = json.loads(batch.parse_summary_json)
            data["business_source"] = dict(system="CUSTOMER_ORDER_CENTER", customer_code="dickie", source_kind="GENERATED")
            data["rows"][0].update(inspection_window="", source_inspection_window="")
            batch.parse_summary_json = json.dumps(data, ensure_ascii=False)
            keep(db, SITE, CUSTOMER, "archive.xlsx", batch.source_sha256, buf.getvalue())
            db.commit()
        summary = client.get(BASE + "/schedule-summary", params=params).json()
        shown = next(r for r in summary["items"] if r["source_row"] == 2)
        assert shown["inspection_window"] == "2027-01-02" and shown["quantity"] == 1000
        assert "验货期 2027-01-02" in shown["label"]
        export = client.get(BASE + "/schedule-summary/export", params={**params, "expected_version": summary["version"]})
        assert export.status_code == 200, export.text
        book = load_workbook(BytesIO(export.content), read_only=True, data_only=True)
        record = next(r for r in book["全厂总表"].values if r[17] == 2)
        assert record[9] == shown["quantity"] and record[11] == shown["inspection_window"]
        book.close()


def test_quantity_dependencies_are_recomputed_before_text_even_when_column_is_later():
    book = Workbook()
    sheet = book.active
    sheet.title = "ITEM表"
    sheet.append(["订单类型", "备注", "拆单来源", "数量"])
    sheet.append(['=IF(D2>0,"正单","")', '=IF(D2=1000,"暂停","")',
                  '=IF(D2=1000,"母单001","")', "=1200-120-80"])
    for formula, expected in [("=1200-120-80", ("正单", "暂停", "母单001", 1000)),
                              ("=1200-120-90", ("正单", None, None, 990))]:
        sheet["D2"] = formula
        values = load_workbook(BytesIO(save_schedule(book, {})), data_only=True)
        assert tuple(c.value for c in values.active[2]) == expected
        values.close()
