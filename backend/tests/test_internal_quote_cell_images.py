"""The synthetic XLSX contains XlsxWriter embed_image cells, WPS DISPIMG and drawing fallbacks."""
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image

from app.services.internal_quote_import import parse_internal_quote_workbook
from test_internal_quote_api import ALL_SECTION_CODES, create_payload, login, make_client


SAMPLE = (Path(__file__).parent / "fixtures" / "quote_cell_images.xlsx").read_bytes()


def changed_part(part, edit):
    output = BytesIO()
    with ZipFile(BytesIO(SAMPLE)) as original, ZipFile(output, "w", ZIP_DEFLATED) as changed:
        for name in original.namelist():
            content = original.read(name)
            if name == part:
                root = ET.fromstring(content)
                edit(root)
                content = ET.tostring(root, encoding="utf-8")
            changed.writestr(name, content)
    return output.getvalue()


def color(content):
    with Image.open(BytesIO(content)) as picture:
        return picture.convert("RGB").getpixel((0, 0))


def test_mold_and_painting_images_survive_confirmation_and_reload(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "cell_image_import", "sales_customer_owner", "sales-business")
        created = client.post("/api/internal-quotes", json=create_payload(suffix="CELL-IMAGE", participating_sections=ALL_SECTION_CODES))
        assert created.status_code == 201, created.text
        base = "/api/internal-quotes/" + created.json()["id"]
        for kind, dept, field, excel_color in [
            ("mold", "engineering", "molds", (255, 0, 0)), ("painting", "painting", "rows", (255, 255, 0))
        ]:
            response = client.post(base + f"/imports/{kind}/preview", files={"file": ("图片.xlsx", SAMPLE)})
            assert response.status_code == 201, response.text
            preview = response.json()
            images = {entry["source_row"]: b64decode(entry["data_base64"]) for entry in preview["embedded_images"]}
            assert len(preview["embedded_images"]) == len(images) == 3
            assert {row: color(data) for row, data in images.items()} == {2: (0, 128, 0), 3: excel_color, 4: (0, 0, 255)}
            receipt = client.post(base + "/imports/" + preview["batch_id"] + "/confirm", json={"revision": preview["target_revision"]})
            assert receipt.status_code == 200, receipt.text
            section = next(s for s in client.get(base).json()["sections"] if s["department"] == dept)
            for row in section["payload"][field]:
                attachment_id, = row["image_attachment_ids"]
                image = client.get(base + f"/attachments/{attachment_id}/download")
                assert image.status_code == 200 and image.content == images[row["source_row"]]
                assert row["image_reference"].endswith(".png")


def test_missing_wps_and_unresolvable_excel_reference_keep_rows_with_warnings():
    def break_wps(root):
        root[0].set("TargetMode", "External")

    source = changed_part("xl/_rels/cellimages.xml.rels", break_wps)
    result = parse_internal_quote_workbook(source, "painting")
    assert result.row_count == 3 and [image.source_row for image in result.embedded_images] == [2, 3]
    assert result.payload_fragment["rows"][2]["image_reference"] == ""
    assert any("第 4 行图片引用" in msg for msg in result.warnings)

    def break_index(root):
        for cell in root.findall(".//{*}c"):
            if cell.get("r") == "A3":
                cell.set("vm", "0")

    source = changed_part("xl/worksheets/sheet3.xml", break_index)
    result = parse_internal_quote_workbook(source, "painting")
    assert {image.source_row for image in result.embedded_images} == {2, 4}
    assert any("第 3 行图片引用" in msg for msg in result.warnings)


def test_skipped_justplay_mold_never_creates_a_row_image_attachment(monkeypatch):
    from test_internal_quote_justplay_components import create_justplay

    with make_client(monkeypatch) as client:
        login(client, "cell_image_jp", "sales_customer_owner", "sales-business", "huakang-b")
        base = "/api/internal-quotes/" + create_justplay(client, suffix="IMAGE-SKIP")["id"]
        preview = client.post(base + "/imports/mold/preview", files={"file": ("图片.xlsx", SAMPLE)}).json()
        assignments = {"molds:0": "component-01", "molds:1": "__skip__", "molds:2": "component-02"}
        result = client.post(base + "/imports/" + preview["batch_id"] + "/confirm", json={
            "revision": preview["target_revision"], "component_assignments": assignments})
        assert result.status_code == 200, result.text
        saved = result.json()["section"]["payload"]["molds"]
        assert [r["source_row"] for r in saved] == [2, 4]
        expected = {r["image_attachment_ids"][0] for r in saved}
        attached = client.get(base + "/attachments").json()
        assert {a["id"] for a in attached if a["content_type"].startswith("image/")} == expected
