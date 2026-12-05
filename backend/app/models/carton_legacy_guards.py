"""Database-side protection of the frozen legacy carton documents."""
from app.models.carton_special_requests import SpecialContinuation, TABLES, UnifiedDelivery

ACTIVE = ("SUBMITTED", "SENT", "QUOTED", "READY", "PARTIALLY_RECEIVED")
RECEIVABLE = ACTIVE[1:]
ERROR = "Archived carton documents are read only"


def _values(values):
    return ", ".join("'" + value + "'" for value in values)


def _parent(request_id, factory_id, condition):
    return (
        "EXISTS (SELECT 1 FROM carton_special_requests r "
        "JOIN carton_special_continuations c ON c.request_id=r.id AND c.factory_id=r.factory_id "
        f"WHERE r.id={request_id} AND r.factory_id={factory_id} AND ({condition}))"
    )


def _unchanged(dialect, columns):
    op = "IS NOT DISTINCT FROM" if dialect == "postgresql" else "IS"
    return " AND ".join(f"OLD.{column} {op} NEW.{column}" for column in columns)


def _permissions(dialect):
    active = f"r.status IN ({_values(ACTIVE)})"
    receivable = f"r.status IN ({_values(RECEIVABLE)})"
    group = (
        "EXISTS (SELECT 1 FROM carton_special_shipments s "
        "WHERE s.factory_id=NEW.factory_id AND s.supplier_id=NEW.supplier_id "
        "AND s.delivery_note_no=NEW.delivery_note_no AND s.delivery_date=NEW.delivery_date "
        f"AND {_parent('s.request_id', 's.factory_id', active)})"
    )
    header = _unchanged(dialect, ("id", "factory_id", "supplier_id", "request_no", "title", "customer_code",
                                  "customer_name", "purpose", "required_date", "created_by", "created_at", "origin"))
    header_details = _unchanged(dialect, ("kind", "workshop_id", "requester_name"))
    line = _unchanged(dialect, ("id", "request_id", "factory_id", "line_no", "item_no", "packaging_type",
                               "paper_quality", "specification", "dimension_unit", "quantity", "unit",
                               "mark_mode", "mark_attachment_id", "mark_asset_id", "mark_asset_revision"))
    version = (
        "NEW.revision=r.revision AND ("
        f"({active} AND NEW.action IN ('SEND','QUOTE','APPROVE','SHIPPED','RECEIVED','DELIVERY_CLOSED','DELIVERY_DEFERRED')) "
        "OR (r.status='COMPLETED' AND NEW.action='RECEIVED'))"
    )
    shipment = _parent("s.request_id", "s.factory_id", receivable)
    return {
        ("carton_special_requests", "UPDATE"): (
            f"{_parent('OLD.id', 'OLD.factory_id', active)} AND {header} "
            f"AND (OLD.origin='SUPPLIER_EXTRA' OR ({header_details})) "
            f"AND NEW.status IN ({_values((*ACTIVE, 'COMPLETED'))}) "
            "AND NEW.revision IN (OLD.revision, OLD.revision + 1)"
        ),
        ("carton_special_lines", "UPDATE"): f"{_parent('OLD.request_id', 'OLD.factory_id', active)} AND {line}",
        ("carton_special_versions", "INSERT"): _parent("NEW.request_id", "NEW.factory_id", version),
        ("carton_special_shipments", "INSERT"): _parent("NEW.request_id", "NEW.factory_id", receivable),
        ("carton_special_shipment_lines", "INSERT"): (
            "EXISTS (SELECT 1 FROM carton_special_shipments s JOIN carton_special_lines l "
            "ON l.request_id=s.request_id AND l.factory_id=s.factory_id "
            "WHERE s.id=NEW.shipment_id AND s.factory_id=NEW.factory_id "
            f"AND l.id=NEW.request_line_id AND {shipment})"
        ),
        ("carton_special_receipt_links", "INSERT"): (
            "EXISTS (SELECT 1 FROM carton_special_shipments s JOIN carton_special_shipment_lines l "
            "ON l.shipment_id=s.id AND l.factory_id=s.factory_id "
            f"WHERE l.id=NEW.shipment_line_id AND l.factory_id=NEW.factory_id AND {shipment})"
        ),
        (UnifiedDelivery.__tablename__, "INSERT"): group,
    }


def continuation_guard_statements(dialect):
    permissions = _permissions(dialect)
    archive = [table.name for table in TABLES] + [UnifiedDelivery.__tablename__]
    for table in [*archive, SpecialContinuation.__tablename__]:
        if dialect == "postgresql":
            yield f"DROP TRIGGER IF EXISTS carton_archive_guard ON {table}"
            yield (f"CREATE TRIGGER carton_archive_truncate BEFORE TRUNCATE ON {table} "
                   "FOR EACH STATEMENT EXECUTE FUNCTION carton_archive_read_only()")
        for operation in ("INSERT", "UPDATE", "DELETE"):
            name = f"archive_{table}_{operation.lower()}"
            permit = permissions.get((table, operation), "FALSE")
            if dialect == "sqlite":
                yield f"DROP TRIGGER IF EXISTS {name}"
                yield (f"CREATE TRIGGER {name} BEFORE {operation} ON {table} "
                       f"WHEN NOT ({permit}) BEGIN SELECT RAISE(ABORT, '{ERROR}'); END")
            elif dialect == "postgresql":
                returning = "OLD" if operation == "DELETE" else "NEW"
                yield (f"CREATE OR REPLACE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$ "
                       f"BEGIN IF ({permit}) THEN RETURN {returning}; END IF; "
                       f"RAISE EXCEPTION '{ERROR}'; END; $$")
                yield (f"CREATE TRIGGER {name} BEFORE {operation} ON {table} "
                       f"FOR EACH ROW EXECUTE FUNCTION {name}()")
