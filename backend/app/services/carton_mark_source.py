"""Validate carton-mark originals before extraction."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from app.services.carton_mark_types import (
    CartonMarkDocumentError,
    DOCUMENT_EXCEL_SUFFIXES,
    DOCUMENT_PDF_SUFFIXES,
    MAX_DOCUMENT_FILE_BYTES,
    MAX_DOCUMENT_ZIP_ENTRIES,
    MAX_DOCUMENT_ZIP_UNCOMPRESSED_BYTES,
    XLS_MAGIC,
)


def validate_carton_mark_document_file(
    file_name: str,
    content: bytes,
    *,
    kind: str,
) -> str:
    safe_name = Path(file_name or "").name
    suffix = Path(safe_name).suffix.lower()
    allowed = DOCUMENT_EXCEL_SUFFIXES if kind == "excel" else DOCUMENT_PDF_SUFFIXES
    label = "客户 Excel" if kind == "excel" else "打印 PDF"
    if not safe_name or suffix not in allowed:
        allowed_text = "/".join(sorted(allowed))
        raise CartonMarkDocumentError(f"{label}文件类型无效，仅支持 {allowed_text}")
    if not content:
        raise CartonMarkDocumentError(f"{label}不能为空")
    if len(content) > MAX_DOCUMENT_FILE_BYTES:
        raise CartonMarkDocumentError(f"{label}不能超过 20 MB")

    if kind == "pdf":
        if not content[:1024].lstrip().startswith(b"%PDF-"):
            raise CartonMarkDocumentError("打印 PDF 内容与 .pdf 扩展名不符")
        return safe_name

    if suffix == ".xls":
        if not content.startswith(XLS_MAGIC):
            raise CartonMarkDocumentError("客户 Excel 内容不是有效的旧版 .xls 工作簿")
        return safe_name

    if not content.startswith(b"PK"):
        raise CartonMarkDocumentError("客户 Excel 内容与 OOXML 扩展名不符")
    try:
        with ZipFile(BytesIO(content)) as archive:
            infos = archive.infolist()
            names = {info.filename.replace("\\", "/") for info in infos}
            if len(infos) > MAX_DOCUMENT_ZIP_ENTRIES:
                raise CartonMarkDocumentError("客户 Excel 压缩包条目过多")
            if any(info.flag_bits & 0x1 for info in infos):
                raise CartonMarkDocumentError("客户 Excel 已加密，无法核对显示文字")
            if sum(info.file_size for info in infos) > MAX_DOCUMENT_ZIP_UNCOMPRESSED_BYTES:
                raise CartonMarkDocumentError("客户 Excel 解压后内容过大")
            if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                raise CartonMarkDocumentError("客户 Excel 缺少工作簿核心文件")
            for name in names:
                path = Path(name)
                if path.is_absolute() or ".." in path.parts:
                    raise CartonMarkDocumentError("客户 Excel 包含不安全的内部路径")
    except CartonMarkDocumentError:
        raise
    except (BadZipFile, OSError, ValueError) as exc:
        raise CartonMarkDocumentError("客户 Excel 不是有效的 OOXML 工作簿") from exc
    return safe_name
