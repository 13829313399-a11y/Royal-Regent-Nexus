from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.drawing.geometry import PositiveSize2D, Transform2D
from PIL import Image
import pytest

from app.services import qc_inspection_intake as intake
from app.services import qc_inspection_schedule_excel as excel
from app.services import qc_inspection_sheet as journal


ACTOR = {'id': 'tester', 'name': '验货员'}


@pytest.fixture(autouse=True)
def isolated_store(monkeypatch, tmp_path):
    monkeypatch.setattr(journal.settings, 'qc_department_data_dir', str(tmp_path))


def manual_entry():
    fields = dict.fromkeys(intake.MANUAL_FIELDS, '')
    fields.update(dateFrom='2026-11-10', customer='原客户', productNo='0001', quantity='20', agency='客验')
    return {'requestKey': str(uuid4()), 'row': fields}


def exported_rows(color='blue'):
    photo = BytesIO()
    Image.new('RGB', (14, 12), color).save(photo, format='JPEG')
    return excel.schedule_workbook([
        {'dateFrom': '2026-11-16', 'dateTo': '2026-11-19', 'customer': '客户甲', 'poNo': '00012',
         'productNo': '00002', 'customerPo': '00091', 'quantity': '20', 'unitsPerCarton': '4',
         'cartonCount': '5', 'agency': '客验', 'result': 'PASS', 'inspectionProblem': '需核对箱唛',
         'remark': '=原样保留\n第二行', 'inspectionExecution': {'sampleQuantity': '0', 'inspector': '张三'},
         'photos': [photo.getvalue()]},
        {'dateFrom': '2026-11-20', 'customer': '客户甲', 'poNo': '00012', 'productNo': '00002', 'quantity': '0'},
    ])


def repack(content, comment=b'same rows, different file bytes'):
    stream = BytesIO(content)
    with ZipFile(stream, 'a') as book:
        book.comment = comment
    return stream.getvalue()


def confirm(content, factory='huaxing'):
    preview = intake.workbook(factory, ACTOR, content)
    return intake.workbook(factory, ACTOR, content, preview['digest'])


def test_pending_manual_corrections_keep_origin_history_and_review_state(monkeypatch):
    original = manual_entry()
    intake.manual('huaxing', ACTOR, original)
    row, = journal.sync('huaxing', [])['items']
    entry_id = row['id']
    body = {'result': 'PASS', 'remark': ''}
    row = journal.save('huaxing', entry_id, {**body, 'revision': row['revision']}, ACTOR)
    row = journal.submit('huaxing', entry_id, {'revision': row['revision']}, ACTOR)
    from app.services import qc_options, qc_weekly_templates
    monkeypatch.setattr(qc_options, 'selection', lambda *_: '原第三方')
    row = journal.save('huaxing', entry_id, {**body, 'revision': row['revision'],
                       'inspectionExecution': {'institutionId': 'former-agency'}}, ACTOR, review=True)
    changes = {**original['row'], 'dateFrom': '2026-11-23', 'dateTo': '2026-11-25',
               'customer': '更正客户', 'productNo': '00012', 'poNo': '00018', 'quantity': '32',
               'agency': '行验', 'unitsPerCarton': '12/箱'}
    changes.pop('remark')
    request = {**body, 'manualOrder': changes, 'revision': row['revision'], 'requestKey': uuid4().hex,
               'inspectionExecution': {'sampleQuantity': '0', 'inspector': '新检验员'}}
    for factory, review, edits, status in [
        ('huaxing', False, changes, 422), ('huakang-a', True, changes, 404),
        ('huaxing', True, {'quantity': '0'}, 422), ('huaxing', True, {'dateTo': '2000-01-01'}, 422),
        ('huaxing', True, {'sourceKey': 'desk:manual:other'}, 422),
    ]:
        with pytest.raises(HTTPException) as exc:
            journal.save(factory, entry_id, {**request, 'manualOrder': edits}, ACTOR, review=review)
        assert exc.value.status_code == status
    saved = journal.save('huaxing', entry_id, request, ACTOR, review=True)
    assert saved == journal.save('huaxing', entry_id, request, ACTOR, review=True)
    assert all(saved[k] == v for k,v in changes.items())
    assert saved['reviewState'] == 'pending' and saved['sourceRecord'] == row['sourceRecord']
    assert saved['inspectionExecution']['sampleQuantity'] == '0'
    assert saved['inspector'] == '新检验员'
    event = journal.audit('huaxing', entry_id)['items'][0]
    assert event['changes']['productNo'] == {'before': '0001', 'after': '00012'}
    assert event['changes']['inspectionExecution.institutionId'] == {'before': 'former-agency', 'after': ''}
    with pytest.raises(HTTPException) as inapplicable:
        journal.save('huaxing', entry_id, {**body, 'revision': saved['revision'],
                     'inspectionExecution': {'institution': '错误机构'}}, ACTOR, review=True)
    assert inapplicable.value.status_code == 422
    assert intake.manual('huaxing', ACTOR, original) == {'count': 0, 'existing': 1}
    with pytest.raises(HTTPException) as stale:
        journal.save('huaxing', entry_id, {**request, 'requestKey': uuid4().hex}, ACTOR, review=True)
    assert stale.value.status_code == 409
    confirmed = journal.review_batch('huaxing', 'confirm', {'entries': [{'id': entry_id, 'revision': saved['revision']}],
                                                           'requestKey': uuid4().hex}, ACTOR)
    assert confirmed['results'][0]['item']['customer'] == '更正客户'
    assert qc_weekly_templates._detail(confirmed['results'][0]['item'], '', 1)['values'][13] == '行验'
    with pytest.raises(HTTPException) as locked:
        journal.save('huaxing', entry_id, {**request, 'revision': saved['revision']+1}, ACTOR, review=True)
    assert locked.value.status_code == 409


