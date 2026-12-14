"""Resolve and publish the active shipping guide for each factory."""

from io import BytesIO, StringIO
from pathlib import Path, PureWindowsPath
import re
from shutil import copyfileobj
from struct import error as StructError
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4
from xml.etree.ElementTree import ParseError, fromstring
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from fastapi import HTTPException
from xlrd.compdoc import CompDoc, CompDocError

from app.core.config import BACKEND_DIR, settings
from app.services import file_open, shipping_exports

GUIDE_NAME = '船务指南.ppt'
BUNDLED_GUIDE = BACKEND_DIR.parent / 'src' / 'features' / 'shipping-management' / 'assets' / 'shipping-guide.ppt'
GUIDE_SUFFIXES = {'.ppt', '.pptx'}
CURRENT_VERSION = 'current'
PPTX_PACKAGE_NS = 'http://schemas.openxmlformats.org/package/2006'
PPTX_NAMESPACES = {
    'http://schemas.openxmlformats.org/presentationml/2006/main':
        'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
    'http://purl.oclc.org/ooxml/presentationml/main':
        'http://purl.oclc.org/ooxml/officeDocument/relationships',
}
PPTX_MAIN_TYPE = 'application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml'


def _is_pptx(content: bytes) -> bool:
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 100 * 1024 * 1024 or archive.testzip():
                return False
            manifest = fromstring(archive.read('[Content_Types].xml'))
            main_type = manifest.find(f"{{{PPTX_PACKAGE_NS}/content-types}}Override[@PartName='/ppt/presentation.xml']")
            if main_type is None or main_type.get('ContentType') != PPTX_MAIN_TYPE:
                return False
            presentation = fromstring(archive.read('ppt/presentation.xml'))
            namespace, _, root = presentation.tag.removeprefix('{').partition('}')
            office_rel = PPTX_NAMESPACES.get(namespace)
            if root != 'presentation' or office_rel is None:
                return False
            package_relationships = fromstring(archive.read('_rels/.rels'))
            if not any(
                rel.get('Type') == f'{office_rel}/officeDocument'
                and rel.get('Target', '').lstrip('/') == 'ppt/presentation.xml'
                and rel.get('TargetMode') != 'External' for rel in package_relationships
            ):
                return False
            slides = presentation.findall(f'{{{namespace}}}sldIdLst/{{{namespace}}}sldId')
            if not slides:
                return True
            relationships = fromstring(archive.read('ppt/_rels/presentation.xml.rels'))
            slide_targets = {
                rel.get('Id'): rel.get('Target', '').removeprefix('/ppt/')
                for rel in relationships
                if rel.get('Type') == f'{office_rel}/slide' and rel.get('TargetMode') != 'External'
            }
            for slide in slides:
                target = slide_targets.get(slide.get(f'{{{office_rel}}}id'), '')
                if not re.fullmatch(r'slides/[^/]+\.xml', target):
                    return False
                if fromstring(archive.read(f'ppt/{target}')).tag != f'{{{namespace}}}sld':
                    return False
            return True
    except (BadZipFile, KeyError, OSError, ParseError, RuntimeError, ValueError, ZlibError):
        return False


def _imported_guide(factory_id: str) -> Path | None:
    folder = settings.shipping_guide_storage_dir / factory_id
    try:
        version = (folder / CURRENT_VERSION).read_text(encoding='ascii')
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as exc:
        raise HTTPException(503, '无法读取当前船务指南，请稍后重试。') from exc
    if re.fullmatch(r'[0-9a-f]{32}', version):
        for path in (folder / version).glob('*'):
            if path.suffix.lower() in GUIDE_SUFFIXES and path.is_file():
                return path
    raise HTTPException(503, '本厂区已导入的船务指南无法读取，请重新导入。')


def resolve(factory_id: str) -> tuple[Path, str]:
    imported = _imported_guide(factory_id)
    if imported is not None:
        return imported, imported.name
    if settings.shipping_guide_path is not None:
        candidates = (settings.shipping_guide_path,)
    else:
        desktop = shipping_exports.desktop_directory()
        candidates = (desktop / GUIDE_NAME, desktop / '船务指南.pptx', BUNDLED_GUIDE)
    for path in candidates:
        if path.suffix.lower() in GUIDE_SUFFIXES and path.is_file():
            return path, GUIDE_NAME if path == BUNDLED_GUIDE else path.name
    raise HTTPException(404, '找不到船务指南，请检查桌面文件或 SHIPPING_GUIDE_PATH 配置。')


def open_edit_copy(factory_id: str, path: Path) -> Path:
    folder = (settings.shipping_guide_edit_dir or settings.shipping_guide_storage_dir) / factory_id / 'editing'
    copy = folder / f'船务指南-编辑-{uuid4().hex[:12]}{path.suffix.lower()}'
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with path.open('rb') as source, copy.open('xb') as target:
            copyfileobj(source, target)
        if settings.shipping_guide_app_path is not None:
            subprocess.Popen([str(settings.shipping_guide_app_path), str(copy)])
        else:
            file_open.open_path(str(copy), require_launch=True)
    except OSError as exc:
        raise HTTPException(503, '无法打开船务指南，可先下载后用 WPS 或 PowerPoint 打开。') from exc
    return copy


def _is_presentation(content: bytes, suffix: str) -> bool:
    if suffix == '.pptx':
        return _is_pptx(content)
    if not content.startswith(bytes.fromhex('D0 CF 11 E0 A1 B1 1A E1')):
        return False
    try:
        return bool(CompDoc(content, logfile=StringIO()).get_named_stream('PowerPoint Document'))
    except (CompDocError, IndexError, OSError, StructError, ValueError):
        return False


def publish(factory_id: str, original_filename: str, content: bytes) -> str:
    filename = PureWindowsPath(original_filename).name
    suffix = Path(filename).suffix.lower()
    if suffix not in GUIDE_SUFFIXES or not _is_presentation(content, suffix):
        raise HTTPException(422, '请选择有效的 PPT 或 PPTX 文件。')
    stem = shipping_exports.normalize_filename_stem(Path(filename).stem)
    filename = stem + suffix
    if len(filename.encode('utf-8')) > 255:
        raise HTTPException(422, '文件名太长，请缩短后重新导入。')

    folder = settings.shipping_guide_storage_dir / factory_id
    version = uuid4().hex
    try:
        folder.mkdir(parents=True, exist_ok=True)
        # Publish the pointer only after a complete file is available. Earlier versions remain on disk.
        with TemporaryDirectory(prefix='.import-', dir=folder) as temporary:
            stage = Path(temporary)
            (stage / version).mkdir()
            (stage / version / filename).write_bytes(content)
            (stage / CURRENT_VERSION).write_text(version, encoding='ascii')
            (stage / version).replace(folder / version)
            (stage / CURRENT_VERSION).replace(folder / CURRENT_VERSION)
    except OSError as exc:
        raise HTTPException(503, '无法保存船务指南，请稍后重试。') from exc
    return filename
