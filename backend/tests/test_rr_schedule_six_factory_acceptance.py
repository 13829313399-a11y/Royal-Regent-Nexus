"""Synthetic six-layout acceptance: real warehouse API, one authorized test site.

The combined workbook is deliberately a *test-only* standard ITEM projection.
It is not a facility for moving production demand or JP account authorization
between sites. Every imported line is tied to its input workbook/sheet/row;
native JP history is retained separately, not declared as shipped.
"""
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from time import monotonic, sleep
from zoneinfo import ZoneInfo

from openpyxl import Workbook, load_workbook

from test_customer_order_unified import _template_bytes
from test_customer_order_huakang_a_unified import template as hka_template
from test_customer_order_huaxing_unified import template as layout_template
from test_customer_order_regional import template as regional_template
from test_carton_schedule_huakang_b import jp_report
from test_carton_procurement_api import _ensure_dickie_customer
from test_molding_sample_api import make_client, login_as


BASE = "/api/carton-procurement"
SITE = "huaxing"
CUSTOMER = "DICKIE"  # the existing isolated formal warehouse-role fixture
TODAY = datetime(2026, 12, 30, 12, tzinfo=ZoneInfo("Asia/Shanghai"))
FIELDS = {
    "order_type": "订单类型", "contract_no": "Contract No.",
    "source_reference": "SO#/Reference", "customer_po": "P/O#:",
    "source_customer_name": "客名", "item_no": "产品编号",
    "product_name": "产品中文名称", "quantity": "數量", "carton_rule": "装箱",
    "inspection_window": "验货日期", "customer_due_date": "客要求走货期",
    "note": "备注", "split_source": "拆单来源",
}
EXPORT_FIELDS = {
    "order_type": "订单类型", "contract_no": "合同号", "item_no": "货号",
    "product_name": "产品名称", "customer_po": "客户 PO", "source_reference": "SO 号",
    "quantity": "数量", "carton_rule": "装箱规则",
    "inspection_window": "验货期", "customer_due_date": "客户走货期",
}
QUEUE = {"ATTENTION": "当前需处理", "FUTURE": "后续待安排",
         "ORDERED": "已下单／历史", "DATA_ISSUE": "仅原表核对"}


def save(book):
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def contents(data):
    return load_workbook(BytesIO(data), data_only=True)


def header(sheet, row=3):
    return {c.value: c.column for c in sheet[row] if c.value}


def text(value):
    return "" if value is None else str(value)


def comparable(field, value):
    if field == "quantity" and value not in ("", None):
        return Decimal(str(value))
    return text(value)


def normalized(values):
    return {field: values.get(field) if field == "quantity" else text(values.get(field))
            for field in FIELDS}


def fixture_row(index, variant):
    n = index * 100 + variant
    near = variant in (1, 3, 4)
    return {
        "order_type": "" if variant == 3 else "正单",
        "contract_no": f"00{n}", "source_reference": f"SO-00{n}",
        "customer_po": "" if variant == 2 else f"00000{n}",
        "source_customer_name": "Dickie", "item_no": f"000{n}-01",
        "product_name": f"虚构测试品{n}", "quantity": 60 + n,
        "carton_rule": "12", "inspection_window": "2026-12-31" if near else "2027-03-15",
        "customer_due_date": "2027-01-01" if near else "2027-03-16",
        "note": "原表暂停核对" if variant == 4 else "",
        "split_source": "D-MOTHER-ONLY" if variant == 4 else "",
    }