def test_pending_import_rejects_manual_order_corrections():
    confirm(exported_rows())
    row = next(r for r in journal.sync('huaxing', [])['items'] if r['result'] == 'PASS')
    pending = journal.submit('huaxing', row['id'], {'revision': row['revision']}, ACTOR)
    with pytest.raises(HTTPException) as exc:
        journal.save('huaxing', row['id'], {'result': 'PASS', 'remark': '', 'revision': pending['revision'],
                     'manualOrder': {'poNo': '001'}}, ACTOR, review=True)
    assert exc.value.status_code == 409


def test_preview_and_append_export_same_rows_without_overwriting():
    entry = manual_entry()
    assert intake.manual('huaxing', ACTOR, entry) == {'count': 1, 'existing': 0}
    assert intake.manual('huaxing', ACTOR, entry) == {'count': 0, 'existing': 1}
    original, = journal.sync('huaxing', [])['items']
    assert original['sourceRecord']['agency'] == '客验'
    content = exported_rows()
    preview = intake.workbook('huaxing', ACTOR, content)
    assert len(preview['rows']) == 2
    assert journal.sync('huaxing', [])['items'] == [original]
    row = preview['rows'][0]
    assert (row['dateFrom'], row['dateTo'], row['poNo'], row['productNo'], row['customerPo']) == (
        '2026-11-16', '2026-11-19', '00012', '00002', '00091')
    assert (row['cartonCount'], row['sampleQuantity'], row['photos']) == ('5', '0', 1)
    assert preview['rows'][1]['quantity'] == '0'
    with pytest.raises(HTTPException) as error:
        intake.workbook('huaxing', ACTOR, content, 'changed')
    assert error.value.status_code == 409
    assert intake.workbook('huaxing', ACTOR, content, preview['digest']) == {'count': 2, 'existing': 0}
    assert intake.workbook('huaxing', {'id': 'other', 'name': '同事'}, content, preview['digest']) == {'count': 0, 'existing': 2}
    current = journal.workbench_items(journal.sync('huaxing', [])['items'])
    assert len(current) == 3 and original in current
    saved = next(item for item in current if item['dateTo'] == '2026-11-19')
    assert saved['result'] == 'PASS' and saved['reviewState'] == ''
    assert saved['remark'] == '=原样保留\n第二行' and saved['inspectionProblem'] == '需核对箱唛'
    assert saved['inspectionExecution'] == {'sampleQuantity': '0', 'inspector': '张三'}
    assert journal.read_photo('huaxing', saved['id'], saved['photos'][0]['id'])[0]
    assert journal.sync('huakang-a', [])['items'] == []


def test_invalid_excel_row_prevents_entire_batch():
    book = load_workbook(BytesIO(exported_rows()))
    book.active['C8'] = '=A7'
    corrupt = BytesIO()
    book.save(corrupt)
    book.close()
    with pytest.raises(HTTPException, match='第 8 行'):
        intake.workbook('huaxing', ACTOR, corrupt.getvalue())
    assert not journal.database_path().exists()


