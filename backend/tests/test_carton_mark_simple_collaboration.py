"""Independent mark evidence journeys: same isolated DB, three real accounts."""
from contextlib import ExitStack
from datetime import datetime
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4
import json

import pytest


FACTORY = "huaxing"
SCOPE = {"factory_id": FACTORY}
ASSETS = "/api/carton-mark/assets"
SUP_ASSETS = "/api/carton-supplier/carton-mark/assets"
SPECIAL = "/api/carton-special-requests"
SUP_SPECIAL = "/api/carton-supplier/special-requests"
PROCUREMENT = "/api/carton-procurement"


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def command(row, **changes):
    return dict(factory_id=FACTORY, request_id=uuid4().hex, expected_revision=row["revision"]) | changes


def image(color="white"):
    from PIL import Image
    output = BytesIO()
    Image.new("RGB", (18, 12), color).save(output, "PNG")
    return output.getvalue()


@pytest.fixture
def actors(monkeypatch, tmp_path):
    # No app/helper import happens before these disposable paths are installed.
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "guard.db").as_posix())
    monkeypatch.setenv("CARTON_ASSET_V1_ENABLED", "true")
    monkeypatch.setenv("CARTON_ASSET_V1_WRITES_ENABLED", "true")
    for key in ("TEMP", "TMP", "TMPDIR"): monkeypatch.setenv(key, str(tmp_path))
    import test_molding_sample_api as fixture
    monkeypatch.setattr(fixture, "TEST_TMP_DIR", tmp_path)
    from fastapi.testclient import TestClient
    from test_carton_supplier_portal import setup_portal, supplier_login, accept_all, grant_supplier_permissions
    with fixture.make_client(monkeypatch) as seed:
        original = setup_portal(seed)
        grant_supplier_permissions(permissions=("carton_asset:read", "carton_asset:manage"))
        with ExitStack() as stack:
            warehouse, supervisor, supplier = [TestClient(seed.app) for _ in range(3)]
            for client in (warehouse, supervisor, supplier): stack.callback(client.close)
            warehouse_profile = fixture.login_as(warehouse, "warehouse_keeper")
            fixture.login_as(supervisor, "carton_supervisor")
            supplier_login(supplier)
            for account in ("warehouse_keeper", "carton_supervisor"):
                for permission in ("read", "manage", "confirm"):
                    fixture.grant_permission_override(account, f"carton_asset:{permission}",
                        factory_id=FACTORY, department="pmc-warehouse")
            assert warehouse.cookies is not supervisor.cookies and supplier.cookies is not warehouse.cookies
            accept_all(supplier)
            from app.services import carton_procurement as core
            monkeypatch.setattr(core, "business_now", lambda: datetime(2026, 10, 22, 12))
            monkeypatch.setattr(core, "business_today", lambda: "2026-10-22")
            workshop = ok(supervisor.post(PROCUREMENT + "/master-data", json=dict(factory_id=FACTORY,
                kind="WORKSHOP", code="箱唛独立测试车间", data={}, reason="隔离夹具实际车间")), 201)
            yield SimpleNamespace(warehouse=warehouse, supervisor=supervisor, supplier=supplier,
                order=original, workshop_id=workshop["id"], warehouse_id=warehouse_profile["id"])


def special(actors, identifier, *, external=False, client=None):
    return ok((client or (actors.supplier if external else actors.warehouse)).get(
        (SUP_SPECIAL if external else SPECIAL) + f"/{identifier}", params=SCOPE))


