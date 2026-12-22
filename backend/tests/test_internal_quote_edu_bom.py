from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook

from app.services.internal_quote_edu_bom import _machine_quote, read_edu_pair, validate_edu_runs
from app.services.internal_quote_calculator import DEFAULT_MACHINE_PRICES
from app.services.internal_quote_prefill import prefill_molding_from_engineering
from test_internal_quote_api import create_payload, login, make_client


def workbook(sheets):
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        tab = book.create_sheet(name)
        for row in rows:
            tab.append(row)
    out = BytesIO()
    book.save(out)
    book.close()
    return out.getvalue()


def sources(key="GM068-C011", note="第一版"):
    sku = "F12-" + key + "0000"
    product = workbook({"BOM": [[sku], ["序号", "零件编号", "名称", "单位", "数量"],
                                [1, "P1", "面", "PCS", 0.5], [2, "P1", "面", "PCS", 0.5]],
                        "工模表": [["产品编号", key], ["", "注塑件编号", "零件编号", "零件名称", "出模数", "出模套数",
                                  "毛重", "净重", "材料", "颜色", "机型(TON)", "周期(秒)", "日产(套)", "备注"],
                                 ["模具编号：M01"], ["", "S1", "P1", "面", 2, 2, 10, 8, "ABS-01", "红", "80T", 40, 0, note],
                                 ["", "S2", "P2", "暂用", 1, 1, 4, 3, "ABS", "", "", "", "", "塞模"]]})
    pack = workbook({"BOM": [[sku], ["编码", "名称", "数量", "材料/规格"], ["B1", "彩盒", 1, note]]})
    return [("工模.xlsx", product), ("包材.xlsx", pack)]


@pytest.mark.parametrize(("tons", "expected"), [
    ("80T", "7A-9A"), ("80.0", "7A-9A"), ("65T", "7A-9A"),
    ("100T", "7A-9A"), ("160T", "14A-16A"), ("190T", "18A"),
    ("200T", "20A"), ("220T", "24A"), ("400T", "60A-65A"),
    ("", ""), ("0", ""), ("80/100T", ""), ("1200T", ""),
])
def test_edu_uses_frozen_price_then_nearest_larger_equipment(tons, expected):
    prices = [{"machine": tonnage, "range": label} for label, tonnage, _ in DEFAULT_MACHINE_PRICES]
    for order in (prices, list(reversed(prices))):
        code, note = _machine_quote(tons, {"machine_prices": order})
        assert code == expected
        if tons == "190T":
            assert "200T／18A" in note


def test_edu_uses_this_quotes_prices_and_keeps_manual_machine_choice():
    prices = {"machine_prices": [{"machine": "80T", "range": "6A"}, {"machine": "80T", "range": "8A"}]}
    parsed, *_ = read_edu_pair(sources(), prices, "GM068")
    assert any("8A" in w for w in parsed.warnings)
    engineering = parsed.payload_fragment
    line, = (molding := prefill_molding_from_engineering(engineering, {}, factory_id="huaxing"))["injection_lines"]
    assert line["machine_code"] == line["engineering_machine_hint"] == "8A"
    run = engineering["molds"][0]["edu_runs"][0]
    run["machine_code"] = "10A"
    auto = prefill_molding_from_engineering(engineering, molding, factory_id="huaxing")
    assert auto["injection_lines"][0]["machine_code"] == "10A"
    line["machine_code"] = "6A"
    edited = prefill_molding_from_engineering(engineering, molding, factory_id="huaxing")
    assert edited["injection_lines"][0]["machine_code"] == "6A"
    del line["engineering_machine_hint"]  # An older saved department choice.
    assert prefill_molding_from_engineering(engineering, molding, factory_id="huaxing")["injection_lines"][0]["machine_code"] == "6A"
    assert _machine_quote("220", prices)[0] == ""


def test_edu_projects_working_shots_without_adopting_theory():
    files = sources()
    parsed, *_ = read_edu_pair(files[::-1], {"machine_prices": [{"machine": "80T", "range": "A2"}]}, "GM068")
    mold, = parsed.payload_fragment["molds"]
    active, plugged = mold["edu_runs"]
    assert (active["net_weight_g"], active["theoretical_output"], active["machine_code"]) == (4, 3960, "A2")
    assert plugged["reference_only"] and len(mold["parts"]) == 2
    assert parsed.payload_fragment.keys() == {"molds"}
    projected = prefill_molding_from_engineering(parsed.payload_fragment, {}, factory_id="huaxing")
    line, = projected["injection_lines"]
    assert not float(line.get("target_output") or 0)
    line["target_output"] = 1500
    updated = prefill_molding_from_engineering(parsed.payload_fragment, projected, factory_id="huaxing")
    assert float(updated["injection_lines"][0]["target_output"]) == 1500
    with pytest.raises(ValueError, match="货号不一致"):
        read_edu_pair([files[0], sources("GM068-C099")[1]], {}, "GM068")
    with pytest.raises(ValueError):
        validate_edu_runs([mold], "huaxing", "other")
    with pytest.raises(ValueError):
        validate_edu_runs([{"edu_runs": [{}]}], "huaxing", "EDU")