def make_generic_inputs(root):
    """Populate the real fixture workbook layouts, not fabricated live customer files."""
    specs = [
        ("华康A", "huakang-a", "test_customer_order_huakang_a_unified.template(headstart)", load_workbook(BytesIO(hka_template("headstart")))),
        ("华康C", "huakang-c", "test_customer_order_huakang_c_layout_replay / layout_template(index)", layout_template("index")),
        ("华康D", "huakang-d", "test_customer_order_regional.template()", load_workbook(BytesIO(regional_template()))),
        ("华登", "huadeng", "test_customer_order_unified._template_bytes()", load_workbook(BytesIO(_template_bytes()))),
        ("华兴", "huaxing", "test_customer_order_huaxing_unified.template(buzzbee)", layout_template("buzzbee")),
    ]
    expected = []
    for index, (label, factory, fixture, book) in enumerate(specs, 1):
        item_sheets = [s for s in book if "item" in s.title.casefold()]
        for sheet in book:
            for area in list(sheet.merged_cells.ranges):
                if area.min_row >= 4:
                    sheet.unmerge_cells(str(area))
            sheet.delete_rows(4, max(1, sheet.max_row - 3))
        for variant in range(1, 6):
            # The Huaxing test template has multiple genuine ITEM lanes.
            sheet = item_sheets[(variant - 1) % len(item_sheets)]
            h = header(sheet)
            if FIELDS["split_source"] not in h:
                sheet.cell(3, sheet.max_column + 1, FIELDS["split_source"])
                h = header(sheet)
            values = fixture_row(index, variant)
            number = max(4, sheet.max_row + 1)
            if variant == 5:
                sheet.cell(number, 1, "已走货订单")
                number += 1
            for key, value in values.items():
                if key == "carton_rule":
                    value = int(value)
                sheet.cell(number, h[FIELDS[key]], value)
            if variant == 5:
                queue = "ORDERED"
            elif variant == 2:
                # Ordinary genuine future demand, blank PO must stay blank.
                queue = "FUTURE"
            elif variant == 3:
                queue = "DATA_ISSUE"
            else:
                queue = "ATTENTION"
            expected.append(dict(origin=label, factory=factory, fixture=fixture, filename=f"{factory}-source.xlsx",
                                 sheet=sheet.title, row=number, fields=values, queue=queue,
                                 section="SHIPPED" if variant == 5 else "PENDING"))
        # Summary sheet contains an intentionally duplicate-looking quantity;
        # accepted ITEM rows are the sole source, not this header alias.
        for sheet in book:
            if "item" in sheet.title.casefold():
                continue
            sheet.cell(4, 3, "TEST-NON-ITEM-SUMMARY")
            sheet.cell(4, 7, "DO-NOT-IMPORT")
            sheet.cell(4, 14, 999999)
        if factory == "huadeng":
            # Exercise the exact cache-loss family independently on one populated
            # project fixture. No Excel invocation or stale result is used.
            from app.services.customer_order_item_results import original_results, save_schedule
            from test_customer_order_item_results import _with_excel_results
            sheet = item_sheets[0]
            values = next(r for r in expected if r["origin"] == label and r["row"] == 4)["fields"]
            calc = book.create_sheet("计算说明")
            calc["A1"], calc["A2"], calc["B1"], calc["B2"] = "A", "A", 100, 0
            sheet["K4"] = "=SUMIF('计算说明'!A1:A2,\"A\",'计算说明'!B1)"
            sheet["E4"] = ('=_xlfn.CONCAT("S",D4)')
            sheet["AF4"] = "本次生成后暂停"
            sheet["AG4"] = "D-母单原凭据"
            sheet["AD4"] = '=IF(K4>=300,AF4,"")'
            sheet["AE4"] = '=IF(K4>=300,AG4,"")'
            raw = _with_excel_results(book, {"K4": 100, "E4": "S" + values["contract_no"]})
            (root / "huadeng-before.xlsx").write_bytes(raw)
            book = load_workbook(BytesIO(raw))
            prior = original_results(book, raw)
            book["计算说明"]["B2"] = 240
            warning = []
            generated = save_schedule(book, prior, warning)
            # Keep formula in the supplied input and require live recomputation.
            formula = load_workbook(BytesIO(generated))
            assert formula["ITEM表"]["K4"].value.startswith("=SUMIF(")
            assert formula["ITEM表"]["E4"].value == '=_xlfn.CONCAT("S",D4)'
            formula.close()
            book.close()
            book = load_workbook(BytesIO(generated))
            prior = original_results(book, generated)
            generated = save_schedule(book, prior, warning)
            book.close()
            values.update(quantity=340, source_reference="S" + values["contract_no"],
                          note="本次生成后暂停", split_source="D-母单原凭据")
            (root / f"{factory}-source.xlsx").write_bytes(generated)
        else:
            (root / f"{factory}-source.xlsx").write_bytes(save(book))
            book.close()
    return expected