def create_special(actors, kind="SAMPLE", *, accepted=True, priced=False, customer_code="DICKIE", client=None):
    client=client or actors.warehouse
    data = dict(factory_id=FACTORY, request_id=uuid4().hex, expected_revision=0, kind=kind,
        title="箱唛留证不控制采购", requester_name="实际经办人", customer_code=customer_code,
        required_date="2026-10-20", workshop_id=actors.workshop_id if kind == "WORKSHOP_MISC" else "",
        lines=[dict(packaging_type="外箱", paper_quality="A33+B", specification="20*10*8", dimension_unit="cm",
            quantity="100", unit="个")])  # mark_mode omitted deliberately.
    row = ok(client.post(SPECIAL, json=data), 201)
    row = ok(client.post(SPECIAL + f"/{row['id']}/send", json=command(row)))
    if priced:
        row = ok(actors.supplier.post(SUP_SPECIAL + f"/{row['id']}/quote", json=command(row,
            version_id=row["current_version_id"], pricing_kind="CHARGEABLE", promised_date="2026-10-20",
            lines=[dict(line_id=paper["id"], unit_price="2") for paper in row["lines"]])))
        row = ok(actors.supervisor.post(SPECIAL + f"/{row['id']}/approve", json=command(row,
            quote_version_id=row["quote_version_id"])))
    if accepted: accept_special(actors, row)
    return special(actors, row["id"], client=client)


def accept_special(actors, row):
    ok(actors.supplier.post("/api/carton-supplier/changes/respond", json=dict(factory_id=FACTORY,
        source_kind="SPECIAL", source_id=row["current_version_id"], expected_revision=row["revision"],
        action="ACCEPT", promised_date="2026-10-20", request_id=uuid4().hex)))


def native_mark_order(actors, kind='SAMPLE', *, customer='DICKIE', user=None, accept=True):
    from test_carton_order_kind import draft
    client = user or actors.warehouse
    body = dict(draft(kind), customer_code=customer, order_date='2026-10-01', due_date='2026-10-20')
    body['lines'] = [dict(body['lines'][0], required_quantity=100)]
    order = ok(client.post(PROCUREMENT + '/orders', json=body), 201)
    ok(client.post(PROCUREMENT + '/orders/' + order['order_no'] + '/submit-supplier',
        json={**SCOPE, 'expected_revision': order['revision']}))
    portal = ok(actors.supplier.get('/api/carton-supplier/workspace', params=SCOPE))
    row = next(item for item in portal['orders'] if item['id'] == order['id'])
    if accept:
        ok(actors.supplier.put('/api/carton-supplier/commitments/batch', json={**SCOPE, 'lines': [
            dict(order_line_id=line['id'], issue_id=row['issue_id'], expected_revision=0, promised_date='2026-10-18')
            for line in row['lines']]}))
    return row


def target(actors, identifier, *, external=False):
    prefix = "/api/carton-supplier/carton-mark" if external else ASSETS
    rows = ok((actors.supplier if external else actors.warehouse).get(prefix + "/binding-targets", params=SCOPE))
    row = next(value for value in rows if value["order_id"] == identifier)
    return dict(order_kind=row["order_kind"], order_id=identifier, expected_revision=row["revision"], issue_id=row["issue_id"])


def asset(actors, identifier, *, external=False):
    rows = ok((actors.supplier if external else actors.warehouse).get(SUP_ASSETS if external else ASSETS, params=SCOPE))
    return next(row for row in rows if row["id"] == identifier)


def upload(actors, *, external=False, targets=None, request_id=None, color="white", filename="camera.png", expected=200):
    request_id = request_id or uuid4().hex
    if external:
        response = actors.supplier.post(SUP_ASSETS + "/upload", data=dict(factory_id=FACTORY,
            request_id=request_id, targets_json=json.dumps(targets or [])),
            files=[("files", (filename, image(color), "image/png"))])
        return ok(response, 201)[0], request_id
    options = dict(status="PENDING", sharing_mode="SUPPLIER", request_id=request_id, owner_department="pmc-warehouse")
    if targets is not None: options["targets"] = targets
    response = actors.warehouse.post(ASSETS + "/batch", data=dict(factory_id=FACTORY,
        options_json=json.dumps([options])), files=[("files", (filename, image(color), "image/png"))])
    return ok(response, expected)[0], request_id


def associate(actors, source, targets, *, external=False, request_id=None, client=None, expected=200):
    client = client or (actors.supplier if external else actors.warehouse)
    payload = dict(revision=source["revision"], request_id=request_id or uuid4().hex, targets=targets)
    response = client.put((SUP_ASSETS if external else ASSETS) + f"/{source['id']}/associations", params=SCOPE, json=payload)
    assert response.status_code == expected, response.text
    return response.json(), payload


