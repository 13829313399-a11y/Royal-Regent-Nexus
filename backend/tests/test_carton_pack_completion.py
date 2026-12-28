from io import BytesIO
import pytest
from openpyxl import load_workbook
from app.services.carton_master_import import template, parse

def test_completion_keeps_master_process_note_on_its_paper_after_sorting():
    from app.services.carton_pack_completion import merge_completion, reusable_lines
    from copy import deepcopy

    outer = dict(packaging_type="外箱", usage_quantity="3", quantity_rule={"mode": "PACKING"}, process_note="OUT")
    inner = dict(packaging_type="内箱", usage_quantity="1", quantity_rule={"mode": "PACKING"}, process_note="IN")
    card = dict(packaging_type="啤卡", usage_quantity=None, process_note="",
                quantity_rule=dict(mode="PER_CARTON", carton_line_no=1, per_carton_quantity="2"))
    for rows in ([outer, inner], [inner, outer], [outer, inner, card]):
        old = {"lines": deepcopy(rows)}
        edited = [{**line, "paper_quality": "A33", "process_note": "本单临时工艺"} for line in reversed(rows)]
        if len(rows) == 3:
            edited[0]["quantity_rule"] = {**card["quantity_rule"], "carton_line_no": 3}
        submitted = {"lines": reusable_lines(edited)}
        assert all("process_note" not in line for line in submitted["lines"])
        result = merge_completion(old, submitted)
        assert old["lines"] == rows
        assert {r["packaging_type"]: r["process_note"] for r in result["lines"]} == {
            r["packaging_type"]: r["process_note"] for r in rows}
        if len(rows) == 3:
            assert result["lines"][0]["quantity_rule"]["carton_line_no"] == 3
            assert result["lines"][2]["packaging_type"] == "外箱"


def test_reuse_follows_order_box_separator_normalization_without_rewriting_the_master():
    from copy import deepcopy
    import pytest
    from fastapi import HTTPException
    from app.services.carton_pack_completion import _matches_selected_papers, merge_completion, reusable_lines

    outer = dict(packaging_type="外箱", usage_quantity="20", specification="32*22*17", dimension_unit="cm")
    custom = dict(outer, packaging_type="Z型箱", usage_quantity="24", specification="30 × 20 × 15 cm", process_note="Z")
    card = dict(packaging_type="压线卡", usage_quantity=None, specification="18*(4+4+4.5)", dimension_unit="cm",
                quantity_rule=dict(mode="PER_CARTON", carton_line_no=2, per_carton_quantity="3"))
    original = {"lines": [outer, custom, card]}
    saved = deepcopy(original)
    submitted = {"lines": reusable_lines([outer, dict(custom, specification="30*20*15 cm"), card])}
    assert _matches_selected_papers(original, submitted)
    for index, change in [(1, {"specification": "30*20*16 cm"}), (1, {"specification": "30*20*15 mm"}),
                          (1, {"dimension_unit": "mm"}), (1, {"usage_quantity": "12"}),
                          (2, {"specification": "18*(4+4.5+4)"})]:
        different = deepcopy(submitted)
        different["lines"][index].update(change)
        assert not _matches_selected_papers(original, different)
        with pytest.raises(HTTPException) as denied:
            merge_completion(original, different)
        assert denied.value.status_code == 409
    submitted["lines"][1]["paper_quality"] = "A33"
    merged = merge_completion(original, submitted)
    assert merged["lines"][1]["paper_quality"] == "A33"
    assert merged["lines"][1]["specification"] == "30 × 20 × 15 cm"
    assert merged["lines"][1]["process_note"] == "Z"
    assert original == saved


