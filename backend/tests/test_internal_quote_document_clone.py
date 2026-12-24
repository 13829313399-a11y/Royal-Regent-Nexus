import importlib
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier

import pytest
from sqlalchemy import select, func

from test_internal_quote_api import create_payload, make_client, login, logout
from test_internal_quote_alternatives import fill, fork, create
from test_internal_quote_series_export import series, request_body, image_bytes


def clone_body(quotes, suffix='COPY-ALL'):
    return dict(quote_no=suffix, version_label='V1.0', business_owner_id=quotes[0]['business_owner_id'],
        business_owner_name=quotes[0]['business_owner_name'], target_customer_price='无', target_date='',
        products=[dict(source_quote_id=q['id'], revision=q['header_revision'], product_name=q['product_name'], qty=q['qty']) for q in quotes])


def test_delete_original_preserves_copied_series_images_prices_and_output(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, 'delete-original', 'admin', '*', '*')
        originals = [fill(client, q) for q in series(client)]
        url = f"/api/internal-quotes/{originals[0]['id']}"
        picture = image_bytes()
        uploaded = client.post(url + '/product-image', data={'revision': originals[0]['header_revision']},
                               files={'file': ('main.png', picture, 'image/png')})
        assert uploaded.status_code == 201, uploaded.text
        originals[0] = client.get(url).json()
        response = client.post(url + '/clone-document', json=clone_body(originals))
        assert response.status_code == 201, response.text
        copy_url = f"/api/internal-quotes/{response.json()['id']}"
        products = client.get(copy_url + '/batch-products').json()
        copies = [client.get(f"/api/internal-quotes/{p['quote_id']}").json() for p in products]
        image_id = products[0]['main_image']['id']
        assert image_id != uploaded.json()['id']
        snapshot = client.get(copy_url + '/reference-snapshot').json()
        assert snapshot['snapshot'] == client.get(url + '/reference-snapshot').json()['snapshot']

        params = {'factory_id': originals[0]['factory_id'], 'page': 1, 'page_size': 10}
        listed = client.get('/api/internal-quotes', params=params).json()['items']
        shown = next(q for q in listed if q['id'] == originals[0]['id'])
        assert not shown['delete_block_reason']
        assert shown['delete_batch_revision'] == originals[0]['delete_batch_revision']
        revision = originals[0]['header_revision']
        assert client.delete(url, params={'revision': revision + 1}).status_code == 409
        deleted = client.delete(url, params={'revision': revision, 'batch_revision': shown['delete_batch_revision']})
        assert deleted.status_code == 204, deleted.text
        assert client.delete(url, params={'revision': revision}).status_code == 404
        for original in originals:
            assert client.get(f"/api/internal-quotes/{original['id']}").status_code == 404
        assert [q['id'] for q in client.get('/api/internal-quotes', params=params).json()['items']] == [copies[0]['id']]
        assert client.get(copy_url + '/reference-snapshot').json() == snapshot
        assert client.get(copy_url + f'/attachments/{image_id}/download').content == picture
        for copied in copies:
            assert client.get(f"/api/internal-quotes/{copied['id']}").json() == copied

        sales = next(s for s in copies[0]['sections'] if s['department'] == 'sales')
        sales['payload']['packaging_materials'][0]['unit_price_rmb'] = 3
        edited = client.put(copy_url + '/sections/sales', json={'revision': sales['revision'], 'payload': sales['payload']})
        assert edited.status_code == 200, edited.text
        copies[0] = client.get(copy_url).json()
        output = client.post(copy_url + '/series-export', json=request_body(copies))
        assert output.status_code == 200, output.text


