"""Per-factory IMAP mailbox configuration, connection test and weekly sync."""
import json
from datetime import date, datetime
from threading import Lock
from unicodedata import normalize
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.core.config import settings
from app.models.shipping_mail import ShippingMailAccount, ShippingMailBatch, ShippingMailItem, ShippingMailSyncRun
from app.services.auth import AuthContext, can
from app.services.shipping_links import Linker, _key
from app.services.shipping_mail.imap import (
    ImapError,
    decrypt_password,
    encrypt_password,
    fetch_recent,
    test_connection,
)
from app.services.shipping_mail_service import (
    PERMISSION,
    SHIPPING_FACTORIES,
    _update_batch_confirmation,
    authorize,
    create_batch_internal,
)
from app.services.shipping_schedule import resolve_planned_ship_date
from app.services.transaction_lock import lock_transaction


# The scheduler and manual requests share the deployment's single API process.
_sync_lock = Lock()
_active_sync_runs: dict[str, str] = {}


def _now() -> str:
    return datetime.now().isoformat(timespec='seconds')


def _new_id(prefix: str) -> str:
    return f'{prefix}-{uuid4().hex}'


def configured_factories() -> list[str]:
    return [
        factory_id.strip()
        for factory_id in settings.shipping_mail_imap_factories.split(',')
        if factory_id.strip() in SHIPPING_FACTORIES
    ]


def get_account(db, factory_id: str) -> ShippingMailAccount | None:
    return db.scalar(select(ShippingMailAccount).where(ShippingMailAccount.factory_id == factory_id))


def _mailbox(username: str, folder: str) -> tuple[str, str]:
    # Changing the IMAP endpoint, port or TLS settings does not change the inbox.
    return (normalize('NFKC', username).strip().casefold(),
            normalize('NFKC', folder or '').strip().casefold() or 'inbox')


def _check_mailbox(db, factory_id: str, username: str, folder: str) -> None:
    # A disabled timer still permits manual sync. Never reveal another site's settings.
    wanted = _mailbox(username, folder)
    others = db.execute(select(ShippingMailAccount.username, ShippingMailAccount.folder).where(
        ShippingMailAccount.factory_id != factory_id,
    ))
    if any(_mailbox(address, name) == wanted for address, name in others):
        raise HTTPException(409, '该邮箱的收件夹已配置在其他厂区，请改用本厂独立邮箱或独立收件夹')


def _connection(account: ShippingMailAccount) -> tuple:
    return (account.host, account.port, account.username, account.folder, account.use_ssl,
            account.password_enc, account.enabled, account.updated_at)


def _check_after_fetch(db, account: ShippingMailAccount, original: tuple) -> None:
    # Hold the site lock only after network I/O. Do not apply a previous
    # connection's messages, credentials or UID cursor to a replacement account.
    lock_transaction(db, 'shipping-mail-records', account.factory_id)
    db.refresh(account)
    if _connection(account) != original:
        raise HTTPException(409, '邮箱配置已变更，请重新连接后同步')
    _check_mailbox(db, account.factory_id, account.username, account.folder)


def account_payload(account: ShippingMailAccount | None) -> dict:
    if account is None:
        return {'configured': False, 'factory_id': '', 'host': '', 'port': 993, 'username': '',
                'use_ssl': True, 'folder': 'INBOX', 'enabled': False, 'has_password': False,
                'last_sync_at': '', 'last_status': 'idle', 'last_error': ''}
    return {
        'configured': True,
        'factory_id': account.factory_id,
        'host': account.host,
        'port': account.port,
        'username': account.username,
        'use_ssl': account.use_ssl,
        'folder': account.folder,
        'enabled': account.enabled,
        'has_password': bool(account.password_enc),
        'last_sync_at': account.last_sync_at,
        'last_status': account.last_status,
        'last_error': account.last_error,
    }