def procurement_facts():
    from sqlalchemy import select
    from app.db import SessionLocal
    from app.models.carton_procurement import CartonOrder, CartonOrderLine, CartonPurchaseOrderIssue
    from app.models.carton_supplier_portal import SupplierCommitment, SupplierShipmentLine
    from app.models.carton_special_requests import SpecialRequest, SpecialVersion, SpecialShipmentLine
    from app.models.auth import SystemNotification
    result = {}
    with SessionLocal() as db:
        for model in (CartonOrder, CartonOrderLine, CartonPurchaseOrderIssue, SupplierCommitment,
                      SupplierShipmentLine, SpecialRequest, SpecialVersion, SpecialShipmentLine, SystemNotification):
            table = model.__table__
            result[table.name] = [dict(row) for row in db.execute(select(table).order_by(*table.primary_key.columns)).mappings()]
    return result


def ship(actors, row, qty="1", *, expected=200, version_id=None):
    payload = command(row, version_id=version_id or row["current_version_id"], delivery_note_no="MARK-DN-"+uuid4().hex[:12],
        delivery_date="2026-10-20", lines=[dict(line_id=row["lines"][0]["id"], quantity=qty, unit_price="2")])
    response = actors.supplier.post(SUP_SPECIAL + f"/{row['id']}/ship", json=payload)
    assert response.status_code == expected, response.text
    return response.json()


def assert_visible_targets(source, expected):
    assert {(row["order_kind"], row["order_id"]) for row in source["associations"]} == set(expected)
    assert not source["pending_bindings"]


def test_direct_regular_sample_misc_links_replace_clear_without_procurement_or_ready(actors):
    from test_carton_unified_deliveries import native_dispatch, EXTERNAL
    sample = native_mark_order(actors)
    misc = native_mark_order(actors, 'WORKSHOP_MISC')
    ok(actors.supplier.post(EXTERNAL, json=native_dispatch(sample, misc)), 201)
    source = upload(actors, targets=[])[0]["asset"]
    assert source["workflow"]["status"] == "PENDING"
    wanted = [target(actors, row_id) for row_id in (actors.order["id"], sample["id"], misc["id"])]
    before = procurement_facts()
    linked, _ = associate(actors, source, wanted)
    assert procurement_facts() == before
    expected = {("REGULAR",actors.order["id"]),("SAMPLE",sample["id"]),("MISC",misc["id"])}
    assert_visible_targets(linked, expected)
    assert_visible_targets(asset(actors, source["id"], external=True), expected)
    assert linked["workflow"]["status"] == "PENDING"
    for row in (sample, misc):
        files = ok(actors.warehouse.get(ASSETS, params={**SCOPE, "order_id": row["id"]}))
        assert source["id"] in {item["id"] for item in files}
    associate(actors, linked, wanted[:2], external=True, expected=403)
    assert asset(actors, source["id"])["revision"] == linked["revision"]
    replaced, _ = associate(actors, linked, wanted[:2])
    assert_visible_targets(replaced, {("REGULAR",actors.order["id"]),("SAMPLE",sample["id"])})
    assert procurement_facts() == before
    cleared, _ = associate(actors, replaced, [])
    assert_visible_targets(cleared, set())
    assert procurement_facts() == before
    linked, _ = associate(actors, cleared, wanted)
    assert_visible_targets(linked, expected)
    assert procurement_facts() == before
    sent = ok(actors.supplier.post(EXTERNAL, json=native_dispatch(sample, misc)), 201)
    assert {line['order_no'] for line in sent['lines']} == {sample['order_no'], misc['order_no']}