def test_delete_series_requires_reconfirmation_after_a_sibling_save(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "delete-stale-series", "admin", "*", "*")
        first, second, third = series(client)
        root = f"/api/internal-quotes/{first['id']}"
        sibling = f"/api/internal-quotes/{second['id']}"
        revision = first["header_revision"]
        stale = first["delete_batch_revision"]
        assert stale and second["delete_batch_revision"] == stale
        assert client.delete(root, params={"revision": revision}).status_code == 409
        response = client.put(sibling + "/sections/engineering", json={
            "revision": 1, "payload": {"molds": [{"item": "第二款新模具"}]},
        })
        assert response.status_code == 200, response.text
        conflict = client.delete(root, params={"revision": revision, "batch_revision": stale})
        assert conflict.status_code == 409 and "重新确认" in conflict.json()["detail"]
        assert client.get(f"/api/internal-quotes/{third['id']}").status_code == 200
        saved = next(s for s in client.get(sibling).json()["sections"] if s["department"] == "engineering")
        assert saved["payload"]["molds"][0]["item"] == "第二款新模具"
        latest = client.get(root).json()
        assert latest["header_revision"] == revision and latest["delete_batch_revision"] != stale
        assert client.delete(root, params={
            "revision": revision, "batch_revision": latest["delete_batch_revision"],
        }).status_code == 204
        assert client.get(sibling).status_code == 404


def test_legacy_series_deletion_checks_sibling_sections_and_attachments(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "legacy-delete", "admin", "*", "*")
        payload = create_payload(suffix="LEGACY-DELETE")
        payload.update(quote_type="series", products=[{"product_name": n, "qty": 1} for n in ("A", "B")])
        response = client.post("/api/internal-quotes", json=payload)
        assert response.status_code == 201, response.text
        first = response.json()
        assert first["module_version"] != "v4"
        root = f"/api/internal-quotes/{first['id']}"
        second = client.get(root + "/batch-products").json()[1]
        sibling = f"/api/internal-quotes/{second['quote_id']}"
        params = {"revision": first["header_revision"], "batch_revision": first["delete_batch_revision"]}
        saved = client.put(sibling + "/sections/engineering", json={
            "revision": 1, "payload": {"molds": [{"item": "旧流程新模具"}]},
        })
        assert saved.status_code == 200, saved.text
        assert client.delete(root, params=params).status_code == 409
        params["batch_revision"] = client.get(root).json()["delete_batch_revision"]
        upload = client.post(sibling + "/attachments", data={"department": "sales"},
                             files={"file": ("new.png", image_bytes(), "image/png")})
        assert upload.status_code == 201, upload.text
        assert client.delete(root, params=params).status_code == 409
        assert client.get(sibling + f"/attachments/{upload.json()['id']}/download").status_code == 200
        params["batch_revision"] = client.get(root).json()["delete_batch_revision"]
        assert client.delete(root, params=params).status_code == 204


def test_delete_source_keeps_legacy_clone_and_comparison_across_missing_generations(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, 'copy-chain', 'admin', '*', '*')
        source = fill(client, create(client, 'SOURCE'))
        url = f"/api/internal-quotes/{source['id']}"
        picture = image_bytes()
        uploaded = client.post(url + '/attachments', data={'department': 'sales'},
                               files={'file': ('sample.png', picture, 'image/png')})
        assert uploaded.status_code == 201, uploaded.text
        source = client.get(url).json()
        legacy_body = clone_body([source], 'LEGACY')
        legacy_body.pop('products')
        legacy = client.post(url + '/clone', json=legacy_body)
        assert legacy.status_code == 201, legacy.text
        legacy_url = f"/api/internal-quotes/{legacy.json()['id']}"
        middle = client.post(url + '/clone-document', json=clone_body([source], 'MIDDLE')).json()
        middle_url = f"/api/internal-quotes/{middle['id']}"
        leaf = client.post(middle_url + '/clone-document', json=clone_body([middle], 'LEAF')).json()
        leaf_url = f"/api/internal-quotes/{leaf['id']}"
        output = client.post(leaf_url + '/direct-issue', json={'revision': leaf['header_revision']})
        assert output.status_code == 200, output.text
        download = leaf_url + f"/exports/{output.json()['id']}/download"
        workbook = client.get(download).content
        assert workbook.startswith(b'PK')
        assert client.delete(middle_url, params={'revision': middle['header_revision']}).status_code == 204
        assert client.get(leaf_url + f"/compare/{source['id']}").status_code == 200
        assert client.delete(url, params={'revision': source['header_revision']}).status_code == 204
        assert client.get(download).content == workbook
        assert [item['id'] for item in client.get(leaf_url + '/version-candidates').json()] == [legacy.json()['id']]
        assert client.get(legacy_url + f"/compare/{leaf['id']}").status_code == 200
        assert client.get(legacy_url + f"/compare/{source['id']}").status_code == 404
        attachment, = client.get(legacy_url + '/attachments').json()
        assert attachment['id'] != uploaded.json()['id']
        assert client.get(legacy_url + f"/attachments/{attachment['id']}/download").content == picture
        assert client.delete(leaf_url, params={'revision': client.get(leaf_url).json()['header_revision']}).status_code == 409


