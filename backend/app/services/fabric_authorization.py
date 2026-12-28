"""Fabric permissions. The shared semi and carton actions keep their own checks."""
from app.services.auth import can, system_position_grant_scope_source, time_window_is_active
from app.services.permission_codes import FABRIC_MONTH_CONTROL, FABRIC_ROLL_APPROVE, FABRIC_STOCK_MANAGE

FACTORY = 'huakang-c'
DEPARTMENT = 'pmc-warehouse'


def allows(actor, *codes):
    return all(can(actor, code, FACTORY, DEPARTMENT) for code in codes)


def can_operate(actor):
    return allows(actor, 'fabric_operations:read', 'fabric_operations:operate')


def can_review(actor):
    return can_operate(actor) and allows(actor, FABRIC_ROLL_APPROVE)


def can_correct(actor):
    return can_review(actor) and allows(actor, 'fabric_operations:correct')


def can_manage(actor):
    return allows(actor, 'fabric_warehouse:read', FABRIC_STOCK_MANAGE)


def can_close_month(actor):
    return allows(actor, 'fabric_operations:read', FABRIC_MONTH_CONTROL)


def can_confirm_settlement(actor):
    # Signing requires a current warehouse appointment, not just an individual permission override.
    if not can_operate(actor) or not can_close_month(actor):
        return False
    for grant in actor.grants:
        if (grant.role_id not in {'position_warehouse_supervisor', 'position_warehouse_manager'}
                or grant.department not in {DEPARTMENT, 'warehouse'}
                or FABRIC_MONTH_CONTROL not in grant.permissions
                or not time_window_is_active(grant.valid_from, grant.valid_until)):
            continue
        scope = system_position_grant_scope_source(grant, FABRIC_MONTH_CONTROL, FACTORY)
        if scope == 'local' or (scope == 'cross_operate' and grant.role_id == 'position_warehouse_manager'):
            return True
    return False
