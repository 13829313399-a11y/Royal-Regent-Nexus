"""One internal-member rule for roster, profiles and private collaboration.

Legacy empty-permission employees remain compatible. Supplier-only accounts are
excluded unless a current formal internal assignment establishes membership.
Bulk roster evaluation reuses IAM source and decision functions with preloaded
provenance; its SQL count does not grow with the number of employees.
"""
from collections import defaultdict
from sqlalchemy import select
from fastapi import HTTPException
from app.models.auth import (AuthUser, EmployeeProfile, AuthPermission, AuthPermissionMetadata,
    AuthRole, AuthRoleMetadata, AuthRolePermission, AuthUserRole, AuthRoleBindingMetadata,
    AuthUserPermissionOverride)
from app.models.identity import EmployeeAssignment, IamOrgUnit, IamOrgDepartment, IamRoleVersion
from app.services.auth import (AuthContext, AuthGrantContext, AuthOverrideContext,
    authorization_decision, time_window_is_active, ALLOWED_FACTORY_IDS,
    SYSTEM_POSITION_CROSS_FACTORY_READ_PERMISSION_CODES)
from app.services.identity_resolver import assignment_active, utc_now
from app.services.identity_sources import source_is_active, binding_grants
from app.services.system_positions import get_system_position
from app.services.iam_scope import default_permission_access_kind
from app.services.permission_codes import is_retired_permission


def external_only(permissions, overrides=(), *, at=None) -> bool:
    """External material grants never establish employment or membership.

    Concrete-department legacy asset-only employees remain compatible; the
    global asset exception is specifically an external supplier authority.
    """
    external_assets = {"carton_asset:read", "carton_asset:manage"}
    external_source = any(code.startswith("carton_supplier:") for code in permissions) or any(
        item.permission_code in external_assets and item.effect == "allow"
        and item.factory_id == item.department == "*"
        and time_window_is_active(item.valid_from, item.valid_until, at) for item in overrides)
    return external_source and all(code.startswith("carton_supplier:") or code in external_assets
                                   for code in permissions)


def is_internal(context: AuthContext) -> bool:
    identity = context.identity or {}
    if not context.account_available or identity.get("employment_status") == "left":
        return False
    formal = any(a.get("org_unit_id") and a["org_unit_id"] != "group" for a in identity.get("active_assignments_summary", []))
    supplier_only = external_only(context.permissions, context.overrides)
    if supplier_only and not formal:
        return False
    if identity.get("identity_mode") == "v2" and not formal and not context.permissions:
        return False
    return True


def require_internal(context: AuthContext):
    if not is_internal(context):
        raise HTTPException(403, {"code": "COLLABORATION_INELIGIBLE", "message": "当前身份不可使用内部成员协作"})
    return context


class _Sources:
    """Only the get protocol needed by the existing IAM source functions."""
    def __init__(self, rows):
        self.rows = rows

    def get(self, model, key):
        return self.rows[model].get(key)


def eligible_member_ids(db, *, at=None, user_ids=None) -> list[str]:
    query = select(AuthUser.id, AuthUser.status, EmployeeProfile).outerjoin(
        EmployeeProfile, EmployeeProfile.user_id == AuthUser.id)
    if user_ids is not None:
        query = query.where(AuthUser.id.in_(user_ids))
    accounts = {uid: (status, profile) for uid, status, profile in db.execute(query)}
    return list(eligible_assignments(db, accounts, at=at))


