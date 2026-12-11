"""Bind a read result to one account, authorized scope and original file."""
import hashlib
import hmac
import json
import re
import secrets
import time

from fastapi import HTTPException

from app.services import carton_mark_model as model, carton_mark_source_cache as source_cache

_KEY = secrets.token_bytes(32)
VERSION = "carton-review-v1"


def read_source(original):
    return source_cache.source(original["excel_file_name"], original["excel_bytes"], original.get("worksheets"))


def sign(payload, owner):
    return hmac.new(_KEY, (owner + "\0" + payload).encode(), hashlib.sha256).hexdigest()


def review_payload(original, provider_signature, **review):
    data = dict(version=VERSION, sha256=hashlib.sha256(original["excel_bytes"]).hexdigest(),
                filename=original["excel_file_name"], worksheets=original.get("worksheets", []),
                provider_signature=provider_signature, expires=int(time.time()) + 3600, **review)
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def verified_review(original, owner, payload, signature):
    if (len(payload) > 500_000 or not re.fullmatch(r"[0-9a-f]{64}", signature)
            or not hmac.compare_digest(sign(payload, owner), signature)):
        raise HTTPException(409, "读取结果不属于当前账号或已失效，请重新读取原稿")
    try:
        data = json.loads(payload)
        if (data["version"] != VERSION or data["expires"] < time.time()
                or data["sha256"] != hashlib.sha256(original["excel_bytes"]).hexdigest()
                or data["filename"] != original["excel_file_name"]):
            raise ValueError("source changed")
        _, provider_signature = model.provider_configuration()
        if provider_signature != data["provider_signature"]:
            raise ValueError("provider changed")
        return data
    except (KeyError, ValueError, TypeError, OSError):
        raise HTTPException(409, "读取结果已过期、原稿或连接已变化，请重新读取") from None