def test_independent_copy_does_not_override_permissions_or_other_dependencies(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, 'original-owner', 'sales_customer_owner', 'sales-business')
        source = create(client, 'MIXED')
        url = f"/api/internal-quotes/{source['id']}"
        uploaded = client.post(url + '/attachments', data={'department': 'sales'},
                               files={'file': ('source.png', image_bytes(), 'image/png')})
        assert uploaded.status_code == 201, uploaded.text
        source = client.get(url).json()
        params = {'revision': source['header_revision']}
        logout(client)
        login(client, 'copy-owner', 'sales_customer_owner', 'sales-business')
        other = client.post(url + '/clone-document', json=clone_body([source]))
        assert other.status_code == 201, other.text
        assert client.delete(url, params=params).status_code == 403
        logout(client)
        login(client, 'foreign-supervisor', 'sales_customer_supervisor', 'sales-business', 'huakang-a')
        assert client.delete(url, params=params).status_code == 403
        logout(client)
        login(client, 'original-owner', 'sales_customer_owner', 'sales-business')

        # Reproduce a legacy copy that still points to a file in the original.
        db_module = importlib.import_module('app.db')
        models = importlib.import_module('app.models.internal_quote')
        section_id = f"{other.json()['id']}-sales"
        with db_module.SessionLocal() as db:
            section = db.get(models.InternalQuoteSection, section_id)
            saved = section.payload_json
            section.payload_json = json.dumps({'image_attachment_ids': [uploaded.json()['id']]})
            db.commit()
        blocked = client.delete(url, params=params)
        assert blocked.status_code == 409 and '附件' in blocked.json()['detail']
        with db_module.SessionLocal() as db:
            db.get(models.InternalQuoteSection, section_id).payload_json = saved
            db.commit()
        assert not client.get(url).json()['delete_block_reason']
        version = fork(client, source, 'version')
        assert '后续方案或版本' in client.get(url).json()['delete_block_reason']
        assert client.delete(url, params=params).status_code == 409
        for quote in (source, version, other.json()):
            assert client.get(f"/api/internal-quotes/{quote['id']}").status_code == 200


def test_former_creator_with_cross_factory_read_cannot_delete_a_copied_quote(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, 'transferred', 'position_sales_business', 'sales-business')
        source = create(client, 'TRANSFER')
        url = f"/api/internal-quotes/{source['id']}"
        assert client.post(url + '/clone-document', json=clone_body([source])).status_code == 201
        logout(client)
        db_module = importlib.import_module('app.db')
        auth = importlib.import_module('app.models.auth')
        with db_module.SessionLocal() as db:
            db.delete(db.get(auth.AuthUserRole, 'user-transferred:position_sales_business:huaxing:sales-business'))
            db.commit()
        login(client, 'transferred', 'position_sales_business', 'sales-business', 'huakang-a')
        assert client.get(url).status_code == 200
        assert not client.get(url + '/alternatives').json()['items'][0]['can_delete']
        assert client.delete(url, params={'revision': source['header_revision']}).status_code == 403


