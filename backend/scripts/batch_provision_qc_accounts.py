"""Provision single-factory QC accounts from a private JSON array or UTF-8 CSV.

Required columns: username, display_name, position, factory_id, phone,
system_position_role_id. Optional: email, note. --output is a NEW private
directory for the Excel distribution workbook. Add --machine-csv only for
machine import (Excel may convert raw CSV passwords to numbers).
Use --dry-run before --apply.
"""
import argparse
import csv
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import sys
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from tempfile import TemporaryDirectory, mkdtemp
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.api.qc_department import _can_delete_pending
from app.db import SessionLocal, engine
from app.models.auth import AuthUser, EmployeeProfile
from app.schemas.auth import RegisterRequest
from app.schemas.system import RegistrationApproveRequest, RegistrationProfileCorrection
from app.services import auth
from app.services.identity_catalog import FACTORIES
from app.services.identity_policy import lock_mutation, require_writes
from app.services.identity_registration import registration_org
from app.services.registration_contacts import contact_key, ensure_registration_contacts_available
from app.services.system import approve_registration_with_system_position_tx, is_superadmin
from app.services.system_positions import get_system_position

POSITIONS = {"position_qc_supervisor", "position_qc_manager", "position_qc_inspector"}
HEADERS = ("厂区", "姓名", "原职位", "系统固定岗位", "登录账号", "初始密码", "已绑定手机",
           "已绑定邮箱", "首次登录强制改密", "登录默认入口", "权限核验结果", "备注")
WORKBOOK_NAME = "账号分发.xlsx"
CSV_NAME = "仅供机器导入-勿用Excel打开.csv"
PASSWORD_UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ"
PASSWORD_LOWER = "abcdefghijkmnopqrstuvwxyz"
PASSWORD_DIGITS = "23456789"
PASSWORD_ALPHABET = PASSWORD_UPPER + PASSWORD_LOWER + PASSWORD_DIGITS
PASSWORD_LENGTH = 16


def generate_initial_password(used=()):
    rng = secrets.SystemRandom()
    for _ in range(32):
        chars = [
            secrets.choice(PASSWORD_UPPER),
            secrets.choice(PASSWORD_LOWER),
            secrets.choice(PASSWORD_DIGITS),
            *(secrets.choice(PASSWORD_ALPHABET) for _ in range(PASSWORD_LENGTH - 3)),
        ]
        rng.shuffle(chars)
        candidate = "".join(chars)
        if candidate not in used:
            auth.validate_password_characters(candidate)
            return candidate
    raise ValueError("无法生成唯一初始密码")


