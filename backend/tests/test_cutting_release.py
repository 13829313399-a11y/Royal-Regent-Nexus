"""Keep the release guard independent of the pilot database and real accounts."""
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from scripts import check_cutting_release as check

BACKEND = Path(__file__).resolve().parents[1]
PROBE = BACKEND / "scripts/check_cutting_release.py"


def candidate(**env):
    return StringIO(json.dumps({"services": {
        "api": {"environment": env},
        "web": {"environment": {"CUTTING_OPS_ENABLED": "true"}},
    }}))


@pytest.mark.parametrize("env", [
    {}, {"CUTTING_OPS_ENABLED": "false"}, {"CUTTING_OPS_ENABLED": None},
    {"CUTTING_OPS_ENABLED": "${CUTTING_OPS_ENABLED}"},
    {"CUTTING_OPS_ENABLED": "true", "CUTTING_PERIOD_ADMIN_ACCEPTANCE": "true"},
    {"CUTTING_OPS_ENABLED": "true", "cutting_ops_enabled": "false"},
])
def test_release_rejects_missing_disabled_or_test_only_api(env):
    with pytest.raises(check.ReleaseError):
        check.plan(candidate(**env), "enabled")


def test_pilot_can_remain_off_elsewhere_and_first_activation_is_verified():
    assert check.plan(candidate(), "disabled") == "disabled"
    assert check.plan(candidate(CUTTING_OPS_ENABLED="true"), "disabled") == "enabled"
    assert check.plan(candidate(CUTTING_OPS_ENABLED="true"), "enabled") == "enabled"


@pytest.mark.parametrize("payload", ["", '{"secret":"private-test"', '{"services":{"api":{}}}',
                                     '{"services":{"api":{"environment":["private-test"]}}}'])
def test_bad_config_fails_closed_without_printing_environment(payload):
    result = subprocess.run([sys.executable, str(PROBE), "plan"], input=payload, text=True, capture_output=True)
    assert result.returncode and not result.stdout and "private-test" not in result.stderr


def test_image_build_dispatches_only_into_memory(tmp_path):
    unrelated = tmp_path / "unrelated.db"
    command = "python -B - smoke < scripts/check_cutting_release.py"
    assert command in (BACKEND.parent / "Dockerfile.backend").read_text(encoding="utf8")
    result = subprocess.run([sys.executable, "-B", "-", "smoke"], cwd=BACKEND,
                            input=PROBE.read_bytes(), capture_output=True, timeout=60,
                            env=dict(os.environ, DATABASE_URL="sqlite:///" + unrelated.as_posix(),
                                     CUTTING_OPS_ENABLED="false"))
    assert result.returncode == 0, result.stderr
    assert not unrelated.exists()


def test_running_api_must_match_plan_before_querying_database(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "cutting_ops_enabled", False)
    check.live("disabled")
    with pytest.raises(check.ReleaseError, match="differs"):
        check.live("enabled")
    monkeypatch.setattr(settings, "cutting_ops_enabled", True)
    monkeypatch.setattr(settings, "cutting_period_admin_acceptance", True)
    with pytest.raises(check.ReleaseError, match="acceptance"):
        check.live("enabled")


def test_live_schema_rejects_missing_ledger_and_cutting_tables(monkeypatch):
    from app.core.config import settings
    from app.models.customer_order_ledger import OrderLedgerLine, OrderLedgerDispatch

    monkeypatch.setattr(settings, "cutting_ops_enabled", True)
    with Session(create_engine("sqlite:///:memory:")) as db:
        for model in (OrderLedgerLine, OrderLedgerDispatch):
            with pytest.raises(check.ReleaseError, match=model.__tablename__):
                check.check_schema(db)
            model.__table__.create(db.connection())
        with pytest.raises(check.ReleaseError, match="schema_ready"):
            check.check_schema(db)
