import json
import csv
import sqlite3
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys

import pytest
from openpyxl import load_workbook
from test_auth_api import make_client


@pytest.mark.parametrize("mode", ["--dry-run", "--inspect-existing", "--apply"])
def test_preflight_leaves_sqlite_target_untouched(monkeypatch, tmp_path, mode):
    script = Path(__file__).resolve().parents[1] / "scripts/batch_provision_qc_accounts.py"
    target = tmp_path / "missing" / "db #1.sqlite"
    source = tmp_path / "manifest.json"
    source.write_text(json.dumps([dict(username="trialqc", display_name="演练员", factory_id="huadeng",
        position="QC", phone="13900001001", system_position_role_id="position_qc_inspector")]))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{target}")
    args = [sys.executable, str(script), mode, "--input", str(source)]
    assert subprocess.run(args, capture_output=True).returncode != 0
    assert not target.parent.exists()
    target.parent.mkdir()
    assert subprocess.run(args, capture_output=True).returncode != 0
    assert not list(target.parent.iterdir())
    db = sqlite3.connect(target)
    db.execute("create table fixture(id integer primary key)")
    db.close()
    before = target.read_bytes(), target.stat().st_mtime_ns
    assert subprocess.run(args, capture_output=True).returncode != 0  # no IAM schema
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before
    assert list(target.parent.iterdir()) == [target]


def test_wal_preflight_reads_committed_frames_without_touching_sidecars(tmp_path):
    from scripts import batch_provision_qc_accounts as batch

    path = tmp_path / "wal.sqlite"
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("create table fixture(value)")
        db.execute("insert into fixture values(42)")
        db.commit()
        db.execute("insert into fixture values(99)")
        before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
        assert path.name + "-wal" in before
        with batch.sqlite_preflight_file(path) as uri:
            reader = sqlite3.connect(uri, uri=True)
            try:
                assert reader.execute("select value from fixture").fetchall() == [(42,)]
            finally:
                reader.close()
        assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
    finally:
        db.close()


def test_preflight_respects_uncommitted_memory_journal(tmp_path):
    from scripts import batch_provision_qc_accounts as batch

    path = tmp_path / "rollback.sqlite"
    writer = sqlite3.connect(path)
    try:
        writer.execute("PRAGMA journal_mode=MEMORY")
        writer.execute("create table fixture(value)")
        writer.execute("insert into fixture values(42)")
        writer.commit()
        writer.execute("BEGIN EXCLUSIVE")
        writer.execute("update fixture set value=99")
        with pytest.raises(ValueError, match="文件锁"):
            with batch.sqlite_preflight_file(path):
                pytest.fail("snapshot accepted uncommitted pages")
    finally:
        writer.close()


def test_journal_mode_change_before_reader_opens_has_no_source_side_effects(tmp_path):
    from scripts import batch_provision_qc_accounts as batch

    path = tmp_path / "switch.sqlite"
    writer = sqlite3.connect(path)
    writer.execute("create table fixture(value)")
    writer.close()
    with batch.sqlite_preflight_file(path) as uri:
        writer = sqlite3.connect(path)
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.close()
        before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
        reader = sqlite3.connect(uri, uri=True)
        try:
            assert reader.execute("select value from fixture").fetchall() == []
        finally:
            reader.close()
        assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