def test_confirm_replaces_both_sources_together(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "edu-pair", "admin", "*", "*")
        quote = client.post("/api/internal-quotes", json={**create_payload(), "customer": "EDU", "quote_no": "F12-GM068-C011", "workflow_mode": "direct_output"}).json()
        root = "/api/internal-quotes/" + quote["id"]
        batches = []
        for note in ("第一版", "第二版"):
            primary, pack = sources(note=note)
            preview = client.post(root + "/imports/mold/preview", files={"file": pack, "edu_companion": primary})
            assert preview.status_code == 201, preview.text
            batch = preview.json()
            assert len(client.get(root + "/attachments").json()) == (0 if not batches else 2)
            confirmed = client.post(root + "/imports/" + batch["batch_id"] + "/confirm", json={"revision": batch["target_revision"], "mode": "replace"})
            assert confirmed.status_code == 200, confirmed.text
            batches.append(batch["batch_id"])
            files = client.get(root + "/attachments").json()
            assert {f["file_name"] for f in files} == {primary[0], pack[0]} and len(files) == 2
            for f in files:
                filedata = client.get(root + "/attachments/" + f["id"] + "/download").content
                assert filedata == dict([primary, pack])[f["file_name"]]
            rep = client.post(root + "/imports/" + batch["batch_id"] + "/confirm", json={"revision": batch["target_revision"], "mode": "replace"})
            assert rep.status_code == 409
        states = {b["batch_id"]: b["status"] for b in client.get(root + "/imports").json()}
        assert [states[b] for b in batches] == ["replaced", "confirmed"]
        from test_internal_quote_alternatives import fork
        copied = fork(client, client.get(root).json(), kind="version")
        target = "/api/internal-quotes/" + copied["id"]
        copied_batch, = client.get(target + "/imports").json()
        assert copied_batch["status"] == "confirmed" and copied_batch["batch_id"] not in batches
        assert {f["id"] for f in client.get(target + "/attachments").json()}.isdisjoint({f["id"] for f in files})


def test_standalone_copy_keeps_edu_pair_after_source_deletion(monkeypatch):
    from test_internal_quote_document_clone import clone_body
    with make_client(monkeypatch) as client:
        login(client, "edu-copy", "admin", "*", "*")
        quote = client.post("/api/internal-quotes", json={
            **create_payload(), "customer": "EDU", "quote_no": "F12-GM068-C011", "workflow_mode": "direct_output",
        }).json()
        url = "/api/internal-quotes/" + quote["id"]
        primary, pack = sources()
        batch = client.post(url + "/imports/mold/preview", files={"file": pack, "edu_companion": primary}).json()
        confirmed = client.post(url + "/imports/" + batch["batch_id"] + "/confirm",
                                json={"revision": batch["target_revision"], "mode": "replace"})
        assert confirmed.status_code == 200, confirmed.text
        current = client.get(url).json()
        copy = client.post(url + "/clone-document", json=clone_body([current], "COPY-GM068-C011"))
        assert copy.status_code == 201, copy.text
        target = "/api/internal-quotes/" + copy.json()["id"]
        assert client.delete(url, params={"revision": current["header_revision"]}).status_code == 204
        copied_batch, = client.get(target + "/imports").json()
        assert copied_batch["batch_id"] != batch["batch_id"] and copied_batch["status"] == "confirmed"
        files = client.get(target + "/attachments").json()
        assert {f["file_name"]: client.get(target + "/attachments/" + f["id"] + "/download").content
                for f in files} == dict([primary, pack])


def test_combined_workbook_preserves_the_exact_attached_customer_files():
    from app.services.edu_bom_originals import add_originals_sheet, embed_originals, read_originals
    from app.services.edu_quote_package import edu_quote_package
    files = sources()
    from openpyxl.comments import Comment
    book = Workbook()
    book.active["A1"].comment = Comment("报价批注", "业务")
    add_originals_sheet(book, files)
    initial = BytesIO()
    book.save(initial)
    book.close()
    internal = embed_originals(initial.getvalue(), files)
    cover = [[]] * 13 + [["", "=1", "=2", "=3"]]
    combined = edu_quote_package(internal, workbook({"总表": cover, "BOM": [["=总表!B14"]]}))
    for content in (internal, combined):
        check = load_workbook(BytesIO(content))
        assert read_originals(content, check) == files
        check.close()

    from zipfile import ZipFile
    from app.services.internal_quote_series_export import combine_series_workbooks
    series = combine_series_workbooks([("产品 A", internal), ("产品 B", internal)])
    from xml.etree import ElementTree as ET
    with ZipFile(BytesIO(series)) as archive:
        embedded = [archive.read(key) for key in archive.namelist() if key.startswith("xl/embeddings/")]
        shapes = [obj.get("shapeId") for key in archive.namelist() if key.startswith("xl/worksheets/sheet")
                  for obj in ET.fromstring(archive.read(key)).findall(".//{*}oleObject")]
        assert len(set(shapes)) == 4
        import re
        all_ids = [shape for key in archive.namelist() if key.endswith(".vml")
                   for shape in re.findall(rb'id="_x0000_s([0-9]+)"', archive.read(key))]
        for embedded_id in shapes:
            assert all_ids.count(embedded_id.encode()) == 1
    assert sorted(embedded) == sorted([data for _, data in files] * 2)


def test_combined_package_references_internal_and_handles_existing_titles():
    from app.services.edu_quote_package import edu_quote_package
    internal = workbook({"报价明细": [[10], [11], [12]], "EDU 报客总表": [["附件"]], "客户原表": [["原表"]]})
    cover = [[], *([[]] * 12), ["", "=ROUND('报价明细'!A1,2)", "=ROUND('报价明细'!A2,2)", "=ROUND('报价明细'!A3,2)"]]
    customer = workbook({"总表": cover, "BOM": [["=总表!B14", "='报价明细'!A1"]]})
    book = load_workbook(BytesIO(edu_quote_package(internal, customer)))
    try:
        assert book.sheetnames[2:] == ["报价明细", "EDU 报客总表", "客户原表"]
        assert book.worksheets[0]["B14"].value == "=ROUND('报价明细'!A1,2)"
        assert book.worksheets[0].title in book.worksheets[1]["A1"].value
        assert book.worksheets[1]["B1"].value == "='报价明细'!A1"
    finally:
        book.close()
