"""Regression contracts for carton optional vs mandatory reason boundaries."""
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.carton_procurement import (
    CartonHistoryOrderBulkDeleteRequest,
    CartonOrderBulkCancelRequest,
    CartonOrderBulkDeleteRequest,
)
from app.schemas.carton_supplier_settlement import ReturnDateCorrection, ReturnDateUpdate
from app.schemas.carton_unified_orders import BatchAction
from app.services.carton_procurement import bulk_delete_history_orders, bulk_delete_orders


@pytest.mark.parametrize("schema_cls", [CartonOrderBulkDeleteRequest, CartonHistoryOrderBulkDeleteRequest])
@pytest.mark.parametrize("payload_extra", [{}, {"reason": ""}, {"reason": "   "}, {"reason": "太短"}])
def test_bulk_delete_requests_always_reject_missing_or_short_reason(schema_cls, payload_extra):
    body = {
        "factory_id": "huaxing",
        "items": [{"order_no": "CT-20261127-001", "expected_revision": 1}],
        **payload_extra,
    }
    with pytest.raises(ValidationError):
        schema_cls.model_validate(body)


@pytest.mark.parametrize("service", [bulk_delete_orders, bulk_delete_history_orders])
@pytest.mark.parametrize("payload_extra", [{}, {"reason": ""}, {"reason": "   "}])
def test_bulk_delete_services_defend_against_missing_or_blank_reason(service, payload_extra):
    fake_payload = SimpleNamespace(factory_id="huaxing", items=[], **payload_extra)
    with pytest.raises(HTTPException) as exc:
        service(None, fake_payload, SimpleNamespace(id="u1"))
    assert exc.value.status_code == 422


def test_bulk_cancel_and_return_date_schemas_allow_omitted_or_blank_reason():
    cancel = CartonOrderBulkCancelRequest.model_validate({
        "factory_id": "huaxing",
        "items": [{"order_no": "CT-20261127-001", "expected_revision": 1}],
    })
    assert cancel.reason == ""

    unified_cancel = BatchAction.model_validate({
        "factory_id": "huaxing",
        "request_id": "1" * 16,
        "action": "CANCEL",
        "items": [{"kind": "PURCHASE", "id": "CT-001", "expected_revision": 1}],
    })
    assert unified_cancel.reason == ""

    with pytest.raises(ValidationError):
        BatchAction.model_validate({
            "factory_id": "huaxing",
            "request_id": "1" * 16,
            "action": "DELETE",
            "items": [{"kind": "PURCHASE", "id": "CT-001", "expected_revision": 1}],
        })

    verify = ReturnDateUpdate.model_validate({
        "factory_id": "huaxing",
        "expected_posting_date": "2026-10-10",
        "expected_date_basis": "RETURN_POSTING",
        "return_date": "2026-10-08",
    })
    assert verify.reason == ""

    correct = ReturnDateCorrection.model_validate({
        "factory_id": "huaxing",
        "request_id": "1" * 16,
        "expected_evidence_revision": 1,
        "expected_evidence_fingerprint": "a" * 64,
        "return_date": "2026-10-08",
        "reason": "",
    })
    assert correct.reason == ""
