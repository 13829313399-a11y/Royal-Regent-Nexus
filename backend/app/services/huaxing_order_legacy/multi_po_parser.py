from __future__ import annotations

import io
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

import pdfplumber
from openpyxl import load_workbook

from app.services.customer_order_ocr import read_scanned_order_pdf


CLIENTS = {
    "maxx": "Maxx",
    "shushupapa": "Shushupapa",
    "barter": "Barter",
}


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _number(value: Any) -> float | int | None:
    text = re.sub(r"[^\d.\-]", "", str(value or ""))
    if not text or text in {"-", "."}:
        return None
    try:
        number = float(text)
        return int(number) if number.is_integer() else number
    except ValueError:
        return None


def _iso_date(value: Any) -> str | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    text = _clean(value).replace("年", "-").replace("月", "-").replace("日", "")
    text = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", text, flags=re.I)
    text = re.sub(r"\s+,", ",", text)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d %B %Y", "%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    match = re.search(r"(20\d{2})[./-](\d{1,2})[./-](\d{1,2})", text)
    if match:
        return f"{match.group(1)}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
    match = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](20\d{2})", text)
    if match:
        return f"{match.group(3)}-{int(match.group(2)):02d}-{int(match.group(1)):02d}"
    match = re.search(
        r"(\d{1,2})\s+([A-Za-z]+),?\s+(20\d{2})",
        text,
        re.I,
    )
    if match:
        return _iso_date(f"{match.group(1)} {match.group(2)} {match.group(3)}")
    return None


def _pdf_bytes(source: str | Path | bytes | BinaryIO) -> bytes:
    if isinstance(source, bytes):
        return source
    if isinstance(source, (str, Path)):
        return Path(source).read_bytes()
    position = source.tell() if hasattr(source, "tell") else None
    payload = source.read()
    if position is not None and hasattr(source, "seek"):
        source.seek(position)
    return payload


def _ocr_contract_page(pytesseract_module, image, language: str) -> str:
    dense = pytesseract_module.image_to_string(
        image,
        lang=language,
        config="--oem 3 --psm 6 -c preserve_interword_spaces=1",
        timeout=30,
    )
    if _barter_header_complete(dense):
        # A complete printed Barter header needs no second reading. Keep the
        # sparse fallback for ambiguous characters and every other PO layout.
        return dense
    # A sparse second pass over the contract header/customer band is especially
    # useful for distinguishing 8/9 in Walmart PO numbers without doubling the
    # OCR cost for the full page.
    with image.crop((0, int(image.height * 0.16), image.width, int(image.height * 0.48))) as header_band:
        sparse = pytesseract_module.image_to_string(
            header_band,
            lang=language,
            config="--oem 3 --psm 11",
            timeout=15,
        )
    return dense + "\n" + sparse


def _barter_header_complete(text: str) -> bool:
    if not re.search(r"\bCONTRACT\s*#\s*:?\s*TNT\s*/\s*F\s*\d{5}\b", text, re.I):
        return False
    customer_lines = [line for line in text.splitlines() if re.match(r"\s*CUSTOMER\s*[:=]", line, re.I)]
    customer_pos = {
        match.group(1)
        for line in customer_lines
        for match in re.finditer(r"\(\s*(\d{10})\s*\)", line)
    }
    delivery = _search(
        r"DELIVERY\s*[:<#]?\s*([A-Z]{3,9}[\s.\-]*\d{1,2}\s*,?\s*20\d{2})", text,
    )
    # The sparse pass historically repairs Walmart's 0990 prefix when dense
    # OCR reports 0980. Preserve that targeted fallback even though all ten
    # characters happen to be numeric.
    return (len(customer_pos) == 1 and not next(iter(customer_pos)).startswith("0980")
            and bool(_iso_date(delivery)))


def read_pdf_pages(
    source: str | Path | bytes | BinaryIO,
    *,
    min_native_chars_per_page: int = 40,
    max_pages: int = 60,
    x_tolerance: float = 2,
    y_tolerance: float = 3,
) -> tuple[list[str], bool]:
    """Read native PDF text, falling back to bounded page-preserving OCR."""
    content = _pdf_bytes(source)
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        if len(pdf.pages) > max_pages:
            raise ValueError(f"扫描 PDF 最多支持 {max_pages} 页，当前为 {len(pdf.pages)} 页")
        pages = [(page.extract_text(x_tolerance=x_tolerance, y_tolerance=y_tolerance) or "") for page in pdf.pages]
    if not pages:
        raise ValueError("PDF 没有页面")
    native_chars = sum(len(re.sub(r"\s+", "", page)) for page in pages)
    if native_chars >= len(pages) * min_native_chars_per_page:
        return pages, False

    return read_scanned_order_pdf(content, len(pages)), True


def read_pdf(source: str | Path | bytes | BinaryIO) -> tuple[str, int]:
    pages, _ = read_pdf_pages(source)
    return "\n".join(pages), len(pages)


def detect_client(text: str, filename: str = "") -> str:
    haystack = f"{filename}\n{text}".upper()
    if any(token in haystack for token in ("SHUSHUPAPA", "SHU SHU PAPA", "PRICESMART")):
        return "shushupapa"
    if any(token in haystack for token in ("MAXX MARKETING", "PO-HK-", "MAXX")):
        return "maxx"
    if any(token in haystack for token in ("BARTER", "TNT", "WAL-MART", "WALMART")):
        return "barter"
    return ""


def _search(pattern: str, text: str, flags: int = re.I) -> str:
    match = re.search(pattern, text, flags)
    return _clean(match.group(1)) if match else ""


def _base_result(client: str, filename: str, pages: int = 0) -> dict[str, Any]:
    return {
        "client": client,
        "client_name": CLIENTS.get(client, "待识别"),
        "filename": filename,
        "pages": pages,
        "po_number": "",
        "customer_po": "",
        "po_date": None,
        "ship_date": None,
        "inspection_date": None,
        "project": "",
        "project_no": "",
        "customer": CLIENTS.get(client, ""),
        "shipment_note": "",
        "lines": [],
        "warnings": [],
        "confidence": "high",
    }


