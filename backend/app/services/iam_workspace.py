"""Read-only, scope-first projection of IAM workflows. Never invokes write planners.

Adapters read unpaged, bounded-column source metadata; the combined authorized
projection is filtered, counted, stably ordered and paged exactly once. Source
failures are explicit and make counts unknown instead of reporting a false zero.
"""
import json
import logging
from collections import defaultdict
from functools import cache
from sqlalchemy import JSON, cast, select, func, literal, union_all, or_, type_coerce
from sqlalchemy.orm import load_only
from fastapi import HTTPException
from app.core.config import settings
from app.core.time import parse_business_timestamp, serialize_process_local_timestamp
from app.models.auth import AuthUser, EmployeeProfile, AuthRegistrationRequest, AuthPasswordResetRequest, AuthAccessRequest, AuthUserPermissionOverride, AuthUserRole, AuthRoleBindingMetadata
from app.models.auth import AuthPermission, AuthPermissionMetadata, AuthRole, AuthRoleMetadata, AuthRolePermission
from app.models.identity import IamDelegation, IamOrgUnit, EmployeeAssignment, IamRoleVersion, IamMutationReceipt
from app.models.position_review import PositionReview
from app.services.auth import can
from app.services.identity_policy import fail, is_group_manager, additional_source_scopes, ensure_change_authority
from app.services.identity_resolver import identity_columns, instant, stamp, utc_now
from app.services.identity_catalog import FACTORIES
from app.services.iam_management_scopes import complete_scopes
from app.services.identity_sources import role_definition, role_definition_from_rows
from app.services import position_workbench_read as positions, position_reviews, system

log = logging.getLogger(__name__)


def local_stamp(value):
    return serialize_process_local_timestamp(value) or ""


def password_detail(db, actor, request_id):
    # The legacy GET expires rows, emits audit events and commits. This adapter
    # derives expiry without changing the request, notifications or audit log.
    if not ("system:user_manage" in actor.permissions):
        fail("FORBIDDEN", "无权查看密码找回申请", 403)
    row = db.get(AuthPasswordResetRequest, request_id)
    if row is None:
        fail("NOT_FOUND", "申请不存在", 404)
    if not system.can_access_password_reset_request(db, actor, row):
        fail("OUTSIDE_MANAGEABLE_SCOPE", "申请超出管理范围", 403)
    return system.password_reset_request_to_out(db, row, actor).model_dump()


def chunks(values, size=350):
    ordered = sorted({value for value in values if value is not None})
    yield from (ordered[start:start + size] for start in range(0, len(ordered), size))


def indexed(db, model, column, keys):
    return {getattr(row, column.key): row for group in chunks(keys)
            for row in db.scalars(select(model).where(column.in_(group)))}