def test_missing_marks_dispatch_still_enforces_acceptance_quantity_and_original_regular_import(actors):
    from test_carton_unified_deliveries import native_dispatch, EXTERNAL
    row = native_mark_order(actors, accept=False)
    def dispatch(qty, *, issue_id=None):
        payload = native_dispatch(row)
        payload["formal_lines"][0].update(quantity=qty, issue_id=issue_id or row["issue_id"])
        return actors.supplier.post(EXTERNAL, json=payload)
    assert dispatch("5").status_code == 409
    ok(actors.supplier.put("/api/carton-supplier/commitments/batch", json={**SCOPE, "lines": [
        dict(order_line_id=p["id"], issue_id=row["issue_id"], expected_revision=0, promised_date="2026-10-18")
        for p in row["lines"]]}))
    ok(dispatch("5"), 201)
    assert dispatch("96").status_code == 409
    assert dispatch("1", issue_id="historical-version").status_code in (403, 409)
    from test_carton_supplier_portal import _dongkang_delivery_file
    current=next(x for x in ok(actors.supplier.get("/api/carton-supplier/workspace",params=SCOPE))["orders"]
                 if x["id"] == actors.order["id"])
    original=_dongkang_delivery_file(current,source_price="2")
    files={"file":("东康原单.xlsx",original)}
    preview=ok(actors.supplier.post("/api/carton-supplier/shipments/import-preview",files=files))
    assert all(group["ready"] for group in preview["groups"])
    confirmed=ok(actors.supplier.post("/api/carton-supplier/shipments/import-confirm",files=files,data=dict(
        sha256=preview["sha256"],selections=json.dumps([dict(factory_id=FACTORY,delivery_note_no="DK-IMPORT-01")]))))
    assert len(confirmed["shipments"]) == 1
    assert ok(actors.supplier.post("/api/carton-supplier/shipments/import-confirm",files=files,data=dict(
        sha256=preview["sha256"],selections=json.dumps([dict(factory_id=FACTORY,delivery_note_no="DK-IMPORT-01")]))))["shipments"][0]["id"] == confirmed["shipments"][0]["id"]


@pytest.mark.parametrize("external",[False,True])
def test_upload_and_direct_link_retry_are_atomic_and_recoverable(actors,external):
    row=native_mark_order(actors)
    targets=[target(actors,row["id"],external=external)]
    bad=[dict(targets[0],expected_revision=targets[0]["expected_revision"]-1)]
    before=ok(actors.warehouse.get(ASSETS,params=SCOPE))
    failed,rid=upload(actors,external=external,targets=bad)
    assert failed["status"] == "failed" and not failed.get("asset")
    assert ok(actors.warehouse.get(ASSETS,params=SCOPE)) == before
    outcome,rid=upload(actors,external=external,targets=targets,request_id=uuid4().hex)
    assert outcome["status"] == "created"
    source=outcome["asset"]
    assert_visible_targets(source,{("SAMPLE",row["id"])})
    assert source["workflow"]["status"] != "READY"
    repeated,_=upload(actors,external=external,targets=targets,request_id=rid)
    assert repeated["asset"]["id"] == source["id"]
    assert len(ok(actors.warehouse.get(ASSETS,params=SCOPE))) == len(before)+1
    source=asset(actors,source["id"],external=external)
    linked,payload=associate(actors,source,targets,external=external)
    client=actors.supplier if external else actors.warehouse
    prefix=SUP_ASSETS if external else ASSETS
    assert ok(client.put(prefix+f"/{source['id']}/associations",params=SCOPE,json=payload))["id"] == source["id"]
    assert client.put(prefix+f"/{source['id']}/associations",params=SCOPE,json={**payload,"targets":[]}).status_code == 409
    denied,_=associate(actors,linked,[dict(targets[0],issue_id="stale-issued-version")],external=external,expected=409)
    assert asset(actors,source["id"],external=external)["revision"] == linked["revision"]
    cleared,_=associate(actors,linked,[],external=external)
    restored,_=associate(actors,cleared,targets,external=external)
    assert restored["id"] == source["id"]
    assert len(ok(actors.warehouse.get(ASSETS,params=SCOPE))) == len(before)+1