def make_jp_input(root):
    """Use native JP fixture headings + original application's audited converter."""
    from app.services.huakang_b_heyuan_export import export_heyuan
    from app.services.customer_order_carton_schedule import parse_business_schedule

    native = load_workbook(BytesIO(jp_report()))
    fields = {k: "".join(str(c.value or "").split()) for k, c in
              [(cell.column, cell) for cell in native["华康B"][3]]}
    cols = {value: key for key, value in fields.items() if value}
    expected, history = [], []
    n = 600
    for sheetname in ("华康B", "问单", "取消单", "华康B已验货"):
        sheet = native[sheetname]
        for i in range(5, sheet.max_row + 1):
            if not sheet.cell(i, 1).value:
                continue
            n += 1
            order_type = "问单" if sheetname == "问单" else ("取消单" if sheetname == "取消单" else text(sheet.cell(i, cols["接单类型"]).value))
            quantity = 60 + n
            original = {"订单编号": f"JP-SO-00{n}", "客名": "Dickie", "客PO": f"0000{n}", "合同": f"00{n}",
                        "货号": f"000{n}", "子货号": f"000{n}-L", "产品名称": f"虚构JP物料{n}", "数量": quantity,
                        "装箱数": 12, "行Q期": "2026-12-31", "截数期": "2027-01-01",
                        "接单类型": order_type, "订单备注": "", "备注": f"JP原表备注{n}"}
            if order_type == "正单" and n % 2 == 0:
                original.update({"行Q期": "2027-03-15", "截数期": "2027-03-16"})
            for key, value in original.items():
                sheet.cell(i, cols[key], value)
            # The fixture JP report intentionally retains separate verified
            # inspection/historical partition; it must not be claimed shipped.
            values = {"order_type": order_type, "contract_no": original["合同"],
                      "source_reference": original["订单编号"], "customer_po": original["客PO"],
                      "source_customer_name": original["客名"], "item_no": original["子货号"],
                      "product_name": original["产品名称"], "quantity": quantity, "carton_rule": "12",
                      "inspection_window": original["行Q期"], "customer_due_date": original["截数期"],
                      "note": f"备注：{original['备注']}", "split_source": ""}
            record = dict(origin="华康B JP", factory="huakang-b", fixture="test_carton_schedule_huakang_b.jp_report()",
                          filename="huakang-b-native.xlsx", sheet=sheetname, row=i,
                          fields=values, parent_item=original["货号"])
            if sheetname == "华康B已验货":
                history.append(dict(record, section="INSPECTED", queue="TRACE_ONLY"))
            else:
                section = "CANCELLED" if sheetname == "取消单" else "PENDING"
                queue = ("DATA_ISSUE" if order_type != "正单" else
                         "FUTURE" if original["截数期"].startswith("2027-03") else "ATTENTION")
                expected.append(dict(record, section=section, queue=queue))
    raw = save(native)
    native.close()
    (root / "huakang-b-native.xlsx").write_bytes(raw)
    converted = export_heyuan(raw, "huakang-b-native.xlsx")
    (root / "huakang-b-converted.xlsx").write_bytes(converted)
    native_result = parse_business_schedule("huakang-b-native.xlsx", raw, "huakang-b")
    converted_result = parse_business_schedule("huakang-b-converted.xlsx", converted, "huakang-b")
    assert native_result["jp_report"] and converted_result["jp_report"]
    assert native_result["jp_complete"] and converted_result["jp_complete"]

    def lookup(parsed):
        return {(r["original_sheet"], str(r["original_row"])): r for r in parsed["rows"]}

    for record in expected:
        point = (record["sheet"], str(record["row"]))
        source_row = lookup(native_result)[point]
        converted_row = lookup(converted_result)[point]
        for f, value in record["fields"].items():
            assert comparable(f, source_row.get(f)) == comparable(f, converted_row.get(f)) == comparable(f, value), (point, f, source_row.get(f), converted_row.get(f), value)
        assert source_row["source_item_no"] == converted_row["source_item_no"] == record["parent_item"]
        assert source_row["schedule_section"] == converted_row["schedule_section"] == record["section"]
        record["converted_row"] = converted_row["source_row"]

    for record in history:
        key = (record["sheet"], str(record["row"]))
        for result in (native_result, converted_result):
            found = next(r for r in result["huakang_b_history"] if (r["original_sheet"], str(r["original_row"])) == key)
            assert found["item_no"] == record["fields"]["item_no"]
            assert found["schedule_section"] == "INSPECTED"
        record["disposition"] = "原JP已验未确认走货，仅保留追溯；不在普通 ITEM 当作已走货或待下单"
    assert len(native_result["rows"]) == len(converted_result["rows"]) == len(expected)
    assert len(native_result["huakang_b_history"]) == len(converted_result["huakang_b_history"]) == len(history)
    return expected, history