def test_offset_photo_in_p_ending_in_q_is_imported_with_its_row():
    photos = []
    for color in ('red', 'green', 'blue'):
        photo = BytesIO()
        Image.new('RGB', (24, 30), color).save(photo, format='PNG')
        photos.append(photo.getvalue())
    book = load_workbook(BytesIO(excel.schedule_workbook([{**manual_entry()['row'], 'photos': photos}])))
    sheet = book.active
    anchor = sheet._images[0].anchor
    anchor._from.col, anchor._from.colOff = 15, 1368425
    anchor.to.colOff = 243205
    anchor.pic.spPr.xfrm = Transform2D(ext=PositiveSize2D(cx=243205, cy=319405))
    sheet['R506'].number_format = '@'
    output = BytesIO()
    book.save(output)
    book.close()
    raw = output.getvalue()
    preview = intake.workbook('huadeng', ACTOR, raw)
    row, = preview['rows']
    assert (preview['count'], row['line'], row['photos']) == (1, 7, 3)
    assert [data for data, _ in intake.parse(raw)[1][0]['photos']] == photos
    assert intake.workbook('huadeng', ACTOR, raw, preview['digest']) == {'count': 1, 'existing': 0}
    entry, = journal.sync('huadeng', [])['items']
    assert len(entry['photos']) == 3


@pytest.mark.parametrize('end_col,end_row,end_offset', [(15, 6, 243205), (16, 7, 243205), (16, 6, 0), (16, 6, 1)])
def test_misplaced_photo_identifies_its_cell(end_col, end_row, end_offset):
    book = load_workbook(BytesIO(exported_rows()))
    anchor = book.active._images[0].anchor
    anchor._from.col = 15
    anchor.to.col, anchor.to.row, anchor.to.colOff = end_col, end_row, end_offset
    anchor.pic.spPr.xfrm = Transform2D(ext=PositiveSize2D(cx=243205, cy=319405))
    output = BytesIO()
    book.save(output)
    book.close()
    with pytest.raises(HTTPException, match='P7.*Q 列'):
        intake.workbook('huadeng', ACTOR, output.getvalue())
    assert not journal.database_path().exists()


@pytest.mark.parametrize('count', [0, 500, 501])
def test_record_limit_counts_filled_rows_and_explains_empty_templates(count):
    book = Workbook()
    sheet = book.active
    sheet.title = intake.DESK_SHEET
    for col, title in enumerate(intake.DESK_HEADERS, 1):
        sheet.cell(6, col, title)
    for n in range(count):
        sheet.append([date(2026, 11, 27), '客户', '', '', str(n)])
    sheet['R600'].number_format = '@'
    raw = BytesIO()
    book.save(raw)
    book.close()
    if count == 500:
        assert intake.workbook('huadeng', ACTOR, raw.getvalue())['count'] == 500
    else:
        message = '没有读到验货记录.*第 7 行' if not count else '读到 501 条.*最多导入 500 条'
        with pytest.raises(HTTPException, match=message):
            intake.workbook('huadeng', ACTOR, raw.getvalue())


def test_legacy_date_bands_and_subtotals_are_not_records(monkeypatch):
    row = ['11月16日-19日', '客户甲', '00012', 'UK', '00021', '玩具', 20, 4, 5, '组装', '客验', '00096', '旧完成状态', '备注']
    band = [date(2026, 11, 20), *([''] * 13)]
    total = ['', '', '', '', '', '总数量', 20, '', '', '', '', '', '', '']
    ratio = ['', '', '', '', '', 12.5, 20, '', 5, '', 3, '', '', '']
    rows = [['标题'], [date(2026, 11, 16)], intake.LEGACY_HEADERS, row, total, ratio, band, intake.LEGACY_HEADERS,
            [date(2026, 11, 20), *row[1:]]]
    monkeypatch.setattr(intake, 'read_xls', lambda _: (rows, {}))
    name, parsed = intake.parse(bytes.fromhex('d0cf11e0a1b11ae1'))
    assert name == intake.LEGACY_SHEET
    assert [item['line'] for item in parsed] == [4, 9]
    assert parsed[0]['fields']['dateTo'] == '2026-11-19'
    assert parsed[1]['fields']['dateFrom'] == '2026-11-20'
    assert parsed[0]['fields']['completion'] == '旧完成状态' and 'result' not in parsed[0]['fields']


def test_identical_lines_and_identical_file_append_again_without_overwriting():
    row = manual_entry()['row']
    raw = excel.schedule_workbook([row, dict(row)])
    preview = intake.workbook('huaxing', ACTOR, raw)
    assert not journal.database_path().exists()
    assert (preview['count'], preview['existing']) == (2, 0)
    assert [r['duplicate'] for r in preview['rows']] == [False, False]
    intake.manual('huaxing', ACTOR, manual_entry())
    old, = journal.sync('huaxing', [])['items']
    assert intake.workbook('huaxing', ACTOR, raw, preview['digest']) == {'count': 2, 'existing': 0}
    assert confirm(raw) == {'count': 2, 'existing': 0}
    current = journal.sync('huaxing', [])['items']
    assert len({item['id'] for item in current}) == 5 and old in current
    assert confirm(raw, 'huakang-a') == {'count': 2, 'existing': 0}


