from io import BytesIO
from urllib.parse import unquote

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook

from test_identity_changes import client  # noqa: F401
from test_iam_api import create_user, login


def test_registration_requires_factory_access_and_only_reads_its_own_year(client, monkeypatch, tmp_path):
    from app.services import shipping_code_mapping

    monkeypatch.setattr(shipping_code_mapping, 'REGISTRATION_ROOT', tmp_path)
    for factory_id in ('huaxing', 'huadeng'):
        folder = tmp_path / factory_id
        folder.mkdir()
        (folder / '2026.json').write_text(f'[{{"code":"{factory_id}"}}]', encoding='utf-8')
    url = '/api/shipping/code-mappings/registration'

    def get(factory_id, year=2026):
        return client.get(url, params={'factory_id': factory_id, 'year': year})

    hx = get('huaxing')
    assert hx.json() == [{'code': 'huaxing', 'sourceFactoryId': 'huaxing'}]
    assert hx.headers['cache-control'] == 'private, no-store'
    assert get('huadeng').json() == [{'code': 'huadeng', 'sourceFactoryId': 'huadeng'}]
    copied = tmp_path / 'huadeng' / '2025.json'
    copied.write_bytes(hx.content)
    assert get('huadeng', 2025).json() == []
    assert copied.read_bytes() == hx.content
    assert client.post('/api/shipping/code-mappings/export', json={'factory_id': 'huadeng', 'rows': hx.json()}).status_code == 409
    assert get('huaxing', 2025).json() == []
    for factory_id in ('huakang-a', 'huakang-b', 'huakang-d'):
        assert get(factory_id).json() == []
    assert get('group').status_code == 422
    assert client.get(url).status_code == 422
    create_user('mapping-factory-user', 'engineer', 'huadeng', 'engineering')
    login(client, 'mapping-factory-user')
    assert get('huaxing').status_code == 403
    client.cookies.clear()
    assert get('huaxing').status_code == 401

    from app.services.auth import AuthContext, AuthGrantContext, get_current_user
    permissions = frozenset({'shipping:read'})
    reader = AuthContext(
        id='reader', username='reader', display_name='测试', roles=('船务',), role_codes=('shipping',),
        permissions=permissions, factory_scopes=('huadeng',), department_scopes=('*',),
        grants=(AuthGrantContext('shipping', '船务', 'huadeng', '*', permissions),),
    )
    monkeypatch.setitem(client.app.dependency_overrides, get_current_user, lambda: reader)
    assert get('huadeng').json() == [{'code': 'huadeng', 'sourceFactoryId': 'huadeng'}]
    assert get('huaxing').status_code == 403


def test_export_same_period_downloads_separate_factory_files(client, monkeypatch, tmp_path):
    from app.services import shipping_exports

    monkeypatch.setattr(shipping_exports, 'EXPORT_ROOT', tmp_path / '导入文件', raising=False)
    desktop = tmp_path / 'desktop'
    monkeypatch.setenv('SHIPPING_DESKTOP_DIR', str(desktop))
    for factory_id in ('huaxing', 'huadeng'):
        response = client.post('/api/shipping/code-mappings/export', json={
            'factory_id': factory_id, 'date': '2026-12', 'rows': [{'code': factory_id}],
        })
        assert response.status_code == 200, response.text
        assert response.headers['content-type'].startswith('text/csv')
        assert unquote(response.headers['content-disposition']).endswith(f'货号映射_{factory_id}_2026-12.csv')
        assert factory_id in response.content.decode('utf-8-sig')
        assert 'x-saved-path' not in response.headers
    assert not list(tmp_path.iterdir())


def test_carton_size_import_requires_write_access_for_requested_factory(monkeypatch):
    from app.api.shipping_mail import router
    from app.services.auth import AuthContext, AuthGrantContext, get_current_user

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    book = Workbook()
    sheet = book.active
    sheet.append(['货号', '做箱SIZE inch', None, None, '外箱唛CM'])
    sheet.append([None, 'L', 'W', 'H', '长', '宽', '高'])
    sheet.append(['00123', 8.75, 6.5, 8.875, 22.86, 17.145, 23.8125])
    buffer = BytesIO()
    book.save(buffer)

    def importer(permission):
        permissions = frozenset({'shipping:read', permission})
        return AuthContext(
            id='shipping-user', username='shipping-user', display_name='测试', roles=('船务',), role_codes=('shipping',),
            permissions=permissions, factory_scopes=('huaxing',), department_scopes=('*',),
            grants=(AuthGrantContext('shipping', '船务', 'huaxing', '*', permissions),),
        )

    def upload(factory_id):
        return client.post('/api/shipping/code-mappings/import', data={'factory_id': factory_id},
                           files={'file': ('尺码.xlsx', buffer.getvalue())})

    monkeypatch.setitem(client.app.dependency_overrides, get_current_user, lambda: importer('shipping:read'))
    assert upload('huaxing').status_code == 403
    monkeypatch.setitem(client.app.dependency_overrides, get_current_user, lambda: importer('shipping:write'))
    assert upload('huadeng').status_code == 403
    response = upload('huaxing')
    assert response.status_code == 200, response.text
    assert response.json()['count'] == 1
    assert response.json()['rows'][0]['code'] == '00123'