class ChangeInputs:
    # Related source records are loaded for this read before evaluating actions.

    def __init__(self, db, candidates):
        self.db = db
        source_ids = (payload.get("source_assignment_id") for _, payload in candidates)
        self.assignments = indexed(db, EmployeeAssignment, EmployeeAssignment.id,
                                   (identifier for identifier in source_ids if isinstance(identifier, str)))
        eligible = []
        review_targets = []
        binding_ids, override_ids, upgrade_ids, role_users = set(), set(), set(), set()

        def identifiers(values):
            return (value for value in values if isinstance(value, str)) if isinstance(values, list) else ()

        for row, payload in candidates:
            source_id = payload.get("source_assignment_id")
            assignment = self.lookup(EmployeeAssignment, self.assignments, source_id) if source_id else None
            if source_id and (not assignment or assignment.user_id != row.target_user_id):
                continue
            link = payload.get("position_review") if source_id and row.request_type == "identity:adjust_packages" else None
            if isinstance(link, dict) and isinstance(link.get("item_key"), str):
                review_targets.append((link["item_key"].partition(":")[2], row.target_user_id))
            eligible.append((row, payload, source_id))
        loaded = indexed(db, PositionReview, PositionReview.id, (identifier for identifier, _ in review_targets))
        self.reviews = {identifier: loaded[identifier] for identifier, uid in review_targets
                        if identifier in loaded and loaded[identifier].user_id == uid}
        for row, payload, source_id in eligible:
            if row.request_type == "identity:upgrade_packages" and isinstance(source_id, str):
                upgrade_ids.add(source_id)
            if row.request_type == "identity:adjust_packages" and source_id:
                delta = payload.get("package_delta")
                # Keep malformed legacy fields out of prefetch. The canonical
                # evaluation still handles them at the original point, after
                # checking the requested source, linked review and history.
                if isinstance(delta, dict):
                    binding_ids.update(identifiers(delta.get("remove_binding_ids")))
                    binding_ids.update(identifiers(delta.get("upgrade_binding_ids")))
            if row.request_type == "identity:confirm_identity" or payload.get("binding_dispositions"):
                role_users.add(row.target_user_id)
            values = payload.get("exception_decisions")
            if isinstance(values, list):
                override_ids.update(value.get("override_id") for value in values
                                    if isinstance(value, dict) and isinstance(value.get("override_id"), str))
        self.overrides = indexed(db, AuthUserPermissionOverride, AuthUserPermissionOverride.id, override_ids)
        self.upgrades = defaultdict(list)
        for group in chunks(upgrade_ids):
            for meta in db.scalars(select(AuthRoleBindingMetadata).where(
                    AuthRoleBindingMetadata.assignment_id.in_(group), AuthRoleBindingMetadata.state == "active")):
                self.upgrades[meta.assignment_id].append(meta)
                binding_ids.add(meta.user_role_id)
        self.bindings = indexed(db, AuthUserRole, AuthUserRole.id, binding_ids)
        self.by_user = defaultdict(list)
        for group in chunks(role_users):
            for binding in db.scalars(select(AuthUserRole).where(AuthUserRole.user_id.in_(group))):
                self.bindings[binding.id] = binding
                self.by_user[binding.user_id].append(binding)
        self.metadata = indexed(db, AuthRoleBindingMetadata, AuthRoleBindingMetadata.user_role_id, binding_ids | self.bindings.keys())
        self.versions = indexed(db, IamRoleVersion, IamRoleVersion.id, (m.role_version_id for m in self.metadata.values()))
        roles = indexed(db, AuthRole, AuthRole.id, (binding.role_id for binding in self.bindings.values()))
        role_meta = indexed(db, AuthRoleMetadata, AuthRoleMetadata.role_id, roles)
        permissions = defaultdict(list)
        for group in chunks(roles):
            for role_id, permission, meta in db.execute(select(AuthRolePermission.role_id, AuthPermission, AuthPermissionMetadata)
                    .join(AuthPermission, AuthRolePermission.permission_id == AuthPermission.id)
                    .outerjoin(AuthPermissionMetadata, AuthPermissionMetadata.permission_id == AuthPermission.id)
                    .where(AuthRolePermission.role_id.in_(group)).order_by(AuthPermission.code)):
                permissions[role_id].append((permission, meta))
        self.definitions = {role_id: role_definition_from_rows(role, role_meta.get(role_id), permissions[role_id])
                            for role_id, role in roles.items()}

    def lookup(self, model, records, identifier):
        # Legacy stored scalar or composite-shaped IDs still use the same
        # SQLAlchemy lookup, including the database's own coercion rules.
        if identifier is None or isinstance(identifier, str):
            return records.get(identifier)
        return self.db.get(model, identifier)

    def upgrade_bindings(self, source_id):
        if isinstance(source_id, str):
            return self.upgrades[source_id]
        return self.db.scalars(select(AuthRoleBindingMetadata).where(
            AuthRoleBindingMetadata.assignment_id == source_id, AuthRoleBindingMetadata.state == "active"))

    def definition(self, role_id):
        if role_id not in self.definitions:
            fail("UNKNOWN_ROLE", "权限包不存在，请刷新后选择", 422)
        return self.definitions[role_id]


