import base64
import json
from io import BytesIO
from threading import Event

import httpx2 as httpx
from fastapi import HTTPException
from PIL import Image

import pytest

from app.services import carton_issue_photo as photo
from app.services.carton_issue_photo import _header, _request_rows, _unlabelled_rows


def box(text, x, y, width=.025, height=.022, score=.98):
    return dict(text=text, x=x, y=y, width=width, height=height, score=score)


def test_issue_photo_recovers_continued_contract_and_rejects_cross_column_quantity():
    boxes = [
        box("合同", .24, .29), box("貨號", .32, .29), box("品名規格", .44, .29),
        box("領料數", .68, .29), box("實發數", .75, .29),
        box("RL-449995-69 1423020051", .205, .333, .185),
        box("125", .689, .334), box("-70", .287, .375),
        box("500125", .62, .375, .102), box("76", .76, .375),
    ]
    header = _header(boxes)
    rows = _request_rows(boxes, header)
    assert [(row["contract_no"], row["item_no"], row["requested_quantity"]) for row in rows] == [
        ("RL-449995-69", "1423020051", "125"), ("-70", "", ""),
    ]
    assert rows[0]["top"] < rows[0]["bottom"] < rows[1]["bottom"]


@pytest.mark.parametrize(("reference", "item", "kind"), [
    ("客戶單號", "客戶料號", "contract"),
    ("合同編號", "客貨號", "contract"),
    ("Contract No.", "Item No.", "contract"),
    ("Ｐ／Ｏ＃", "產品編號", "po"),
    ("PO / 合同号", "產品貨號", "po"),
    ("客戶採購單號", "ITEM", "customer_po"),
])
def test_issue_photo_reads_project_header_aliases_with_item_first(reference, item, kind):
    boxes = [
        box(item, .17, .29, .07), box(reference, .35, .29, .08),
        box("合同数量", .58, .29, .08), box("实发数", .70, .29, .06),
        box("IT001", .17, .34, .07), box("RL-007", .35, .34, .08),
        box("500", .60, .34), box("25", .72, .34),
    ]
    row, = _request_rows(boxes, _header(boxes))
    assert (row["contract_no"], row["reference_kind"], row["item_no"], row["requested_quantity"]) == (
        "RL-007", kind, "IT001", "",
    )


def test_issue_photo_keeps_contract_and_po_columns_separate():
    boxes = [
        box("合同號", .17, .29, .07), box("P/O#", .35, .29, .08),
        box("產品貨號", .53, .29, .08), box("請領數量", .70, .29, .06),
        box("RL-007", .17, .34, .07), box("PO-0008", .35, .34, .08),
        box("森林动物", .53, .34, .08), box("125", .72, .34),
    ]
    row, = _request_rows(boxes, _header(boxes))
    assert (row["contract_no"], row["customer_po"], row["item_no"], row["requested_quantity"]) == (
        "RL-007", "PO-0008", "森林动物", "125",
    )


def test_partial_scan_preserves_number_evidence_but_never_guesses_quantity():
    rows = _unlabelled_rows([
        box("NO: 0021452", .73, .15),
        box("RL-449995-69", .2, .33), box("1423020051", .4, .334), box("125", .7, .335),
        box("4500225182-3", .2, .38),
    ])
    assert [row["evidence"] for row in rows] == ["RL-449995-69 · 1423020051", "4500225182-3"]
    assert all(not row["requested_quantity"] and not row["contract_no"] for row in rows)


@pytest.fixture
def sample_photo():
    output = BytesIO()
    im = Image.new("RGB", (70, 100), "#f9f4e9")
    im.getexif()[0x010E] = "private metadata"
    im.save(output, format="JPEG", exif=im.getexif())
    return output.getvalue()


@pytest.fixture
def configured_vision(monkeypatch):
    from pydantic import SecretStr
    from app.core.config import settings

    values = {
        "document_tools_ai_mode": "auto",
        "document_tools_qwen_api_key": SecretStr("vision-test-key"),
        "document_tools_qwen_base_url": "https://vision.test/compatible-mode/v1",
        "document_tools_qwen_protocol": "openai",
        "document_tools_qwen_layout_model": "vision-test-model",
    }
    for key, value in values.items():
        monkeypatch.setattr(settings, key, value)
    return settings


