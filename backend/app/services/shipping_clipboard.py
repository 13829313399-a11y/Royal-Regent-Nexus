"""Put a batch of shipping workbooks on the local Windows file clipboard."""
from collections.abc import Iterable
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from fastapi import HTTPException

from app.services.shipping_exports import INVALID_FILENAME_CHARS, RESERVED_FILENAME


# Only literal paths go through stdin. SetFileDropList publishes a persistent
# CF_HDROP list so Explorer can still paste the files after this process exits.
_SET_FILES = """
$ErrorActionPreference = 'Stop'
if (-not [Environment]::UserInteractive) { exit 1 }
Add-Type -AssemblyName System.Windows.Forms
$files = New-Object System.Collections.Specialized.StringCollection
foreach ($path in (ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd()))) {
    [void]$files.Add($path)
}
[System.Windows.Forms.Clipboard]::SetFileDropList($files)
$actual = [System.Windows.Forms.Clipboard]::GetFileDropList()
if ($actual.Count -ne $files.Count) { exit 1 }
foreach ($path in $files) { if (-not $actual.Contains($path)) { exit 1 } }
"""


def _set_files(paths: list[Path]) -> None:
    if os.name != 'nt':
        raise HTTPException(400, '复制文件需要本机 Windows 服务，请使用下载。')
    exe = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        subprocess.run(
            [str(exe), '-NoProfile', '-NonInteractive', '-STA', '-Command', _SET_FILES],
            input=json.dumps([str(path) for path in paths]).encode('ascii'),
            capture_output=True, check=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(503, '无法写入本机剪贴板，请稍后重试或使用下载。') from exc


def _clear_batch(folder: Path, *, before: float | None = None) -> None:
    try:
        if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
            return
        if before is not None and folder.stat().st_mtime >= before:
            return
        for path in folder.iterdir():
            if path.suffix.lower() in {'.xls', '.xlsx'}:
                path.unlink()
        folder.rmdir()
    except OSError:
        # A pasted workbook may still be open in Excel. Retry on a later copy.
        pass


def _write_workbook(folder: Path, filename: str, content: bytes) -> Path:
    name = INVALID_FILENAME_CHARS.sub('_', filename).strip(' .')
    stem, suffix = os.path.splitext(name)
    if suffix.lower() not in {'.xls', '.xlsx'} or not content:
        raise HTTPException(422, '文档内容或格式异常，请先检查文件。')
    if RESERVED_FILENAME.match(stem):
        stem = '_' + stem
    version = 1
    while True:
        tag = '' if version == 1 else f' ({version})'
        path = folder / f'{stem}{tag}{suffix}'
        try:
            with path.open('xb') as output:
                output.write(content)
            return path
        except FileExistsError:
            version += 1


def copy_workbooks(documents: Iterable[tuple[str, bytes]]) -> int:
    # The clipboard references paths, so keep successful batches alive for paste.
    root = Path(tempfile.gettempdir()) / 'rr-shipping-clipboard'
    try:
        root.mkdir(mode=0o700, exist_ok=True)
        if root.is_symlink() or root.is_junction():
            raise HTTPException(500, '临时文件夹不可用，请使用下载。')
        cutoff = time.time() - 86400
        for old in root.glob('batch-*'):
            _clear_batch(old, before=cutoff)
        folder = Path(tempfile.mkdtemp(prefix='batch-', dir=root))
        try:
            paths = [_write_workbook(folder, name, data) for name, data in documents]
            _set_files(paths)
            return len(paths)
        except Exception:
            _clear_batch(folder)
            raise
    except OSError as exc:
        raise HTTPException(500, '无法准备复制文件，请检查临时目录、磁盘空间和文件名。') from exc