def _parse_maxx(text: str, filename: str, pages: int) -> dict[str, Any]:
    result = _base_result("maxx", filename, pages)
    result.update({
        "po_number": _search(r"P\.\s*O\.\s*NO\.\s*([^\s(]+)", text),
        "po_date": _iso_date(_search(r"P\.\s*O\.\s*DATE\s+([^\n]+)", text)),
        "ship_date": _iso_date(_search(r"\bDELIVERY\s+(\d{1,2}/\d{1,2}/20\d{2})", text)),
        "customer_po": _search(r"CUSTOMER\s*/\s*PO#\s+([^\n]+)", text),
        "project": _search(r"Project#\s+([^\n]+)", text),
        "shipment_note": _search(r"SPECIAL REMARKS:\s*([^\n]+)", text),
        "customer": "MAXX",
    })
    result["project_no"] = _search(r"Project#\s+([A-Z0-9-]+)", text)
    currency_headers = set(re.findall(r"\b([A-Z]{3})\s+UNIT\s+PRICE\s+([A-Z]{3})\s+AMOUNT\b", text.upper()))
    if currency_headers == {("USD", "USD")}:
        result["source_currency"] = "USD"
    line_re = re.compile(
        r"(?m)^(\d{6}(?:-\d+)?)\s+(.+?)\s+([\d,]+)\s+(Pieces?|PCS|Sets?|Set|Lot)\s+([\d,.]+)\s+([\d,.]+)\s*$",
        re.I,
    )
    for match in line_re.finditer(text):
        item, description = match.group(1), _clean(match.group(2))
        result["lines"].append({
            "item_code": item,
            "description": description,
            "quantity": _number(match.group(3)),
            "unit": match.group(4),
            "unit_price": _number(match.group(5)),
            "amount": _number(match.group(6)),
            "is_charge": item == "510080" or "tooling" in description.lower(),
        })
    known = {(line["item_code"], line["description"]) for line in result["lines"]}
    no_unit_re = re.compile(
        r"(?m)^(\d{6}(?:-\d+)?)\s+(.+?)\s+([\d,]+)\s+([\d,.]+)\s+([\d,.]+)\s*$",
        re.I,
    )
    for match in no_unit_re.finditer(text):
        key = (match.group(1), _clean(match.group(2)))
        if key in known:
            continue
        result["lines"].append({
            "item_code": match.group(1), "description": key[1],
            "quantity": _number(match.group(3)), "unit": "",
            "unit_price": _number(match.group(4)), "amount": _number(match.group(5)),
            "is_charge": match.group(1) == "510080" or "tooling" in key[1].lower(),
        })
    if not result["lines"]:
        result["warnings"].append("未从 Maxx PO 识别到产品行，请人工核对原文件。")
    if result["shipment_note"] and "ship" in result["shipment_note"].lower():
        dates = re.findall(r"\b(\d{1,2}\s+[A-Za-z]+,?\s+20\d{2})", result["shipment_note"])
        if dates:
            result["ship_date"] = _iso_date(dates[-1]) or result["ship_date"]
    return result


def _normalise_excel_header(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", _clean(value).upper())


def _right_value(values: list[Any], label_col: int) -> Any:
    for value in values[label_col + 1:]:
        if value not in (None, ""):
            return value
    return ""


def _label_value(rows: list[list[Any]], labels: tuple[str, ...]) -> Any:
    wanted = tuple(_normalise_excel_header(label) for label in labels)
    for values in rows:
        for col, value in enumerate(values):
            text = _clean(value)
            normalised = _normalise_excel_header(text)
            if not text:
                continue
            for raw_label, label in zip(labels, wanted):
                if normalised == label:
                    return _right_value(values, col)
                # SPECIAL REMARKS 等字段常把标签和值放在同一合并单元格。
                if normalised.startswith(label) and ":" in text:
                    tail = text.split(":", 1)[1].strip()
                    if tail:
                        return tail
    return ""


def _maxx_excel_lines(rows: list[list[Any]]) -> list[dict[str, Any]]:
    header_row = -1
    columns: dict[str, int] = {}
    aliases = {
        "item_code": ("ITEMNO",),
        "description": ("ITEMDESCRIPTION", "DESCRIPTION"),
        "quantity": ("QUANTITY",),
        "unit": ("UM", "UNIT"),
        "unit_price": ("USDUNITPRICE", "UNITPRICE"),
        "amount": ("USDAMOUNT", "AMOUNT"),
    }
    for row_no, values in enumerate(rows):
        current: dict[str, int] = {}
        for col, value in enumerate(values):
            token = _normalise_excel_header(value)
            for field, names in aliases.items():
                if token in names and field not in current:
                    current[field] = col
                    break
        if {"item_code", "description", "quantity"}.issubset(current):
            header_row = row_no
            columns = current
            break
    if header_row < 0:
        return []

    header = rows[header_row]
    usd_prices = all(field in columns and _normalise_excel_header(header[columns[field]]) == label
                     for field, label in (("unit_price", "USDUNITPRICE"), ("amount", "USDAMOUNT")))
    result: list[dict[str, Any]] = []
    for values in rows[header_row + 1:]:
        item = _clean(values[columns["item_code"]]) if columns["item_code"] < len(values) else ""
        description = _clean(values[columns["description"]]) if columns["description"] < len(values) else ""
        quantity = (
            _number(values[columns["quantity"]])
            if columns["quantity"] < len(values)
            else None
        )
        if item.upper().startswith(("TOTAL", "PAYMENT", "SPECIAL", "TERMS")):
            break
        if not item and not description and quantity is None:
            continue
        if not item or not description or quantity is None:
            continue
        unit = (
            _clean(values[columns["unit"]])
            if "unit" in columns and columns["unit"] < len(values)
            else ""
        )
        unit_price = (
            _number(str(values[columns["unit_price"]]))
            if "unit_price" in columns and columns["unit_price"] < len(values)
            else None
        )
        amount = (
            _number(str(values[columns["amount"]]))
            if "amount" in columns and columns["amount"] < len(values)
            else None
        )
        result.append({
            "item_code": item,
            "description": description,
            "quantity": quantity,
            "unit": unit,
            "unit_price": unit_price,
            "amount": amount,
            "source_currency": "USD" if usd_prices else "",
            "is_charge": item == "510080" or "tooling" in description.lower(),
        })
    return result


def _parse_maxx_excel(rows: list[list[Any]], filename: str) -> dict[str, Any]:
    result = _base_result("maxx", filename)
    po_raw = _clean(_label_value(rows, ("P.O. NO.", "PO NO.", "PONO")))
    po_match = re.search(r"\b(PO-[A-Z0-9-]+)\b", po_raw, re.I)
    project = _clean(_label_value(rows, ("PROJECT#", "PROJECT NO.")))
    project_no = _search(r"^([A-Z0-9-]+)", project)
    delivery = _clean(_label_value(rows, ("DELIVERY MANUFACTURER CODE", "DELIVERY")))
    remarks = _clean(_label_value(rows, ("SPECIAL REMARKS",)))
    shipment_dates = re.findall(
        r"\b(?:\d{1,2}[./-]\d{1,2}[./-]20\d{2}|\d{1,2}\s+[A-Za-z]+,?\s+20\d{2})\b",
        remarks,
        re.I,
    )
    result.update({
        "po_number": (
            po_match.group(1).upper()
            if po_match
            else (po_raw.split()[0] if po_raw else "")
        ),
        "po_date": _iso_date(_label_value(rows, ("P.O. DATE", "PO DATE"))),
        "ship_date": (
            _iso_date(shipment_dates[-1])
            if shipment_dates
            else _iso_date(delivery)
        ),
        "customer_po": _clean(_label_value(rows, ("CUSTOMER/ PO#", "CUSTOMER PO#"))),
        "project": project,
        "project_no": project_no,
        "shipment_note": remarks,
        "customer": "MAXX",
        "lines": _maxx_excel_lines(rows),
    })
    if not result["lines"]:
        result["confidence"] = "low"
        result["warnings"].append(
            "已识别为 Maxx Excel，但没有读到 ITEM NO./QUANTITY 产品明细；未生成空白新单。"
        )
    return result


_SHUSHUPAPA_DATE = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
    r"\s*\d{1,2}(?:st|nd|rd|th)?\s*,?\s*20\d{2}"
)


def _shushupapa_date(value: str) -> str | None:
    match = re.fullmatch(
        r"([A-Za-z]+)\s*(\d{1,2})(?:st|nd|rd|th)?\s*,?\s*(20\d{2})",
        _clean(value), re.I,
    )
    if not match:
        return None
    month, day, year = match.groups()
    if month.lower() == "sept":
        month = "Sep"
    return _iso_date(f"{month} {day}, {year}")


