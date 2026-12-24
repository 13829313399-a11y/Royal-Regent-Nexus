"""Filename and desktop discovery helpers for the shipping module."""
import os
from pathlib import Path
import re

from fastapi import HTTPException


INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_FILENAME = re.compile(r'^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)', re.I)

FACTORY_LABELS = {
    'huaxing': '华兴', 'huadeng': '华登',
    'huakang-a': '华康 A', 'huakang-b': '华康 B', 'huakang-d': '华康 D',
}


def download_folder(factory_id: str) -> str:
    if factory_id not in FACTORY_LABELS:
        raise HTTPException(422, '请选择船务厂区')
    return FACTORY_LABELS[factory_id].replace(' ', '')


def pickup_filename(customer: str, location: str, trip: str, extension: str) -> str:
    parts = (customer, location[:1] + trip, '客上车', '出货表')
    return _safe_name(' '.join(part for part in parts if part) + extension)


def browser_filename(factory_id: str, filename: str, *, shipment: bool = False) -> str:
    site = download_folder(factory_id)
    name = _safe_name(filename)
    if shipment and name.endswith('客上车 出货表.xlsx'):
        return name
    return f'{site}-{name}'


def save_shipping_download(factory_id: str, filename: str, content: bytes) -> str:
    folder = Path.home() / 'Downloads' / '船务表格' / download_folder(factory_id)
    folder.mkdir(parents=True, exist_ok=True)
    safe_name = _safe_name(filename)
    stem, suffix = os.path.splitext(safe_name)
    version = 1
    while True:
        target = folder / (safe_name if version == 1 else f'{stem} ({version}){suffix}')
        try:
            with target.open('xb') as output:
                output.write(content)
            return str(target)
        except FileExistsError:
            version += 1


def _safe_name(filename: str) -> str:
    name = INVALID_FILENAME_CHARS.sub('_', filename).strip(' .')
    return name or 'shipping.xls'


def normalize_filename_stem(value: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise HTTPException(422, '文件名必须是文字。')
    value = value.strip()
    if not value and allow_empty:
        return ''
    if not value:
        raise HTTPException(422, '请输入文件名。')
    stem = re.sub(r'(?:\.xlsx?)+$', '', value, flags=re.I).rstrip()
    if not stem or stem.endswith('.') or INVALID_FILENAME_CHARS.search(stem) or RESERVED_FILENAME.match(stem):
        raise HTTPException(422, '文件名包含系统保留名称或不允许的字符。')
    if len(stem.encode('utf-8')) > 240:
        raise HTTPException(422, '文件名太长，请缩短后保存。')
    return stem


# Store the stem only. Automatic and legacy names end in .xlsx, even if a
# product code happens to start with the tag. Keep the signed header intact.
_SUPPLEMENT_CUSTOM = ':manual:'


def custom_supplement_name(stored: str) -> str:
    if not stored or not stored.startswith(_SUPPLEMENT_CUSTOM):
        return ''
    stem = stored.removeprefix(_SUPPLEMENT_CUSTOM)
    try:
        return f'{stem}.xlsx' if normalize_filename_stem(stem) == stem else ''
    except HTTPException:
        return ''


def automatic_supplement_name(filename: str) -> str:
    return INVALID_FILENAME_CHARS.sub('_', filename)


def supplement_storage_name(value: str, *, automatic: str = '') -> str:
    if isinstance(value, str):
        # Users often paste a second extension after a space. A stored stem must
        # round-trip through the same validation used when reading history.
        value = re.sub(r'(?:\.xlsx?\s*)+$', '.xlsx', value, flags=re.I)
    stem = normalize_filename_stem(value, allow_empty=bool(automatic))
    return f'{_SUPPLEMENT_CUSTOM}{stem}' if stem else automatic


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