def test_pending_section_protects_original_even_after_archive(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, 'pending-owner', 'sales_customer_supervisor', 'sales-business')
        source = create(client, 'PENDING', 'section_review')
        url = f"/api/internal-quotes/{source['id']}"
        assert client.post(url + '/clone-document', json=clone_body([source])).status_code == 201
        saved = client.put(url + '/sections/sales', json={'revision': 1, 'payload': {'currency': 'HKD', 'confirmed': True}})
        submitted = client.post(url + '/sections/sales/submit', json={'revision': saved.json()['revision']})
        assert submitted.status_code == 200, submitted.text
        params = {'revision': client.get(url).json()['header_revision']}
        assert client.delete(url, params=params).status_code == 409
        archived = client.post(url + '/archive', json={**params, 'reason': '暂停'})
        assert archived.status_code == 200, archived.text
        assert client.delete(url, params={'revision': archived.json()['header_revision']}).status_code == 409


def test_concurrent_delete_and_clone_leave_no_partial_copy(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, 'clone-race', 'admin', '*', '*')
        source = create(client, 'RACE')
        url = f"/api/internal-quotes/{source['id']}"
        barrier = Barrier(2)

        def mutate(delete):
            barrier.wait(timeout=10)
            if delete:
                return client.delete(url, params={'revision': source['header_revision']})
            return client.post(url + '/clone-document', json=clone_body([source]))

        with ThreadPoolExecutor(max_workers=2) as pool:
            removed, copied = pool.map(mutate, [True, False])
        assert removed.status_code == 204, removed.text
        assert copied.status_code in (201, 404), copied.text
        listed = client.get('/api/internal-quotes', params={'factory_id': source['factory_id']}).json()
        if copied.status_code == 201:
            assert [row['id'] for row in listed] == [copied.json()['id']]
            assert client.get(f"/api/internal-quotes/{listed[0]['id']}").json() == copied.json()
        else:
            assert listed == []


@pytest.mark.parametrize('append_blank', [False, True])
def test_ordinary_customer_clone_can_issue_without_justplay_components(monkeypatch, append_blank):
    with make_client(monkeypatch) as client:
        login(client, 'ordinary-clone-owner', 'admin', '*', '*')
        source = fill(client, create(client, 'ORDINARY-CLONE'))
        assert source['customer'] == '测试客户'
        body = clone_body([source], 'ORDINARY-COPY')
        if append_blank:
            body['products'].append(dict(product_name='普通客新增款', qty=2000, region_code='mainland'))
        response = client.post(f"/api/internal-quotes/{source['id']}/clone-document", json=body)
        assert response.status_code == 201, response.text
        copied = response.json()
        assert copied['customer'] == source['customer']
        assert copied['readiness']['state'] == 'ready'
        products = client.get(f"/api/internal-quotes/{copied['id']}/batch-products").json()
        assert len(products) == (2 if append_blank else 1)
        quotes = [client.get(f"/api/internal-quotes/{row['quote_id']}").json() for row in products]
        for quote in quotes:
            sales = next(s for s in quote['sections'] if s['department'] == 'sales')
            assert sales['payload'].get('pricing_mode') != 'component'
            assert not sales['payload'].get('pricing_components')
        if append_blank:
            assert quotes[1]['readiness']['state'] != 'ready'
            blocked = client.post(f"/api/internal-quotes/{copied['id']}/series-export", json=request_body(quotes))
            assert blocked.status_code == 409, blocked.text
            assert '普通客新增款' in blocked.json()['detail']['message']
            quotes[1] = fill(client, quotes[1])
            output = client.post(f"/api/internal-quotes/{copied['id']}/series-export", json=request_body(quotes))
        else:
            output = client.post(f"/api/internal-quotes/{copied['id']}/direct-issue", json={'revision': copied['header_revision']})
        assert output.status_code == 200, output.text
        original = client.get(f"/api/internal-quotes/{source['id']}").json()
        assert original['status'] == source['status']
        assert original['sections'] == source['sections']


