from typing import Annotated, Literal
from pydantic import Field, StringConstraints
from app.services.cutting_schemas import Command, Quantity, Text, Strict
from app.services.cutting_planning_schemas import BusinessDate


class MaterialRequest(Command):
    task_id: Text
    plan_version: Annotated[int, Field(strict=True, ge=1)]
    row: Annotated[int, Field(strict=True, ge=0, le=299)]
    material_id: Text
    material_revision: Annotated[int, Field(strict=True, ge=1)]
    quantity: Quantity
    business_date: BusinessDate
    due_date: BusinessDate | None = None
    mapping_basis: Annotated[str, Field(min_length=4, max_length=500)]


class ReceiptLine(Strict):
    original_id: Text
    quantity: Quantity


class ReceiptCommand(Command):
    business_date: BusinessDate
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ''


class MaterialReceipt(ReceiptCommand, ReceiptLine):
    pass


class BatchReceipt(ReceiptCommand):
    lines: Annotated[list[ReceiptLine], Field(min_length=1, max_length=300)]


def command_model(action, payload):
    if action == 'receive':
        return BatchReceipt if 'lines' in payload else MaterialReceipt
    if action == 'request':
        return MaterialRequest
    return MaterialReuse if action == 'reuse' else MaterialDecision


class MaterialDecision(Command):
    original_id: Text
    business_date: BusinessDate


class RecoverMaterial(Strict):
    action: Literal['request', 'receive', 'void', 'close', 'reuse']
    command: dict


class MaterialReuse(MaterialDecision):
    plan_version: Annotated[int, Field(strict=True, ge=1)]