def test_different_file_same_fields_and_workbench_photo_reexport():
    raw = exported_rows()
    assert confirm(raw) == {'count': 2, 'existing': 0}
    original = journal.sync('huaxing', [])['items']
    edited_container = repack(raw)
    p = intake.workbook('huaxing', ACTOR, edited_container)
    assert (p['count'], p['existing']) == (2, 0)
    assert not any(r['duplicate'] for r in p['rows'])
    assert edited_container != raw
    assert confirm(edited_container) == {'count': 2, 'existing': 0}
    reexport = excel.export('huaxing', {'entries': [{'id': r['id'], 'revision': r['revision']} for r in original]})
    assert intake.parse(reexport)[1][0]['photos'][0][0] != intake.parse(raw)[1][0]['photos'][0][0]
    assert confirm(reexport) == {'count': 2, 'existing': 0}
    assert len(journal.sync('huaxing', [])['items']) == 6

    changed_photo = exported_rows('green')
    assert confirm(changed_photo) == {'count': 2, 'existing': 0}
    assert all(row in journal.sync('huaxing', [])['items'] for row in original)


def test_schedule_reimport_matches_annotated_and_preexisting_plain_workbooks(monkeypatch):
    from base64 import b64encode
    from contextlib import closing
    from pydantic import SecretStr
    from test_qc_photo_assets import EXPORT_MARKS, neutral_photo, assert_rendered_marks

    monkeypatch.setattr(journal.settings, 'qc_department_gateway_token', SecretStr('isolated-schedule-test-key'))
    intake.manual('huaxing', ACTOR, manual_entry())
    original, = journal.sync('huaxing', [])['items']
    eid = original['id']
    for number, size in enumerate(((720, 640), (420, 300))):
        original = journal.add_photo('huaxing', eid, dict(revision=original['revision'],
            name=f'合成{number}.png', content=b64encode(neutral_photo(size=size)).decode(),
            requestKey=uuid4().hex), ACTOR)

    def schedule(entry):
        return excel.export('huaxing', {'entries': [{'id': eid, 'revision': entry['revision']}]})

    plain = schedule(original)
    pid = original['photos'][0]['id']
    marked = journal.save_photo_annotations('huaxing', eid, dict(photoId=original['photos'][0]['id'],
        annotationVersion=0, annotations=EXPORT_MARKS), ACTOR)['entry']
    annotated = schedule(marked)
    _, rows = intake.parse(annotated)
    unmarked_photos = [p[0] for p in intake.parse(plain)[1][0]['photos']]
    assert any(photo[0] not in unmarked_photos for photo in rows[0]['photos'])
    with ZipFile(BytesIO(annotated)) as book:
        assert_rendered_marks(book.read('xl/media/image1.jpeg'))
    for attachment in (plain, annotated):
        preview = intake.workbook('huaxing', ACTOR, attachment)
        assert (preview['count'], preview['existing']) == (1, 0)
        assert not preview['rows'][0]['duplicate']
        assert intake.workbook('huaxing', ACTOR, attachment, preview['digest']) == {'count': 1, 'existing': 0}
    assert marked in journal.sync('huaxing', [])['items']

    # Both rows append even if the original's marks change after preview.
    mixed = BytesIO()
    with closing(load_workbook(BytesIO(annotated))) as book:
        cells = [cell.value for cell in book.active[7]]
        cells[4] = 'NEW-SKU'
        book.active.append(cells)
        book.save(mixed)
    preview = intake.workbook('huaxing', ACTOR, mixed.getvalue())
    assert not any(row['duplicate'] for row in preview['rows'])
    journal.save_photo_annotations('huaxing', eid, dict(photoId=pid, annotationVersion=1,
        annotations=[]), ACTOR)
    assert intake.workbook('huaxing', ACTOR, mixed.getvalue(), preview['digest']) == {'count': 2, 'existing': 0}
    assert confirm(annotated) == {'count': 1, 'existing': 0}
    assert len(journal.sync('huaxing', [])['items']) == 6

    # Replacing a JPEG or tampering with the proof does not match the existing record.
    changed, forged = BytesIO(), BytesIO()
    with ZipFile(BytesIO(annotated)) as original_book, ZipFile(changed, 'w') as modified:
        for name in original_book.namelist():
            image = neutral_photo('JPEG', size=(510, 300)) if name == 'xl/media/image1.jpeg' else original_book.read(name)
            modified.writestr(name, image)
    with closing(load_workbook(BytesIO(annotated))) as book:
        prop, = book.custom_doc_props
        prop.value = prop.value[:-64] + '0' * 64
        book.save(forged)
    for attachment in (changed, forged):
        assert intake.workbook('huaxing', ACTOR, attachment.getvalue())['count'] == 1