def test_pack_blank_name_preview():
    book=load_workbook(BytesIO(template("configurations")))
    book["导入数据"].append(["00731",None,"三件","外箱","A33",30,20,15,"cm","个",3,"否","启用",None])
    book["导入数据"].append(["00731","测试名称","十二件","外箱","B33",50,40,30,"cm","个",12,"否","启用",None])
    b=BytesIO();book.save(b)
    entries,errors=parse(b.getvalue(),"pack.xlsx","configurations")
    assert not errors, errors
    assert entries[0][1]["product_name"]=="" and entries[0][1]["code"]=="00731"

def test_pack_full_api(monkeypatch,tmp_path):
    import test_molding_sample_api as fixture
    monkeypatch.setattr(fixture,"TEST_TMP_DIR",tmp_path)
    monkeypatch.setenv("ONLINE_DOCUMENTS_ENABLED","false")
    monkeypatch.setenv("COLLABORATION_ENABLED","false")
    from test_molding_sample_api import make_client, login_as
    from test_carton_master_import_api import excel, upload
    from uuid import uuid4
    from copy import deepcopy
    from decimal import Decimal
    base="/api/carton-procurement"; factory="huakang-b"
    with make_client(monkeypatch) as client:
        login_as(client,"admin")
        for f in (factory,"huadeng"):
            resp=client.post(base+"/customers",json={"factory_id":f,"customer_code":"JP","customer_name":"JP"})
            assert resp.status_code==201,resp.text
        assert client.post(base+"/customers",json={"factory_id":factory,"customer_code":"MOCK-OTHER","customer_name":"虚构乙客"}).status_code==201
        rows=[["00731",None,"三件","外箱","A33",30,20,15,"cm","个",3,"否","启用",None],
              ["00731","测试名称","十二件","外箱","B33",50,40,30,"cm","个",12,"否","启用",None]]
        blob=excel("configurations",rows)
        def imp(factory=factory):
            r=upload(client,"configurations",blob,factory=factory);assert r.status_code==200,r.text
            p=r.json(); assert not p["errors"],p
            result=upload(client,"configurations",blob,p["preview_token"],factory=factory)
            assert result.status_code==200,result.text
            return result.json()
        def read(f=factory):
            r=client.get(base+"/master-data",params={"factory_id":f});assert r.status_code==200,r.text
            return [v for v in r.json()["records"] if v["kind"]=="CONFIG"]
        assert imp()["added"]==2
        original=read(); a=next(v for v in original if v["data"]["lines"][0]["usage_quantity"]=="3");b=next(v for v in original if v["id"]!=a["id"])
        assert a["needs_completion"] and a["data"]["product_name"]==""
        assert imp()["skipped"]==2
        assert imp("huadeng")["added"]==2
        def body(rec, action, lines, contract, amount=1500, item="00731", request_id=None):
            result={"factory_id":factory,"customer_code":"JP","customer_name":"JP",
              "contract_no":contract,"item_no":item,"product_name":"测试名称","product_order_quantity":amount,
              "order_date":"2026-12-25","due_date":"2026-12-31","status":"CONFIRMED","note":"仅本次测试备注",
              "request_id":request_id or uuid4().hex,"lines":deepcopy(lines),"master_config_action":action}
            if rec:result.update(master_config_id=rec["id"],master_config_revision=rec["revision"])
            return result
        outer={"packaging_type":"外箱","paper_quality":"A33","specification":"30*20*15","dimension_unit":"cm","unit":"个","usage_quantity":"3"}
        card={"packaging_type":"啤卡","paper_quality":"C33","specification":"20*10","dimension_unit":"cm","unit":"张","usage_quantity":None,
              "quantity_rule":{"mode":"PER_CARTON","carton_line_no":1,"per_carton_quantity":"1"}}
        def create(payload,code=201):
            r=client.post(base+"/orders",json=payload);assert r.status_code==code,r.text
            return r.json()
        def confirm(order,code=200):
            r=client.post(base+f"/orders/{order['order_no']}/submit-supplier",json={"factory_id":factory,"expected_revision":order["revision"]})
            assert r.status_code==code,r.text
            return r.json()
        # Real Huakang B JP import and source link using a completely synthetic report.
        from test_carton_schedule_huakang_b import justplay, start, confirm as confirm_import
        from app.services import carton_file_jobs
        monkeypatch.setattr(carton_file_jobs,"LOCK_ROOT",tmp_path)
        jp=load_workbook(BytesIO(justplay(suffix="")))
        for name,heading in (("华康B","接单未完成报表"),("问单","问单排货报表"),("取消单","接单取消单报表"),("华康B已验货","2026年接单已验货排货报表")):
            tab=jp[name];tab["E1"]="华康B车间JP客"+heading;tab["Y3"]="备注"
            if name!="华康B":tab.delete_rows(5,max(0,tab.max_row-4))
        tab=jp["华康B"]
        for i,(contract,qty,count) in enumerate([("MOCK-ONE",1500,3),("MOCK-BATCH-3",1500,3),("MOCK-BATCH-12",900,12),
                                                ("MOCK-INNER", 1500, "1/3"), ("MOCK-BATCH-Z", 100, 10)],5):
            for col,value in {"A":"SO-"+contract,"B":"JP","C":f"0000{i}","E":contract,"F":"007","G":"00731","I":"测试名称","K":qty,"L":count,"O":"2026-12-30","P":"2026-12-30","V":"2026-12-31","W":"正单","U":"虚构订单"}.items():tab[f"{col}{i}"]=value
        src=BytesIO();jp.save(src)
        job,preview=start(client,src.getvalue(),"business",day="2026-12-25")
        receipt=confirm_import(client,job,preview);batch=receipt["batches"][0]["batch_id"]
        def point(n):return {"batch_id":batch,"source_sheet":"华康B","source_row":n}
        inner = {**outer, "packaging_type": "内箱", "usage_quantity": "1", "specification": "10*10*10"}
        linked = body(None, None, [outer], "MOCK-INNER")
        linked.pop("master_config_action")
        linked.update(schedule_source=point(8), customer_po="00008", customer_due_date="2026-12-31")
        assert "装数" in create(linked, 422)["detail"]
        linked.update(request_id=uuid4().hex, lines=[outer, inner])
        whole = create(linked)
        edit = {k: v for k, v in linked.items() if k not in ("request_id", "status", "schedule_source")}
        edit.update(expected_revision=whole["revision"], lines=[outer], reason="虚构改单")
        rejected = client.patch(base + "/orders/" + whole["order_no"], json=edit)
        assert rejected.status_code == 422 and "装数" in rejected.text
        issued = confirm(whole)
        assert {line["packaging_type"]: Decimal(line["required_quantity"]) for line in issued["lines"]} == {
            "内箱": 1500, "外箱": 500}
        draft=body(a,"COMPLETE",[outer,card],"MOCK-ONE")
        draft.update(schedule_source=point(5),customer_po="00005",customer_due_date="2026-12-31")
        stale=create(body(a,"COMPLETE",[outer,card],"MOCK-STALE"))

        o=create(draft); assert create(draft)["id"]==o["id"]
        assert read()==original
        assert [(l["packaging_type"],Decimal(l["required_quantity"])) for l in o["lines"]]==[("外箱",Decimal(500)),("啤卡",Decimal(500))]
        confirm(o);confirm(stale,409)
        after=read(); assert len(after)==2
        aa=next(v for v in after if v["id"]==a["id"]);bb=next(v for v in after if v["id"]==b["id"])
        assert aa["data"]["product_name"]=="测试名称" and len(aa["data"]["lines"])==2 and not aa["needs_completion"]
        assert bb["data"]==b["data"] and bb["revision"]==b["revision"]
        assert imp()["skipped"]==2
        login_as(client,"admin"); assert len(read())==2
        # same material for another contract; no new variant
        changed_customer=body(aa,"REUSE",[outer,card],"MOCK-TWO");changed_customer.update(customer_code="MOCK-OTHER",customer_name="虚构乙客")
        confirm(create(changed_customer))
        other={**outer,"paper_quality":"B33","specification":"50*40*30","usage_quantity":"12"}
        twelve=create(body(bb,"REUSE",[other],"MOCK-TWELVE",900))
        assert Decimal(twelve["lines"][0]["required_quantity"])==75
        confirm(twelve);assert len(read())==2
        # Mixed packing uses each row's own selected revision and paper lines, not row 1.
        request={"factory_id":factory,"request_id":uuid4().hex,"sources":[point(6),point(7)],"planned_due_date":"2026-12-30","lines":[outer],
                 "packing_choices":[{**point(6),"master_config_id":aa["id"],"master_config_revision":aa["revision"]},
                                    {**point(7),"master_config_id":bb["id"],"master_config_revision":bb["revision"]}]}
        response=client.post(base+"/orders/from-schedule-batch",json=request)
        assert response.status_code==201,response.text
        orders=response.json()
        assert [[Decimal(l["required_quantity"]) for l in x["lines"]] for x in orders]==[[500,500],[75]]
        assert client.post(base+"/orders/from-schedule-batch",json=request).json()==orders
        res=client.post(base+"/orders/bulk-submit-supplier",json={"factory_id":factory,"items":[{"order_no":o["order_no"],"expected_revision":o["revision"]} for o in orders]})
        assert res.status_code==200,res.text
        assert len(read())==2
        create(body(aa,"REUSE",[other],"MOCK-BAD"),422)
        create(body(aa,"REUSE",[outer,card],"MOCK-SUFFIX",item="00731 X"),422)
        foreign=read("huadeng")[0]
        create(body(foreign,"REUSE",[outer,card],"MOCK-FOREIGN"),422)
        once={**outer,"specification":"31*20*15"}
        confirm(create(body(aa,"ONCE",[once,card],"MOCK-ONCE")));assert len(read())==2
        # conflicting nonempty fields cannot be overwritten
        create(body(aa,"COMPLETE",[once,card],"MOCK-CONFLICT"),409)
        confirm(create(body(aa,"NEW",[once,card],"MOCK-NEW")));assert len(read())==3
        assert len(read())==3
        six={**outer,"usage_quantity":"6","specification":"36*20*15"}
        confirmed_six=confirm(create(body(None,"ONCE",[six],"MOCK-SIX",900)))
        assert Decimal(confirmed_six["lines"][0]["required_quantity"])==150 and len(read())==3
        print("before",a["id"],a["revision"],b["id"],b["revision"],"after",aa["id"],aa["revision"],bb["id"],bb["revision"],"configs",len(read()))

        # The existing ID-only API also accepts an old master with implicit
        # packing counts. The same implicit rules in hand-entered lines fail.
        mixed = [
            {**outer, "usage_quantity": "10"},
            {**outer, "packaging_type": "Z型箱", "usage_quantity": "24"},
            {**outer, "packaging_type": "平卡", "usage_quantity": "10", "specification": "20*10", "unit": "张"},
            {**card, "quantity_rule": {**card["quantity_rule"], "carton_line_no": 2, "per_carton_quantity": "3"}},
        ]
        confirm(create(body(None, "NEW", mixed, "MOCK-MASTER-Z", 100)))
        saved = next(v for v in read() if any(l["packaging_type"] == "Z型箱" for l in v["data"]["lines"]))
        assert not saved["data"]["lines"][1].get("quantity_rule")
        selected = {**point(9), "master_config_id": saved["id"], "master_config_revision": saved["revision"]}
        payload = {**request, "request_id": uuid4().hex, "sources": [point(9)], "packing_choices": [selected]}
        route = base + "/orders/from-schedule-batch"
        manual = {**payload, "request_id": uuid4().hex, "packing_choices": [{**selected, "lines": mixed}]}
        denied = client.post(route, json=manual)
        assert denied.status_code == 422 and "其他纸品" in denied.text
        actual = client.post(route, json=payload)
        assert actual.status_code == 201, actual.text
        order, = actual.json()
        assert [Decimal(l["required_quantity"]) for l in order["lines"]] == [10, 5, 10, 15]
        assert client.post(route, json=payload).json() == [order]
        confirm(order)
        current = next(v for v in read() if v["id"] == saved["id"])
        assert (current["revision"], current["data"]) == (saved["revision"], saved["data"])