def vision_fixture():
    return {"document_no": "000713", "has_header": True, "rows": [
        {"contract_no": "RL-00021/07", "reference_kind": "contract", "customer_po": "000080B",
         "item_no": "货件009", "requested_quantity": "12.50", "top": .31, "bottom": .38,
         "unit_price": "sensitive"},
        {"customer_po": "000018", "reference_kind": "customer_po", "item_no": "ABC-002",
         "requested_quantity": "涂改", "top": .42, "bottom": .45},
    ]}


def use_mock_transport(monkeypatch, handler):
    monkeypatch.setattr(photo, "_vision_client", lambda timeout: httpx.Client(
        transport=httpx.MockTransport(handler), timeout=timeout, follow_redirects=False, trust_env=False))


def successful_reply(text):
    return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": text}}]})


def test_unified_vision_uses_shared_transport_and_returns_only_issue_fields(
    monkeypatch, configured_vision, sample_photo
):
    requests = []

    def provider(request):
        requests.append(request)
        return successful_reply(json.dumps(vision_fixture()))

    use_mock_transport(monkeypatch, provider)
    monkeypatch.setattr(photo, "_read_local_issue_photo", lambda _: pytest.fail("vision should be used first"))
    result = photo.read_issue_photo(sample_photo, ".jpg", allow_server_vision=True)
    request, = requests
    body = json.loads(request.content)
    assert str(request.url) == "https://vision.test/compatible-mode/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer vision-test-key"
    assert body["model"] == "vision-test-model"
    image, instruction = body["messages"][0]["content"]
    assert image["type"] == "image_url"
    prefix, encoded = image["image_url"]["url"].split(",", 1)
    assert prefix == "data:image/png;base64"
    with Image.open(BytesIO(base64.b64decode(encoded))) as sent:
        assert sent.size == (70, 100) and not sent.getexif() and not sent.info
    assert "实发数" in instruction["text"] and "涂改" in instruction["text"]
    assert result == {"document_no": "000713", "rotation": 0, "has_header": True, "rows": [
        {"contract_no": "RL-00021/07", "reference_kind": "contract", "customer_po": "000080B",
         "item_no": "货件009", "requested_quantity": "12.50", "evidence": "RL-00021/07 · 000080B · 货件009",
         "top": .31, "bottom": .38},
        {"contract_no": "000018", "reference_kind": "customer_po", "item_no": "ABC-002",
         "requested_quantity": "", "evidence": "000018 · ABC-002", "top": .42, "bottom": .45},
    ]}


@pytest.mark.parametrize("condition", ["missing_key", "missing_url", "off", "http_error", "malformed", "empty"])
def test_vision_unavailable_or_unusable_returns_the_original_local_result(
    condition, monkeypatch, configured_vision, sample_photo
):
    from pydantic import SecretStr

    def provider(request):
        if condition == "http_error":
            return httpx.Response(401, text="provider detail")
        if condition == "malformed":
            return successful_reply("sensitive non-json response")
        if condition == "empty":
            return successful_reply(json.dumps({"document_no": "A01", "rows": [{"requested_quantity": "8"}]}))
        pytest.fail("disabled or incomplete config must not send an image")

    if condition == "missing_key":
        monkeypatch.setattr(configured_vision, "document_tools_qwen_api_key", SecretStr(""))
    elif condition == "missing_url":
        monkeypatch.setattr(configured_vision, "document_tools_qwen_base_url", "")
    elif condition == "off":
        monkeypatch.setattr(configured_vision, "document_tools_ai_mode", "off")
    use_mock_transport(monkeypatch, provider)
    local = {"document_no": "000713", "rotation": 90, "rows": [], "has_header": False}
    monkeypatch.setattr(photo, "_read_local_issue_photo", lambda _: local)
    assert photo.read_issue_photo(sample_photo, ".jpg", allow_server_vision=True) is local


