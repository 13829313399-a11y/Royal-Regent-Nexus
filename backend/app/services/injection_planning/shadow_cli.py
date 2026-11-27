"""Offline, authenticated shadow comparison on an explicitly selected SQLite copy."""

import argparse
import getpass
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.auth import AuthSession
from app.services.auth import authenticated_session_user, hash_session_token

from .authz import Scope
from .ledger import digest
from .shadow import Manifest, compare, load_snapshot, universe


def manifest_template(db, scope, job_id):
    snap, job = load_snapshot(db, scope, job_id)
    ids = universe(snap)
    return {
        "factory": scope.factory,
        "dataset": None,
        "job_id": job_id,
        "snapshot_id": job["result"]["snapshot_id"],
        "observation": snap.as_of,
        "cutoff": None,
        "scope_receipt": None,
        "latest_file_receipt": None,
        "source_batch": None,
        "file_digest": None,
        "p3_receipt": None,
        "universe_hash": digest(ids),
        "manual": [
            {"demand_id": d, "status": None, "source_row": None, "evidence": None}
            for d in ids
        ],
        "waiting_exclusions": {},
        "p3_moves": [],
        "p4_variant": "stable",
        "operator_log": {},
    }


def run():
    parser = argparse.ArgumentParser(
        description="华兴影子对照。只读隔离副本，沿用原生登录、作业归属及导出权限。"
    )
    parser.add_argument("--sqlite-copy", required=True, type=Path)
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="新建私有报告或清单，已有文件受到保护",
    )
    parser.add_argument(
        "--session-stdin",
        action="store_true",
        help="从私有管道读取原生会话，适用于隔离自动验收",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("--job", required=True)
    report = sub.add_parser("compare")
    report.add_argument("--manifest", type=Path, required=True)
    report.add_argument("--workbook", type=Path, required=True)
    args = parser.parse_args()
    if not args.sqlite_copy.is_file():
        parser.error("隔离副本不存在")
    token = (
        sys.stdin.readline().strip()
        if args.session_stdin
        else getpass.getpass("隔离副本中有效的本机试用会话（输入隐藏）：")
    )
    engine = sa.create_engine(
        "sqlite://",
        creator=lambda: sqlite3.connect(
            args.sqlite_copy.resolve().as_uri() + "?mode=ro", uri=True
        ),
    )
    try:
        with Session(engine) as db:
            db.execute(sa.text("PRAGMA query_only=ON"))
            session = db.scalar(
                sa.select(AuthSession).where(
                    AuthSession.token_hash == hash_session_token(token)
                )
            )
            if not session or datetime.fromisoformat(session.expires_at).astimezone(
                timezone.utc
            ) <= datetime.now(timezone.utc):
                parser.error("请使用隔离副本有效期内的原生登录")
            user = authenticated_session_user(
                db, session, method="GET", path="/api/injection-planning/optimizer/jobs"
            )
            scope = Scope("huaxing", user)
            if args.command == "init":
                value = manifest_template(db, scope, args.job)
            else:
                value = compare(
                    db,
                    scope,
                    Manifest.model_validate_json(args.manifest.read_bytes()),
                    args.workbook,
                )
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, indent=2)
    except HTTPException as exc:
        parser.error(str(exc.detail))
    finally:
        engine.dispose()


if __name__ == "__main__":
    run()