class Projection:
    def __init__(self, db, actor, now, *, user_ids=None, open_only=False):
        self.db, self.actor, self.now = db, actor, now
        self.user_ids = user_ids
        self.open_only = open_only
        self._people = None
        self._scopes = None

    def for_users(self, statement, column):
        return statement if self.user_ids is None else statement.where(column.in_(self.user_ids))

    @property
    def people(self):
        if self._people is None:
            f, d, title, org = identity_columns(include_org=True)
            self._people = {u.id: (u, p, o or factory or "", dept or "", t or "") for u, p, factory, dept, t, o in
                self.db.execute(self.for_users(select(AuthUser, EmployeeProfile, f, d, title, org).outerjoin(EmployeeProfile), AuthUser.id).options(
                    load_only(AuthUser.id, AuthUser.username, AuthUser.display_name, AuthUser.status),
                    load_only(EmployeeProfile.user_id, EmployeeProfile.identity_mode, EmployeeProfile.employment_epoch, EmployeeProfile.employment_status)))}
        return self._people

    @property
    def scopes(self):
        if self._scopes is None:
            self._scopes = system.target_users_scopes(self.db, list(self.people))
        return self._scopes

    def allowed(self, uid, codes):
        required = self.scopes.get(uid, set())
        return all(can(self.actor, code, f, d) for f, d in complete_scopes(required or {("*", "*")}) for code in codes)

    def task(self, kind, row, uid, org, dept, proposed, raw, state, actions, blocked, created, revision):
        person = self.people.get(uid)
        u = person[0] if person else None
        detail = {"record_actor_id": getattr(row, "reviewer_user_id", None) or getattr(row, "decision_by_user_id", None) or "",
                  "record_reason": getattr(row, "review_comment", None) or getattr(row, "decision_comment", None) or getattr(row, "reason", "")}
        if kind == "position":
            from app.services.position_reviews import review_out
            review = review_out(row)
            detail["record_before"] = (review.get("base_official") or {}).get("position", "")
            detail["record_after"] = (review.get("confirmed_profile") or {}).get("position", "")
            detail["record_decision_at"] = row.decision_at if raw in {"returned", "applied"} else ""
            detail["record_receipt_id"] = row.receipt_command_id if detail["record_decision_at"] else ""
            if not detail["record_decision_at"]:
                detail["record_actor_id"] = ""
                detail["record_reason"] = ""
        elif kind == "registration":
            detail["record_decision_at"] = local_stamp(row.reviewed_at)
        elif kind == "password-reset":
            decision = row.rejected_at if raw == "rejected" else row.last_issued_at or row.approved_at
            detail["record_decision_at"] = local_stamp(decision)
            detail["record_completed_at"] = local_stamp(row.completed_at)
        else:
            detail["record_decision_at"] = row.decided_at
            if raw == "cancelled" and row.effective_at and row.updated_at != row.decided_at:
                # Older cancellations of scheduled changes left the original
                # approver and approval time in place.
                detail["record_decision_at"] = ""
                detail["record_actor_id"] = ""
        return {**detail, "key": f"{kind}:{row.id}", "kind": kind, "source_id": row.id, "source_revision": str(revision),
            "subject": {"user_id": uid or "", "display_name": u.display_name if u else getattr(row, "display_name", "未匹配账号"),
                        "username": u.username if u else getattr(row, "username", "")},
            "org_unit_id": org, "department": dept, "current_position": person[4] if person else "", "proposed_position": proposed,
            "raw_status": raw, "state": state, "created_at": created, "available_actions": actions, "blocked_reasons": blocked}

    def position(self, registration=False):
        position_reviews.require_schema(self.db)
        codes = ("system:user_manage", "system:access_manage")
        provisional = positions.provisional_registration_users(self.db, self.user_ids) if registration else set()
        extras = additional_source_scopes(self.db, self.user_ids) if registration else {}
        model = AuthRegistrationRequest if registration else PositionReview
        query = self.for_users(select(model), model.user_id)
        if self.open_only:
            query = query.where(model.status.in_(("pending", "returned")))
        rows = self.db.scalars(query)
        output = []
        for row in rows:
            declared = positions.declaration(row)
            org, dept = declared["org_unit_id"], declared["department_code"]
            provisional_visible = registration and row.status == "pending" and row.user_id in provisional and all(
                positions.allowed_scope(self.actor, f, d) for f, d in complete_scopes(extras.get(row.user_id, set())))
            if not (provisional_visible or self.allowed(row.user_id, codes)) or not positions.allowed_scope(self.actor, org, dept):
                continue
            u, profile, *_ = self.people[row.user_id]
            blocked = []
            if not position_reviews.writes_enabled(): blocked.append("当前仅可查看，岗位更新暂不可提交")
            if not registration and (not profile or profile.identity_mode != "v2"):
                blocked.append("需先核实历史授权来源")
            if not registration and profile and (profile.employment_epoch != row.employment_epoch or profile.employment_status == "left"):
                blocked.append("任职周期已变化，此申请不再适用")
            if u.status != ("pending" if registration else "active"): blocked.append("账号当前不可办理")
            pending = row.status == "pending"
            actions = ["preview", "commit", "reject" if registration else "return"] if pending and not blocked else []
            output.append(self.task("registration" if registration else "position", row, row.user_id, org, dept, declared["position"],
                row.status, ("blocked" if blocked else "actionable") if pending else "waiting_employee" if row.status == "returned" else "closed", actions, blocked if pending else [],
                local_stamp(row.created_at) if registration else row.created_at, positions.revision(row)))
        return output

    def password(self):
        output = []
        query = self.for_users(select(AuthPasswordResetRequest), AuthPasswordResetRequest.user_id)
        if self.open_only:
            query = query.where(AuthPasswordResetRequest.status.in_(("pending", "approved", "expired")))
        for row in self.db.scalars(query):
            if not system.can_access_password_reset_request(self.db, self.actor, row,
                    target_scopes=self.scopes.get(row.user_id, set())):
                continue
            person = self.people.get(row.user_id)
            raw, state, actions, blocked = system.password_reset_state(row, person[0] if person else None, self.now, self.actor)
            output.append(self.task("password-reset", row, row.user_id, row.factory_id, row.department, "密码找回", row.status, state, actions,
                blocked, local_stamp(row.submitted_at or row.created_at), f"{row.status}:{row.issue_count}:{row.updated_at}"))
        return output

    def changes(self, *, change_ids=None):
        output = []
        orgs = {o.id: o.legacy_factory_id or o.id for o in self.db.scalars(select(IamOrgUnit))}
        query = select(AuthAccessRequest).where(AuthAccessRequest.request_type.like("identity:%"))
        if self.open_only:
            query = query.where(AuthAccessRequest.lifecycle_state.in_(("draft", "pending_approval", "scheduled")))
        query = self.for_users(query, AuthAccessRequest.target_user_id)
        if not is_group_manager(self.actor):
            query = query.where(AuthAccessRequest.requester_user_id == self.actor.id)
        records = self.db.scalars(query) if change_ids is None else (
            row for group in chunks(change_ids) for row in self.db.scalars(query.where(AuthAccessRequest.id.in_(group))))
        candidates = [(row, json.loads(row.payload_json)) for row in records
                      if self.allowed(row.target_user_id, ("system:user_manage",))]
        if not candidates:
            return output
        inputs = ChangeInputs(self.db, candidates)
        position_read = positions.PositionScopeInputs(self.db, self.actor, {r.user_id for r in inputs.reviews.values()}, self.now) if inputs.reviews else None

        @cache
        def delegations():
            return list(self.db.scalars(select(IamDelegation).where(
                IamDelegation.user_id == self.actor.id, IamDelegation.status == "active")))

        for row, payload in candidates:
            spec = payload.get("new_assignment") or {}
            required = set()
            authority_scopes = {(o, orgs.get(o, o), d) for o, d in self.scopes.get(row.target_user_id, set())}
            roles = []
            invalid_reference = False
            def include_binding(binding, meta, upgrade=False, *, legacy_lookup=False):
                if not binding or binding.user_id != row.target_user_id:
                    return False
                required.add((binding.factory_id or "*", binding.department or "*"))
                definition = role_definition(self.db, binding.role_id) if legacy_lookup else inputs.definition(binding.role_id)
                fixed = None
                if meta and meta.role_version_id:
                    fixed = (self.db.get(IamRoleVersion, meta.role_version_id) if legacy_lookup
                             else inputs.versions.get(meta.role_version_id))
                definitions = [json.loads(fixed.definition_json) if fixed else definition]
                if upgrade: definitions.append(definition)
                for value in definitions:
                    factories = json.loads(meta.scope_ceiling_json) if meta and meta.scope_ceiling_json is not None else (
                        ["*"] if value["scope_mode"] == "cross_factory_operate" else [binding.factory_id])
                    required.update((f or "*", binding.department or "*") for f in factories)
                    authority_scopes.update((f, f, binding.department or "*") for f in factories)
                if row.request_type == "identity:confirm_identity":
                    # Retain the read boundary for historical/in-flight confirmation requests.
                    proposed = ["*"] if definition["scope_mode"] == "cross_factory_operate" else [binding.factory_id]
                    required.update((f or "*", binding.department or "*") for f in proposed)
                    authority_scopes.update((f, f, binding.department or "*") for f in proposed)
                if upgrade:
                    roles.append({"role_id": binding.role_id, "factories": factories})
                return True
            source_id = payload.get("source_assignment_id")
            if source_id:
                assignment = inputs.lookup(EmployeeAssignment, inputs.assignments, source_id)
                if not assignment or assignment.user_id != row.target_user_id: continue
                required.add((orgs.get(assignment.org_unit_id, assignment.org_unit_id), assignment.department_code))
                authority_scopes.add((assignment.org_unit_id, orgs.get(assignment.org_unit_id, assignment.org_unit_id), assignment.department_code))
                if row.request_type == "identity:adjust_packages":
                    delta = payload.get("package_delta") or {}
                    spec = {"org_unit_id": assignment.org_unit_id, "department_code": assignment.department_code,
                            "role_bindings": delta.get("add_packages", [])}
                    link = payload.get("position_review")
                    if link:
                        review = inputs.reviews.get(link["item_key"].split(":", 1)[1])
                        if not review or review.user_id != row.target_user_id: continue
                        try:
                            positions.ensure_item_scope(self.db, self.actor, review, read=position_read)
                        except HTTPException:
                            continue
                        official = link["confirmed_profile"]
                        spec.update(org_unit_id=official["org_unit_id"], department_code=official["department_code"],
                                    official_position_title=official["position"])
                    recorded_scopes = json.loads(row.result_json or "{}").get("reviewed_scopes", [])
                    for organization, factory, department in recorded_scopes:
                        required.add((factory or organization, department))
                        authority_scopes.add((organization, factory, department))
                    touched = delta.get("remove_binding_ids", []) + delta.get("upgrade_binding_ids", [])
                    for binding_id in ([] if recorded_scopes and row.lifecycle_state == "applied" else touched):
                        meta = inputs.lookup(AuthRoleBindingMetadata, inputs.metadata, binding_id)
                        if not meta or meta.assignment_id != assignment.id or not include_binding(
                                inputs.lookup(AuthUserRole, inputs.bindings, binding_id), meta, True,
                                legacy_lookup=not isinstance(binding_id, str)):
                            invalid_reference = True
                if row.request_type == "identity:upgrade_packages":
                    effective = instant(row.effective_at) if row.effective_at else self.now
                    for meta in inputs.upgrade_bindings(source_id):
                        if meta.valid_until and instant(meta.valid_until) <= effective: continue
                        legacy_lookup = not isinstance(source_id, str)
                        binding = (self.db.get(AuthUserRole, meta.user_role_id) if legacy_lookup
                                   else inputs.bindings.get(meta.user_role_id))
                        if not include_binding(binding, meta, True, legacy_lookup=legacy_lookup):
                            invalid_reference = True
            decisions = {v["binding_id"] for v in payload.get("binding_dispositions", [])}
            if row.request_type == "identity:confirm_identity" or decisions:
                found = set()
                for binding in inputs.by_user[row.target_user_id]:
                    meta = inputs.metadata.get(binding.id)
                    if binding.id in decisions or row.request_type == "identity:confirm_identity" and (not meta or meta.state == "active"):
                        include_binding(binding, meta); found.add(binding.id)
                if decisions - found: invalid_reference = True
            if invalid_reference: continue
            for decision in payload.get("exception_decisions", []):
                override = inputs.lookup(AuthUserPermissionOverride, inputs.overrides, decision.get("override_id"))
                if override and override.user_id == row.target_user_id:
                    required.add((override.factory_id, override.department))
                    authority_scopes.add((override.factory_id, override.factory_id, override.department))
            if spec:
                if spec["org_unit_id"] not in orgs: continue
                required.add((orgs[spec["org_unit_id"]], spec["department_code"]))
                authority_scopes.add((spec["org_unit_id"], orgs[spec["org_unit_id"]], spec["department_code"]))
                for binding in spec.get("role_bindings", []):
                    scope = binding.get("factory_scope") or {"kind": "home"}
                    factories = list(FACTORIES) if scope["kind"] == "all_current" else scope.get("factory_ids", []) if scope["kind"] == "selected" else [orgs[spec["org_unit_id"]]]
                    required.update((f, binding["department"]) for f in factories)
                    authority_scopes.update((f, f, binding["department"]) for f in factories)
                    roles.append({"role_id": binding["role_id"], "factories": factories})
            # Payload destinations are part of read visibility too, independently
            # of the target's current identity. Never run prepare/snapshot_role.
            required = complete_scopes(required)
            if any(not can(self.actor, "system:user_manage", f, d) for f, d in required): continue
            authority_scopes.update((f, f, d) for f, d in required)
            raw = row.lifecycle_state
            if raw == "scheduled" and row.effective_at and instant(row.effective_at) <= self.now: raw = "applied"
            writes = settings.authz_mode == "enforce" and settings.authz_writes_enabled and settings.iam_identity_writes_enabled
            if row.request_type == "identity:adjust_packages" or row.id.startswith("studio-confirm-"):
                writes = writes and settings.iam_access_studio_writes_enabled and self.actor.id not in {row.requester_user_id, row.target_user_id}
            authority = True
            try: ensure_change_authority(self.db, self.actor, row.target_user_id, authority_scopes, roles, load_delegations=delegations)
            except HTTPException: authority = False
            # A user's draft can still be previewed and submitted for approval.
            editable = writes and (raw == "draft" and row.requester_user_id == self.actor.id or authority)
            actions = ["preview"] if editable and raw in {"draft", "pending_approval"} else []
            state = "scheduled" if raw == "scheduled" else ("actionable" if actions else "blocked") if raw in {"draft", "pending_approval"} else "closed"
            person = self.people.get(row.target_user_id)
            output.append(self.task("identity-change", row, row.target_user_id, spec.get("org_unit_id") or (person[2] if person else ""),
                spec.get("department_code") or (person[3] if person else ""), spec.get("official_position_title") or payload.get("official_position_title") or "高级任职变更",
                row.lifecycle_state, state, actions, ["需由有权管理员核对"] if state == "blocked" else [], row.created_at, row.revision))
        return output


