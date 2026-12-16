"""Fabric permissions. The shared semi and carton actions keep their own checks."""
from app.services.auth import can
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