def save_account(db, user: AuthContext, payload: dict) -> dict:
    factory_id = str(payload.get('factory_id') or '')
    authorize(user, factory_id, 'import')
    host = str(payload.get('host') or '').strip()
    username = str(payload.get('username') or '').strip()
    if not host or not username:
        raise HTTPException(422, '请填写邮件服务器和邮箱地址')
    if '@' not in username or ':' in username or username.lower() == host.lower():
        raise HTTPException(422, '邮箱地址应填写完整邮箱，例如 xiaomei89@163.com，不能填写服务器地址')
    password = str(payload.get('password') or '')
    folder = str(payload.get('folder') or 'INBOX').strip() or 'INBOX'
    # Two sites may try to reserve the same mailbox at the same time.
    lock_transaction(db, 'shipping-mail-accounts', 'configuration')
    lock_transaction(db, 'shipping-mail-records', factory_id)
    _check_mailbox(db, factory_id, username, folder)
    account = get_account(db, factory_id)
    if account is not None and username != account.username and not password:
        raise HTTPException(422, '更换邮箱地址后必须重新填写新邮箱的授权码')
    if account is not None and not password and not account.password_enc:
        raise HTTPException(422, '请填写网易邮箱授权码')
    if account is None:
        if not password:
            raise HTTPException(422, '首次配置需要填写邮箱密码')
        account = ShippingMailAccount(
            id=_new_id('mailacct'), factory_id=factory_id,
            created_at=_now(), updated_at=_now(), last_uid='', last_sync_at='',
            last_status='idle', last_error='',
        )
        db.add(account)
    elif (account.username, account.folder, account.host, account.port) != (
        username, folder, host, int(payload.get('port') or 993),
    ):
        account.last_uid = account.last_sync_at = account.last_error = ''
        account.last_status = 'idle'
    if password:
        account.password_enc = encrypt_password(password)
    account.host = host
    account.port = int(payload.get('port') or 993)
    account.username = username
    account.use_ssl = bool(payload.get('use_ssl', True))
    account.folder = folder
    account.enabled = bool(payload.get('enabled', False))
    # A folder may be changed and changed back while one fetch is in flight.
    account.updated_at = datetime.now().isoformat(timespec='microseconds')
    db.commit()
    return account_payload(account)


def test_account(db, user: AuthContext, factory_id: str, password: str = '') -> dict:
    authorize(user, factory_id, 'import')
    account = get_account(db, factory_id)
    if account is None:
        raise HTTPException(404, '该厂区尚未配置邮箱')
    _check_mailbox(db, factory_id, account.username, account.folder)
    connection = _connection(account)
    try:
        secret = password or decrypt_password(account.password_enc)
        test_connection(account.host, account.port, account.username, secret, account.use_ssl, account.folder)
    except ImapError as error:
        _check_after_fetch(db, account, connection)
        account.password_enc = ''
        account.last_status = 'error'
        account.last_error = str(error)
        account.updated_at = datetime.now().isoformat(timespec='microseconds')
        db.commit()
        raise HTTPException(400, str(error)) from error
    _check_after_fetch(db, account, connection)
    account.last_status = 'connected'
    account.last_error = ''
    account.updated_at = datetime.now().isoformat(timespec='microseconds')
    db.commit()
    return {'ok': True, 'message': '邮箱连接成功'}


