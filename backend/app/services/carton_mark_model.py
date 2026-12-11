"""Evidence and bounded provider calls for generic carton-mark reading."""
import hashlib
import json
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr

from app.core.config import settings

READ_SLOTS = BoundedSemaphore(1)
PROMPT_VERSION = "carton-source-selection-v1"


class ReadError(ValueError):
    pass


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    kind: str
    location: str
    text: str


def normalized(value):
    return " ".join(value.split())


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ReadError("模型响应存在重复字段")
        result[key] = value
    return result


def connection_from_file(path):
    from dotenv import dotenv_values
    data = dotenv_values(path)
    return {"base_url": data.get("DOCUMENT_TOOLS_QWEN_BASE_URL") or "",
            "model": data.get("DOCUMENT_TOOLS_QWEN_LAYOUT_MODEL") or "",
            "api_key": SecretStr(data.get("DOCUMENT_TOOLS_QWEN_API_KEY") or ""),
            "protocol": data.get("DOCUMENT_TOOLS_QWEN_PROTOCOL") or "openai"}


def request_plan(evidence, template, connection, *, prompt, client=None, max_tokens=3500, images=None):
    """One bounded paid request, no automatic retry or redirect of credentials."""
    base = connection["base_url"].rstrip("/")
    parsed = urlsplit(base)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or not connection["model"]
            or not connection["api_key"].get_secret_value()):
        raise ReadError("请配置有效的HTTPS模型地址、模型名和私有密钥")
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": json.dumps({
        "template": {key: template[key] for key in ("id", "fields", "layout_variants")},
        "evidence": [e.model_dump() for e in evidence]}, ensure_ascii=False)}]
    if images:
        import base64
        if connection['protocol'] != 'openai' or parsed.hostname != 'api.deepseek.com' or connection['model'] != 'deepseek-flash':
            raise ReadError('图片读稿仅支持已配置的 DeepSeek Flash 官方接口')
        if len(images) > 12 or sum(len(i.get('data', '')) for i in images) > 8_000_000:
            raise ReadError('图片读稿超过12张或8MB，请缩小工作表范围；未调用API')
        known = {e.id for e in evidence}
        parts = [{'type': 'text', 'text': messages[1]['content']}]
        for entry in images:
            try:
                content = base64.b64decode(entry['data'], validate=True)
                if entry['id'] not in known or not content.startswith(b'\xff\xd8\xff'):
                    raise ValueError()
            except (KeyError, ValueError, TypeError):
                raise ReadError('图片读稿来源或格式无效；未调用API') from None
            parts.extend([{'type': 'text', 'text': f"图片来源 {entry['id']}：{entry['location']}；只解释图示和制版要求，不能提供当前业务数字。"},
                          {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + entry['data'], 'detail': 'original'}}])
        messages[1]['content'] = parts
    body = {"model": connection["model"], "messages": messages, "stream": False,
            "max_tokens": max(1000, min(16000, max_tokens)), "response_format": {"type": "json_object"}}
    if parsed.hostname == "api.deepseek.com":
        body["thinking"] = {"type": "disabled"}
    if connection["protocol"] == "dashscope":
        endpoint = base + "/services/aigc/multimodal-generation/generation" if base.endswith("/api/v1") else base + "/api/v1/services/aigc/multimodal-generation/generation"
        body = {"model": connection["model"], "input": {"messages": [
            {**m, "content": [{"text": m["content"]}]} for m in messages]},
            "parameters": {"max_tokens": max(1000, min(16000, max_tokens)), "response_format": {"type": "json_object"}}}
    elif connection["protocol"] == "openai":
        endpoint = base if base.endswith("/chat/completions") else base + "/chat/completions"
    else:
        raise ReadError("读稿仅支持现有OpenAI兼容或DashScope协议")
    owned = client is None
    client = client or httpx.Client(timeout=httpx.Timeout(90, connect=15), follow_redirects=False, trust_env=False)
    try:
        try:
            response = client.post(endpoint, headers={"Authorization": "Bearer " + connection["api_key"].get_secret_value()}, json=body)
        except httpx.HTTPError:
            raise ReadError("模型连接失败；未自动重试，未生成读稿结果") from None
        if response.status_code != 200:
            raise ReadError(f"模型返回HTTP {response.status_code}；未自动重试，未采用结果")
        try:
            if len(response.content) > 256000:
                raise ValueError("size")
            obj = response.json()
            choice = obj.get("output", obj)["choices"][0]
            if choice["finish_reason"] not in {"stop", "end_turn"}:
                raise ValueError("incomplete")
            content = choice["message"]["content"]
            text = content if isinstance(content, str) else "".join(c["text"] for c in content)
            if not isinstance(text, str) or not text.strip():
                raise ValueError("empty")
        except (KeyError, IndexError, TypeError, ValueError):
            raise ReadError("模型响应不完整；未采用结果") from None
        return text, {"requested_model": connection["model"], "returned_model": obj.get("model"),
                      "request_id": obj.get("id"), "usage": obj.get("usage"), "prompt_version": PROMPT_VERSION}
    finally:
        if owned:
            client.close()


def provider_configuration():
    if not settings.document_tools_enabled or not settings.carton_mark_ai_enabled:
        raise ReadError("DeepSeek箱唛生成尚未启用")
    path = Path(settings.carton_mark_ai_connection_file)
    if not settings.carton_mark_ai_connection_file or not path.is_file():
        raise ReadError("DeepSeek连接尚未配置")
    connection = connection_from_file(path)
    parsed = urlsplit(connection["base_url"])
    if (parsed.hostname != "api.deepseek.com" or parsed.scheme != "https"
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or connection["protocol"] != "openai" or connection["model"] != "deepseek-flash"
            or not connection["api_key"].get_secret_value()):
        raise ReadError("箱唛专用连接须配置DeepSeek官方Flash接口")
    signature = hashlib.sha256(json.dumps([connection["base_url"], connection["model"],
        connection["api_key"].get_secret_value()], ensure_ascii=True).encode()).hexdigest()
    return connection, signature


def status():
    try:
        provider_configuration()
    except (ReadError, OSError, ValueError, KeyError):
        return {"available": False, "message": "读稿服务暂不可用，可在生成设置中选择原版导出。"}
    return {"available": True, "message": "明确同意后读取本次原稿，生成预览后请核对箱面。"}
