"""Archive shipping exports in the shared drop folders and on the local desktop."""
from datetime import datetime
from itertools import count
import logging
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

EXPORT_ROOT = Path(r'D:\导入文件')
FOLDERS = {
    'so_dk': 'SO 出货表',
    'so_dk_mail': 'SO 出货表/邮件资料',
    'so_zuru': 'SO 出货表',
    'truck_buzzbee': '车的排出货表',
    'truck_bulk': '车的排出货表',
    'truck_export': '车的排出货表',
    'supplement': '补料单',
    'customs': '通关一体化资料',
}
MONTHLY_SORTED_MODULES = {'so_dk', 'so_dk_mail', 'so_zuru', 'truck_buzzbee', 'truck_bulk', 'truck_export', 'supplement'}
DESKTOP_FOLDERS = {**FOLDERS, 'so_w217': 'W217 车单', 'pallets': '卡板对账', 'codes': '货号映射'}
logger = logging.getLogger(__name__)


def _safe_name(filename: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', filename).strip(' .')
    return name or 'shipping.xls'


def desktop_directory() -> Path:
    override = os.environ.get('SHIPPING_DESKTOP_DIR')
    if override:
        return Path(override)
    if os.name == 'nt':
        import ctypes

        # CSIDL_DESKTOPDIRECTORY follows Explorer's folder redirection.
        path = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, path) == 0 and path.value:
            return Path(path.value)
    return Path.home() / 'Desktop'


def save_desktop_copy(module: str, filename: str, content: bytes, now: datetime | None = None,
                      *, factory: str = '') -> Path | None:
    """Publish a complete copy; preserve different exports that have the same filename."""
    date = now or datetime.now()
    temporary = None
    try:
        folder = desktop_directory() / '船务表格' / f'{date.year}年' / f'{date.month:02d}月' / DESKTOP_FOLDERS[module]
        if factory:
            folder /= _safe_name(factory)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / _safe_name(filename)
        with NamedTemporaryFile(dir=folder, prefix='.shipping-', suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
        for version in count(1):
            candidate = target if version == 1 else target.with_name(f'{target.stem} ({version}){target.suffix}')
            try:
                # Neither operation replaces an existing file, including across workers.
                if os.name == 'nt':
                    temporary.rename(candidate)
                else:
                    os.link(temporary, candidate)
                return candidate
            except FileExistsError:
                try:
                    if candidate.stat().st_size == len(content) and candidate.read_bytes() == content:
                        return candidate
                except (FileNotFoundError, PermissionError):
                    continue
    except OSError:
        logger.warning('无法保存船务桌面副本：%s', filename, exc_info=True)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                logger.warning('无法清理船务临时文件：%s', temporary, exc_info=True)
    return None


def save_generated_file(module: str, filename: str, content: bytes) -> str:
    now = datetime.now()
    save_desktop_copy(module, filename, content, now)
    return save_import_file(module, filename, content, now)


def build_so_target(folder: Path, filename: str, now: datetime | None = None) -> Path:
    """Build <YYYY年MM月>/<filename> monthly archive path."""
    current = now or datetime.now()
    month_dir = folder / f'{current.year}年{current.month:02d}月'
    return month_dir / _safe_name(filename)


def archive_matches(target: Path, content: bytes) -> bool:
    try:
        return target.stat().st_size == len(content) and target.read_bytes() == content
    except OSError:
        return False


def save_import_file(module: str, filename: str, content: bytes, now: datetime | None = None) -> str:
    base_folder = EXPORT_ROOT / FOLDERS[module] if module in FOLDERS else EXPORT_ROOT
    try:
        if module in MONTHLY_SORTED_MODULES:
            path = build_so_target(base_folder, filename, now=now)
        else:
            path = base_folder / _safe_name(filename)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return str(path)
    except OSError:
        return ''
