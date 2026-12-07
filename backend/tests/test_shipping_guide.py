from pathlib import Path
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.shipping_mail import router
from app.core.config import settings
from app.services import file_open
from app.services.auth import AuthContext, AuthGrantContext, get_current_user


def test_guide_reopens_the_saved_original_and_enforces_shipping_access(tmp_path, monkeypatch):
    guide = tmp_path / '船务指南.ppt'
    guide.write_bytes(b'original')
    monkeypatch.setattr(settings, 'shipping_guide_path', guide)
    launcher = Mock()
    monkeypatch.setattr(file_open, 'open_path', launcher)
    permissions = {'shipping:read'}

    def user():
        allowed = frozenset(permissions)
        return AuthContext(id='u', username='user', display_name='船务', roles=('船务',),
                           role_codes=('shipping',), permissions=allowed, factory_scopes=('huaxing',),
                           department_scopes=('*',), grants=(AuthGrantContext('shipping', '船务', 'huaxing', '*', allowed),))

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = user
    with TestClient(app, base_url='http://localhost', client=('127.0.0.1', 10000)) as client:
        params = {'factory_id': 'huaxing'}
        url = '/api/shipping/guide'
        assert client.get(url, params=params).content == b'original'
        assert client.post(url + '/open', params=params).status_code == 403
        permissions.add('shipping:write')
        assert client.post(url + '/open', params={'factory_id': 'huadeng'}).status_code == 403
        assert client.post(url + '/open', params=params, headers={'origin': 'https://remote.example'}).status_code == 400
        launcher.assert_not_called()
        for expected in [b'original', b'edited and saved']:
            assert client.post(url + '/open', params=params).json() == {'filename': guide.name}
            launcher.assert_called_with(str(guide), require_launch=True)
            assert client.get(url, params=params).content == expected
            if expected == b'original':
                Path(launcher.call_args.args[0]).write_bytes(b'edited and saved')
        launcher.side_effect = OSError('no application')
        assert client.post(url + '/open', params=params).status_code == 503
        guide.unlink()
        assert client.post(url + '/open', params=params).status_code == 404