class Entry(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    username: str = Field(pattern=r"^[a-z][a-z0-9]*$", max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    factory_id: str
    position: str = Field(min_length=1, max_length=128)
    system_position_role_id: str
    phone: str = Field(min_length=1, max_length=64)
    email: str = Field(default="", max_length=128)
    note: str = Field(default="", max_length=32767)

    def profile(self):
        return RegistrationProfileCorrection(**self.model_dump(), department="qc", org_unit_id=self.factory_id)


def load_entries(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream)) if path.suffix.lower() == ".csv" else json.load(stream)
    if not isinstance(rows, list) or not rows:
        raise ValueError("清单须为非空 JSON 数组或含表头的 CSV")
    entries = []
    for index, row in enumerate(rows, 1):
        try:
            entry = Entry.model_validate(row)
        except ValidationError as error:
            raise ValueError(f"第 {index} 条字段格式错误") from error
        for field, text in entry.model_dump().items():
            if ILLEGAL_CHARACTERS_RE.search(text):
                raise ValueError(f"第 {index} 条 {field} 含表格不支持的控制字符")
        if (entry.factory_id not in FACTORIES or entry.system_position_role_id not in POSITIONS
                or not re.fullmatch(r"1[0-9]{10}", contact_key(entry.phone, "phone"))
                or entry.email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", entry.email)):
            raise ValueError(f"第 {index} 条厂区、权限职位或联系方式格式错误")
        entries.append(entry)
    return entries


def preflight(db, entries):
    seen = {"username": set(), "phone": set(), "email": set()}
    issues = []
    for index, entry in enumerate(entries, 1):
        for field, values in seen.items():
            value = getattr(entry, field)
            key = value if field == "username" else contact_key(value, field)
            if key and key in values:
                issues.append(f"第 {index} 条 {field} 与清单内其他记录重复")
            values.add(key)
        if db.scalar(select(AuthUser.id).where(AuthUser.username == entry.username)):
            issues.append(f"第 {index} 条登录名已占用")
        try:
            registration_org(db, entry.factory_id, entry.factory_id, "qc")
            ensure_registration_contacts_available(db, entry.phone, entry.email)
        except HTTPException as error:
            issues.append(f"第 {index} 条：{error.detail['message']}")
    if issues:
        raise ValueError("\n".join(issues))


def verify(db, entry, user):
    db.flush()
    db.expire_all()
    context = auth.build_auth_context(db, user)
    profile = db.get(EmployeeProfile, user.id)
    leader = entry.system_position_role_id != "position_qc_inspector"
    expected = {"read": True, "order_write": True, "result_write": True,
                "review": leader, "record_delete": False}
    if (user.status != "active" or not context.force_password_change
            or profile.identity_mode != "v2" or not profile.primary_assignment_id
            or profile.primary_factory_id != entry.factory_id or profile.primary_department != "qc"
            or (profile.phone, profile.email, profile.position) != (entry.phone, entry.email, entry.position)
            or {(g.role_id, g.department, g.factory_id) for g in context.grants}
            != {(entry.system_position_role_id, "qc", entry.factory_id)}
            or _can_delete_pending(context, entry.factory_id) != leader
            or any(auth.can(context, f"qc_inspection:{p}", entry.factory_id, "qc") != allowed
                   for p, allowed in expected.items())
            or any(auth.can(context, "qc_inspection:read", f, "qc") for f in FACTORIES if f != entry.factory_id)):
        raise ValueError("建后厂区、首次改密或权限回读不一致，整批回滚")


def provision(db, entries, actor_name, batch_id):
    require_writes()
    lock_mutation(db)
    operator = db.scalar(select(AuthUser).where(AuthUser.username == actor_name, AuthUser.status == "active"))
    actor = auth.build_auth_context(db, operator) if operator else None
    if not actor or not is_superadmin(actor) or actor.force_password_change:
        raise ValueError("须指定已启用且已完成改密的管理员")
    preflight(db, entries)
    passwords = {}
    used = set()
    for entry in entries:
        password = generate_initial_password(used)
        used.add(password)
        profile = entry.profile()
        registration = auth.register_user_tx(db, RegisterRequest(
            **profile.model_dump(), username=entry.username, password=password, confirm_password=password))
        approval = RegistrationApproveRequest(profile=profile, system_position_role_id=entry.system_position_role_id,
                                              review_comment="QC 批量开户")
        approve_registration_with_system_position_tx(db, actor, registration.request_id, approval)
        user = db.scalar(select(AuthUser).where(AuthUser.username == entry.username))
        user.force_password_change = 1
        auth.add_auth_audit(db, "batch_provision_force_password_change", username=user.username,
                            user_id=user.id, detail=f"batch={batch_id};actor={actor.id};factory={entry.factory_id}")
        verify(db, entry, user)
        passwords[entry.username] = password
    return passwords


def export_files(directory, entries, passwords, machine_csv):
    book = Workbook()
    sheet = book.active
    sheet.title = "账号分发"
    sheet.append(HEADERS)
    for entry in entries:
        values = [FACTORIES[entry.factory_id], entry.display_name, entry.position,
                  get_system_position(entry.system_position_role_id).name, entry.username,
                  passwords[entry.username], entry.phone, entry.email, "是",
                  f"/modules/qc/inspection-operations?factory={entry.factory_id}",
                  "通过", entry.note]
        sheet.append(values)
        for cell in sheet[sheet.max_row]:
            cell.data_type = "s"
            cell.number_format = "@"
    sheet.freeze_panes = "A2"
    book.save(directory / WORKBOOK_NAME)
    if machine_csv:
        with (directory / CSV_NAME).open("x", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            for row in sheet.values:
                writer.writerow(row)


def copy_sqlite_for_preflight(path, destination):
    # SQLite file format §1.3.10: an exclusive rollback writer must lock the
    # entire shared-byte range. Hold one byte while copying; this also covers
    # MEMORY journals whose uncommitted pages can spill into the main file.
    shared_byte = 0x40000002
    files = [path, Path(str(path) + "-wal"), Path(str(path) + "-journal")]

    def versions():
        result = {}
        for file in files:
            try:
                st = file.stat()
            except FileNotFoundError:
                if file == path:
                    raise
            else:
                result[file] = (st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns, st.st_mtime_ns)
        return result

    with path.open("rb") as source:
        try:
            if os.name == "nt":
                import msvcrt
                source.seek(shared_byte)
                msvcrt.locking(source.fileno(), msvcrt.LK_NBRLCK, 1)
                source.seek(0)
            else:
                import fcntl
                fcntl.lockf(source, fcntl.LOCK_SH | fcntl.LOCK_NB, 1, shared_byte)
        except OSError as error:
            raise ValueError("数据库正被占用或不支持文件锁，请稍后重新预检") from error
        before = versions()
        if not os.path.samestat(os.fstat(source.fileno()), path.stat()):
            raise ValueError("数据库文件已更换，请重新预检")
        with destination.open("xb") as output:
            shutil.copyfileobj(source, output)
        for sidecar in files[1:]:
            if sidecar in before:
                shutil.copyfile(sidecar, destination.parent / sidecar.name)
        # WAL writers can append or checkpoint without taking an exclusive
        # main-file lock. Reject a copy spanning any such change.
        if versions() != before:
            raise ValueError("预检期间数据库已变化，请重新预检")


@contextmanager
def sqlite_preflight_file(path):
    # A mode=ro SQLite handle can still create WAL/SHM files, even when the
    # header was in rollback mode immediately before opening. SQLite only
    # opens the private copy. Never copy SHM: SQLite rebuilds the index.
    with TemporaryDirectory(prefix="qc-preflight-") as scratch:
        destination = Path(scratch) / path.name
        # POSIX byte locks belong to a process. Use a fresh owner so reading
        # or closing this descriptor cannot disturb a caller's SQLite locks.
        with ProcessPoolExecutor(1, mp_context=get_context("spawn")) as worker:
            worker.submit(copy_sqlite_for_preflight, path, destination).result()
        yield destination.as_uri() + "?mode=rw"


@contextmanager
def preflight_session():
    if engine.dialect.name != "sqlite":
        with SessionLocal() as db:
            db.execute(text("SET TRANSACTION READ ONLY"))
            yield db
        return

    if not engine.url.database or engine.url.database == ":memory:" or engine.url.query.get("uri") == "true":
        raise ValueError("SQLite 预检需要已有数据库的文件路径")
    path = Path(engine.url.database).resolve(strict=True)
    with sqlite_preflight_file(path) as uri:
        reader = create_engine("sqlite://", creator=lambda: sqlite3.connect(uri, uri=True))
        try:
            with SessionLocal(bind=reader) as db:
                db.connection().exec_driver_sql("PRAGMA query_only=ON")
                db.connection().exec_driver_sql("BEGIN")
                yield db
        finally:
            reader.dispose()


@contextmanager
def batch_transaction():
    # Some shared authorization-denial paths commit their audit before
    # raising. The CLI owns the OUTER transaction, including on those paths.
    with engine.connect() as connection:
        transaction = connection.begin()
        with SessionLocal(bind=connection, join_transaction_mode="rollback_only") as db:
            yield db, transaction.commit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    for name in ("inspect-existing", "dry-run", "apply"):
        mode.add_argument("--" + name, action="store_true")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--actor")
    parser.add_argument("--machine-csv", action="store_true", help="额外生成机器导入 CSV；人工分发使用 XLSX")
    args = parser.parse_args()
    if args.apply and (not args.actor or not args.output):
        parser.error("--apply 需要 --actor 与 --output（新目录）")
    entries = load_entries(args.input)
    if not args.apply:
        with preflight_session() as db:
            if args.inspect_existing:
                names = db.scalars(select(AuthUser.username).where(
                    AuthUser.username.not_in(auth.DEFAULT_USERNAMES | {auth.QC_RECORD_ADMIN_USERNAME})))
                counts = Counter("小写字母" if re.fullmatch("[a-z]+", n) else "纯数字" if n.isdigit()
                                 else "其他" for n in names)
            preflight(db, entries)
        if args.inspect_existing:
            print("非内置账号登录名分布：", dict(counts))
        print("只读预检通过：", len(entries), "条；厂区与权限职位：",
              dict(Counter((e.factory_id, e.system_position_role_id) for e in entries)))
        return
    with batch_transaction() as (db, commit):
        batch_id = uuid4().hex
        output = args.output
        if not output.name:
            raise ValueError("--output 须指定新的输出目录名")
        reserve = output.parent / f".{output.name}.provisioning-lock"
        try:
            fd = os.open(reserve, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        except FileExistsError:
            raise FileExistsError(f"输出目录已被另一批开户任务占用：{output}") from None
        try:
            if output.exists() or output.is_symlink():
                raise FileExistsError(f"输出目录已存在：{output}")
            stage = Path(mkdtemp(dir=output.parent, prefix=f".待核对-{batch_id}-"))
            try:
                passwords = provision(db, entries, args.actor, batch_id)
                try:
                    export_files(stage, entries, passwords, args.machine_csv)
                except Exception:
                    raise ValueError("分发表写入失败，整批取消；请核对表格字段和输出目录") from None
                for file in stage.iterdir():
                    file.chmod(0o600)
            except BaseException:
                for name in (WORKBOOK_NAME, CSV_NAME):
                    (stage / name).unlink(missing_ok=True)
                stage.rmdir()
                raise
            # A commit error can mean the acknowledgement was lost. Keep the
            # unpublished pair until its batch audit has been reconciled.
            try:
                commit()
                stage.rename(output)
            except (Exception, KeyboardInterrupt):
                raise ValueError(f"分发表未确认发布。请按审计 batch={batch_id} 核对 {len(entries)} 条开户事务；"
                                 f"确认全部已提交后才可将暂存目录 {stage} 重命名为 {output}。") from None
        finally:
            reserve.unlink(missing_ok=True)
        print(f"已开通并核验 {len(entries)} 人；Excel 分发表：{output / WORKBOOK_NAME}")


if __name__ == "__main__":
    try:
        main()
    except SQLAlchemyError:
        sys.exit("数据库操作失败，请核对数据库状态；未输出员工字段或 SQL 参数")
    except (HTTPException, ValueError, OSError) as error:
        sys.exit(error.detail if isinstance(error, HTTPException) else str(error))