def test_document_clone_preserves_independent_products_images_reference_and_issued_source(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, 'whole-cloner', 'admin', '*', '*')
        quotes = [fill(client, q) for q in series(client)]
        # Distinct costs catch accidental reuse of the first product's payloads.
        for index, code, key, name, price in [(1, 'engineering', 'materials', '第二款五金', 1.2),
                                              (2, 'sales', 'packaging_materials', '第三款彩盒', 3.25)]:
            q = quotes[index]
            section = next(s for s in q['sections'] if s['department'] == code)
            payload = deepcopy(section['payload'])
            payload[key][0].update(item=name, unit_price_rmb=price)
            saved = client.put(f"/api/internal-quotes/{q['id']}/sections/{code}", json={
                'revision': section['revision'], 'payload': payload})
            assert saved.status_code == 200, saved.text
            quotes[index] = client.get(f"/api/internal-quotes/{q['id']}").json()
        # One distinct version is chosen for the second product.
        quotes[1] = fork(client, quotes[1], 'version')
        attachment = client.post(f"/api/internal-quotes/{quotes[0]['id']}/product-image", data={'revision': quotes[0]['header_revision']},
            files={'file': ('paint.png', image_bytes(), 'image/png')})
        assert attachment.status_code == 201, attachment.text
        quotes[0] = client.get(f"/api/internal-quotes/{quotes[0]['id']}").json()
        response = client.post(f"/api/internal-quotes/{quotes[0]['id']}/direct-issue", json={'revision': quotes[0]['header_revision']})
        assert response.status_code == 200, response.text
        quote_id = quotes[0]['id']
        issued_url = f"/api/internal-quotes/{quote_id}/exports/{response.json()['id']}/download"
        issued_bytes = client.get(issued_url).content
        quotes[0] = client.get(f'/api/internal-quotes/{quote_id}').json()
        original = deepcopy(quotes)
        body = clone_body(quotes)
        body['products'][1].update(product_name='改名后的第二款', qty=7000)
        body['products'].append(dict(product_name='新增空白款', qty=3000, region_code='mainland', pricing_components=['主体', '包装盘']))
        response = client.post(f'/api/internal-quotes/{quote_id}/clone-document', json=body)
        assert response.status_code == 201, response.text
        first = response.json()
        products = client.get(f"/api/internal-quotes/{first['id']}/batch-products").json()
        assert len(products) == 4
        copies = [client.get(f"/api/internal-quotes/{p['quote_id']}").json() for p in products]
        assert [q['product_name'] for q in copies] == [quotes[0]['product_name'], '改名后的第二款', quotes[2]['product_name'], '新增空白款']
        assert copies[1]['qty'] == 7000
        for source, target in zip(quotes, copies):
            assert target['cloned_from_quote_id'] == source['id']
            assert target['reference_snapshot_id'] != source['reference_snapshot_id']
            assert target['final_release_status'] != 'issued' and target['status'] == 'drafting'
            for s in source['sections']:
                t = next(x for x in target['sections'] if x['department'] == s['department'])
                assert t['is_required'] == s['is_required']
                assert t['payload'] == s['payload']
                if s['is_required']: assert t['calculation_status'] == 'valid'
        new_sales = next(s for s in copies[-1]['sections'] if s['department'] == 'sales')
        assert [p['name'] for p in new_sales['payload']['pricing_components']] == ['主体', '包装盘']
        assert new_sales['filled_at'] == ''
        attachments = client.get(f"/api/internal-quotes/{first['id']}/attachments").json()
        assert len(attachments) == 1 and attachments[0]['id'] != attachment.json()['id']
        assert products[0]['main_image']['id'] == attachments[0]['id']
        assert products[0]['main_image']['id'] != attachment.json()['id']
        db_module = importlib.import_module('app.db')
        model = importlib.import_module('app.models.internal_quote').InternalQuoteReferenceSet
        with db_module.SessionLocal() as db:
            for source, target in zip(quotes, copies):
                assert db.get(model, target['reference_snapshot_id']).snapshot_json == db.get(model, source['reference_snapshot_id']).snapshot_json
        assert client.get(issued_url).content == issued_bytes
        for source in original:
            current = client.get(f"/api/internal-quotes/{source['id']}").json()
            for key in ['header_revision', 'status', 'final_release_status', 'sections', 'reference_snapshot_id']:
                assert current[key] == source[key]