def _shushupapa_section(text: str, label: str, following: str) -> re.Match | None:
    return re.search(
        rf"(?:{label})\s*:\s*:?[ \t]*(.*?)(?=(?:{following})\s*:|$)",
        text, re.I | re.S,
    )


def _shushupapa_amount_words(value: str) -> int | None:
    """Read only a complete English dollars/cents amount; return integer cents."""
    match = re.fullmatch(
        r"([A-Za-z -]+)\s+Dollars?(?:\s+and\s+([A-Za-z -]+)\s+Cents?)?\.?",
        _clean(value), re.I,
    )
    if not match:
        return None
    small = dict(zip(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
        range(20),
    ))
    small.update(dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10))))

    def under_thousand(tokens: list[str]) -> int | None:
        if not tokens:
            return None
        value = 0
        if len(tokens) >= 2 and tokens[1] == "hundred":
            if small.get(tokens[0], 0) not in range(1, 10):
                return None
            value = small[tokens[0]] * 100
            tokens = tokens[2:]
            if tokens[:1] == ["and"]:
                tokens = tokens[1:]
            if not tokens:
                return value
        if len(tokens) == 1 and tokens[0] in small:
            return value + small[tokens[0]]
        if (len(tokens) == 2 and small.get(tokens[0], 0) in range(20, 100, 10)
                and small.get(tokens[1], 0) in range(1, 10)):
            return value + small[tokens[0]] + small[tokens[1]]
        return None

    def integer(words: str) -> int | None:
        tokens = words.lower().replace("-", " ").split()
        total = 0
        last_scale = 10**9
        while any(word in {"thousand", "million"} for word in tokens):
            index = next(index for index, word in enumerate(tokens) if word in {"thousand", "million"})
            scale = {"thousand": 1000, "million": 1000000}[tokens[index]]
            group = under_thousand(tokens[:index])
            if not group or scale >= last_scale:
                return None
            total += group * scale
            last_scale = scale
            tokens = tokens[index + 1:]
            if tokens[:1] == ["and"]:
                tokens = tokens[1:]
        if not tokens:
            return total or None
        remainder = under_thousand(tokens)
        return total + remainder if remainder is not None else None

    dollars = integer(match.group(1))
    cents = integer(match.group(2)) if match.group(2) else 0
    if dollars is None or cents is None or not 0 <= cents < 100:
        return None
    return dollars * 100 + cents