def test_old_mark_routes_only_append_evidence_and_keep_quote_acceptance(actors):
    row = native_mark_order(actors)
    source = upload(actors, targets=[])[0]["asset"]
    before = procurement_facts()
    for client, prefix in ((actors.supplier, SUP_SPECIAL), (actors.warehouse, SPECIAL)):
        data = {**SCOPE, "request_id": uuid4().hex, "expected_revision": 1,
                "mark_mode": "EXISTING", "asset_id": source["id"], "asset_revision": source["revision"]}
        response = client.post(prefix + f"/{row['id']}/lines/{row['lines'][0]['id']}/mark", json=data)
        assert response.status_code in (404, 409)
        upload_data = {**SCOPE, "request_id": uuid4().hex, "expected_revision": 1, "role": "DRAFT"}
        response = client.post(prefix + f"/{row['id']}/attachments", data=upload_data,
                               files={"file": ("pending.png", image("blue"), "image/png")})
        assert response.status_code in (404, 409)
    linked, _ = associate(actors, source, [target(actors, row["id"])])
    assert linked["workflow"]["status"] == "PENDING"
    assert_visible_targets(linked, {("SAMPLE", row["id"])})
    assert procurement_facts() == before


def test_special_order_revision_inherits_associations_and_dispatched_files_stay_frozen(actors):
    from test_carton_unified_deliveries import native_dispatch, EXTERNAL
    from app.db import SessionLocal
    from app.models.carton_supplier_portal import SupplierShipmentLine
    from sqlalchemy import select
    row = native_mark_order(actors)
    original = upload(actors, targets=[target(actors, row["id"])])[0]["asset"]
    ok(actors.supplier.post(EXTERNAL, json=native_dispatch(row)), 201)

    def frozen_manifest():
        with SessionLocal() as db:
            paper = db.scalars(select(SupplierShipmentLine).where(
                SupplierShipmentLine.order_line_id == row["lines"][0]["id"])).one()
            return json.loads(paper.snapshot_json)["file_manifest"]
    old = frozen_manifest()
    entry = next(file for file in old if file["asset_id"] == original["id"])
    assert entry["asset_revision"] == original["revision"] and entry["sha256"] == original["sha256"]
    before = procurement_facts()
    options = dict(status="PENDING", previous_asset_id=original["id"], previous_revision=original["revision"],
                   request_id=uuid4().hex)
    revised = ok(actors.warehouse.post(ASSETS+"/batch", data=dict(factory_id=FACTORY, options_json=json.dumps([options])),
        files=[("files", ("new-version.png", image("yellow"), "image/png"))]))[0]["asset"]
    assert revised["id"] != original["id"] and revised["workflow"]["status"] == "PENDING"
    assert_visible_targets(revised, {("SAMPLE", row["id"])})
    associate(actors, revised, [])
    assert frozen_manifest() == old and procurement_facts() == before
    downloaded = actors.supplier.get(SUP_ASSETS+f"/{original['id']}/document", params=SCOPE)
    assert downloaded.status_code == 200 and downloaded.content == image()


def test_legacy_pending_binding_requires_no_separate_approval_and_is_not_auto_migrated(actors):
    source=upload(actors,targets=[])[0]["asset"]
    from app.db import SessionLocal
    from app.models.carton_mark import CartonMarkAsset
    from app.models.auth import AuthUser
    from app.services.auth import build_auth_context
    from app.services import carton_mark_assets as library, carton_mark_sharing as sharing
    current_target=target(actors,actors.order["id"])
    with SessionLocal() as db:
        stored=db.get(CartonMarkAsset,source["id"])
        actor=build_auth_context(db,db.get(AuthUser,actors.warehouse_id))
        # Exact retained pre-upgrade request; GETs must neither apply nor erase it.
        library.audit(db,actor,stored,sharing.PROPOSED,dict(id="LEGACY-PENDING",order_id=actors.order["id"],
            order_no=actors.order["order_no"],contract_no=actors.order["contract_no"],item_no=actors.order["item_no"],
            issue_id=current_target["issue_id"],supplier_id=stored.shared_supplier_id if hasattr(stored,"shared_supplier_id") else
                sharing.current(db,stored)["shared_supplier_id"],sha256=stored.sha256,requested_at="2026-10-19T12:00:00"))
        db.commit()
    visible=asset(actors,source["id"],external=True)
    assert len(visible["pending_bindings"]) == 1 and not visible["associations"]
    assert len(asset(actors,source["id"],external=True)["pending_bindings"]) == 1
    before=procurement_facts()
    denied = actors.supplier.put(SUP_ASSETS+f"/{source['id']}/binding",params=SCOPE,
        json=dict(revision=visible["revision"],order_ids=[actors.order["id"]]))
    assert denied.status_code == 403, denied.text
    linked,_=associate(actors,source,[current_target])
    assert_visible_targets(linked,{("REGULAR",actors.order["id"])})
    assert procurement_facts() == before
    from app.models.carton_procurement import CartonAuditEvent
    from sqlalchemy import select
    with SessionLocal() as db:
        assert any(json.loads(event.detail_json).get("id") == "LEGACY-PENDING" for event in db.scalars(select(
            CartonAuditEvent).where(CartonAuditEvent.event_type == sharing.PROPOSED)))