def source_matches(kind, source):
    return not kind or source == kind or kind == "position-registration" and source in {"position", "registration"}


def read_sources(projection, kind=""):
    actor = projection.actor
    coverage, items = [], []
    readers = {"position": projection.position, "registration": lambda: projection.position(True),
               "password-reset": projection.password, "identity-change": projection.changes}
    for source, reader in readers.items():
        readable = "system:user_manage" in actor.permissions and (
            source not in {"position", "registration"} or "system:access_manage" in actor.permissions)
        if not readable:
            coverage.append({"kind": source, "readable": False, "state": "not_authorized"})
            continue
        if source_matches(kind, source):
            try:
                with projection.db.no_autoflush:
                    items.extend(reader())
            except Exception:
                projection.db.rollback()
                coverage.append({"kind": source, "readable": True, "state": "unavailable", "message": "此来源暂不可用，请重试"})
                log.exception("IAM workspace source unavailable: %s", source)
                continue
        coverage.append({"kind": source, "readable": True, "state": "ready"})
    return items, coverage


def filtered_union(items, q, target_user_id, from_at, to_at):
    branches = []
    models = {"position": PositionReview, "registration": AuthRegistrationRequest,
              "password-reset": AuthPasswordResetRequest, "identity-change": AuthAccessRequest}
    from app.services.work_center.service import Epoch
    for source, model in models.items():
        ids = [r["source_id"] for r in items if r["kind"] == source]
        if not ids: continue
        uid = model.target_user_id if source == "identity-change" else model.user_id
        created = model.submitted_at if source == "password-reset" else model.created_at
        name = func.coalesce(AuthUser.display_name, model.display_name) if source == "password-reset" else AuthUser.display_name
        username = func.coalesce(AuthUser.username, model.username) if source == "password-reset" else AuthUser.username
        branch = select(literal(source).label("kind"), model.id.label("id"), Epoch(created).label("created"))\
            .select_from(model).outerjoin(AuthUser, AuthUser.id == uid).where(model.id.in_(ids))
        if q.strip(): branch = branch.where(or_(name.contains(q.strip(), autoescape=True), username.contains(q.strip(), autoescape=True)))
        if target_user_id: branch = branch.where(uid == target_user_id)
        if from_at: branch = branch.where(Epoch(created) >= instant(from_at).timestamp())
        if to_at: branch = branch.where(Epoch(created) <= instant(to_at).timestamp())
        branches.append(branch)
    return union_all(*branches).subquery() if branches else None