def _parse_shushupapa(text: str, filename: str, pages: int) -> dict[str, Any]:
    result = _base_result("shushupapa", filename, pages)
    # The native template uses separate bullet glyphs between wrapped lines.
    # Remove only those glyphs, retaining page separators for source evidence.
    text = re.sub(r"[•\uf0b7]", "", text)
    compact = re.sub(r"\s+", "", text).upper()
    customer = "BJs" if "BJSCDU" in compact else (
        "Price Smart" if "PRICESMART" in compact else "SHUSHUPAPA"
    )
    destination_match = _shushupapa_section(
        text, r"Destination\s*&\s*Shipping", r"Incoterms|Quality\s*&\s*Compliance",
    )
    destination = _clean(destination_match.group(1)) if destination_match else ""
    terminal_po = re.search(
        r"^[ \t]*(Costco|Price[ \t]*Smart|Meijer)[ \t]+PO[ \t]*(?:\r?\n[ \t]*)?Number[ \t]*:[ \t]*"
        r"(?:(?:\r?\n[ \t]*)?((?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]*)(?=[ \t]*(?:\r?\n|\f|$)))?",
        text, re.I | re.M,
    )
    terminal_retailer = terminal_po.group(1).casefold() if terminal_po else ""
    terminal_number = (terminal_po.group(2) or "") if terminal_po else ""
    if re.match(r"Meijer\b", destination, re.I) or (not destination and terminal_retailer == "meijer"):
        customer = "Meijer"
    elif re.search(r"Costco", destination, re.I) or terminal_retailer == "costco":
        customer = "Costco"
    country = _search(
        r"(?:Costco\s*Wholesale|Meijer|Destination\s*Country\s*:)\s*(Japan|Canada|Australia|United\s*Kingdom|United\s*States|USA|UK)\b",
        destination,
    )
    # Anchor to the labelled supplier PO line so a terminal customer PO can
    # never become the supplier identity if the first header is missing.
    po_match = re.search(r"^\s*PO\s*Number\s*:\s*([A-Z0-9-]+)", text, re.I | re.M)
    issue_match = re.search(rf"Issue\s*Date\s*:\s*({_SHUSHUPAPA_DATE})", text, re.I)
    delivery_match = _shushupapa_section(
        text, r"Delivery\s*Date", r"Destination\s*&\s*Shipping|Incoterms|Quality\s*&\s*Compliance",
    )
    # Older BJs/PriceSmart PDFs print only the 'on or before' sentence.
    delivery_text = delivery_match.group(1) if delivery_match else text
    ship_match = re.search(rf"\bon\s*(?:or\s*before\s*)?({_SHUSHUPAPA_DATE})", delivery_text, re.I)
    quality_match = _shushupapa_section(
        text, r"Quality\s*&\s*Compliance", r"Packaging\s*&\s*Marking|Payment\s*Terms",
    )
    quality_text = _clean(quality_match.group(1)).rstrip(" -") if quality_match else ""
    quality_parts = re.split(r"(?<=[.!?])\s+", quality_text, maxsplit=1)
    standard = quality_parts[0]
    quality_notes = quality_parts[1] if len(quality_parts) > 1 else ""
    packaging_match = _shushupapa_section(
        text, r"Packaging\s*&\s*Marking", r"Payment\s*Terms|Intellectual\s*Property",
    )
    packaging = _clean(packaging_match.group(1)) if packaging_match else ""
    master_matches = list(re.finditer(r"Master\s*Carton\s*Packed\s*(?:with|:)\s*(\d+)\s*pcs?\b", text, re.I))
    master_packs = {int(match.group(1)) for match in master_matches if int(match.group(1)) > 0}
    if len(master_packs) > 1:
        raise ValueError("Shushupapa PO 的 Master Carton 装箱数量互相冲突，请核对原单。")

    result.update({
        "po_number": po_match.group(1) if po_match else "",
        "customer_po": terminal_number,
        "po_date": _shushupapa_date(issue_match.group(1)) if issue_match else None,
        "ship_date": _shushupapa_date(ship_match.group(1)) if ship_match else None,
        "customer": customer,
        "country": country,
        "destination": destination,
        "standard": standard,
    })
    lineage: dict[str, Any] = {}

    def evidence(field: str, match: re.Match | None, raw: str | None = None) -> None:
        if match:
            lineage[field] = {
                "source": "po_pdf", "source_file": filename,
                "page": text[:match.start()].count("\f") + 1,
                "raw_text": _clean(raw if raw is not None else match.group(0)),
            }

    evidence("po_number", po_match)
    evidence("customer_po", terminal_po)
    evidence("po_date", issue_match)
    evidence("ship_date", delivery_match, ship_match.group(0) if ship_match else None)
    evidence("country", destination_match)
    evidence("customer", destination_match or terminal_po)
    evidence("standard", quality_match, quality_text)
    result["source_lineage"] = lineage

    # Restrict row detection to the item table, not eight-digit numbers in
    # terms/addresses. More than one product requires a supported row parser.
    end = re.search(r"Total\s*Order\s*Value|Terms\s*and\s*Conditions", text, re.I)
    item_text = text[:end.start()] if end else text
    starts = list(re.finditer(r"^\s*(\d{8})(?=\s)", item_text, re.M))
    if len(starts) > 1:
        raise ValueError("Shushupapa PO 含多条产品明细，当前版式未支持逐行定位；请核对原单，不能只导入首项。")
    if not starts:
        result["confidence"] = "low"
        result["warnings"].append("未定位到 Shushupapa 产品明细行。")
        return result
    row_text = item_text[starts[0].end():].strip()
    # A second numeric detail is still a second product when its SKU format
    # is unsupported. Do not absorb it into the first product's description.
    numeric_details = re.findall(
        r"\b\d[\d,]*\s*(?:pcs)?\s+\$?\d[\d,.]*[^\n]*?USD\s*\$?\d[\d,.]*",
        row_text, re.I,
    )
    if len(numeric_details) > 1:
        raise ValueError("Shushupapa PO 含多条产品明细或未支持的货号格式；请核对原单，不能只导入首项。")
    line = re.search(
        r"(?s)^(.+?)\s+([\d,]+)\s*(?:pcs)?\s+\$?([\d,.]+)\s*(.*?)"
        r"USD\s*\$?([\d,.]+)(.*)$", row_text, re.I,
    )
    if not line:
        result["confidence"] = "low"
        result["warnings"].append("未定位到 Shushupapa 产品数量、单价和金额，请核对原单表格。")
        return result
    description, quantity, price, first_pack, amount, continuation = line.groups()
    # In the six-column native template the description and casepack may
    # continue below the numeric row. Split only at explicit packing words.
    pack_continuation = re.search(
        r"\d+\s*(?:pcs?\s*(?:per|Darth|Storm)|[- ]*Vader|[- ]*Trooper)|\b(?:POD|CDU)\s*\.?\s*$",
        continuation, re.I | re.S,
    )
    if customer == "Meijer" and re.fullmatch(r"\d+\s*pcs?\s+Per", _clean(first_pack), re.I):
        pack_continuation = re.search(r"\bTray\.?\s*$", continuation, re.I) or pack_continuation
    if pack_continuation:
        description += " " + continuation[:pack_continuation.start()]
        casepack = _clean(first_pack + " " + continuation[pack_continuation.start():])
    else:
        description += " " + continuation
        casepack = _clean(first_pack)
    base_line = _shushupapa_product_line(
        source_item=starts[0].group(1), description=_clean(description),
        quantity=quantity, unit_price=price, amount=amount,
        casepack=casepack, customer=customer,
    )
    base_line.update({
        "customer": customer, "country": country, "standard": standard,
        "source_currency": "USD",
        "source_page": text[:starts[0].start()].count("\f") + 1,
        "source_warnings": [], "source_lineage": lineage,
    })
    for field in ("quantity", "unit_price", "amount", "description"):
        lineage[field] = {
            "source": "po_pdf", "source_file": filename, "page": base_line["source_page"],
            "raw_text": _clean(starts[0].group(1) + " " + row_text),
        }
    if quality_notes:
        base_line["shipment_note"] = "；".join(filter(None, (base_line["shipment_note"], quality_notes)))
        base_line["remarks"] = quality_notes
        evidence("remarks", quality_match, quality_text)
    result["source_currency"] = "USD"
    lineage["source_currency"] = {
        "source": "po_pdf", "source_file": filename, "page": base_line["source_page"],
        "raw_text": "USD " + amount,
    }
    if master_packs:
        master_pack = next(iter(master_packs))
        factory_pack, external_pack = _shushupapa_mixed_packs(casepack)
        mixed_total = factory_pack + external_pack if factory_pack is not None and external_pack is not None else None
        # PriceSmart's established schedule outer_pack counts only this
        # factory's pieces. The physical carton also contains external pieces.
        if mixed_total is not None and mixed_total != master_pack:
            raise ValueError("Shushupapa PO 的混装比例与 Master Carton 装箱数量冲突，请核对原单。")
        if base_line.get("outer_pack") is None:
            base_line["outer_pack"] = master_pack
            qty = base_line.get("quantity")
            base_line["cartons"] = int(qty / master_pack) if qty is not None and qty % master_pack == 0 else None
        evidence("master_carton", master_matches[0])
        if mixed_total is None:
            evidence("outer_pack", master_matches[0])
        else:
            lineage["outer_pack"] = {
                "source": "po_pdf", "source_file": filename,
                "page": base_line["source_page"], "raw_text": casepack,
                "rule": "Price Smart 按本厂装量" if customer == "Price Smart" else "本厂与外厂装量合计",
            }
    if casepack:
        # POD is the printed packaging description; it does not on its own
        # establish a master-carton quantity or a special colour-box type.
        color_box = re.sub(r"(\d+)\s*pcs?\s*Per\s*POD\.?", r"；\1 pcs/POD", casepack, flags=re.I)
        base_line["color_box"] = color_box.replace(" ；", "；").strip("； ")
        lineage["color_box"] = {
            "source": "po_pdf", "source_file": filename,
            "page": base_line["source_page"], "raw_text": casepack,
        }
    tba = re.search(r"(?:Final\s*)?carton\s*markings\s*and\s*label\s*specifications\s*are\s*TBA\s*\(To\s*Be\s*Advised\)", packaging, re.I)
    if tba:
        note = _clean(tba.group(0)) + "."
        base_line.update({"label": "TBA（待客户提供）", "box_mark": "TBA（待客户提供）"})
        base_line["remarks"] = "；".join(filter(None, (base_line.get("remarks"), note)))
        base_line["shipment_note"] = "；".join(filter(None, (base_line["shipment_note"], note)))
        base_line["source_warnings"].append("PO 的箱唛和标签为 TBA（待客户提供），需确认后补充。")
        evidence("label", packaging_match, note)
        evidence("box_mark", packaging_match, note)
    if customer == "Meijer" and terminal_retailer == "meijer" and not terminal_number:
        base_line["source_warnings"].append("原单 Meijer PO Number 栏留空，客户 PO 待补。")

    words_match = _shushupapa_section(text, r"Total\s*Order\s*Value", r"Terms\s*and\s*Conditions|(?:Costco|Price\s*Smart|Meijer)\s*PO\s*Number")
    if words_match:
        words = _clean(words_match.group(1))
        # 'Terms and Conditions' is a heading without a colon in this layout.
        words = re.split(r"Terms\s*and\s*Conditions", words, flags=re.I)[0].strip()
        words_amount = _shushupapa_amount_words(words)
        if words_amount is not None and abs(words_amount / 100 - float(base_line["amount"])) > 0.005:
            warning = (
                f"PO 金额大写为 USD {words_amount / 100:,.2f}，与明细金额 USD {float(base_line['amount']):,.2f} 不一致；"
                "保留原明细数量、单价和金额，请人工核对原单。"
            )
            base_line["amount_words_conflict"] = True
            base_line["source_warnings"].append(warning)
            result["confidence"] = "low"
            evidence("amount_words", words_match, words)
    result["warnings"].extend(base_line["source_warnings"])
    shipments = [
        (_iso_date(ship.group(1)), _number(ship.group(2)))
        for ship in re.finditer(r"(?m)^(\d{1,2}/\d{1,2}/20\d{2})\s+([\d,]+)\s*$", text)
    ]
    if customer == "BJs" and shipments:
        result["lines"] = _split_shushupapa_shipments(base_line, result["po_number"], shipments)
    else:
        base_line.update({"po_number": result["po_number"], "ship_date": result["ship_date"]})
        result["lines"] = [base_line]
    return result


