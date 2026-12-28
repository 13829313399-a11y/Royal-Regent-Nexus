"""Server-owned scoring contracts. A version name alone is never a snapshot."""
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

STANDARD = json.loads(
    (Path(__file__).parent / "mobile/score-standard.json").read_text(encoding="utf-8")
)
STANDARDS = {STANDARD["version"]: STANDARD}
RISK_LINE = 55
SAMPLE_SIZE = 5


def registered(snapshot):
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("version"), str):
        return None
    rule = STANDARDS.get(snapshot["version"])
    if rule and snapshot == rule and json.dumps(snapshot, sort_keys=True) == json.dumps(rule, sort_keys=True):
        return rule
    return None


def verdict(total, rule):
    return total >= rule["passScore"] if rule and type(total) is int else None


def compatible(rule):
    return rule and [(i["key"], i["max"]) for i in rule["items"]] == [
        (i["key"], i["max"]) for i in STANDARD["items"]]


def average(scores):
    return float((Decimal(sum(scores))/len(scores)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def totals(rating, rule):
    """Validate both unfinished and submitted scores without using client totals."""
    values = rating.get("items")
    if not isinstance(values, dict) or set(values) != {f["key"] for f in rule["items"]}:
        raise ValueError("评分项目不完整")
    subtotal, missing = 0, False
    state = rating.get("state")
    if state not in ("draft", "partial", "submitted"):
        raise ValueError("无效的提交状态")
    for field in rule["items"]:
        item = values[field["key"]]
        if not isinstance(item, dict) or "score" not in item:
            raise ValueError("评分项目格式有误")
        value, status = item["score"], item.get("status")
        if status == "unrated" and value is None:
            missing = True
        elif (status == "rated" or (status == "draft" and state == "draft")) and (
                type(value) is int and 0 <= value <= field["max"]):
            subtotal += value
        else:
            raise ValueError("项目分值或未评状态错误")
    if state != "draft" and (state == "partial") != missing:
        raise ValueError("请统一确认各项，未评项目不能判定合格")
    return dict(total=None if missing else subtotal, subtotal=subtotal,
                passed=verdict(subtotal, rule) if state == "submitted" else None)


def line(raw, total):
    rating = json.loads(raw).get("rating") if raw else None
    if not isinstance(rating, dict) or rating.get("state") != "submitted":
        return None
    rule = registered(rating.get("standard"))
    if not rule or type(total) is not int:
        return None
    try:
        score = totals(rating, rule)["total"]
    except ValueError:
        return None
    return rule["passScore"] if score == total == rating.get("total") else None


def comparable(raw, total):
    if line(raw, total) is None:
        return None
    return total if compatible(json.loads(raw)["rating"]["standard"]) else None