def attach_receipts(db, items):
    # Only expose a command number linked to the visible task and its recorded
    # outcome. Reading a full receipt still requires the original operator.
    data = (type_coerce(IamMutationReceipt.result_json, JSON) if db.get_bind().dialect.name == "sqlite"
            else cast(IamMutationReceipt.result_json, JSON))
    for source, operations, id_field, state_field in (
            ("registration", ["position_workbench"], "item_key", "source_status"),
            ("identity-change", ["identity_commit", "identity_approve"], "id", "state"),
            ("identity-change", ["access_studio"], "change_id", "decision")):
        visible = {item["key"] if source == "registration" else item["source_id"]: item
                   for item in items if item["kind"] == source}
        if not visible:
            continue
        identifier = data[id_field].as_string()
        query = select(identifier, data[state_field].as_string(), IamMutationReceipt.idempotency_key).where(
            IamMutationReceipt.operation.in_(operations), identifier.in_(visible)).order_by(IamMutationReceipt.created_at)
        for key, status, command in db.execute(query):
            if visible[key]["raw_status"] == status:
                visible[key]["record_receipt_id"] = command


def tasks(db, actor, *, page=1, page_size=30, q="", kind="", state="open", org_unit_id="",
          target_user_id="", from_at="", to_at="", include_bucket_counts=False, sort="oldest"):
    if not ({"system:user_manage", "system:access_manage"} & actor.permissions):
        fail("FORBIDDEN", "无权查看办理工作区", 403)
    now = utc_now()
    projection = Projection(db, actor, now, user_ids=[target_user_id] if target_user_id else None)
    items, coverage = read_sources(projection, "" if include_bucket_counts else kind)
    partial = any(c["state"] == "unavailable" and source_matches(kind, c["kind"]) for c in coverage)
    org_items = [r for r in items if not org_unit_id or r["org_unit_id"] == org_unit_id]
    eligible = {r["key"]: r for r in org_items if source_matches(kind, r["kind"]) and (
        not state or state == "open" and r["state"] != "closed" or r["state"] == state)}
    union = filtered_union(eligible.values(), q, target_user_id, from_at, to_at)
    total, actionable, result = 0, 0, []
    if union is not None:
        total = db.scalar(select(func.count()).select_from(union))
        actionable_ids = [r["key"] for r in eligible.values() if r["state"] == "actionable"]
        actionable = db.scalar(select(func.count()).select_from(union).where((union.c.kind + ":" + union.c.id).in_(actionable_ids)))
        offset = (page - 1) * page_size
        if sort == "activity":
            # These scoped projections are already in memory. Normalize each source's
            # clock at its adapter before ordering across legacy local and UTC times.
            keys = db.execute(select(union.c.kind, union.c.id))
            visible = [eligible[f"{kind}:{source_id}"] for kind, source_id in keys]
            def activity(item):
                when = item.get("record_completed_at") or item.get("record_decision_at") or item["created_at"]
                timestamp = parse_business_timestamp(when)
                return (timestamp.timestamp() if timestamp else 0, item["key"])
            result = sorted(visible, key=activity, reverse=True)[offset:offset + page_size]
            attach_receipts(db, result)
        else:
            order = (union.c.created.desc(), union.c.id.desc(), union.c.kind.desc()) if sort == "newest" else (union.c.created, union.c.id, union.c.kind)
            keys = db.execute(select(union).order_by(*order).offset(offset).limit(page_size)).mappings()
            result = [eligible[f"{r['kind']}:{r['id']}"] for r in keys]
    response = {"items": result, "page": page, "page_size": page_size,
        "visible_total": None if partial else total, "actionable_total": None if partial else actionable,
        "count_scope": "current_normalized_filter", "coverage": coverage, "partial": partial, "server_now": stamp(now)}
    if include_bucket_counts:
        buckets = {c["kind"]: 0 if c["state"] == "ready" else None for c in coverage}
        opened = filtered_union([r for r in org_items if r["state"] != "closed"], q, target_user_id, from_at, to_at)
        if opened is not None:
            buckets.update(db.execute(select(opened.c.kind, func.count()).group_by(opened.c.kind)).all())
        response["bucket_counts"] = buckets
    return response