def _shushupapa_header_columns(rows: list[list[Any]]) -> tuple[int, dict[str, int]]:
    aliases = {
        "item_code": ("ITEM", "ITEMNO"),
        "description": ("DESCRIPTION",),
        "quantity": ("QUANTITY",),
        "unit_price": ("UNITPRICE",),
        "casepack": ("CASEPACK",),
        "amount": ("TOTALAMOUNT",),
    }
    for row_no, values in enumerate(rows):
        current: dict[str, int] = {}
        for col, value in enumerate(values):
            token = _normalise_excel_header(value)
            for field, names in aliases.items():
                if token in names and field not in current:
                    current[field] = col
        if {"item_code", "description", "quantity", "unit_price"}.issubset(current):
            return row_no, current
    return -1, {}


def _shushupapa_mixed_packs(casepack: str) -> tuple[int | None, int | None]:
    upper_pack = casepack.upper()
    bjs_pack = re.search(
        r"(\d+)\s*PCS?\s*DARTH.*?(\d+)\s*PCS?\s*STORM", upper_pack, re.S,
    )
    price_pack = re.search(
        r"(\d+)\s*[- ]*\s*VADER.*?(\d+)\s*[- ]*\s*TROOPER", upper_pack, re.S,
    )
    match = bjs_pack or price_pack
    return (int(match.group(1)), int(match.group(2))) if match else (None, None)


def _shushupapa_product_line(
    *,
    source_item: Any,
    description: Any,
    quantity: Any,
    unit_price: Any,
    amount: Any,
    casepack: Any,
    customer: str,
) -> dict[str, Any]:
    source = _clean(source_item)
    product = _clean(description)
    pack = _clean(casepack)
    internal_item = source
    if source == "50002008":
        internal_item = "50002008"
    elif customer == "BJs" and source in {"50002010", "50002011"}:
        # 排期首页明确：BJs 带电款使用内部货号 50002011。
        internal_item = "50002011"
    elif source in {"50002010", "50002011"} and customer != "Meijer":
        internal_item = "50002010"

    factory_per_carton, external_per_carton = _shushupapa_mixed_packs(pack)

    qty = _number(quantity)
    price = _number(unit_price)
    parsed_amount = _number(amount)
    cartons = (
        int(qty / factory_per_carton)
        if qty is not None
        and factory_per_carton
        and float(qty).is_integer()
        and int(qty) % factory_per_carton == 0
        else None
    )
    external_quantity = (
        cartons * external_per_carton
        if cartons is not None and external_per_carton is not None
        else None
    )
    total_pack = (
        (
            factory_per_carton
            if customer == "Price Smart"
            else factory_per_carton + external_per_carton
        )
        if factory_per_carton is not None and external_per_carton is not None
        else None
    )
    return {
        "item_code": internal_item,
        "po_item_code": source,
        "description": product,
        "quantity": qty,
        "external_quantity": external_quantity,
        "unit": "pcs",
        "unit_price": price,
        "amount": parsed_amount,
        "inner_pack": factory_per_carton,
        "outer_pack": total_pack,
        "cartons": cartons,
        "casepack": pack,
        "shipment_note": (
            f"与外厂混装（本厂：{factory_per_carton}PCS+外厂：{external_per_carton}PCS）"
            if factory_per_carton is not None and external_per_carton is not None
            else ""
        ),
    }


def _split_shushupapa_shipments(
    base_line: dict[str, Any],
    po_number: str,
    shipments: list[tuple[str | None, float | int | None]],
) -> list[dict[str, Any]]:
    factory_pack = _number(base_line.get("inner_pack"))
    external_pack = (
        (_number(base_line.get("outer_pack")) or 0) - (factory_pack or 0)
        if base_line.get("outer_pack") is not None
        else None
    )
    # 跟单现有排期的分单号按走货日期升序编号；同日保持 PO 原顺序。
    ordered_shipments = sorted(
        enumerate(shipments),
        key=lambda entry: (entry[1][0] or "9999-12-31", entry[0]),
    )
    result = []
    for index, (_, (ship_date, cartons)) in enumerate(ordered_shipments, 1):
        if cartons is None:
            continue
        line = dict(base_line)
        quantity = cartons * factory_pack if factory_pack is not None else None
        line.update({
            "po_number": f"{po_number}-{index}",
            "ship_date": ship_date,
            "quantity": quantity,
            "external_quantity": (
                cartons * external_pack if external_pack is not None else None
            ),
            "cartons": cartons,
            "amount": (
                round(float(quantity) * float(line["unit_price"]), 2)
                if quantity is not None and line.get("unit_price") is not None
                else None
            ),
        })
        result.append(line)
    return result


def _parse_shushupapa_excel(
    rows: list[list[Any]],
    text: str,
    filename: str,
) -> dict[str, Any]:
    result = _base_result("shushupapa", filename)
    upper = text.upper()
    customer = "BJs" if "BJS CDU" in upper else (
        "Price Smart" if "PRICESMART" in upper else "SHUSHUPAPA"
    )
    po_number = _search(r"PO\s*Number:\s*([A-Z0-9-]+)", text)
    result.update({
        "po_number": po_number,
        "customer_po": _search(
            r"PriceSmart\s*PO\s*Number:\s*([A-Z0-9-]+)",
            text,
        ),
        "po_date": _iso_date(_search(
            r"Issue\s*Date:\s*([A-Za-z]+\s*\d{1,2}(?:st|nd|rd|th)?\s*,?\s*20\d{2})",
            text,
        )),
        "ship_date": _iso_date(_search(
            r"on\s+or\s+before\s+([A-Za-z]+\s*\d{1,2}(?:st|nd|rd|th)?\s*,?\s*20\d{2})",
            text,
        )),
        "customer": customer,
    })
    header_row, columns = _shushupapa_header_columns(rows)
    if header_row < 0:
        result["confidence"] = "low"
        result["warnings"].append(
            "已识别为 Shushupapa Excel，但未找到 Item # / Quantity 产品明细表头。"
        )
        return result

    base_line = None
    for values in rows[header_row + 1:]:
        item = (
            _clean(values[columns["item_code"]])
            if columns["item_code"] < len(values)
            else ""
        )
        if not re.fullmatch(r"\d{8}", item):
            continue
        base_line = _shushupapa_product_line(
            source_item=item,
            description=(
                values[columns["description"]]
                if columns["description"] < len(values)
                else ""
            ),
            quantity=(
                values[columns["quantity"]]
                if columns["quantity"] < len(values)
                else None
            ),
            unit_price=(
                values[columns["unit_price"]]
                if columns["unit_price"] < len(values)
                else None
            ),
            amount=(
                values[columns["amount"]]
                if "amount" in columns and columns["amount"] < len(values)
                else None
            ),
            casepack=(
                values[columns["casepack"]]
                if "casepack" in columns and columns["casepack"] < len(values)
                else ""
            ),
            customer=customer,
        )
        break
    if not base_line:
        result["confidence"] = "low"
        result["warnings"].append(
            "已识别为 Shushupapa Excel，但产品明细行为空。"
        )
        return result

    shipment_header = -1
    for row_no, values in enumerate(rows):
        row_text = " ".join(_clean(value) for value in values if value not in (None, ""))
        normalized = _normalise_excel_header(row_text)
        if "CARGOREADYDATE" in normalized and "CDUUNITQUANTITY" in normalized:
            shipment_header = row_no
            break
    shipments: list[tuple[str | None, float | int | None]] = []
    if shipment_header >= 0:
        for values in rows[shipment_header + 1:]:
            nonempty = [value for value in values if value not in (None, "")]
            if len(nonempty) < 2:
                if shipments:
                    break
                continue
            ship_date = _iso_date(nonempty[0])
            cartons = _number(nonempty[1])
            if ship_date and cartons is not None:
                shipments.append((ship_date, cartons))
            elif shipments:
                break

    if customer == "BJs" and shipments:
        result["lines"] = _split_shushupapa_shipments(
            base_line,
            po_number,
            shipments,
        )
        parsed_total = sum(
            float(line.get("quantity") or 0) for line in result["lines"]
        )
        po_total = float(base_line.get("quantity") or 0)
        if abs(parsed_total - po_total) > 0.0001:
            result["confidence"] = "low"
            result["warnings"].append(
                f"BJs 分批数量合计 {parsed_total:g} 与 PO 数量 {po_total:g} 不一致，请人工核对。"
            )
    else:
        base_line["po_number"] = po_number
        base_line["ship_date"] = result["ship_date"]
        result["lines"] = [base_line]

    if customer == "BJs" and base_line.get("po_item_code") != base_line.get("item_code"):
        result["warnings"].append(
            "BJs PO 的 Item # 50002010 已按当前排期规则映射为内部货号 50002011。"
        )
    return result