@pytest.mark.parametrize("old_state",["CANCELLED","DELETED"])
def test_cancelled_or_deleted_previous_customer_cannot_be_used_to_clear_without_permission(actors,old_state):
    source=upload(actors,targets=[target(actors,actors.order["id"])])[0]["asset"]
    from sqlalchemy import select,delete
    from app.db import SessionLocal
    from app.models.carton_procurement import CartonOrder,CartonCustomer
    from app.models.carton_customer_assignment import CartonCustomerAssignment
    from test_molding_sample_api import ensure_test_user
    ensure_test_user("carton_warehouse")
    from app.models.auth import AuthUser
    with SessionLocal() as db:
        old=db.get(CartonOrder,actors.order["id"])
        if old_state == "CANCELLED": old.status="CANCELLED"
        else: old.deleted_at="2026-10-20T12:00:00"
        customer=db.scalar(select(CartonCustomer).where(CartonCustomer.factory_id==FACTORY,CartonCustomer.customer_code=="DICKIE"))
        peer=db.scalar(select(AuthUser).where(AuthUser.username=="carton_warehouse"))
        db.execute(delete(CartonCustomerAssignment).where(CartonCustomerAssignment.customer_id==customer.id))
        db.add(CartonCustomerAssignment(customer_id=customer.id,user_id=peer.id,factory_id=FACTORY))
        db.commit()
    response=actors.warehouse.put(ASSETS+f"/{source['id']}/associations",params=SCOPE,
        json=dict(revision=source["revision"],request_id=uuid4().hex,targets=[]))
    assert response.status_code == 403,response.text
    # A supervisor with direct order_adjust may remove an old relationship.
    cleared,_=associate(actors,source,[],client=actors.supervisor)
    assert_visible_targets(cleared,set())


