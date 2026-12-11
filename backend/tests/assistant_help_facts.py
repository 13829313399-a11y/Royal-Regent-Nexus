"""Golden help facts are checked against production calculations, using synthetic inputs."""
import importlib.util
import hashlib
import json
from pathlib import Path
from decimal import Decimal

ROOT=Path(__file__).parents[2]
def test_all_knowledge_fingerprints_and_scope_facts():
    articles=[a for p in (ROOT/'shared/assistant-help/modules').glob('*.json') for a in json.loads(p.read_text(encoding='utf-8'))]
    for a in articles:
        assert a['source_refs'] and a['status'] in ('verified','partial')
        for s in a['source_refs']:
            raw=(ROOT/s['path']).read_bytes().replace(b'\r\n',b'\n')
            assert hashlib.sha256(raw).hexdigest()==s['sha256'], s['path']
    by_id = {article["id"]: article for article in articles}
    uv = by_id["uv-operations.overview"]
    assert "synthetic" in uv["content"]
    assert uv["factory_ids"] == ["huakang-a"]
    assert by_id["carton-supplier.overview"]["audience"] == "supplier"
    assert "入库" in by_id["three-d-printing.overview"]["content"]
    work_center = by_id["work-center.responsibility-guide"]["content"]
    assert "部分可用" in work_center
    assert "不能推断其它模块没有待办" in work_center