_BARTER_DIGIT_TRANSLATION = str.maketrans({
    "O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2",
    "S": "5", "$": "5", "§": "5", "G": "6", "T": "7", "B": "8",
})
_BARTER_PRODUCT_NAMES_ZH = {"AF QUICK DRAW": "绿色发声枪"}


def _barter_digits(value: Any) -> str:
    return re.sub(r"\D", "", _clean(value).upper().translate(_BARTER_DIGIT_TRANSLATION))


def _barter_number(value: Any) -> float | int | None:
    translated = _clean(value).upper().translate(_BARTER_DIGIT_TRANSLATION)
    return _number(translated)


def _barter_contract_range(filename: str, page_count: int) -> tuple[int, int] | None:
    match = re.search(r"TNT\s*(\d{5})\s*[-_]\s*(\d{5})", Path(filename).stem, re.I)
    if not match:
        return None
    start, end = int(match.group(1)), int(match.group(2))
    return (start, end) if end >= start and end - start + 1 == page_count else None


def _barter_customer_po(text: str) -> str:
    matches: list[str] = []
    for line in text.splitlines():
        upper = line.upper()
        if "CUSTOMER" not in upper:
            continue
        tail = upper.split("USA", 1)[-1]
        matches.extend(re.findall(r"\d{10}", _barter_digits(tail)))
    return next(
        (value for value in matches if value.startswith("0990")),
        next((value for value in matches if value.startswith("09")), matches[0] if matches else ""),
    )


def _barter_date_code(text: str, item_code: str) -> str:
    # Translate only an explicitly identified numeric field. Translating the
    # whole sentence destroys DATE CODE and can turn the trailing word TO into
    # digits. Handwritten punctuation is not evidence for a missing digit.
    candidates: set[str] = set()
    for line in text.upper().splitlines():
        line = re.sub(r"[‐‑‒–—−]", "-", line)
        match = re.search(r"\bWM\s*([0-9OQDISZBGL ]+)\s*RR\s*[-~]?\s*(.*)", line)
        if match:
            if _barter_digits(match.group(1)) != item_code:
                continue
            tail = match.group(2)
        else:
            match = re.search(r"\bDATE\s*C[O0]DE\s*[:#-]?\s*RR\s*[-~]?\s*(.*)", line)
            if not match:
                continue
            tail = match.group(1)
        digits = re.match(r"([0-9OQDISZBGL](?:\s*[0-9OQDISZBGL]){3})(?=\s|TO\b|$|[.,;])", tail)
        if digits:
            candidates.add(_barter_digits(digits.group(1)))
    return f"WM{item_code}RR-{next(iter(candidates))}" if len(candidates) == 1 else ""


def _barter_scan_line(text):
    """Read one printed line independently of ticks, box counts and sparse OCR fragments."""
    rows = re.findall(
        r'(?im)^[ \t]*([0-9BOIS]{4,})[ \t]+([^\n]+?)[ \t]+'
        r'(\d{1,3}(?:(?:,[ \t]*|[ \t]+)\d{3})+|\d+)[ \t]+PCS[ \t]+[_ (]*'
        r'(\d{1,3})[.,]{1,2}(\d{4})[ \t]*/[ \t]*P[CO][S3]([^\n]*)', text)
    if not rows:
        return None
    if len(set(rows)) != 1:
        return ()  # two readings with incompatible detail lines
    item, name, units, whole, fraction, tail = rows[0]
    # Require grouped thousands and an explicit cents separator. A partial
    # amount should not be divided by the quantity to replace a printed price.
    amount = re.fullmatch(r'[\s一_|~+«—),*✓v-]*(\d{1,3}(?:,\s*\d{3})*|\d+)\s*[.,]\s*(\d{2})[^\d]*', tail)
    total = float(re.sub(r'\D', '', amount[1]) + '.' + amount[2]) if amount else None
    price, qty = float(whole + '.' + fraction), int(re.sub(r'\D', '', units))
    if ',' not in units and len(units.split()) > 1:
        # The leading digits may belong to the model name, not the quantity.
        suffix = int(units.split()[-1])
        if total is None:
            return ()
        if abs(suffix * price - total) < 0.005:
            name, qty = name + ' ' + units.rsplit(None, 1)[0], suffix
        elif abs(qty * price - total) >= 0.005:
            return ()
    return _barter_digits(item), _clean(name).upper(), qty, price, total


def _barter_printed_sku(text, item):
    """A second reading must agree with a valid UPC and the printed WM code."""
    codes = set(re.findall(r'(?i)\bDATE\s+C[O0]DE\s*:?\s*WMS?(\d{5})RR[-~\s]', text))
    candidates = set()
    for prefix, code, check in re.findall(
            r'(?i)\bUPC\s*:\s*[0O][~-]+([\d.]{5,6})[~-]+(\d{5})[~-]+(\d)\b', text):
        digits = '0' + prefix.replace('.', '') + code + check
        if len(digits) == 12 and sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(digits)) % 10 == 0:
            candidates.add(code)
    if len(candidates) == 1 and candidates == codes:
        candidate = candidates.pop()
        if _one_digit(candidate, item):
            return candidate
    return item


def _one_digit(a, b):
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1


def _barter_totals(text):
    return {float(re.sub(r'\D', '', integer) + '.' + cents) for integer, cents in
            re.findall(r'(?im)^[ \t]*TOTAL[ \t]*[:：]?[ \t]*(\d{1,3}(?:,[ \t]*\d{3})*)[.,][ \t]*(\d{2})\b', text)}


def _barter_sparse_amount(text, item, name, quantity, totals):
    # Require a second reading of the SAME item, description, unit price
    # and amount, plus a printed total. Freight is not a second reading.
    lines = [_clean(s).upper() for s in text.splitlines() if s.strip()]
    if len(totals) != 1:
        return None
    prices = set()
    for i in range(len(lines) - 3):
        if lines[i:i+2] != [item, name]:
            continue
        match = re.fullmatch(r'(\d{1,3}\.\d{4})\s*/\s*PCS', lines[i+2])
        if match and re.fullmatch(r'\d{1,3}(?:,\d{3})*\.\d{2}', lines[i+3]):
            amount = float(lines[i+3].replace(',', ''))
            price = float(match[1])
            if amount in totals and abs(quantity * price - amount) < 0.005:
                prices.add(price)
    return prices.pop() if len(prices) == 1 else None


