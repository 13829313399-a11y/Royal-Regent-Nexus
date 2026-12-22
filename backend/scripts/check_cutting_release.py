"""Huakang C release checks. Only smoke writes, always to a new in-memory database."""
import argparse
import json
import os
import sys


class ReleaseError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise ReleaseError(message)


def flag(environment, name):
    # The settings loader is case-insensitive. Conflicting spellings depend on env order.
    matches = [value for key, value in environment.items() if key.upper() == name]
    require(len(matches) <= 1, f"Ambiguous {name} in rendered API environment")
    value = str(matches[0] if matches else "false").lower()
    require(value in {"1", "true", "yes", "on", "y", "t", "0", "false", "no", "off", "n", "f"},
            f"Invalid {name} in rendered API environment")
    return value in {"1", "true", "yes", "on", "y", "t"}


def plan(stream, previous):
    # Never log the rendered Compose model. It includes private runtime values.
    try:
        environment = json.load(stream)["services"]["api"]["environment"]
    except (ValueError, TypeError, KeyError):
        raise ReleaseError("Cannot read rendered Compose API environment") from None
    require(isinstance(environment, dict), "Expected the resolved API environment from compose config --format json")
    enabled = flag(environment, "CUTTING_OPS_ENABLED")
    require(enabled or previous == "disabled",
            "CUTTING_OPS_ENABLED must remain true. Restore the approved API overlay before stopping services.")
    if enabled:
        require(not flag(environment, "CUTTING_PERIOD_ADMIN_ACCEPTANCE"),
                "Disable CUTTING_PERIOD_ADMIN_ACCEPTANCE for production")
    return "enabled" if enabled else "disabled"


def principal(factory, department, *permissions):
    from app.services.auth import AuthContext, AuthGrantContext

    codes = frozenset(permissions)
    grant = AuthGrantContext(role_id="probe", role_name="probe", factory_id=factory,
                             department=department, permissions=codes)
    return AuthContext(id="release-probe", username="probe", display_name="probe", roles=("probe",),
                       role_codes=("probe",), permissions=codes, factory_scopes=(factory,),
                       department_scopes=(department,), grants=(grant,), active_permission_codes=codes)


def sales(factory):
    return principal(factory, "sales-business", "customer_order:read", "customer_order:dispatch")


def check_capabilities(db):
    from app.api import customer_order_ledger as ledger
    from app.services import cutting_ops

    require(cutting_ops.FACTORY == "huakang-c", "Unexpected cutting factory")
    for factory in ("huakang-c", "huakang-d"):
        caps = ledger.capabilities(factory, db=db, current_user=sales(factory))
        require(caps["dispatch"] and caps["cutting_dispatch_enabled"] == (factory == "huakang-c"),
                f"Unexpected order dispatch capabilities for {factory}")
    reader = principal("huakang-c", "sales-business", "customer_order:read")
    require(not ledger.capabilities("huakang-c", db=db, current_user=reader)["cutting_dispatch_enabled"],
            "Read-only sales profile must not dispatch to cutting")


def check_schema(db):
    from sqlalchemy import inspect
    from app.api import cutting_operations
    from app.models.customer_order_ledger import OrderLedgerLine, OrderLedgerDispatch

    inspector = inspect(db.connection())
    for model in (OrderLedgerLine, OrderLedgerDispatch):
        table = model.__table__
        require(inspector.has_table(table.name) and
                set(table.columns.keys()) <= {field["name"] for field in inspector.get_columns(table.name)},
                f"Missing order ledger structure: {table.name}")
    reader = principal("huakang-c", "production", "cutting_ops:read")
    access = cutting_operations.access(db, reader, "huakang-c")
    for key in ("enabled", "schema_ready", "orders_schema_ready", "reporting_schema_ready", "usage_schema_ready",
                "periods_schema_ready", "settlements_schema_ready", "payments_schema_ready"):
        require(access.get(key) is True, f"Cutting readiness failed: {key}")
    check_capabilities(db)