def combined_inputs(root):
    root.mkdir(parents=True, exist_ok=True)
    records = make_generic_inputs(root)
    jp_records, trace_only = make_jp_input(root)
    records += jp_records
    actual = {}
    for r in records:
        if r["factory"] == "huakang-b":
            wb = contents((root / "huakang-b-converted.xlsx").read_bytes())
            sheet = wb["ITEM表"]
            point = r["converted_row"]
        else:
            wb = contents((root / r["filename"]).read_bytes())
            sheet = wb[r["sheet"]]
            point = r["row"]
        h = header(sheet)
        values = {key: sheet.cell(point, h[field]).value if field in h else None for key, field in FIELDS.items()}
        if r["factory"] == "huakang-b":
            assert text(values["item_no"]) == r["parent_item"]
            values["item_no"] = sheet.cell(point, h["子货号"]).value
        actual[id(r)] = normalized(values)
        expected = normalized(r["fields"])
        assert actual[id(r)] == expected, (r["origin"], point, actual[id(r)], expected)
        wb.close()

    book = Workbook()
    sheet = book.active
    sheet.title = "ITEM表"
    sheet.append(["六厂项目测试模板统一排期 · 模拟资料"])
    sheet.append(["仅按可读字段投影至隔离华兴模拟客户；源坐标详见说明"])
    sheet.append([*FIELDS.values(), "测试来源厂", "测试来源文件", "测试来源表", "测试来源行"])
    def append_record(r):
        values = actual[id(r)]
        # Literal text even if a source note starts with "=".
        row = [values[k] for k in FIELDS] + [r["origin"], r["filename"], r["sheet"], r["row"]]
        sheet.append(row)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
        r["merged_row"] = sheet.max_row

    for r in records:
        if r["section"] == "PENDING":
            append_record(r)
    sheet.append(["取消单"])
    for r in records:
        if r["section"] == "CANCELLED":
            append_record(r)
    sheet.append(["已走货订单"])
    for r in records:
        if r["section"] == "SHIPPED":
            append_record(r)
    assert all(r.get("merged_row") for r in records)
    # The header above begins with order type, so a section marker in its own
    # order type cell remains correctly recognized by the existing reader.
    trace = book.create_sheet("来源核对说明")
    trace.append(["源厂", "源文件", "源页", "源行", "合并ITEM行", "处置", "原合同", "原SO", "原PO", "原货号", "数量"])
    for r in records + trace_only:
        v = r["fields"]
        trace.append([r["origin"], r["filename"], r["sheet"], r["row"], r.get("merged_row"), r.get("disposition", "模拟字段投影"),
                      v["contract_no"], v["source_reference"], v["customer_po"], v["item_no"], v["quantity"]])
    # Explicitly prove non-ITEM summaries do not create demand.
    book.create_sheet("接单表").append(["DO-NOT-IMPORT", 999999])
    book.create_sheet("正单评审表").append(["DO-NOT-IMPORT", 999999])
    payload = save(book)
    book.close()
    (root / "six-factory-combined.xlsx").write_bytes(payload)
    return payload, records, trace_only


def rows_by_point(rows):
    result = {(r["source_sheet"], int(r["source_row"])): r for r in rows}
    assert len(result) == len(rows)
    return result