def _checked_barter_figures(scanned, text, cartons, pack, warnings, page):
    def hold():
        warnings.append(f"第 {page} 页原件件数、箱规或金额不能唯一核实，保留原页待核对")
        return None, None, None, None

    if not scanned:
        return hold()
    item, name, qty, price, amount = scanned
    if not qty or not price or amount == 0:
        return hold()
    packed = (cartons * pack) if cartons and pack else None
    if amount is None:
        if packed and packed != qty:
            return hold()
        warnings.append(f"第 {page} 页行金额未能完整识别，按原单件数与单价计算，需核对")
    elif abs(qty * price - amount) >= 0.005:
        totals = _barter_totals(text)
        repeated = _barter_sparse_amount(text, item, name, qty, totals)
        implied_qty, implied_price = round(amount / price), round(amount / qty, 4)
        if repeated and _one_digit(f'{price:.4f}', f'{repeated:.4f}'):
            price = repeated
        elif totals and totals != {amount}:
            return hold()
        elif (cartons and _one_digit(str(qty), str(implied_qty))
              and (packed == implied_qty or (not pack and qty % cartons and implied_qty % cartons == 0))
              and abs(implied_qty * price - amount) < 0.005):
            qty = implied_qty
        elif (packed == qty and _one_digit(f'{price:.4f}', f'{implied_price:.4f}')
              and (totals or [(a, b) for a, b in zip(f'{price:.4f}', f'{implied_price:.4f}')
                              if a != b] == [('8', '6')])
              and abs(qty * implied_price - amount) < 0.005):
            price = implied_price
        else:
            return hold()
        warnings.append(f"第 {page} 页按原件复核扫描差异，件数 {qty}，单价 {price:g}，请核对")
    if (packed and packed != qty) or (cartons and qty % cartons) or (pack and qty % pack):
        warnings.append(f"第 {page} 页箱规与核实件数不符，保留 {qty} 件，箱规待核对")
        cartons = pack = None
    return qty, price, cartons, pack


def _parse_barter_page(
    text: str,
    *,
    page_number: int,
    expected_contract: str | None,
    ocr_used: bool,
) -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    contract_match = re.search(r"CONTRACT\s*[^\n]*?TNT\s*/?\s*F?\s*([0-9OQDISZTBG]{5})", text, re.I)
    parsed_contract = (
        f"TNT/F{_barter_digits(contract_match.group(1))}"
        if contract_match and len(_barter_digits(contract_match.group(1))) == 5
        else ""
    )
    contract = expected_contract or parsed_contract
    if expected_contract and parsed_contract and expected_contract != parsed_contract:
        warnings.append(f"第 {page_number} 页合同号 OCR 为 {parsed_contract}，已按文件名页序校正为 {expected_contract}")

    delivery = _search(
        r"DELIVERY\s*[:<#]?\s*([A-Z]{3,9}[\s.\-]*\d{1,2}\s*,?\s*20\d{2})",
        text,
    )
    ship_date = _iso_date(delivery)
    customer_po = _barter_customer_po(text)

    product_line = next((
        _clean(line) for line in text.splitlines()
        if re.search(r"\bP[CO]S\b", line, re.I) and re.search(r"/\s*P[CO]S", line, re.I)
    ), "")
    product_match = re.search(
        r"^\s*([A-Z0-9]{4,})\s+(.+?)\s+([0-9OQDISZTBG§$,]+)\s+P[CO]S\s+"
        r"[_(]*\s*([0-9OQDISZTBG§$,.]+)\s*/\s*P[CO]S[),]?\s+"
        r"(?:[-_]\s+)?([0-9OQDISZTBG§$,. ]+)",
        product_line,
        re.I,
    )
    item_code = _barter_digits(product_match.group(1)) if product_match else ""
    description = _clean(product_match.group(2)).upper() if product_match else ""
    scanned = _barter_scan_line(text) if ocr_used else None
    if scanned:
        item_code, description = scanned[:2]
        checked = _barter_printed_sku(text, item_code)
        if checked != item_code:
            warnings.append(f"第 {page_number} 页货号扫描为 {item_code}，UPC 与日期码均为 {checked}，请核对原单")
            item_code = checked
    known_product = next((
        name for name in _BARTER_PRODUCT_NAMES_ZH
        if name in description or name in text.upper()
    ), None)
    if known_product:
        description = known_product
        product_name_zh = _BARTER_PRODUCT_NAMES_ZH[known_product]
        if not item_code:
            warnings.append(f"第 {page_number} 页 {description} 的原单货号未能确认，请按原单补录。")
    else:
        product_name_zh = description

    parsed_quantity = _barter_number(product_match.group(3)) if product_match else None
    unit_price = _barter_number(product_match.group(4)) if product_match else None
    parsed_amount = _barter_number(product_match.group(5)) if product_match else None
    carton_match = re.search(r"\(\s*([0-9OQDISZTBG§$, ]+)\s+[CG]TN\s*\)", text, re.I)
    cartons = _barter_number(carton_match.group(1)) if carton_match else None
    pack_match = re.search(r"([0-9OQDISZTBG§$]+)\s+P[CO]\s+PER\s+MASTER", text, re.I)
    outer_pack = _barter_number(pack_match.group(1)) if pack_match else None
    quantity = parsed_quantity
    if scanned is not None:
        quantity, unit_price, cartons, outer_pack = _checked_barter_figures(
            scanned, text, cartons, outer_pack, warnings, page_number)
        parsed_amount = None if not scanned or quantity is None else scanned[4]
        if not scanned:
            item_code = ''
    elif ocr_used:
        # A partial scan must never replace a printed quantity using carton
        # counts or produce a new price by dividing a clipped amount.
        if ((cartons and outer_pack and quantity and cartons * outer_pack != quantity)
                or (parsed_amount is not None and quantity and unit_price
                    and abs(unit_price * quantity - parsed_amount) > 0.05)):
            warnings.append(f"第 {page_number} 页扫描不完整，件数与金额待核对")
            quantity = cartons = outer_pack = unit_price = parsed_amount = None
    else:
        if cartons and outer_pack:
            calculated_quantity = int(float(cartons) * float(outer_pack))
            if parsed_quantity is None or abs(float(parsed_quantity) - calculated_quantity) > 0.001:
                warnings.append(f"第 {page_number} 页数量已按箱数×装箱数校正为 {calculated_quantity}")
            quantity = calculated_quantity
        if quantity and parsed_amount:
            implied_price = round(float(parsed_amount) / float(quantity), 4)
            if (0 < implied_price < 1000 and
                    (unit_price is None or abs(float(unit_price) * float(quantity) - float(parsed_amount)) > 0.05)):
                warnings.append(f"第 {page_number} 页 HKD 单价已按行金额÷数量校正为 {implied_price:g}")
                unit_price = implied_price
    if unit_price is not None and not 0 < float(unit_price) < 1000:
        warnings.append(f"第 {page_number} 页 HKD 单价 OCR 异常，已留待历史排期或人工校正")
        unit_price = None
    amount = parsed_amount
    if quantity is not None and unit_price is not None:
        calculated_amount = round(float(quantity) * float(unit_price), 2)
        if parsed_amount is None or abs(float(parsed_amount) - calculated_amount) > 0.05:
            warnings.append(f"第 {page_number} 页金额已按数量×HKD单价校正为 {calculated_amount:.2f}")
        amount = calculated_amount

    line = {
        "po_number": contract,
        "customer_po": customer_po,
        "ship_date": ship_date,
        "item_code": item_code,
        "product_name_zh": product_name_zh,
        "description": description,
        "quantity": quantity,
        "unit": "pcs",
        "unit_price": unit_price,
        "amount": amount,
        "outer_pack": outer_pack,
        "cartons": cartons,
        "date_code": _barter_date_code(text, item_code) if item_code else "",
        "color_box": "英文盒（2026版本）" if "2026" in text and "GREEN BOX" in text.upper() else "",
        "customer_label": "RFID" if "RFID" in text.upper() else "",
        "label": "外箱利宝" if "CARTON LABEL" in text.upper() else "",
        "battery": "AA（2pcs）" if re.search(r"2\s+P[CO]S\s+.*AA", text, re.I) else "",
        "country": "WM USA",
        "source_page": page_number,
        "_ocr_used": ocr_used,
        "_ocr_reconciled": bool(warnings),
    }
    return line, warnings