@pytest.mark.parametrize("commit_acknowledged", [False, True])
def test_distribution_pair_stays_unpublished_on_uncertain_commit(tmp_path, monkeypatch, commit_acknowledged):
    from scripts import batch_provision_qc_accounts as batch
    from sqlalchemy.exc import SQLAlchemyError

    class TrialSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def commit(self):
            if not commit_acknowledged:
                raise SQLAlchemyError("sensitive fixture")

    def interrupted_publish(self, target):
        assert not target.exists(), "destination must not exist before Windows-safe rename"
        raise OSError("simulated interruption")

    output = tmp_path / "published"
    @contextmanager
    def transaction():
        trial = TrialSession()
        yield trial, trial.commit

    monkeypatch.setattr(batch, "batch_transaction", transaction)
    monkeypatch.setattr(batch, "load_entries", lambda path: [])
    monkeypatch.setattr(batch, "provision", lambda *args: {})
    monkeypatch.setattr(Path, "rename", interrupted_publish)
    monkeypatch.setattr(sys, "argv", ["batch", "--apply", "--machine-csv", "--actor", "admin", "--input", "fixture",
                        "--output", str(output)])
    with pytest.raises(ValueError, match="batch=") as failure:
        batch.main()
    assert "sensitive fixture" not in str(failure.value)
    assert not output.exists()
    assert not (tmp_path / f".{output.name}.provisioning-lock").exists()
    stage, = tmp_path.glob(".待核对-*")
    assert {p.suffix for p in stage.iterdir()} == {".csv", ".xlsx"}


def test_publish_renames_into_nonexistent_destination_for_windows(tmp_path, monkeypatch):
    from scripts import batch_provision_qc_accounts as batch

    output = tmp_path / "windows-out"
    seen = []
    real_rename = Path.rename

    def checked_rename(self, target):
        seen.append((self.exists(), target.exists()))
        return real_rename(self, target)

    @contextmanager
    def transaction():
        yield object(), lambda: None

    monkeypatch.setattr(batch, "batch_transaction", transaction)
    monkeypatch.setattr(batch, "load_entries", lambda path: [])
    monkeypatch.setattr(batch, "provision", lambda *args: {})
    monkeypatch.setattr(Path, "rename", checked_rename)
    monkeypatch.setattr(sys, "argv", ["batch", "--apply", "--actor", "admin", "--input", "fixture",
                        "--output", str(output)])
    batch.main()
    assert seen == [(True, False)]
    assert (output / batch.WORKBOOK_NAME).is_file()
    assert not (tmp_path / f".{output.name}.provisioning-lock").exists()