def test_document_clone_rejects_incomplete_foreign_stale_and_unauthorized_sources(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, 'clone-boundaries', 'admin', '*', '*')
        quotes = series(client)
        endpoint = f"/api/internal-quotes/{quotes[0]['id']}/clone-document"
        body = clone_body(quotes)
        bad = deepcopy(body); bad['products'].pop()
        assert client.post(endpoint, json=bad).status_code == 409
        bad = deepcopy(body); bad['products'][1] = bad['products'][0]
        assert client.post(endpoint, json=bad).status_code == 409
        bad = deepcopy(body); bad['products'][1]['revision'] += 1
        assert client.post(endpoint, json=bad).status_code == 409
        foreign = series(client, 'ANOTHER-DOCUMENT')
        bad = deepcopy(body); bad['products'][1].update(source_quote_id=foreign[1]['id'])
        assert client.post(endpoint, json=bad).status_code == 409
        logout(client); login(client, 'no-clone-permission', 'warehouse_keeper', 'pmc-warehouse')
        assert client.post(endpoint, json=body).status_code == 403


def test_document_clone_rolls_back_entire_batch_on_later_failure(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, 'clone-atomic', 'admin', '*', '*')
        quotes = series(client)
        service = importlib.import_module('app.services.internal_quote_document_clone')
        original = service._create_sections
        calls = 0
        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2: raise RuntimeError('second product failed')
            return original(*args, **kwargs)
        with monkeypatch.context() as patch:
            patch.setattr(service, '_create_sections', fail_second)
            with pytest.raises(RuntimeError, match='second product failed'):
                client.post(f"/api/internal-quotes/{quotes[0]['id']}/clone-document", json=clone_body(quotes, 'NO-PARTIAL-COPY'))
        db_module = importlib.import_module('app.db')
        model = importlib.import_module('app.models.internal_quote').InternalQuote
        with db_module.SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(model).where(model.batch_quote_no == 'NO-PARTIAL-COPY')) == 0


def test_saved_painting_blockers_and_series_errors_identify_all_products(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, 'readiness-owner', 'admin', '*', '*')
        quotes = [fill(client, q) for q in series(client)]
        for i in (1, 2):
            q = quotes[i]
            response = client.post(f"/api/internal-quotes/{q['id']}/participation", json={'revision': q['header_revision'], 'add_sections': ['painting']})
            assert response.status_code == 200, response.text
            q = client.get(f"/api/internal-quotes/{q['id']}").json()
            painting = next(s for s in q['sections'] if s['department'] == 'painting')
            response = client.put(f"/api/internal-quotes/{q['id']}/sections/painting", json={'revision': painting['revision'], 'payload': {
                'quote_mode': 'detail', 'rows': [{'name': '包装盘', 'cost_allocation': 'split', 'paint_cost_hkd': None,
                    'labor_cost_hkd': None, 'operations': {'clamp': {'quantity': 1, 'unit_price_hkd': 0.68}}}]}})
            assert response.status_code == 200 and response.json()['calculation_status'] == 'blocked', response.text
            quotes[i] = client.get(f"/api/internal-quotes/{q['id']}").json()
            assert '油漆、人工待填写' in quotes[i]['readiness']['blockers'][0]['reason']
        response = client.post(f"/api/internal-quotes/{quotes[0]['id']}/series-export", json=request_body(quotes))
        assert response.status_code == 409, response.text
        detail = response.json()['detail']
        assert len(detail['products']) == 2
        assert all(q['product_name'] in detail['message'] for q in quotes[1:])
        assert "'message':" not in detail['message']
        assert client.get(f"/api/internal-quotes/{quotes[0]['id']}/exports").json() == []