def test_association_customer_supplier_factory_and_fresh_permission_boundaries(actors,monkeypatch):
    original_target=target(actors,actors.order["id"])
    source=upload(actors,targets=[original_target])[0]["asset"]
    ok(actors.supervisor.post(PROCUREMENT+"/customers",json=dict(factory_id=FACTORY,
        customer_code="OTHERCLIENT",customer_name="其他客户")),201)
    other=native_mark_order(actors,customer="OTHERCLIENT",user=actors.supervisor)
    other_target=target(actors,other["id"],external=True)
    before=procurement_facts()
    associate(actors,source,[original_target,other_target],client=actors.supervisor,expected=422)
    associate(actors,source,[original_target,other_target],external=True,expected=403)
    vendor_source=upload(actors,external=True,targets=[original_target],color="blue")[0]["asset"]
    associate(actors,vendor_source,[original_target,other_target],external=True,expected=422)
    assert asset(actors,source["id"])["revision"] == source["revision"]
    assert procurement_facts() == before
    from sqlalchemy import select
    from app.db import SessionLocal
    from app.models.carton_procurement import CartonSupplier
    with SessionLocal() as db:
        db.add(CartonSupplier(id="MARK-OTHER",factory_id=FACTORY,supplier_code="MARK-OTHER",
            supplier_name="其他供应商",status="ACTIVE",created_at="2026-10-20",updated_at="2026-10-20"))
        db.commit()
    private=ok(actors.supervisor.post(ASSETS+"/batch",data=dict(factory_id=FACTORY,options_json=json.dumps([
        dict(status="PENDING",sharing_mode="SUPPLIER",supplier_id="MARK-OTHER",owner_department="pmc-warehouse",targets=[])])),
        files=[("files",("other-supplier.png",image("red"),"image/png"))]))[0]["asset"]
    assert private
    assert actors.supplier.get(SUP_ASSETS+f"/{private['id']}/document",params=SCOPE).status_code == 404
    assert actors.supplier.put(SUP_ASSETS+f"/{private['id']}/associations",params=SCOPE,
        json=dict(revision=private["revision"],request_id=uuid4().hex,targets=[])).status_code == 404
    for client,prefix in ((actors.warehouse,ASSETS),(actors.supplier,SUP_ASSETS)):
        response=client.put(prefix+f"/{source['id']}/associations",params={"factory_id":"huakang-a"},
            json=dict(revision=source["revision"],request_id=uuid4().hex,targets=[]))
        assert response.status_code in {403,404},response.text
    from test_carton_supplier_portal import revoke_supplier_permission
    revoke_supplier_permission("carton_supplier:edit")
    associate(actors,vendor_source,[],external=True,expected=403)
    assert asset(actors,source["id"])["revision"] == source["revision"]
    from app.models.auth import AuthUser
    from app.services import carton_procurement as core
    old_lock=core._lock_receipt_factory
    touched=[]
    def disabled_after_lock(db,factory):
        old_lock(db,factory)
        actor=db.get(AuthUser,actors.warehouse_id)
        actor.status="disabled"
        db.flush()
        touched.append(True)
    monkeypatch.setattr(core,"_lock_receipt_factory",disabled_after_lock)
    associate(actors,source,[],expected=403)
    monkeypatch.setattr(core,"_lock_receipt_factory",old_lock)
    assert touched
    assert asset(actors,source["id"])["revision"] == source["revision"]
    assert procurement_facts() == before


def test_extra_pending_or_undeclared_marks_dispatch_but_real_receiving_classification_is_required(actors):
    extra=dict(packaging_type="外箱",paper_quality="A33+B",specification="20*10*8",dimension_unit="cm",
        quantity="10",unit="个",unit_price="0",purpose="车间周转用纸品",free_confirmed=False)
    payload=command({"revision":0},delivery_note_no="EXTRA-MARK-PENDING",delivery_date="2026-10-20",extra_lines=[extra])
    path="/api/carton-supplier/unified-deliveries"
    assert actors.supplier.post(path,json=payload).status_code == 422
    extra["free_confirmed"]=True
    group=ok(actors.supplier.post(path,json=payload),201)
    assert not group['special'] and group['lines'][0]['source_type'] == 'AD_HOC_REVIEW'
    paper = group['lines'][0]
    locations = ok(actors.warehouse.get(PROCUREMENT + '/inventory/locations', params=SCOPE))
    location = next(value['id'] for value in locations if value['bin_code'] == 'A-01')
    line = dict(shipment_line_id=paper['id'], received_quantity='10', unit_price='0',
        zero_price_kind='FREE', price_action='FREE', price_reason='供应商确认免费', dimension_unit='cm',
        location_allocations=[dict(location_id=location, quantity='10')])
    receive = dict(**SCOPE, request_id=uuid4().hex, acceptance_date='2026-10-20',
                   formal=dict(expected_revision=group['formal']['revision'], lines=[line]))
    endpoint = '/api/carton-unified-deliveries/' + group['id'] + '/receive'
    assert actors.warehouse.post(endpoint, json=receive).status_code == 422
    line.update(no_order_decision='MISC', requested_by='实际车间经办人', workshop_id=actors.workshop_id)
    accepted = ok(actors.warehouse.post(endpoint, json=receive))
    assert accepted['lines'][0]['business_kind'] == 'MISC'
    assert accepted['lines'][0]['receipt_classification']['workshop_id'] == actors.workshop_id
