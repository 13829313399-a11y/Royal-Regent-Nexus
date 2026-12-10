from urllib.parse import unquote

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

    assert get('huaxing').json() == [{'code': 'huaxing'}]
    assert get('huadeng').json() == [{'code': 'huadeng'}]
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
    assert get('huadeng').json() == [{'code': 'huadeng'}]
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
