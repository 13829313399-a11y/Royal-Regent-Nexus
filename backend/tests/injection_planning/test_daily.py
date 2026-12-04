from dataclasses import replace
import pytest
from fastapi import HTTPException
from app.services.injection_planning.daily import (
    COLUMNS,
    query_rows,
    save_view,
    private_views,
)
from app.services.injection_planning.daily_facts import effective_quantity
from app.schemas.injection_daily import Query, View
from test_master_data import make


def test_exact_queries_and_personal_view(db, scope):
    for k in ("0008", "10008"):
        make(
            db,
            scope,
            "demand",
            k,
            {"source_identity": k, "order_no": k, "product": "=1+1"},
        )
    assert len(COLUMNS) == 33 and len(set(c[0] for c in COLUMNS)) == 33
    data = query_rows(
        db, scope, Query(search="0008", filters=[{"field": "completed", "op": "empty"}])
    )
    assert data["pagination"]["total"] == 1
    assert data["data"][0]["completed"] is None and data["data"][0]["day_shots"] is None
    assert data["data"][0]["order_no"] == "0008"
    assert (
        query_rows(db, scope, Query(search="0008", exact=False, offset=1, limit=1))[
            "pagination"
        ]["total"]
        == 2
    )
    assert "'=1+1" in query_rows(db, scope, Query(), export=True)
    prod = replace(scope, user=replace(scope.user, grants=(scope.user.grants[1],)))
    assert len(query_rows(db, prod, Query())["columns"]) == 32
    with pytest.raises(HTTPException) as denied:
        query_rows(db, prod, Query(sort="price"))
    assert denied.value.status_code == 403
    v = View(
        name="本厂夜班",
        expected_version=0,
        columns=[{"key": "order_no", "width": 120}],
        query=Query(),
    )
    assert (
        save_view(db, scope, v, lambda s: s)
        == save_view(db, scope, v, lambda s: s)
        == {"version": 1}
    )
    assert private_views(db, scope)[0]["columns"][0]["width"] == 120
    assert private_views(db, replace(scope, user=replace(scope.user, id="other"))) == []


def test_multioutput_rounding_and_unknown():
    d = {"quantities": {"required_sets": {"value": 13, "state": "confirmed"}}}
    assert effective_quantity(
        d, {"outputs": [{"per_shot": 4, "per_set": 3}, {"per_shot": 4, "per_set": 1}]}
    ) == (10, 10)
    assert effective_quantity({}, {}) == (None, None)
