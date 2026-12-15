"""Print a receipt-line CSV from a consistent read-only SQLite snapshot or PostgreSQL transaction."""
import argparse
import csv
from pathlib import Path
import sys

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session


def csv_value(value):
    """Keep user-entered references as text when the CSV is opened in a spreadsheet."""
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def pending_proposal(current):
    proposal = current["state"]["proposal"]
    if proposal and proposal["status"] not in {"APPLIED", "WITHDRAWN", "SUPERSEDED"}:
        return proposal
    return None


def classify(current):
    cost, payable = current["cost"], current["payable"]
    flags = []
    review = current["review"]
    paper, receipt = current["line"], current["receipt"]
    if receipt.status != "POSTED" or paper.effective_quantity <= 0:
        flags.append("已冲销或无有效收料")
    if not current["binding"] or (current["invalid"] and not current["fixed_free"] and not flags):
        flags.append("缺来源")
    if current["fixed_free"]:
        flags.append("明确免费")
    elif cost is None and payable is None:
        flags.append("双边均未知")
    elif payable is None:
        flags.append("仅库存已补")
    elif cost is None:
        flags.append("仅应付已确认")
    elif cost != payable:
        flags.append("双边不同价")
    else:
        flags.append("明确免费" if payable == 0 else "双边一致")
    if current["state"]["proposal"]:
        pending = pending_proposal(current) is not None
    else:
        pending = (review and review.status == "PROPOSED") or (current["evidence"] and payable is None)
    if pending:
        flags.append("在途提议")
    return " / ".join(flags)


def audit(db, output, factory=None):
    from app.models.carton_procurement import CartonReceiptLine
    from app.services import carton_price_correction as pricing
    query = select(CartonReceiptLine.factory_id, CartonReceiptLine.id)
    if factory is not None:
        if not factory.strip():
            raise ValueError("factory must not be blank")
        query = query.where(CartonReceiptLine.factory_id == factory.strip())
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["厂区", "收料单", "收料行", "送货单号", "有效数量", "单位", "币种", "库存当前价", "应付当前价",
                     "库存依据", "应付依据", "分类", "来源或阻断说明", "送货来源类型", "送货单ID", "送货行ID",
                     "原始收料价", "原应付核价记录", "原核价状态", "原记录价", "在途提议ID", "原单供应商报价", "后补供应商报价"])
    previous_factory = None
    for site, line_id in db.execute(query.order_by(CartonReceiptLine.factory_id, CartonReceiptLine.id)):
        if site != previous_factory:
            records = pricing.events(db, site)
            previous_factory = site
        row = pricing.source(db, site, line_id, records)
        paper, receipt, review = row["line"], row["receipt"], row["review"]
        values = [
            site, receipt.id, line_id, receipt.delivery_note_no, paper.effective_quantity,
            paper.unit, paper.currency, row["cost"], row["payable"], row["cost_basis"],
            row["payable_basis"], classify(row), " / ".join(row["invalid"]), *(row["binding"] or ("", "", "")),
            paper.unit_price, review.id if review else None, review.status if review else None,
            review.proposed_unit_price if review else None, (pending_proposal(row) or {}).get("id"),
            row["original_supplier_price"], (row["evidence"] or {}).get("supplier_unit_price"),
        ]
        writer.writerow(map(csv_value, values))


def main():
    sys.stdout.reconfigure(encoding="utf-8", newline="")
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--sqlite", type=Path, help="consistent snapshot, opened mode=ro")
    group.add_argument("--postgres-env", help="name of environment variable containing PostgreSQL SQLAlchemy URL")
    parser.add_argument("--factory", help="restrict to one factory ID (default: all factories in the snapshot)")
    args = parser.parse_args()
    if args.factory is not None and not args.factory.strip():
        parser.error("--factory must not be blank")
    if args.sqlite:
        import sqlite3
        path = args.sqlite.resolve(strict=True)
        engine = create_engine("sqlite://", creator=lambda: sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))
    else:
        import os
        from sqlalchemy.engine import make_url
        url = make_url(os.environ[args.postgres_env])
        if url.get_backend_name() != "postgresql":
            parser.error("expected PostgreSQL URL")
        engine = create_engine(url, isolation_level="REPEATABLE READ")
    with engine.connect() as connection:
        if args.sqlite:
            connection.exec_driver_sql("PRAGMA query_only=ON")
            connection.exec_driver_sql("BEGIN")
        else:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        with Session(bind=connection, autoflush=False) as session:
            audit(session, sys.stdout, args.factory)
        connection.rollback()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