def test_mixed_batch_appends_all_rows_and_retry_preserves_later_edits():
    raw = exported_rows()
    confirm(raw)
    original = journal.sync('huaxing', [])['items']
    book = load_workbook(BytesIO(raw))
    book.active['P8'] = '只改第二条备注'
    output = BytesIO()
    book.save(output)
    book.close()
    changed = output.getvalue()
    preview = intake.workbook('huaxing', ACTOR, changed)
    assert [r['duplicate'] for r in preview['rows']] == [False, False]
    assert intake.workbook('huaxing', ACTOR, changed, preview['digest']) == {'count': 2, 'existing': 0}
    current = journal.sync('huaxing', [])['items']
    assert len(current) == 4 and all(row in current for row in original)
    added, = [row for row in current if row['remark'] == '只改第二条备注']
    journal.save('huaxing', added['id'], {'revision': added['revision'], 'result': '', 'remark': '后来编辑'}, ACTOR)
    after_edit = journal.sync('huaxing', [])['items']
    assert intake.workbook('huaxing', ACTOR, changed, preview['digest']) == {'count': 0, 'existing': 2}
    assert journal.sync('huaxing', [])['items'] == after_edit


def test_effective_saved_fields_and_literal_identifiers_are_compared():
    body = manual_entry()
    body['row'].update(poNo='00019', unitsPerCarton='4', quantity='20.00', cartonCount='5')
    intake.manual('huaxing', ACTOR, body)
    existing, = journal.sync('huaxing', [])['items']
    journal.save('huaxing', existing['id'], {'revision': existing['revision'], 'result': 'FAIL',
                 'remark': '第一行\r\n第二行', 'inspectionProblem': '问题',
                 'inspectionExecution': {'sampleQuantity': '0', 'inspector': '现有验货员'}}, ACTOR)
    row = {**body['row'], 'quantity': '20', 'remark': '第一行\n第二行', 'result': 'FAIL',
           'sampleQuantity': '0', 'inspectionProblem': '问题', 'inspector': '现有验货员'}
    assert confirm(excel.schedule_workbook([row])) == {'count': 1, 'existing': 0}
    for change in ({'poNo': '19'}, {'sampleQuantity': ''}, {'result': 'PASS'}, {'inspectionProblem': ''},
                   {'inspector': '另一位验货员'}, {'dateTo': '2026-11-11'}):
        assert confirm(excel.schedule_workbook([{**row, **change}])) == {'count': 1, 'existing': 0}


def test_legacy_completion_is_original_data_not_derived_status(monkeypatch):
    def legacy_file(value):
        return bytes.fromhex('d0cf11e0a1b11ae1') + value.encode()

    def read(raw):
        completion = '待复检' if raw.endswith(b'changed') else '已完成'
        row = [date(2026, 11, 20), '客户', '00012', '', '00021', '', 20, 4, 5, '', '客验', '', completion, '备注']
        return ([['标题'], [date(2026, 11, 20)], intake.LEGACY_HEADERS, row], {})

    monkeypatch.setattr(intake, 'read_xls', read)
    assert confirm(legacy_file('first')) == {'count': 1, 'existing': 0}
    old, = journal.sync('huaxing', [])['items']
    assert old['completion'] == '未完成' and old['sourceRecord']['completion'] == '已完成'
    assert confirm(legacy_file('repacked')) == {'count': 1, 'existing': 0}
    assert confirm(legacy_file('changed')) == {'count': 1, 'existing': 0}
    assert old in journal.sync('huaxing', [])['items']


def test_concurrent_confirmations_of_different_files_check_in_the_write_transaction():
    raw = excel.schedule_workbook([manual_entry()['row']])
    other = repack(raw)
    content = [raw, other]
    previews = [intake.workbook('huaxing', ACTOR, candidate) for candidate in content]
    assert [p['count'] for p in previews] == [1, 1]
    with ThreadPoolExecutor(max_workers=2) as pool:
        commits = [pool.submit(intake.workbook, 'huaxing', ACTOR, data, p['digest'])
                   for data, p in zip(content, previews)]
        assert [f.result()['count'] for f in commits] == [1, 1]
    assert len(journal.sync('huaxing', [])['items']) == 2