def test_batch_provision_and_first_login(monkeypatch, tmp_path):
    source = tmp_path / "manifest.json"
    rows = [dict(username="trialqc", display_name="演练员", factory_id="huadeng",
                 position="QC文员", phone="+8613900001001", system_position_role_id="position_qc_inspector",
                 note="=1+1"),
            dict(username="triallead", display_name="演练主管", factory_id="huakang-a",
                 position="主管", phone="13900001002", system_position_role_id="position_qc_supervisor")]
    script = Path(__file__).resolve().parents[1] / "scripts/batch_provision_qc_accounts.py"

    def run(*args):
        return subprocess.run([sys.executable, str(script), "--input", str(source), *args],
                              capture_output=True, text=True)

    with make_client(monkeypatch, AUTHZ_MODE="enforce", AUTHZ_WRITES_ENABLED="true", QC_DOSSIER_ENABLED="false",
                     IAM_IDENTITY_WRITES_ENABLED="true") as client:
        from app.db import SessionLocal
        from app.models.auth import AuthUser
        from sqlalchemy import select

        source.write_text(json.dumps(rows))
        assert run("--inspect-existing").returncode == 0
        assert run().returncode == 0
        with SessionLocal() as db:
            assert not db.scalar(select(AuthUser.id).where(AuthUser.username == "trialqc"))
        output = tmp_path / "exports"
        args = ("--apply", "--actor", "admin", "--output")
        bad_note = "private-fixture-marker\x01"
        source.write_text(json.dumps([{**rows[0], "note": bad_note}]))
        refused = run(*args, str(tmp_path / "invalid-note"))
        assert refused.returncode and "private-fixture-marker" not in refused.stdout + refused.stderr
        source.write_text(json.dumps([{**rows[0], "note": "x" * 32768}]))
        assert run("--dry-run").returncode != 0
        source.write_text(json.dumps(rows))

        # Existing output directory must be rejected before any writes.
        occupied = tmp_path / "occupied"
        occupied.mkdir()
        assert run(*args, str(occupied)).returncode != 0

        # Exercise the shared service pattern: persist a denial audit by
        # committing its Session after another employee has already passed.
        hook = """
import sys
from scripts import batch_provision_qc_accounts as batch
from fastapi import HTTPException
original = batch.approve_registration_with_system_position_tx
def deny_second(db, actor, request_id, approval):
    if approval.profile.display_name == '演练主管':
        db.commit()
        raise HTTPException(403, 'fixture denial')
    return original(db, actor, request_id, approval)
batch.approve_registration_with_system_position_tx = deny_second
try:
    batch.main()
except HTTPException as error:
    sys.exit(error.status_code == 403 and 3 or 1)
"""
        denied = subprocess.run([sys.executable, "-c", hook, "--input", str(source), *args, str(tmp_path / "denied")],
                                cwd=script.parents[1], capture_output=True, text=True)
        assert denied.returncode == 3, denied.stderr
        assert not (tmp_path / "denied").exists()
        with SessionLocal() as db:
            from app.models.auth import AuthRegistrationRequest
            from app.models.identity import EmployeeAssignment
            assert not list(db.scalars(select(AuthUser.id).where(AuthUser.username.in_(["trialqc", "triallead"]))))
            assert not list(db.scalars(select(AuthRegistrationRequest.id)))
            assert not list(db.scalars(select(EmployeeAssignment.id).where(EmployeeAssignment.official_position_title.in_(["QC文员", "主管"]))))
        result = run(*args, str(output), "--machine-csv")
        assert result.returncode == 0, result.stderr
        book = load_workbook(output / "账号分发.xlsx")
        assert book.active.max_row == 3
        pw_qc = book.active["F2"].value
        pw_lead = book.active["F3"].value
        assert pw_qc and pw_lead and pw_qc != pw_lead
        assert len(pw_qc) >= 12 and len(pw_lead) >= 12
        assert pw_qc not in result.stdout + result.stderr and pw_lead not in result.stdout + result.stderr
        assert book.active["F2"].data_type == "s" and book.active["F2"].number_format == "@"
        assert book.active["G2"].data_type == "s" and book.active["G2"].value == "+8613900001001"
        assert book.active["L2"].data_type == "s" and book.active["L2"].value == "=1+1"
        with (output / "仅供机器导入-勿用Excel打开.csv").open(encoding="utf-8-sig") as stream:
            csv_rows = list(csv.reader(stream))
            assert csv_rows[1][5] == pw_qc and csv_rows[2][5] == pw_lead
            assert csv_rows[1][6] == "+8613900001001"
            assert csv_rows[1][-1] == "=1+1"
        source.write_text(json.dumps([{**rows[1], "username": "trialnew", "phone": "13900001003"}, rows[0]]))
        assert run(*args, str(tmp_path / "replay")).returncode != 0
        with SessionLocal() as db:
            assert not db.scalar(select(AuthUser.id).where(AuthUser.username == "trialnew"))
        # Neither account can log in with the other account's initial password.
        assert client.post("/api/auth/login", json={"username": "trialqc", "password": pw_lead}).status_code == 401
        assert client.post("/api/auth/login", json={"username": "triallead", "password": pw_qc}).status_code == 401
        login = {"username": "trialqc", "password": pw_qc}
        assert client.post("/api/auth/login", json=login).json()["force_password_change"]
        assert client.get("/api/qc-department/huadeng/api/health").status_code == 403
        changed = client.post("/api/auth/change-password", json={
            "current_password": pw_qc, "new_password": "Replaced-New", "confirm_password": "Replaced-New"})
        assert changed.status_code == 200, changed.text
        assert client.post("/api/auth/login", json={**login, "password": "Replaced-New"}).json()["force_password_change"] is False
        source.write_text(json.dumps([{**rows[1], "username": "trialnew", "phone": "13900001003"}]))
        excel_only = tmp_path / "excel"
        assert run(*args, str(excel_only)).returncode == 0
        assert [p.name for p in excel_only.iterdir()] == ["账号分发.xlsx"]