def test_pack_order_only_inactive_and_failure_retry(monkeypatch, tmp_path):
    import test_molding_sample_api as fixture
    from test_molding_sample_api import make_client, login_as
    from test_carton_master_import_api import excel, upload
    from uuid import uuid4
    from sqlalchemy import delete, select
    monkeypatch.setattr(fixture, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    monkeypatch.setenv("ONLINE_DOCUMENTS_ENABLED", "false")
    monkeypatch.setenv("COLLABORATION_ENABLED", "false")
    base, factory = "/api/carton-procurement", "huakang-b"
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        assert client.post(base+"/customers", json={"factory_id":factory,"customer_code":"MOCK","customer_name":"虚构客户"}).status_code==201
        blob=excel("configurations", [["00731",None,"三件","外箱","A33",30,20,15,"cm","个",3,"否","启用",None],
            ["00731","样本十二件","停用套","外箱","B33",50,40,30,"cm","个",12,"否","停用",None]])
        preview=upload(client,"configurations",blob,factory=factory).json()
        assert not preview["errors"],preview
        assert upload(client,"configurations",blob,preview["preview_token"],factory=factory).status_code==200
        def records():
            response=client.get(base+"/master-data",params={"factory_id":factory});assert response.status_code==200,response.text
            return [r for r in response.json()["records"] if r["kind"]=="CONFIG"]
        initial=records();active=next(r for r in initial if r["status"]=="ACTIVE"); inactive=next(r for r in initial if r["status"]=="INACTIVE")
        profile=login_as(client,"carton_warehouse")
        from app.db import SessionLocal
        from app.models.auth import AuthUserRole,AuthPermission,AuthUserPermissionOverride
        with SessionLocal() as db:
            db.execute(delete(AuthUserRole).where(AuthUserRole.user_id==profile["id"]))
            db.add(AuthUserRole(id="pack-test-order-role",user_id=profile["id"],role_id="carton_warehouse_keeper",factory_id=factory,department="pmc-warehouse"))
            permission=db.scalar(select(AuthPermission).where(AuthPermission.code=="carton_procurement:master_manage"))
            db.add(AuthUserPermissionOverride(id="pack-test-deny-master",user_id=profile["id"],permission_id=permission.id,effect="deny",factory_id=factory,department="*"))
            db.commit()
        login_as(client,"carton_warehouse")
        scope=client.get(base+"/master-data",params={"factory_id":factory}).json()
        assert scope["can_manage"] is False
        outer={"packaging_type":"外箱","paper_quality":"A33","specification":"30*20*15","dimension_unit":"cm","unit":"个","usage_quantity":"3"}
        body={"factory_id":factory,"customer_code":"MOCK","customer_name":"虚构客户","contract_no":"MOCK-DENY","item_no":"00731","product_name":"虚构品名","product_order_quantity":1500,"order_date":"2026-12-25","due_date":"2026-12-31","status":"CONFIRMED","request_id":uuid4().hex,"lines":[outer],"master_config_id":active["id"],"master_config_revision":active["revision"],"master_config_action":"COMPLETE"}
        r=client.post(base+"/orders",json=body);assert r.status_code==403,r.text
        assert records()==initial
        body["master_config_action"]="ONCE"
        r=client.post(base+"/orders",json=body);assert r.status_code==201,r.text
        order=r.json()
        r=client.post(base+f"/orders/{order['order_no']}/submit-supplier",json={"factory_id":factory,"expected_revision":order["revision"]})
        assert r.status_code==200,r.text
        assert records()==initial
        login_as(client,"admin")
        body.update(master_config_id=inactive["id"],master_config_revision=inactive["revision"],master_config_action="REUSE",contract_no="MOCK-INACTIVE",request_id=uuid4().hex,lines=[{**outer,"paper_quality":"B33","specification":"50*40*30","usage_quantity":"12"}])
        r=client.post(base+"/orders",json=body); assert r.status_code in (409,422), r.text
        assert records()==initial
        print("order-only COMPLETE denied / ONCE formal success / stopped record denied / 2 records unchanged")
        # The first member changes the original record inside the bulk transaction.
        # The second carries the same old revision but a genuinely different name; both roll back.
        body.update(master_config_id=active["id"],master_config_revision=active["revision"],master_config_action="COMPLETE",lines=[outer])
        drafts=[]
        for contract in ("MOCK-ROLLBACK-A","MOCK-ROLLBACK-B"):
            body.update(contract_no=contract,request_id=uuid4().hex,product_name="虚构品名" if contract.endswith("-A") else "冲突品名")
            r=client.post(base+"/orders",json=body);assert r.status_code==201,r.text;drafts.append(r.json())
        bulk={"factory_id":factory,"items":[{"order_no":o["order_no"],"expected_revision":o["revision"]} for o in drafts]}
        r=client.post(base+"/orders/bulk-submit-supplier",json=bulk);assert r.status_code==409,r.text
        assert records()==initial
        # Retry the same unchanged draft and revision after the full rollback.
        first=drafts[0]
        r=client.post(base+f"/orders/{first['order_no']}/submit-supplier",json={"factory_id":factory,"expected_revision":first["revision"]})
        assert r.status_code==200,r.text
        after=records(); assert len(after)==2
        new=next(x for x in after if x["id"]==active["id"])
        assert new["revision"]==active["revision"]+1 and new["data"]["product_name"]=="虚构品名"
        assert next(x for x in after if x["id"]==inactive["id"])==inactive
        print("bulk second stale conflict 409; first completion rolled back; original draft single retry successful; active same ID revision",active["revision"],"->",new["revision"])


@pytest.mark.parametrize("factory", ["huakang-a", "huaxing", "huakang-b", "huadeng"])
def test_pack_four_site_same_batch_completion(monkeypatch, tmp_path, factory):
    import test_molding_sample_api as fixture
    from test_molding_sample_api import make_client, login_as
    from test_carton_master_import_api import excel, upload
    from uuid import uuid4
    from decimal import Decimal
    from copy import deepcopy
    monkeypatch.setattr(fixture, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setenv("ONLINE_DOCUMENTS_ENABLED", "false")
    monkeypatch.setenv("COLLABORATION_ENABLED", "false")
    base = "/api/carton-procurement"
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        from app.services import carton_file_jobs
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        assert client.post(base+"/customers", json={"factory_id":factory,"customer_code":"MOCK","customer_name":"虚构客户"}).status_code==201
        blob=excel("configurations",[["00731",None,"三件","外箱","A33",30,20,15,"cm","个",3,"否","启用",None]])
        p=upload(client,"configurations",blob,factory=factory).json()
        assert not p["errors"],p
        assert upload(client,"configurations",blob,p["preview_token"],factory=factory).status_code==200
        def read():
            r=client.get(base+"/master-data",params={"factory_id":factory});assert r.status_code==200,r.text
            return [x for x in r.json()["records"] if x["kind"]=="CONFIG"]
        initial=read();a=initial[0];assert a["needs_completion"] and a["data"]["product_name"]==""
        outer={"packaging_type":"外箱","paper_quality":"A33","specification":"30*20*15","dimension_unit":"cm","unit":"个","usage_quantity":"3"}
        card={"packaging_type":"啤卡","paper_quality":"C33","specification":"20*10","dimension_unit":"cm","unit":"张","usage_quantity":None,"quantity_rule":{"mode":"PER_CARTON","carton_line_no":1,"per_carton_quantity":"1"}}
        def draft(contract,quantity=1500,name="虚构品名",lines=None,action="COMPLETE",item="00731"):
            payload={"factory_id":factory,"customer_code":"MOCK","customer_name":"虚构客户","contract_no":contract,"item_no":"00731","product_name":name,"product_order_quantity":quantity,"order_date":"2026-12-25","due_date":"2026-12-31","status":"CONFIRMED","request_id":uuid4().hex,"lines":deepcopy(lines or [outer,card]),"master_config_id":a["id"],"master_config_revision":a["revision"],"master_config_action":action}
            if item != "00731":
                payload.update(item_no=item, master_config_id="", master_config_revision=0)
            r=client.post(base+"/orders",json=payload);assert r.status_code==201,r.text;return r.json()
        def bulk(*orders):
            return client.post(base+"/orders/bulk-submit-supplier",json={"factory_id":factory,"items":[{"order_no":o["order_no"],"expected_revision":o["revision"]} for o in orders]})
        first=draft("MOCK-1501",1501);second=draft("MOCK-1500")
        new_a = draft("MOCK-A", action="NEW")
        new_b = draft("MOCK-B", action="NEW", name="不同的品名")
        duplicate = bulk(new_a, new_b)
        assert duplicate.status_code == 409, duplicate.text
        detail = duplicate.json()["detail"]
        for term in (new_a["order_no"], new_b["order_no"], "另存新包装", "00731", "A33",
                     "装数 3", "2 项纸品", "本批未确认", "仅本次使用"):
            assert term in detail
        assert read() == initial
        retry = bulk(new_b, new_a)
        assert retry.status_code == 409 and new_a["order_no"] in retry.json()["detail"]
        assert read() == initial
        conflict_name=draft("MOCK-NAME",name="另一品名")
        conflict_paper=draft("MOCK-PAPER",lines=[outer,{**card,"paper_quality":"D33"}])
        old=draft("MOCK-INDEPENDENT")
        for o,qty in [(first,501),(second,500)]:
            assert [Decimal(l["required_quantity"]) for l in o["lines"]]==[qty,qty]
        for conflict in (conflict_name,conflict_paper):
            x=bulk(first,conflict);assert x.status_code==409,x.text
            assert first["order_no"] in x.json()["detail"] and conflict["order_no"] in x.json()["detail"]
            assert read()==initial
        from app.services import carton_pack_completion as pack
        from fastapi import HTTPException
        actual_require=pack.master.require_manage
        calls=[]
        def deny_second(*args,**kwargs):
            calls.append(args[2])
            if len(calls)==2:raise HTTPException(403,"模拟第二单权限拒绝")
            return actual_require(*args,**kwargs)
        with monkeypatch.context() as gate:
            gate.setattr(pack.master,"require_manage",deny_second)
            rejected=bulk(first,second);assert rejected.status_code==403,rejected.text
            assert len(calls)==2
        assert read()==initial
        x=bulk(first,second)
        print("same batch status",x.status_code, "before",a["id"],a["revision"])
        assert x.status_code==200,x.text
        for o,qty in zip(x.json(),[501,500]):
            assert o["status"]=="PENDING_SUPPLIER"
            assert [Decimal(l["required_quantity"]) for l in o["lines"]]==[qty,qty]
            assert o["master_config_id"]==a["id"]
        after=read();assert len(after)==1
        b=after[0];assert b["id"]==a["id"] and b["revision"]==a["revision"]+1 and b["data"]["product_name"]=="虚构品名"
        assert {s["order_no"] for s in b["sources"]}=={first["order_no"],second["order_no"]}
        assert read()==after
        stale=client.post(base+f"/orders/{old['order_no']}/submit-supplier",json={"factory_id":factory,"expected_revision":old["revision"]})
        assert stale.status_code==409,stale.text
        assert bulk(old).status_code==409
        assert read()==after
        login_as(client,"admin");assert read()==after
        # Five orders share only the reusable packaging. Quantities, notes, source
        # contracts, procurement documents and permissions are still per order.
        def fresh(contract, quantity=1500, **options):
            return draft(contract, quantity, item="00732", action=options.pop("action", "NEW"), **options)

        five = [fresh(f"PACK-{i}", 1500 + 3*i, lines=[{**outer, "process_note": f"临时工艺{i}"}, card])
                for i in range(5)]
        outside = fresh("PACK-STALE")
        once = fresh("PACK-ONCE", action="ONCE")
        variant = fresh("PACK-VARIANT", lines=[outer, {**card, "paper_quality": "D33"}])
        different_name = fresh("PACK-CONFLICT", name="不同的品名")
        rejected = bulk(five[0], five[1], different_name)
        assert rejected.status_code == 409 and read() == after
        assert five[0]["order_no"] in rejected.json()["detail"]
        # A denied later order must also roll back the shared record and earlier sends.
        def deny_after_save(*args, **kwargs):
            if args[0].scalar(pack.select(pack.CartonMasterRecord).where(
                    pack.CartonMasterRecord.factory_id == factory,
                    pack.CartonMasterRecord.kind == "CONFIG", pack.CartonMasterRecord.code == "00732")):
                raise HTTPException(403, "模拟后续订单权限拒绝")
            return actual_require(*args, **kwargs)
        with monkeypatch.context() as gate:
            gate.setattr(pack.master, "require_manage", deny_after_save)
            denied = bulk(five[0], five[1])
            assert denied.status_code == 403, denied.text
        assert read() == after
        sent = bulk(*five, once, variant)
        assert sent.status_code == 200, sent.text
        confirmed = {o["order_no"]: o for o in sent.json()}
        assert len(confirmed) == 7
        configs = [v for v in read() if v["code"] == "00732"]
        assert len(configs) == 2
        shared = next(v for v in configs if len(v["sources"]) == 5)
        assert {v["order_no"] for v in shared["sources"]} == {o["order_no"] for o in five}
        assert not any(p.get("process_note") for p in shared["data"]["lines"])
        for i, source in enumerate(five):
            order = confirmed[source["order_no"]]
            assert order["status"] == "PENDING_SUPPLIER" and order["contract_no"] == f"PACK-{i}"
            assert order["master_config_id"] == shared["id"]
            assert order["master_config_revision"] == shared["revision"]
            assert [Decimal(line["required_quantity"]) for line in order["lines"]] == [500 + i] * 2
            assert order["lines"][0]["process_note"] == f"临时工艺{i}"
        assert not confirmed[once["order_no"]]["master_config_id"]
        assert confirmed[variant["order_no"]]["master_config_id"] not in ("", shared["id"])
        assert bulk(outside).status_code == 409
        assert [v for v in read() if v["code"] == "00732"] == configs


@pytest.mark.parametrize("factory", ["huakang-a", "huaxing", "huakang-b", "huadeng"])
def test_pack_single_schedule_requires_inner_without_guessing(factory):
    from app.services.carton_pack_completion import intent
    from fastapi import HTTPException
    import pytest
    outer={"packaging_type":"外箱","paper_quality":"A33","specification":"30*20*15","dimension_unit":"cm","unit":"个","usage_quantity":"3"}
    with pytest.raises(HTTPException) as error:
        intent(None,None,factory,"00731","虚构", [outer],None,0,"ONCE",{"carton_rule":"1/3"})
    assert error.value.status_code==422
    inner={**outer,"packaging_type":"内箱","usage_quantity":"1","specification":"10*10*10"}
    result=intent(None,None,factory,"00731","虚构",[outer,inner],None,0,"ONCE",{"carton_rule":"1/3"})
    assert result["action"]=="ONCE"
