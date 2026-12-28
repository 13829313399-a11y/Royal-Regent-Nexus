"""Factory-only job titles must be assignable without granting business access."""
import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from test_access_studio import client, draft_for, source_rows
from test_iam_api import create_user, login
from test_identity_changes import commit as commit_identity, confirm, draft, identity
from test_position_reviews import commit
from test_system_user_management_api import make_client, register_payload

FACTORY = "huakang-c"
PMC = "pmc-warehouse"
ROLES = {
    "position_fabric_warehouse_clerk": "布料仓文员",
    "position_fabric_warehouse_supervisor": "布料仓主管",
    "position_semi_warehouse_clerk": "布料半成品仓文员",
    "position_semi_warehouse_supervisor": "布料半成品仓主管",
}


def test_factory_and_department_are_exact_for_all_four_titles():
    from app.services.permission_scope_policy import role_scope_policy, scope_is_applicable
    from app.services.system_positions import POSITION_ONLY_ROLE_IDS, get_system_position, recommend_system_position_role_id

    assert POSITION_ONLY_ROLE_IDS == ROLES.keys()
    for role_id, title in ROLES.items():
        item = get_system_position(role_id)
        assert (item.name, item.required_factory_id, item.department) == (title, FACTORY, PMC)
        assert item.scope_mode == "own_factory" and item.permission_codes == ()
        policy = role_scope_policy(role_id)
        assert scope_is_applicable(policy, FACTORY, PMC)
        assert recommend_system_position_role_id(title, PMC, FACTORY) == role_id
        for factory, department in (("huakang-b", PMC), ("huaxing", PMC), ("*", PMC),
                                    (FACTORY, "*"), (FACTORY, "warehouse"), (FACTORY, "engineering")):
            assert not scope_is_applicable(policy, factory, department)
            assert not recommend_system_position_role_id(title, department, factory)
    assert recommend_system_position_role_id("仓库主管", PMC, FACTORY) == "position_warehouse_supervisor"
    assert recommend_system_position_role_id("仓管员", PMC, FACTORY) == "position_warehouse_keeper"


def check_empty_position(client, account, role_id):
    assert account["roles"] == [ROLES[role_id]]
    assert account["profile"]["primary_factory_id"] == FACTORY
    assert account["profile"]["primary_department"] == PMC
    assert account["permissions"] == account["factory_scopes"] == account["department_scopes"] == []
    assert not any(item["allowed"] for item in account["effective_access"])
    grant, = account["grants"]
    assert (grant["role_id"], grant["factory_id"], grant["department"]) == (role_id, FACTORY, PMC)
    assert not grant["permissions"] and not grant["unrestricted_department"]
    for warehouse in ("fabric", "semi"):
        assert client.get(f"/api/warehouse-operations/{warehouse}?factory_id={FACTORY}").status_code == 403
    assert client.get("/api/iam/system-positions").status_code == 403


def test_stale_permission_links_and_pinned_versions_cannot_expand_a_warehouse_title():
    from app.services.auth import AuthGrantContext
    from app.services.identity_sources import binding_grants

    role_id = "position_fabric_warehouse_clerk"
    codes = frozenset({"molding_sample:production_read"})
    linked = AuthGrantContext(role_id, ROLES[role_id], FACTORY, PMC, codes, binding_id="b",
                              read_permissions=codes, scope_mode="cross_factory_read", unrestricted_department=True)
    version = SimpleNamespace(role_id=role_id, definition_json=json.dumps({
        "role_code": role_id, "permissions": list(codes), "read_permissions": list(codes),
        "scope_mode": "cross_factory_operate", "unrestricted_department": True,
    }))
    db = Mock()
    db.get.return_value = version
    pinned = SimpleNamespace(role_version_id="v", assignment_id="a", scope_ceiling_json=None)
    for sources in ({}, {"b": pinned}):
        grant, = binding_grants(db, [linked], sources, codes)
        assert not grant.permissions and not grant.read_permissions and not grant.unrestricted_department
        assert grant.scope_mode == "own_factory" and grant.data_scope == "department"
        assert grant.assignment_id == ("a" if sources else "")


