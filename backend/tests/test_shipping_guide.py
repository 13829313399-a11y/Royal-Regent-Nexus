from io import BytesIO
from pathlib import Path
import subprocess
from unittest.mock import Mock
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.shipping_mail import router
from app.core.config import settings
from app.services import file_open, shipping_exports, shipping_guides
from app.services.auth import AuthContext, AuthGrantContext, get_current_user


def _pptx(*, include_slide=True):
    package = 'http://schemas.openxmlformats.org/package/2006'
    presentation = 'http://schemas.openxmlformats.org/presentationml/2006/main'
    office_rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    content = BytesIO()
    with ZipFile(content, 'w') as workbook:
        workbook.writestr('[Content_Types].xml', f'<Types xmlns="{package}/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Override PartName="/ppt/presentation.xml" '
                         'ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
                         '<Override PartName="/ppt/slides/slide1.xml" '
                         'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/></Types>')
        workbook.writestr('_rels/.rels', f'<Relationships xmlns="{package}/relationships">'
                         f'<Relationship Id="rId1" Type="{office_rel}/officeDocument" Target="ppt/presentation.xml"/></Relationships>')
        workbook.writestr('ppt/presentation.xml', f'<p:presentation xmlns:p="{presentation}" xmlns:r="{office_rel}">'
                         '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>'
                         '<p:sldSz cx="9144000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
        workbook.writestr('ppt/_rels/presentation.xml.rels', f'<Relationships xmlns="{package}/relationships">'
                         f'<Relationship Id="rId1" Type="{office_rel}/slide" Target="slides/slide1.xml"/></Relationships>')
        if include_slide:
            workbook.writestr('ppt/slides/slide1.xml', f'<p:sld xmlns:p="{presentation}"><p:cSld><p:spTree>'
                             '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                             '<p:grpSpPr/></p:spTree></p:cSld></p:sld>')
    return content.getvalue()


def test_guide_opens_independent_edit_copies_and_enforces_shipping_access(tmp_path, monkeypatch):
    guide = tmp_path / '船务指南.ppt'
    guide.write_bytes(b'original')
    monkeypatch.setattr(settings, 'shipping_guide_path', guide)
    monkeypatch.setattr(settings, 'shipping_guide_app_path', None)
    monkeypatch.setattr(settings, 'shipping_guide_storage_dir', tmp_path / 'versions')
    monkeypatch.setattr(settings, 'shipping_guide_edit_dir', None)
    edit_root = tmp_path / 'versions' / 'huaxing' / 'editing'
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
        first = client.post(url + '/open', params=params).json()
        first_copy = Path(first['edit_path'])
        assert first['filename'] == guide.name
        assert first_copy.parent == edit_root
        assert first_copy.suffix == '.ppt'
        launcher.assert_called_with(str(first_copy), require_launch=True)
        assert first_copy.read_bytes() == b'original'
        first_copy.write_bytes(b'edited and saved')

        second = client.post(url + '/open', params=params).json()
        second_copy = Path(second['edit_path'])
        assert second_copy != first_copy
        assert second_copy.read_bytes() == b'original'
        assert first_copy.read_bytes() == b'edited and saved'
        assert client.get(url, params=params).content == b'original'
        launcher.side_effect = OSError('no application')
        assert client.post(url + '/open', params=params).status_code == 503
        guide.unlink()
        assert client.post(url + '/open', params=params).status_code == 404

        monkeypatch.setattr(settings, 'shipping_guide_path', None)
        monkeypatch.setattr(shipping_exports, 'desktop_directory', lambda: tmp_path)
        bundled = client.get(url, params=params)
        assert bundled.status_code == 200
        assert bundled.content.startswith(bytes.fromhex('D0 CF 11 E0 A1 B1 1A E1'))
        assert bundled.headers['cache-control'] == 'no-store'
        assert client.get(url, params={'factory_id': 'huadeng'}).status_code == 403

        desktop_guide = tmp_path / '船务指南.pptx'
        desktop_guide.write_bytes(b'desktop original')
        assert client.get(url, params=params).content == b'desktop original'
        application = tmp_path / 'WPS演示.exe'
        monkeypatch.setattr(settings, 'shipping_guide_app_path', application)
        launch_app = Mock()
        monkeypatch.setattr(subprocess, 'Popen', launch_app)
        opened = client.post(url + '/open', params=params).json()
        assert opened['filename'] == desktop_guide.name
        assert Path(opened['edit_path']).read_bytes() == b'desktop original'
        launch_app.assert_called_once_with([str(application), opened['edit_path']])


def test_import_activates_the_saved_guide_for_one_factory_only(tmp_path, monkeypatch):
    default = tmp_path / 'default.ppt'
    original = shipping_guides.BUNDLED_GUIDE.read_bytes()
    default.write_bytes(original)
    storage = tmp_path / 'versions'
    monkeypatch.setattr(settings, 'shipping_guide_path', default)
    monkeypatch.setattr(settings, 'shipping_guide_app_path', None)
    monkeypatch.setattr(settings, 'shipping_guide_storage_dir', storage)
    monkeypatch.setattr(settings, 'shipping_guide_edit_dir', tmp_path / 'copies')
    edit_root = tmp_path / 'copies' / 'huaxing' / 'editing'
    launcher = Mock()
    monkeypatch.setattr(file_open, 'open_path', launcher)
    read_only = frozenset({'shipping:read'})
    can_write = read_only | {'shipping:write'}

    def user():
        return AuthContext(
            id='u', username='user', display_name='船务', roles=('船务',), role_codes=('shipping',),
            permissions=can_write, factory_scopes=('huaxing', 'huadeng'), department_scopes=('*',),
            grants=(
                AuthGrantContext('shipping', '船务', 'huaxing', '*', can_write),
                AuthGrantContext('shipping', '船务', 'huadeng', '*', read_only),
            ),
        )

    buf = BytesIO()
    with ZipFile(buf, 'w') as pptx:
        pptx.writestr('[Content_Types].xml', '<Types/>')
        pptx.writestr('ppt/presentation.xml', '<presentation/>')
    spoofed = buf.getvalue()
    updated = _pptx()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = user
    url = '/api/shipping/guide'
    hx = {'factory_id': 'huaxing'}
    hd = {'factory_id': 'huadeng'}
    with TestClient(app, base_url='http://localhost', client=('127.0.0.1', 10000)) as client:
        assert client.post(url, params=hd, files={'file': ('指南.pptx', updated)}).status_code == 403
        assert client.post(url, params=hx, files={'file': ('第一版.ppt', original)}).json() == {'filename': '第一版.ppt'}
        assert client.post(url, params=hx, files={'file': ('更新指南.pptx', updated)}).json() == {'filename': '更新指南.pptx'}
        assert client.post(url, params=hx, files={'file': ('损坏的指南.pptx', b'not a pptx')}).status_code == 422
        assert client.post(url, params=hx, files={'file': ('假指南.pptx', spoofed)}).status_code == 422
        assert client.post(url, params=hx, files={'file': ('缺页指南.pptx', _pptx(include_slide=False))}).status_code == 422
        assert client.post(url, params=hx, files={'file': ('损坏的指南.ppt', original[:64])}).status_code == 422

        downloaded = client.get(url, params=hx)
        assert downloaded.content == updated
        assert downloaded.headers['cache-control'] == 'no-store'
        assert client.get(url, params=hd).content == original
        opened = client.post(url + '/open', params=hx).json()
        assert opened['filename'] == '更新指南.pptx'
        path = Path(opened['edit_path'])
        launcher.assert_called_once_with(str(path), require_launch=True)
        assert path.parent == edit_root
        assert path.read_bytes() == updated
        assert len(list((storage / 'huaxing').glob('*/第一版.ppt'))) == 1
        assert not (storage / 'huadeng').exists()
        assert default.read_bytes() == original