def test_six_factory_test_layouts_whole_file_reconciles_summary_and_download(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    root = Path(os.environ.get("RR_SIX_EVIDENCE", tmp_path / "evidence"))
    payload, records, trace_only = combined_inputs(root)
    expected = {("ITEM表", r["merged_row"]): r for r in records}
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _ensure_dickie_customer(client)
        login_as(client, "warehouse_keeper")
        from app.services import carton_procurement as core, carton_file_jobs
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        monkeypatch.setattr(core, "business_now", lambda: TODAY)
        monkeypatch.setattr(core, "business_today", lambda: TODAY.date().isoformat())

        def upload(filename, bits):
            return client.post(BASE + "/weekly-imports", params={"factory_id": SITE}, data={"customer_code": CUSTOMER},
                               files={"file": (filename, bits)})
        # Do not make the specialized B workbook legal in another factory.
        b_raw = (root / "huakang-b-native.xlsx").read_bytes()
        b_converted = (root / "huakang-b-converted.xlsx").read_bytes()
        denied = [upload("native-jp.xlsx", b_raw), upload("converted-jp.xlsx", b_converted)]
        assert [r.status_code for r in denied] == [422, 422]
        # Match the project's current UI protocol: start file job, poll the
        # parsed result, then complete the authenticated import once.
        submitted = client.post(BASE + "/file-jobs/imports",
            params={"factory_id": SITE, "import_type": "WEEKLY_SCHEDULE"},
            data={"customer_code": CUSTOMER}, files={"file": ("six-factory-combined.xlsx", payload)})
        assert submitted.status_code == 202, submitted.text
        path = BASE + "/file-jobs/" + submitted.json()["id"]
        deadline = monotonic() + 40
        status = submitted.json()
        while status["status"] == "PROCESSING" and monotonic() < deadline:
            sleep(.1)
            reply = client.get(path, params={"factory_id": SITE})
            assert reply.status_code == 200, reply.text
            status = reply.json()
        assert status["status"] == "READY", status
        before = client.get(BASE + "/schedule-summary", params={"factory_id": SITE, "queue": "ALL"})
        assert before.status_code == 200 and before.json()["counts"]["ALL"] == 0
        response = client.post(path + "/complete", params={"factory_id": SITE})
        assert response.status_code == 200, response.text
        accepted = response.json()
        repeat = client.post(path + "/complete", params={"factory_id": SITE})
        assert repeat.status_code == 200 and repeat.json()["id"] == accepted["id"]
        raw = rows_by_point(accepted["parse_summary"]["rows"])
        assert set(raw) == set(expected), (set(raw) - set(expected), set(expected) - set(raw))

        for point, oracle in expected.items():
            values = oracle["fields"]
            observed = raw[point]
            for key in FIELDS:
                assert comparable(key, observed.get(key)) == comparable(key, values.get(key)), (point, key, observed.get(key), values.get(key))
            assert observed["schedule_section"] == oracle["section"]

        # True summary endpoint(s), not a client-side fabricated table.
        def summary(queue):
            result = client.get(BASE + "/schedule-summary", params={"factory_id": SITE, "queue": queue, "limit": 100})
            assert result.status_code == 200, result.text
            return result.json()

        working, anomalies = summary("ALL"), summary("DATA_ISSUE")
        queue_pages = {q: summary(q) for q in ("ATTENTION", "FUTURE", "ORDERED")}
        for q, result in queue_pages.items():
            assert set(rows_by_point(result["items"])) == {point for point, r in expected.items() if r["queue"] == q}
        work = rows_by_point(working["items"])
        audit = rows_by_point(anomalies["items"])
        assert not set(work).intersection(audit)
        assert set(work).union(audit) == set(expected)
        actual = {**work, **audit}
        for point, oracle in expected.items():
            observed = actual[point]
            assert observed["factory_id"] == SITE and observed["customer_code"] == CUSTOMER
            assert observed["batch_id"] == accepted["id"]
            for key in ("order_type", "contract_no", "source_reference", "customer_po", "item_no",
                        "product_name", "quantity", "carton_rule", "customer_due_date", "note"):
                assert comparable(key, observed.get(key)) == comparable(key, oracle["fields"].get(key)), (point, key, observed.get(key), oracle["fields"].get(key))
            assert observed["queue"] == oracle["queue"], (point, observed["queue"], oracle["queue"], observed["label"])
            assert observed["schedule_section"] == oracle["section"]
            if oracle["queue"] == "DATA_ISSUE":
                assert not observed["can_order"] and not observed["manual_mark_action"]
            if "暂停" in oracle["fields"]["note"]:
                assert observed["paused"] is True

        counters = {q: sum(r["queue"] == q for r in records) for q in QUEUE}
        assert working["counts"] == {**{q: counters[q] for q in ("ATTENTION", "FUTURE", "ORDERED")},
                                      "ALL": len(work)}
        assert len(audit) == counters["DATA_ISSUE"]

        download = client.get(BASE + "/schedule-summary/export", params={"factory_id": SITE,
                                                                         "expected_version": working["version"]})
        assert download.status_code == 200, download.text
        (root / "warehouse-summary-download.xlsx").write_bytes(download.content)
        out = contents(download.content)
        exported = {}
        for sheetname, source in (("全厂总表", work), ("原表核对", audit)):
            sheet = out[sheetname]
            titles = header(sheet, 1)
            for number in range(2, sheet.max_row + 1):
                def cell(k):
                    return sheet.cell(number, titles[k]).value
                point = (cell("原表页"), int(cell("原表行号")))
                assert point not in exported
                exported[point] = (sheetname, number)
                assert point in source
                oracle = expected[point]
                for key, title in EXPORT_FIELDS.items():
                    assert comparable(key, cell(title)) == comparable(key, oracle["fields"].get(key)), (sheetname, number, key, cell(title), oracle["fields"].get(key))
                assert cell("当前分类") == QUEUE[oracle["queue"]]
                assert cell("来源批次 ID") == accepted["id"]
                assert cell("来源文件") == "six-factory-combined.xlsx"
                if "暂停" in oracle["fields"]["note"]:
                    assert oracle["fields"]["note"] in cell("下单状态与变动说明")
                # Contract/item/PO/SO leading zeros are literal text in the XLSX.
                for title in ("合同号", "货号", "客户 PO", "SO 号"):
                    c = sheet.cell(number, titles[title])
                    if c.value not in (None, ""):
                        assert c.data_type == "s", (point, title, c.data_type)
        out.close()
        assert set(exported) == set(expected)
        orders = client.get(BASE + "/orders", params={"factory_id": SITE})
        assert orders.status_code == 200
        assert orders.json()["total"] == 0
        from sqlalchemy import select, func
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonOrder, CartonPurchaseOrderIssue, CartonInventoryMovement
        with SessionLocal() as db:
            assert all(db.scalar(select(func.count()).select_from(model)) == 0 for model in
                       (CartonOrder, CartonPurchaseOrderIssue, CartonInventoryMovement))
        # Full imported original is available byte-for-byte to its own customer.
        original = client.get(BASE + "/schedule-summary/original",
                              params={"factory_id": SITE, "customer_code": CUSTOMER})
        assert original.status_code == 200 and original.content == payload

    (root / "intake-summary.json").write_text(json.dumps(accepted, ensure_ascii=False, indent=2), encoding="utf8")
    (root / "summary-all.json").write_text(json.dumps(working, ensure_ascii=False, indent=2), encoding="utf8")
    (root / "summary-anomalies.json").write_text(json.dumps(anomalies, ensure_ascii=False, indent=2), encoding="utf8")
    for q, result in queue_pages.items():
        (root / f"summary-{q.lower()}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    proof = Workbook()
    sheet = proof.active
    sheet.title = "逐行核对"
    sheet.append(["源厂测试模板", "原件页", "原行", "合并行", "原合同", "完整货号", "SO", "原PO", "原数量", "原订单类型",
                  "期望分类", "API分类", "API可下单", "导出页", "导出行", "结果"])
    for point, oracle in expected.items():
        v = oracle["fields"]
        outname, outrow = exported[point]
        sheet.append([oracle["origin"], oracle["sheet"], oracle["row"], point[1], v["contract_no"], v["item_no"],
                      v["source_reference"], v["customer_po"], v["quantity"], v["order_type"], oracle["queue"],
                      actual[point]["queue"], actual[point]["can_order"], outname, outrow, "一致"])
    history = proof.create_sheet("JP历史追溯")
    history.append(["原件页", "原行", "原货号", "原合同", "处置"])
    for r in trace_only:
        history.append([r["sheet"], r["row"], r["fields"]["item_no"], r["fields"]["contract_no"], r["disposition"]])
    proof.save(root / "six-factory-row-proof.xlsx")
    proof.close()
    (root / "row-proof.json").write_text(json.dumps({"records": records, "trace_only": trace_only,
        "counts": counters, "batch_id": accepted["id"], "raw_and_converted_jp_cross_site_denied": [r.json() for r in denied],
        "combined_sha256": sha256(payload).hexdigest(), "zero_orders_issues_movements": True},
        ensure_ascii=False, indent=2), encoding="utf8")
    print("SIX LAYOUTS", len(expected), "API/real XLSX rows reconciled, JP trace", len(trace_only),
          counters, "batch", accepted["id"], "no purchase/send/inventory writes")