def test_legacy_registration_all_four_require_approval_without_implicit_grants(monkeypatch):
    with make_client(monkeypatch) as api:
        for index, (role_id, title) in enumerate(ROLES.items()):
            payload = {**register_payload(f"fabric-{index}"), "phone": f"1380000000{index}",
                       "factory_id": FACTORY, "department": PMC, "position": title}
            assert api.post("/api/auth/register", json=payload).json()["status"] == "pending"
            login(api, "admin")
            row = next(r for r in api.get("/api/system/registration-requests").json()
                       if r["username"] == payload["username"])
            assert row["recommended_role_ids"] == [role_id]
            pending_url = f"/api/iam/users/{row['user_id']}"
            access = api.get(pending_url + "/access").json()
            pending = api.post(pending_url + "/system-position/preview", json={
                "system_position_role_id": role_id, "base_revision": access["authorization_version"],
            })
            assert pending.status_code == 422 and "审核确认" in pending.text, pending.text
            url = f"/api/system/registration-requests/{row['id']}/approve"
            profile = {k: payload[k] for k in ("display_name", "phone", "email", "factory_id", "department", "position")}
            for change in ({"factory_id": "huakang-b"}, {"department": "warehouse"}):
                rejected = api.post(url, json={"system_position_role_id": role_id, "profile": {**profile, **change}})
                assert rejected.status_code == 422, rejected.text
            result = api.post(url, json={"system_position_role_id": role_id, "profile": profile})
            assert result.status_code == 200, result.text
            check_empty_position(api, login(api, payload["username"], payload["password"]), role_id)
            api.post("/api/auth/logout")


def test_legacy_warehouse_title_must_follow_the_assignment(client):
    uid = create_user("legacy-warehouse", "position_fabric_warehouse_supervisor", FACTORY, PMC)
    person = identity(client, uid)
    binding, = person["role_bindings"]
    for source in ("individual_exception", "external_collaboration", "system_administration"):
        row = draft(client, uid, "confirm_identity", new_assignment={
            "org_unit_id": FACTORY, "department_code": PMC, "official_position_title": person["position"],
        }, binding_dispositions=[{"binding_id": binding["id"], "source": source}])
        rejected = client.post(f"/api/iam/identity-changes/{row['id']}/preview")
        assert rejected.status_code == 422 and "POSITION_REQUIRES_ASSIGNMENT" in rejected.text, rejected.text
    confirmed = confirm(client, uid)
    active, = confirmed["role_bindings"]
    assert active["assignment_id"] == confirmed["primary_assignment"]["id"]
    assert active["source_type"] == "assignment"
    transfer = draft(client, uid, "primary_assignment_transfer", source_assignment_id=active["assignment_id"],
                     new_assignment={"org_unit_id": "huakang-b", "department_code": PMC,
                                     "official_position_title": "仓库文员", "role_bindings": []})
    result = commit_identity(client, transfer)
    assert result.status_code == 200, result.text
    account = login(client, "legacy-warehouse", "123456")
    assert account["profile"]["primary_factory_id"] == "huakang-b"
    assert account["roles"] == account["grants"] == account["permissions"] == []