def test_vision_deadline_does_not_wait_for_upstream_before_local_ocr(
    monkeypatch, configured_vision, sample_photo
):
    provider_started = Event()
    unblock_provider = Event()

    def provider(request):
        provider_started.set()
        unblock_provider.wait(5)
        return successful_reply(json.dumps(vision_fixture()))

    def local(_):
        assert provider_started.is_set() and not unblock_provider.is_set()
        return {"document_no": "LOCAL", "rotation": 0, "rows": [], "has_header": False}

    monkeypatch.setattr(photo, "_VISION_SECONDS", .25)
    use_mock_transport(monkeypatch, provider)
    monkeypatch.setattr(photo, "_read_local_issue_photo", local)
    try:
        assert photo.read_issue_photo(sample_photo, ".jpg", allow_server_vision=True)["document_no"] == "LOCAL"
    finally:
        unblock_provider.set()


def test_double_failure_keeps_manual_finding_available(monkeypatch, configured_vision, sample_photo):
    from app.services.assistant.document_ocr import OcrError

    def unavailable(_):
        raise OcrError("ocr_unavailable")

    use_mock_transport(monkeypatch, lambda _: httpx.Response(403, text="private upstream response"))
    monkeypatch.setattr(photo, "_read_local_issue_photo", unavailable)
    with pytest.raises(HTTPException) as caught:
        photo.read_issue_photo(sample_photo, ".jpg", allow_server_vision=True)
    assert caught.value.status_code == 503
    assert "手动输入合同或货号" in caught.value.detail
    assert "private" not in caught.value.detail


@pytest.mark.parametrize(("filename", "contents", "status"), [
    ("note.pdf", b"%PDF-not-an-image", 422),
    ("empty.jpg", b"", 422),
    ("fake.jpg", b"pretend photo", 422),
    ("large.jpg", b"x" * (photo.MAX_PHOTO_BYTES + 1), 413),
], ids=["not-image", "empty", "fake-jpeg", "oversized"])
def test_issue_photo_route_rejects_invalid_inputs(filename, contents, status, monkeypatch):
    from test_molding_sample_api import login_as, make_client

    with make_client(monkeypatch) as client:
        login_as(client, "warehouse_keeper")
        response = client.post("/api/carton-procurement/inventory/issue-photo",
                               data={"factory_id": "huaxing"}, files={"file": (filename, contents)})
        assert response.status_code == status, response.text


def test_issue_photo_route_enforces_factory_and_inventory_permission_without_inventory_change(
    monkeypatch, sample_photo
):
    from test_molding_sample_api import login_as, make_client

    path = "/api/carton-procurement/inventory/issue-photo"
    with make_client(monkeypatch) as client:
        from sqlalchemy import select
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonInventoryMovement
        from app.services import carton_file_jobs

        def inventory_state():
            with SessionLocal() as db:
                return db.execute(select(CartonInventoryMovement.__table__).order_by(CartonInventoryMovement.id)).all()

        def run(operation, contents, extension, allow_server_vision):
            jobs.append((operation, extension, contents == sample_photo, allow_server_vision))
            return {"document_no": "000713", "rotation": 0, "rows": [], "has_header": True}

        def post(factory, allow_vision=False):
            return client.post(path, data={"factory_id": factory, "allow_server_vision": str(allow_vision)},
                               files={"file": ("note.jpg", sample_photo, "image/jpeg")})

        jobs = []
        monkeypatch.setattr(carton_file_jobs, "run_file_job", run)
        login_as(client, "qc_inspector")
        assert post("huaxing").status_code == 403
        login_as(client, "warehouse_keeper")
        assert post("huakang-a").status_code == 403
        assert jobs == []
        before = inventory_state()
        result = post("huaxing", allow_vision=True)
        assert result.status_code == 200, result.text
        assert result.json()["document_no"] == "000713"
        assert jobs == [("issue_photo", ".jpg", True, True)]
        assert inventory_state() == before


def test_unconfirmed_photo_uses_local_even_if_shared_vision_is_enabled(monkeypatch, configured_vision, sample_photo):
    monkeypatch.setattr(photo, "_read_vision", lambda _: pytest.fail("an unconfirmed photo must stay local"))
    local = {"document_no": "000713", "rotation": 0, "rows": [], "has_header": False}
    monkeypatch.setattr(photo, "_read_local_issue_photo", lambda _: local)
    assert photo.read_issue_photo(sample_photo, ".jpg") is local
