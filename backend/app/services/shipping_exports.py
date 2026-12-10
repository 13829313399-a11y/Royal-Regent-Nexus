"""Filename and desktop discovery helpers for the shipping module."""
import os
from pathlib import Path
import re

from fastapi import HTTPException


INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_FILENAME = re.compile(r'^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)', re.I)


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