def test_workbench_checks_posting_and_business_scope_before_binding_an_empty_position(client):
    role_id = "position_semi_warehouse_supervisor"
    title = ROLES[role_id]
    payload = {**register_payload("semi-chief"), "factory_id": FACTORY, "department": PMC, "position": title}
    assert client.post("/api/auth/register", json=payload).json()["status"] == "pending"
    login(client, "admin")
    root = "/api/iam/position-workbench"
    row = next(r for r in client.get(root + "/queue").json()["items"] if r["user"]["username"] == payload["username"])
    key, uid = row["item_key"], row["user"]["id"]
    assert client.get(f"{root}/items/{key}").json()["recommended_role_ids"] == [role_id]
    packages = {p["role_id"]: p for p in client.get(root + "/packages", params={"item_key": key}).json()["items"]}
    assert all(packages[r]["assignable"] and packages[r]["capability_summary"] == [] for r in ROLES)
    query = {"item_key": key, "scope_kind": "selected", "org_unit_id": FACTORY, "department_code": PMC}
    initial = {p["role_id"]: p for p in client.get(root + "/packages", params=query).json()["items"]}
    assert all(initial[r]["assignable"] for r in ROLES)
    assert not initial["position_warehouse_keeper"]["assignable"]
    other = client.get(root + "/packages", params={**query, "org_unit_id": "huakang-b", "factory_ids": FACTORY})
    assert other.status_code == 200 and not any(p["assignable"] for p in other.json()["items"] if p["role_id"] in ROLES)
    selection = {"role_id": role_id, "permission_department": PMC, "definition_hash": packages[role_id]["definition_hash"],
                 "factory_scope": {"kind": "home", "factory_ids": []}}
    profile = {"org_unit_id": FACTORY, "department_code": PMC, "position": title}
    body = {"decision": "apply_package", "expected_source_revision": row["source_revision"],
            "confirmed_profile": profile, "independent_allow_decisions": [], "package_selections": [selection]}
    url = f"{root}/items/{key}/preview"
    for change in ({"org_unit_id": "huakang-a"}, {"department_code": "warehouse"}):
        result = client.post(url, json={**body, "confirmed_profile": {**profile, **change}})
        assert result.status_code == 422, result.text
    for scope in ({"kind": "all_current", "factory_ids": []}, {"kind": "selected", "factory_ids": [FACTORY, "huaxing"]}):
        result = client.post(url, json={**body, "package_selections": [{**selection, "factory_scope": scope}]})
        assert result.status_code in (400, 422), result.text
    preview = client.post(url, json=body)
    assert preview.status_code == 200, preview.text
    assert not preview.json()["permission_diffs"]["added"] and not source_rows(uid)
    result, _ = commit(client, key, preview.json())
    assert result.status_code == 200, result.text
    assert identity(client, uid)["position"] == title
    account = login(client, payload["username"], payload["password"])
    assert account["identity"]["identity_mode"] == "v2" and account["grants"][0]["assignment_id"]
    check_empty_position(client, account, role_id)


def test_studio_preserves_other_grants_and_rejects_wrong_posting_or_transfer(client):
    role_id = "position_fabric_warehouse_clerk"
    addition = {"role_id": role_id, "department": PMC, "factory_scope": {"kind": "selected", "factory_ids": [FACTORY]}}
    other_id = create_user("other-site", "position_warehouse_keeper", "huakang-b", PMC)
    other = confirm(client, other_id)
    rejected = client.post(f"/api/iam/users/{other_id}/access-studio/preview",
                           json=draft_for(other, add_packages=[addition]))
    assert rejected.status_code == 422, rejected.text
    uid = create_user("pmc-staff", "position_warehouse_keeper", FACTORY, PMC)
    person = confirm(client, uid)
    original = source_rows(uid)
    url = f"/api/iam/users/{uid}/access-studio"
    replacing = client.post(url + "/preview", json=draft_for(
        person, remove_binding_ids=list(original), add_packages=[addition],
    ))
    assert replacing.status_code == 200 and replacing.json()["requires_empty_confirmation"], replacing.text
    preview = client.post(url + "/preview", json=draft_for(person, add_packages=[addition]))
    assert preview.status_code == 200, preview.text
    diff = preview.json()["permission_diffs"]
    assert diff["retained"] and not (diff["added"] or diff["removed"] or diff["source_changed"])
    changed = client.post(url + "/commit", headers={"Idempotency-Key": str(uuid4())},
                          json={"preview_token": preview.json()["preview_token"], "risk_acknowledged": True})
    assert changed.status_code == 200, changed.text
    after = source_rows(uid)
    assert original.items() <= after.items()
    binding_id, = after.keys() - original.keys()
    assert after[binding_id][0] == role_id
    current = identity(client, uid)
    leaving_title = client.post(url + "/preview", json=draft_for(current, remove_binding_ids=list(original)))
    assert leaving_title.status_code == 200 and leaving_title.json()["requires_empty_confirmation"], leaving_title.text
    blocked = client.post(url + "/commit", headers={"Idempotency-Key": str(uuid4())},
                          json={"preview_token": leaving_title.json()["preview_token"], "risk_acknowledged": True})
    assert blocked.status_code == 422, blocked.text
    for edit in ({"scope_updates": [{"binding_id": binding_id, "factory_ids": ["huakang-b"]}]},
                 {"official_posting": {"org_unit_id": "huakang-b", "department_code": PMC, "position": "仓管"}}):
        result = client.post(url + "/preview", json=draft_for(current, **edit))
        assert result.status_code in (400, 422), result.text
    assert source_rows(uid) == after
