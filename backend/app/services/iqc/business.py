"""Read the mobile archive as written. No mobile write operations or monthly formula."""
import calendar
import re
import unicodedata
from datetime import date
from . import rules


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


LEGACY = {
    "performance": (
        ("交货期", 10), ("交货质量", 15), ("包装方法", 5), ("供方态度", 3),
        ("送货单填写", 3), ("送货时间", 5), ("内部运作", 5), ("交货数量", 5),
        ("采购员评估", 5), ("最高领导人评估", 4)),
    "assessment": (
        ("交货期", 10), ("交货质量", 15), ("包装方法", 5), ("供方态度", 5),
        ("送货单填写", 5), ("送货时间", 5), ("内部运作", 5), ("交货数量", 5),
        ("联络人员评估", 5)),
}


def fold(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def string(value):
    return value if isinstance(value, str) and value.strip() else None


def factory_ids_match(record, factory_id):
    """Legacy IDs are optional, but all supplied aliases must agree with the archive."""
    return all(part.get(key, factory_id) == factory_id
               for part in (record, record.get("rating") or {}) for key in ("factoryId", "factory_id"))


def iso_day(value):
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    return None


def checked_day(value):
    if not iso_day(value):
        raise Problem(400, "日期无效，请使用 YYYY-MM-DD")
    return value


def criteria(record, form):
    """A missing value, an unfinished form or inconsistent snapshot cannot publish a score."""
    if form in LEGACY:
        session = (record.get("sessions") or {}).get(form) or {}
        scores = session.get("scores")
        if session.get("finished") is not True or not isinstance(scores, list) or len(scores) != len(LEGACY[form]):
            return []
        fields = [dict(key=str(i), label=name, max=cap, score=scores[i], basis=None)
                  for i, (name, cap) in enumerate(LEGACY[form])]
    elif form == "rating":
        rating = record.get("rating") or {}
        if not isinstance(rating, dict) or rating.get("state") != "submitted" or not iso_day(rating.get("date")):
            return []
        standard, values = rating.get("standard") or {}, rating.get("items") or {}
        if not isinstance(standard, dict) or not string(standard.get("version")):
            return []
        definitions = standard.get("items")
        if not isinstance(definitions, list) or not definitions or not isinstance(values, dict):
            return []
        fields = []
        for field in definitions:
            if not isinstance(field, dict) or not string(field.get("key")):
                return []
            item = values.get(field["key"])
            if not isinstance(item, dict) or item.get("status") != "rated" or not string(field.get("label")):
                return []
            fields.append(dict(key=field["key"], label=field["label"], max=field.get("max"),
                               basis=string(field.get("basis")), score=item.get("score"),
                               reason=string(item.get("reason")), issueIds=item.get("issueIds", [])))
        if len({f["key"] for f in fields}) != len(fields) or len(values) != len(fields):
            return []
    else:
        return []
    if any(type(f["score"]) is not int or type(f["max"]) is not int or not 0 <= f["score"] <= f["max"]
           for f in fields):
        return []
    if form == "rating":
        total = sum(f["score"] for f in fields)
        if (type(rating.get("total")) is not int or total != rating["total"] or
                not rules.registered(standard)):
            return []
    return fields


def material_numbers(r):
    values = [r.get(k) for k in ("materialNo", "partNo", "itemCode")]
    values.extend(i.get("materialNo") for i in r.get("issues") or [])
    for item in r.get("items") or []:
        if isinstance(item, dict):
            values.extend([item.get("itemCode"), item.get("partNo")])
    return list(dict.fromkeys(v for v in values if string(v)))


def issue_photos(r):
    return [p for p in r.get("photos") or [] if p.get("kind") == "issue"]


def has_issue(r):
    return bool(string(r.get("note")) or issue_photos(r))


def pending_rating(record):
    state = (record.get("rating") or {}).get("state")
    if state == "submitted" and not criteria(record, "rating"):
        return "review"
    return state if state in ("draft", "partial") else None


class Filters:
    def __init__(self, params, parse_dates=True):
        self.params = params
        text = fold(params.get("q", ""))
        if "\x00" in text:
            raise Problem(400, "搜索文字含无效字符")
        if len(text) > 240:
            raise Problem(400, "搜索文字不能超过 240 字")
        low, high = [], []
        if params.get("from"):
            low.append(checked_day(params["from"]))
        if params.get("to"):
            high.append(checked_day(params["to"]))
        if low and high and low[0] > high[0]:
            raise Problem(400, "开始日期不能晚于结束日期")
        month = params.get("month")
        if month:
            first = checked_day(month + "-01")
            last = calendar.monthrange(int(month[:4]), int(month[5:]))[1]
            low.append(first)
            high.append(f"{month}-{last:02}")
        if parse_dates:
            day = r"\d{4}-\d{2}-\d{2}"
            def extract(match):
                start = checked_day(match[1])
                end = checked_day(match[2] or start)
                if start > end:
                    raise Problem(400, "日期范围顺序有误")
                low.append(start)
                high.append(end)
                return " "
            text = re.sub(rf"(?<!\S)({day})(?:\s*(?:\.\.|~|至)\s*({day}))?(?!\S)", extract, text)
        self.start = max(low, default=None)
        self.end = min(high, default=None)
        self.terms = text.split()
        if len(self.terms) > 12:
            raise Problem(400, "请将搜索条件缩减至 12 个关键词以内")

    def dates(self, column, args):
        conditions = []
        for op, value in ((">=", self.start), ("<=", self.end)):
            if value:
                conditions.append(f"{column} {op} ?")
                args.append(value)
        return "".join(" AND " + c for c in conditions)

    def number(self, key, default, maximum):
        value = str(self.params.get(key, default))
        if not re.fullmatch(r"[0-9]{1,7}", value) or not 1 <= int(value) <= maximum:
            raise Problem(400, "分页参数超出范围")
        return int(value)