def eligible_assignments(db, accounts, *, at=None):
    """Return active assignments of eligible accounts in this batch, including legacy staff."""
    if not accounts:
        return {}
    at = at or utc_now()
    profiles = {uid: profile for uid, (_, profile) in accounts.items()}
    orgs, departments, assignments, versions = {}, {}, {}, {}
    formal = set()
    current = defaultdict(list)
    assignment_rows = select(EmployeeAssignment, IamOrgUnit, IamOrgDepartment).select_from(
        EmployeeAssignment).join(IamOrgUnit, IamOrgUnit.id == EmployeeAssignment.org_unit_id).outerjoin(
        IamOrgDepartment, (IamOrgDepartment.org_unit_id == EmployeeAssignment.org_unit_id) &
        (IamOrgDepartment.department_code == EmployeeAssignment.department_code)
    ).where(EmployeeAssignment.user_id.in_(accounts)).order_by(EmployeeAssignment.valid_from, EmployeeAssignment.id)
    for assignment, org, dept in db.execute(assignment_rows):
        assignments[assignment.id] = assignment
        orgs[org.id] = org
        if dept:
            departments[(dept.org_unit_id, dept.department_code)] = dept
        profile = profiles[assignment.user_id]
        if profile and dept and org.status == dept.status == "active" and assignment_active(assignment, profile, at):
            current[assignment.user_id].append((assignment, org))
            if org.kind in {"factory", "functional_unit"}:
                formal.add(assignment.user_id)
    source_db = _Sources({EmployeeAssignment: assignments, IamOrgUnit: orgs,
                          IamOrgDepartment: departments, IamRoleVersion: versions})

    catalog = db.execute(select(AuthPermission, AuthPermissionMetadata).outerjoin(
        AuthPermissionMetadata, AuthPermissionMetadata.permission_id == AuthPermission.id))
    permissions, read_codes = {}, set()
    for permission, metadata in catalog:
        if is_retired_permission(permission.code) or (metadata and metadata.status != "active"):
            continue
        permissions[permission.id] = permission
        if (metadata.access_kind if metadata else default_permission_access_kind(permission.code)) == "read":
            read_codes.add(permission.code)
    active_codes = frozenset(p.code for p in permissions.values())

    bindings = {}
    binding_meta, role_meta, roles = {}, {}, {}
    role_codes, role_read = defaultdict(set), defaultdict(set)
    binding_rows = select(AuthUserRole, AuthRoleBindingMetadata, AuthRole, AuthRoleMetadata,
                          IamRoleVersion, AuthRolePermission.permission_id).select_from(AuthUserRole).outerjoin(
        AuthRoleBindingMetadata, AuthRoleBindingMetadata.user_role_id == AuthUserRole.id).outerjoin(
        AuthRole, AuthRole.id == AuthUserRole.role_id).outerjoin(
        AuthRoleMetadata, AuthRoleMetadata.role_id == AuthUserRole.role_id).outerjoin(
        IamRoleVersion, IamRoleVersion.id == AuthRoleBindingMetadata.role_version_id).outerjoin(
        AuthRolePermission, AuthRolePermission.role_id == AuthUserRole.role_id
    ).where(AuthUserRole.user_id.in_(accounts))
    for binding, meta, role, role_info, version, permission_id in db.execute(binding_rows):
        bindings[binding.id] = binding
        if meta:
            binding_meta[binding.id] = meta
        if role:
            roles[role.id] = role
        if role_info:
            role_meta[role_info.role_id] = role_info
        if version:
            versions[version.id] = version
        permission = permissions.get(permission_id)
        if permission:
            role_codes[binding.role_id].add(permission.code)
            if permission.code in read_codes:
                role_read[binding.role_id].add(permission.code)

    grants = defaultdict(list)
    for b in bindings.values():
        meta, profile = binding_meta.get(b.id), profiles.get(b.user_id)
        if not source_is_active(source_db, meta, profile, at):
            continue
        if meta and (meta.state != "active" or not time_window_is_active(meta.valid_from, meta.valid_until, at)):
            continue
        role = roles.get(b.role_id)
        fixed = get_system_position(b.role_id) is not None
        scope = role_meta[b.role_id].scope_mode if fixed and b.role_id in role_meta else "own_factory"
        grant = AuthGrantContext(role_id=b.role_id, role_name=role.name if role else b.role_id,
            factory_id=b.factory_id, department=b.department, permissions=frozenset(role_codes[b.role_id]),
            data_scope="all" if b.factory_id == "*" or scope != "own_factory" else "factory" if fixed else "department",
            scope_mode=scope, read_permissions=frozenset(role_read[b.role_id]), unrestricted_department=fixed,
            binding_id=b.id, role_code=role.code if role else b.role_id,
            valid_from=meta.valid_from if meta else "", valid_until=meta.valid_until if meta else "")
        grants[b.user_id].extend(binding_grants(source_db, [grant], binding_meta, active_codes))
    overrides = defaultdict(list)
    for o in db.scalars(select(AuthUserPermissionOverride).where(
            AuthUserPermissionOverride.user_id.in_(accounts), AuthUserPermissionOverride.status == "active")):
        p = permissions.get(o.permission_id)
        if p and p.code in active_codes and source_is_active(source_db, o, profiles.get(o.user_id), at) and time_window_is_active(o.valid_from, o.valid_until, at):
            overrides[o.user_id].append(AuthOverrideContext(id=o.id, permission_code=p.code, effect=o.effect,
                factory_id=o.factory_id, department=o.department, valid_from=o.valid_from, valid_until=o.valid_until, source_type=o.source_type))
    result = {}
    for uid, (status, p) in accounts.items():
        if status != "active" or (p and p.employment_status == "left"):
            continue
        if uid in formal:
            result[uid] = current[uid]
            continue
        gs, os = tuple(grants[uid]), tuple(overrides[uid])
        ctx = AuthContext(id=uid, username="", display_name="", roles=(), role_codes=(), permissions=frozenset(),
            factory_scopes=(), department_scopes=(), grants=gs, overrides=os,
            active_permission_codes=active_codes, permission_catalog_loaded=True,
            identity={"identity_mode": p.identity_mode if p else "legacy"})
        scopes = {(g.factory_id, g.department) for g in gs} | {(o.factory_id, o.department) for o in os}
        if any(g.role_code == "admin" and g.factory_id == "*" and g.department in {"*", "system"} for g in gs):
            scopes.add(("*", "*"))
        allowed = {code for code in active_codes if any(authorization_decision(ctx, code, f, d, at=at)[0] for f, d in scopes)}
        cross_codes = {code for g in gs if g.unrestricted_department for code in g.permissions
                       if g.scope_mode != "own_factory" or code in SYSTEM_POSITION_CROSS_FACTORY_READ_PERMISSION_CODES}
        allowed.update(code for code in cross_codes - allowed if any(authorization_decision(ctx, code, f, "*", at=at)[0] for f in ALLOWED_FACTORY_IDS))
        if external_only(allowed, os, at=at):
            continue
        if p and p.identity_mode == "v2" and not allowed:
            continue
        result[uid] = current[uid]
    return result
