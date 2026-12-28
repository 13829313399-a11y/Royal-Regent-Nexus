"""Shared material identity checks for vendor evidence and formal carton papers."""
import re
from decimal import Decimal, InvalidOperation, localcontext
from unicodedata import normalize


BOX_SPECIFICATION_ERROR = "请按 长*宽*高 填写三组正数，例如 25*20*15"
# Known three-dimensional box names. Other papers may use two dimensions
# or a manufacturing expression, such as the score positions of a 压线卡.
_BOX_TYPES = {"普通箱", "普通型", "半翼箱", "外箱", "内箱", "纸箱", "纸板箱"}
_DIMENSION_SEPARATOR = re.compile(r"\s*[*×xX]\s*|\s+")
_DIMENSION_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_DIMENSION_SUFFIX = re.compile(r"\s*(cm|厘米|inch|in|英寸|mm|毫米|inches)\s*$", re.I)


def carton_dimension_tokens(specification: str) -> tuple[list[str], str] | None:
    """Parse the full dimension string, keeping any explicit unit suffix."""
    value = normalize("NFKC", specification).strip()
    suffix = _DIMENSION_SUFFIX.search(value)
    numbers = _DIMENSION_SEPARATOR.split(value[:suffix.start()].rstrip() if suffix else value)
    if len(numbers) not in (2, 3) or not all(_DIMENSION_NUMBER.fullmatch(number) for number in numbers):
        return None
    return numbers, suffix.group(1) if suffix else ""


def scored_card_axes(specification: str) -> tuple[tuple[Decimal, ...], tuple[Decimal, ...]] | None:
    """A single segmented axis and a plain axis. Keep both orientation and segment order."""
    if "+" not in specification and "＋" not in specification:
        return None
    value = normalize("NFKC", specification).strip()
    if len(value) > 255:
        return None
    axes = re.split(r"[*×xX]", _DIMENSION_SUFFIX.sub("", value))
    if len(axes) != 2:
        return None
    result = []
    for axis in axes:
        axis = axis.strip()
        if axis.startswith("(") and axis.endswith(")") and "+" in axis:
            parts = [part.strip() for part in axis[1:-1].split("+")]
        else:
            parts = [axis]
        if any(not _DIMENSION_NUMBER.fullmatch(part) or Decimal(part) <= 0 for part in parts):
            return None
        result.append(tuple(Decimal(part) for part in parts))
    if (len(result[0]) > 1) == (len(result[1]) > 1):
        return None
    return result[0], result[1]


def expanded_score_specification(specification: str, packaging_type: str) -> str | None:
    if packaging_type.strip() != "压线卡":
        return None
    axes = scored_card_axes(specification)
    if not axes:
        return None
    with localcontext() as ctx:
        ctx.prec = 260  # The entire field is at most 255 characters.
        return "*".join(format(sum(axis), "f") for axis in axes)


def is_carton_box(packaging_type: str) -> bool:
    return re.sub(r"\s+", "", normalize("NFKC", packaging_type or "")) in _BOX_TYPES


def is_carton_parent(packaging_type, specification):
    """Custom cartons retain their recorded name and three dimensions."""
    if is_carton_box(packaging_type):
        return True
    name = re.sub(r"\s+", "", normalize("NFKC", packaging_type or ""))
    if not name.endswith(("箱", "盒")):
        return False
    parsed = carton_dimension_tokens(specification or "")
    return bool(parsed and len(parsed[0]) == 3 and all(Decimal(n) > 0 for n in parsed[0]))


def normalize_order_specification(
    specification: str, packaging_type: str, *, require_box_height: bool = True, allow_empty: bool = False
) -> str:
    value = specification.strip()
    dimensions = carton_dimension_tokens(value)
    if dimensions is not None and len(dimensions[0]) == 3 and all(Decimal(part) > 0 for part in dimensions[0]):
        numbers, suffix = dimensions
        return "*".join(numbers) + (f" {suffix}" if suffix else "")
    if require_box_height and is_carton_box(packaging_type) and (value or not allow_empty):
        raise ValueError(BOX_SPECIFICATION_ERROR)
    return value


def text_identity(value):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", str(value or "").strip().casefold())


def dimension_identity(value):
    # A two-segment score has three numbers, but is not a three-dimensional box.
    if scored_card_axes(str(value or "")):
        return ()
    numbers = re.findall(r"\d+(?:[.,]\d+)?", str(value or ""))
    if len(numbers) not in {2, 3}:
        return ()
    try:
        return tuple(str(Decimal(number.replace(",", ".")).normalize()) for number in numbers)
    except InvalidOperation:
        return ()


def dimension_unit(value, *, standalone=False):
    text = str(value or "").strip()
    if "+" in text or "＋" in text:
        text = normalize("NFKC", text)
    found = _DIMENSION_SUFFIX.fullmatch(text) if standalone else _DIMENSION_SUFFIX.search(text)
    if not found:
        return ""
    unit = found.group(1).casefold()
    return "inch" if unit in {"inches", "inch", "in", "英寸"} else "mm" if unit in {"mm", "毫米"} else "cm"


def material_conflicts(source, target, *, dongkang_delivery=False):
    """Only Dongkang delivery evidence has the approved 普通箱 -> 外箱 alias."""
    conflicts = []
    for key, label in (("packaging_type", "纸品类型"), ("paper_quality", "纸质")):
        value = str(source.get(key) or "").strip()
        missing = {"", "待复核"}
        if key == "packaging_type" and source.get("packaging_type_explicit") is False:
            value = ""  # Parser defaults are not evidence that the vendor specified a type.
        if (key == "packaging_type" and dongkang_delivery and value == "普通箱"
                and str(target.get(key) or "").strip() == "外箱"):
            continue  # Compare the approved alias without rewriting either source snapshot.
        if value not in missing and text_identity(value) != text_identity(target.get(key)):
            conflicts.append(label)
    source_spec = str(source.get("specification") or "").strip()
    if source_spec and source_spec != "待复核":
        target_spec = str(target.get("specification") or "").strip()
        axes = scored_card_axes(source_spec)
        other_axes = scored_card_axes(target_spec)
        if axes or other_axes:
            # Neither flattened dimensions nor concatenated digits identify the fold positions.
            matches = axes == other_axes
        elif re.search(r"[+＋]", source_spec + target_spec) and any(
            str(line.get("packaging_type") or "").strip() == "压线卡" for line in (source, target)
        ):
            matches = normalize("NFKC", source_spec) == normalize("NFKC", target_spec)
        else:
            dimensions = dimension_identity(source_spec)
            matches = (dimensions == dimension_identity(target_spec) if dimensions
                       else text_identity(source_spec) == text_identity(target_spec))
        if not matches:
            conflicts.append("规格")
        declared_source = dimension_unit(source.get("dimension_unit"))
        embedded_source = dimension_unit(source_spec)
        declared_target = dimension_unit(target.get("dimension_unit"))
        embedded_target = dimension_unit(target.get("specification"))
        source_unit = declared_source or embedded_source
        target_unit = declared_target or embedded_target or "cm"
        if (declared_source and embedded_source and declared_source != embedded_source) or (declared_target and embedded_target and declared_target != embedded_target):
            conflicts.append("尺寸单位")
        if source_unit and source_unit != target_unit:
            if "尺寸单位" not in conflicts:
                conflicts.append("尺寸单位")
    return conflicts
