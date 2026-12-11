import json

import httpx
import pytest
from pydantic import SecretStr

from app.services.carton_mark_flexible import TEMPLATE
from app.services.carton_mark_model import Evidence, ReadError, request_plan


def connection(base_url="https://api.deepseek.com"):
    return dict(base_url=base_url, model="deepseek-flash", api_key=SecretStr("PRIVATE_TEST_SECRET"), protocol="openai")


def inputs():
    return [Evidence(id="E1", kind="current_cell", location="SM!B2", text="00012")], {"records": []}


def test_shared_compatible_connection_returns_bounded_json_and_usage():
    entries,raw=inputs();requests=[]
    def handler(request):
        requests.append(request)
        body=json.loads(request.content)
        assert body["model"]=="deepseek-flash" and body["response_format"]=={"type":"json_object"}
        assert body["thinking"]=={"type":"disabled"}
        assert body["max_tokens"]==3500 and not body["stream"]
        assert "PRIVATE_TEST_SECRET" not in request.content.decode()
        return httpx.Response(200,json={"id":"response-1","model":"deepseek-v4.1-flash-1017",
            "usage":{"total_tokens":123},"choices":[{"finish_reason":"stop","message":{"content":json.dumps(raw)}}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        text,receipt=request_plan(entries, TEMPLATE, connection(), prompt="Map current source", client=client)
    assert len(requests)==1 and str(requests[0].url)=="https://api.deepseek.com/chat/completions"
    assert receipt["usage"]["total_tokens"]==123
    assert json.loads(text) == raw


@pytest.mark.parametrize("status",[302,401,402,429,503])
def test_provider_failures_do_not_retry_or_expose_secret_or_response(status):
    entries,_=inputs();calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(status,text="PRIVATE_TEST_SECRET",headers={"location":"https://other.invalid"})
    with httpx.Client(transport=httpx.MockTransport(handler),follow_redirects=False) as client:
        with pytest.raises(ReadError) as error:request_plan(entries, TEMPLATE, connection(), prompt="Map current source", client=client)
    assert len(calls)==1 and "PRIVATE_TEST_SECRET" not in str(error.value)


def test_incomplete_response_is_not_accepted_and_http_url_never_receives_key():
    entries,_=inputs();calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(200,json={"choices":[{"finish_reason":"length","message":{"content":"{}"}}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ReadError):request_plan(entries, TEMPLATE, connection(), prompt="Map current source", client=client)
        with pytest.raises(ReadError):request_plan(entries, TEMPLATE, connection(base_url="http://unsafe.invalid"), prompt="Map current source", client=client)
    assert len(calls)==1