def sync_account(db, factory_id: str, *, trigger: str = 'manual', user: AuthContext | None = None, since_days: int = 8, limit: int = 50, include_synced: bool = False, request_id: str | None = None) -> dict:
    # Only the existing scheduler may run without an interactive operator.
    if user is not None:
        authorize(user, factory_id, 'import')
    elif trigger != 'weekly':
        raise HTTPException(403, '手动同步需要有效的船务操作人')
    account = get_account(db, factory_id)
    if account is None:
        raise HTTPException(404, '该厂区尚未配置邮箱')
    if trigger != 'manual' and not account.enabled:
        raise HTTPException(409, '该厂区邮箱已停用')
    if not account.password_enc:
        raise HTTPException(409, '请先保存并连接该厂区邮箱')
    with _sync_lock:
        active_run_id = _active_sync_runs.get(factory_id)
        run_id = f'mailrun-{factory_id}-{request_id}' if request_id else _new_id('mailrun')
        if request_id:
            existing = db.get(ShippingMailSyncRun, run_id)
            if existing is not None and existing.factory_id == factory_id:
                return run_payload(existing, interrupted=existing.status == 'running' and run_id != active_run_id)
        if active_run_id:
            raise HTTPException(409, '该厂区邮箱正在同步，请等待当前同步完成')
        _check_mailbox(db, factory_id, account.username, account.folder)
        run = ShippingMailSyncRun(
            id=run_id, factory_id=factory_id, trigger=trigger, status='running',
            fetched=0, imported=0, confirmed=0, failed=0, message='', started_at=_now(), finished_at='',
        )
        db.add(run)
        db.commit()
        _active_sync_runs[factory_id] = run_id
    try:
        return _complete_sync(db, account, run, user=user, since_days=since_days, limit=limit, include_synced=include_synced)
    finally:
        with _sync_lock:
            _active_sync_runs.pop(factory_id, None)


def _complete_sync(db, account: ShippingMailAccount, run: ShippingMailSyncRun, *, user: AuthContext | None,
                   since_days: int, limit: int, include_synced: bool) -> dict:
    factory_id = run.factory_id
    actor = user.id if user is not None else 'system:imap'
    can_confirm = user is None or can(user, PERMISSION['confirm'], factory_id)
    can_generate = user is None or can(user, PERMISSION['write'], factory_id)
    generated_task_ids: list[str] = []
    connection = _connection(account)
    try:
        password = decrypt_password(account.password_enc)
        messages = fetch_recent(
            account.host, account.port, account.username, password, account.use_ssl, account.folder,
            since_days=max(1, min(int(since_days), 3650)),
            limit=max(1, min(int(limit), 500)),
            last_uid='' if include_synced else account.last_uid,
        )
        _check_after_fetch(db, account, connection)
        if messages:
            result = create_batch_internal(
                db, factory_id, [(name, raw) for _, name, raw in messages],
                created_by=actor, source='imap', commit=False,
            )
            item_ids = [item['id'] for item in result.get('items') or []]
            run.imported = len(item_ids)
            run.confirmed = 0
            run.message = f'拉取 {len(messages)} 封，新增 {run.imported} 封'
            if result.get('duplicates'):
                run.message += f'，跳过重复 {result["duplicates"]} 封'
            if result.get('skipped_cross_factory'):
                run.message += f'，已跳过其他厂区收录的相同邮件 {result["skipped_cross_factory"]} 封'
            pending = []
            if item_ids and not can_confirm:
                run.message += '，本次仅收件，等待有确认权限的人员核对'
            for item_id in item_ids if can_confirm else ():
                item = db.get(ShippingMailItem, item_id)
                if item is None or item.factory_id != factory_id or item.status != 'pending':
                    continue
                fields = json.loads(item.fields_json or '{}')
                if not _key(fields.get('so_number')):
                    continue
                planned = resolve_planned_ship_date(
                    ship_date=fields.get('ship_date', ''),
                    cutoff_date=fields.get('cutoff_date', ''),
                    si_deadline=fields.get('si_deadline', ''),
                    received_at=item.received_at,
                )
                if planned is None:
                    continue
                pending.append((item, planned))
            if pending:
                confirmed = Linker(db, factory_id).confirm_all(pending, actor)
                generated_task_ids = [task.id for task, fresh in confirmed if fresh]
                run.confirmed = len(confirmed)
            if run.confirmed:
                _update_batch_confirmation(db, db.get(ShippingMailBatch, result['batch']['id']))
                run.message += f'，自动确认 {run.confirmed} 封，生成 {len(generated_task_ids)} 条 SO 任务'
                if not can_generate:
                    run.message += '，无维护权限，未自动制单'
            max_uid = max((int(uid) for uid, _, _ in messages if uid.isdigit()), default=0)
            if max_uid:
                account.last_uid = str(max_uid)

        else:
            run.message = '没有新邮件'
        run.fetched = len(messages)
        account.last_sync_at = _now()
        account.last_status = 'ok'
        account.last_error = ''
        run.status = 'ok'
    except Exception as error:  # noqa: BLE001 - 定时任务不能因单次同步中断
        db.rollback()
        # Acquire before setting the status. Taking a transaction lock expires
        # previously loaded ORM state, including the sync run.
        lock_transaction(db, 'shipping-mail-records', factory_id)
        db.refresh(account)
        run.status = 'error'
        run.message = str(error) if isinstance(error, (ImapError, HTTPException)) else f'{type(error).__name__}: {error}'
        if _connection(account) == connection:
            account.last_status = 'error'
            account.last_error = run.message
    run.finished_at = _now()
    if _connection(account) == connection:
        account.updated_at = datetime.now().isoformat(timespec='microseconds')
    db.add(run)
    db.add(account)
    db.commit()
    if generated_task_ids and can_generate and run.status == 'ok':
        try:
            from app.services.shipping_autogen import generate_for_task
            context = user
            if context is None and run.trigger == 'weekly':
                from app.models.auth import AuthUser
                from app.services.auth import build_auth_context
                admin = db.scalar(select(AuthUser).where(AuthUser.username == 'admin'))
                context = build_auth_context(db, admin) if admin is not None else None
            if context is not None:
                for task_id in generated_task_ids:
                    generate_for_task(db, context, factory_id, task_id)
        except Exception:  # noqa: BLE001
            pass
    return run_payload(run)