def _parse_barter_pages(
    page_texts: list[str], filename: str, *, ocr_used: bool = False,
) -> dict[str, Any]:
    result = _base_result("barter", filename, len(page_texts))
    result["customer"] = "WM USA"
    contract_range = _barter_contract_range(filename, len(page_texts))
    page_warnings: list[str] = []
    pages = [_parse_barter_page(text, page_number=n, expected_contract=None, ocr_used=ocr_used)
             for n, text in enumerate(page_texts, 1)]
    counts = Counter(line['po_number'] for line, _ in pages)
    def signature(line):
        return tuple(line[k] for k in ('po_number', 'customer_po', 'item_code', 'quantity'))
    signatures = Counter(signature(line) for line, _ in pages)
    for page_number, (line, warnings) in enumerate(pages, 1):
        if contract_range:
            expected = f"TNT/F{contract_range[0] + page_number - 1}"
            actual = line['po_number']
            if actual != expected:
                if (not counts[expected] and (not actual or counts[actual] > 1) and
                        signatures[signature(line)] == 1 and line['item_code'] and line['quantity']):
                    line['po_number'] = expected
                    warnings.append(f"第 {page_number} 页合同号缺失或重读，按文件名暂列 {expected}，请核对原页")
                else:
                    warnings.append(f"第 {page_number} 页与文件名顺序不一致，保留原页合同号 {actual}，请核对")
        line['source_warnings'] = warnings
        page_warnings.extend(warnings)
        if line.get("po_number") or any(line.get(key) for key in ("item_code", "quantity", "customer_po")):
            result["lines"].append(line)
    if result["lines"]:
        first = result["lines"][0]
        result.update({
            "po_number": first.get("po_number") or "",
            "customer_po": first.get("customer_po") or "",
            "ship_date": first.get("ship_date"),
        })
    if ocr_used:
        result["confidence"] = "medium"
        result["warnings"].append(
            f"该 Barter 合同为扫描件，已逐页 OCR 提取 {len(page_texts)} 页；导出前请复核合同号、客户 PO、数量、日期码及 CRD。"
        )
    if contract_range:
        result["warnings"].append(
            f"文件名合同范围 TNT/F{contract_range[0]}–TNT/F{contract_range[1]} 共 {len(page_texts)} 页，逐页核对原单。"
        )
    if page_warnings:
        result["warnings"].append("；".join(page_warnings[:8]) + ("；其余校正详见逐行预览" if len(page_warnings) > 8 else ""))
    if not result["lines"]:
        result["confidence"] = "low"
        result["warnings"].append("未识别到 Barter 产品行，请核对合同版式。")
    return result


def _parse_barter(text: str, filename: str, pages: int) -> dict[str, Any]:
    """Backward-compatible entry point for native-text Barter documents."""
    return _parse_barter_pages(text.split("\f") if "\f" in text else [text], filename)


def _parse_excel(source: str | Path | bytes | BinaryIO, filename: str) -> dict[str, Any]:
    payload = io.BytesIO(source) if isinstance(source, bytes) else source
    wb = load_workbook(payload, data_only=True, read_only=True)
    try:
        text_parts: list[str] = []
        rows: list[list[Any]] = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                values = list(row)
                rows.append(values)
                text_parts.extend(_clean(v) for v in values if v not in (None, ""))
        text = "\n".join(text_parts)
        client = detect_client(text, filename)
        if client == "maxx":
            return _parse_maxx_excel(rows, filename)
        if client == "shushupapa":
            return _parse_shushupapa_excel(rows, text, filename)
        result = _base_result(client, filename)
        result["warnings"].append("Excel PO 已读取；字段版式不固定，导入前请在待确认表核对。")
        for values in rows:
            joined = " | ".join(_clean(v) for v in values if v not in (None, ""))
            if not result["po_number"]:
                result["po_number"] = _search(r"(?:P\.?O\.?\s*(?:NO\.?)?|PURCHASE ORDER NO\.?)\s*[:#]?\s*([A-Z0-9-]+)", joined)
        return result
    finally:
        wb.close()


def _check_line_math(result: dict[str, Any]) -> None:
    """自洽校验：逐行 数量×单价 = 行金额（所有客户统一走一遍）。"""
    for line in result.get("lines") or []:
        qty = _number(line.get("quantity")) or 0
        price = _number(line.get("unit_price")) or 0
        amount = _number(line.get("amount")) or 0
        if qty > 0 and price > 0 and amount > 0:
            expect = round(qty * price, 2)
            if abs(expect - amount) > 0.05:
                result.setdefault("warnings", []).append(
                    f"{line.get('item_code') or line.get('description', '')[:20]}: "
                    f"数量×单价({qty}×{price}={expect})与金额({amount})不符，请人工核对（注意是否有折扣）"
                )


def parse_po(source: str | Path | bytes | BinaryIO, filename: str = "") -> dict[str, Any]:
    name = filename or (Path(source).name if isinstance(source, (str, Path)) else "upload")
    if name.lower().endswith((".xlsx", ".xlsm")):
        result = _parse_excel(source, name)
        _check_line_math(result)
        return result
    content = _pdf_bytes(source)
    page_texts, ocr_used = read_pdf_pages(content)
    text = "\n".join(page_texts)
    pages = len(page_texts)
    client = detect_client(text, name)
    if client == "maxx":
        result = _parse_maxx(text, name, pages)
    elif client == "shushupapa":
        if not ocr_used:
            # This native template has close baselines and no literal space
            # glyphs. Other customer layouts retain their existing tolerances.
            page_texts, _ = read_pdf_pages(content, x_tolerance=1, y_tolerance=1)
        result = _parse_shushupapa("\f".join(page_texts), name, pages)
    elif client == "barter":
        result = _parse_barter_pages(page_texts, name, ocr_used=ocr_used)
    else:
        result = _base_result("", name, pages)
        result["confidence"] = "low"
        result["warnings"].append("无法自动识别客户，请在页面选择客户后再处理。")
    if not result.get("po_number"):
        result["warnings"].append("未识别到订单号。")
    _check_line_math(result)
    return result