def live(expected):
    from app.core.config import settings

    require(settings.cutting_ops_enabled == (expected == "enabled"), "Running API differs from cutting release plan")
    if not settings.cutting_ops_enabled:
        return
    require(not settings.cutting_period_admin_acceptance, "Unexpected cutting acceptance mode")
    from sqlalchemy import text
    from sqlalchemy.orm import Session
    from app.db import engine

    require(engine.dialect.name == "postgresql", "Live check requires production PostgreSQL")
    with Session(engine, autoflush=False) as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        require(db.scalar(text("SHOW transaction_read_only")) == "on", "Cannot enforce read-only transaction")
        db.execute(text("SET LOCAL statement_timeout = '10s'"))
        check_schema(db)
        db.rollback()


def smoke():
    # Run in a separate build process. No application imports before the isolated settings.
    os.environ.update(DATABASE_URL="sqlite:///:memory:", CUTTING_OPS_ENABLED="true",
                      SEED_DEFAULT_ACCOUNTS="false", CUTTING_PERIOD_ADMIN_ACCEPTANCE="false")
    from fastapi import HTTPException
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from app.api import customer_order_ledger, cutting_operations
    from app.schemas.customer_order_ledger import DispatchIn
    from app.services import customer_order_ledger as ledger, cutting_ops, cutting_orders

    engine = create_engine("sqlite:///:memory:")
    tables = [t for t in ledger.Line.metadata.tables.values() if t.name.startswith("order_ledger_")]
    ledger.Line.metadata.create_all(engine, tables=tables + list(cutting_ops.TABLES) + list(cutting_orders.TABLES))
    with Session(engine) as db:
        check_capabilities(db)
        for factory in ("huakang-c", "huakang-d"):
            db.add(ledger.Line(id=factory, factory_id=factory, customer_code="index", customer_name="INDEX",
                               identity_key="probe", reference_no="probe", product_no="sample", quantity=1,
                               data={"quantity": "1", "requested_ship_date": "2030-01-01"},
                               created_at="2026-01-01", updated_at="2026-01-01"))
        db.commit()
        revision = 1
        for _ in range(2):
            request = DispatchIn(expected_revision=revision, recipients=["cutting"])
            result = customer_order_ledger.dispatch("huakang-c", "huakang-c", request, db, sales("huakang-c"))
            revision = result["revision"]
        try:
            request = DispatchIn(expected_revision=1, recipients=["cutting"])
            customer_order_ledger.dispatch("huakang-d", "huakang-d", request, db, sales("huakang-d"))
        except HTTPException as error:
            require(error.status_code == 422, "Unexpected rejection of Huakang D cutting dispatch")
            db.rollback()
        else:
            raise ReleaseError("Huakang D dispatch reached Huakang C cutting")
        dispatch = db.scalars(select(ledger.Dispatch)).one()
        require(dispatch.factory_id == "huakang-c" and dispatch.received_at, "Expected one automatic receipt")
        reader = principal("huakang-c", "production", "cutting_ops:read")
        order = cutting_operations.read_order("huakang-c", db, reader, "huakang-c")
        require(order["workflow_status"] == "awaiting_bom" and not order["needs_receipt"]
                and order["current"]["version"] == 1, "Unexpected cutting order after repeated dispatch")
        normal = DispatchIn(expected_revision=1, recipients=["pmc", "warehouse", "injection"])
        customer_order_ledger.dispatch("huakang-d", "huakang-d", normal, db, sales("huakang-d"))
        recipients = db.scalars(select(ledger.Dispatch.recipient).where(ledger.Dispatch.factory_id == "huakang-d"))
        require(sorted(recipients) == sorted(normal.recipients), "Huakang D standard dispatch changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("smoke")
    actions.add_parser("current")
    states = ("enabled", "disabled")
    actions.add_parser("plan").add_argument("--previous", choices=states, default="enabled")
    actions.add_parser("live").add_argument("--expected", choices=states, default="enabled")
    args = parser.parse_args()
    if args.action == "plan":
        print(plan(sys.stdin, args.previous))
    elif args.action == "current":
        from app.core.config import settings
        print("enabled" if settings.cutting_ops_enabled else "disabled")
    elif args.action == "live":
        live(args.expected)
        print(f"Cutting release verified: {args.expected}")
    else:
        smoke()
        print("Cutting dispatch, automatic receipt, replay and factory isolation verified")


if __name__ == "__main__":
    try:
        main()
    except ReleaseError as error:
        sys.exit(str(error))
    except Exception as error:
        # Validation/driver exceptions may contain credentials or SQL parameters.
        sys.exit(f"Cutting release check failed ({type(error).__name__})")