def run_payload(run: ShippingMailSyncRun, *, interrupted: bool = False) -> dict:
    return {
        'id': run.id, 'factory_id': run.factory_id, 'trigger': run.trigger, 'status': 'error' if interrupted else run.status,
        'fetched': run.fetched, 'imported': run.imported, 'confirmed': run.confirmed,
        'failed': run.failed, 'message': '上次同步已中断，可以重新同步。' if interrupted else run.message,
        'started_at': run.started_at, 'finished_at': run.finished_at,
    }


def list_runs(db, user: AuthContext, factory_id: str, limit: int = 20) -> list[dict]:
    authorize(user, factory_id, 'read')
    with _sync_lock:
        active_run_id = _active_sync_runs.get(factory_id)
        rows = db.scalars(
            select(ShippingMailSyncRun)
            .where(ShippingMailSyncRun.factory_id == factory_id)
            .order_by(ShippingMailSyncRun.started_at.desc())
            .limit(limit)
        ).all()
    return [run_payload(row, interrupted=row.status == 'running' and row.id != active_run_id) for row in rows]


def configured_weekdays() -> list[int]:
    days: list[int] = []
    for token in settings.shipping_mail_imap_weekdays.split(','):
        token = token.strip()
        if token.isdigit() and 0 <= int(token) <= 6 and int(token) not in days:
            days.append(int(token))
    return days or [3, 4, 5]


def auto_sync_window(now: datetime) -> bool:
    """Hourly collection window: from the start hour through 23:00; no runs after midnight."""
    return (
        now.weekday() in configured_weekdays()
        and settings.shipping_mail_imap_hour <= now.hour <= settings.shipping_mail_imap_end_hour
    )


def due_for_sync(account: ShippingMailAccount, now: datetime) -> bool:
    if not account.enabled:
        return False
    if not auto_sync_window(now):
        return False
    if not account.last_sync_at:
        return True
    try:
        last = datetime.fromisoformat(account.last_sync_at)
    except ValueError:
        return True
    if last.date() != date.today():
        return True
    return last.hour < now.hour
