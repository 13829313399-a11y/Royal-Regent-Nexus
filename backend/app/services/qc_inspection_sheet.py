"""Inline inspection journal; additive storage, no writes to Sales or reviewed history."""
import base64
import binascii
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4
import warnings

from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import settings
from app.core.time import business_date_from_timestamp, business_today
from app.services import qc_workflow as wf
from app.services import qc_photo_assets as photo_assets
from app.services.qc_inspection_results import (
    RESULTS, EDITABLE_RESULTS, ALLOWED_INSPECTION_RESULTS, is_historical_rejection, workbench_result,
)

# Shared Excel MIME for summary/report downloads.
MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
# Keep the template business fields; the final editing columns follow the requested result / remark / photos order.
COLUMNS = [('date', '日期'), ('customer', '客户'), ('poNo', 'PO#'), ('country', '出口国'),
           ('productNo', '货号'), ('productName', '产品名称'), ('quantity', '数量'),
           ('unitsPerCarton', '装箱'), ('cartonCount', '箱数'), ('production', '生产'),
           ('agency', '机构'), ('customerPo', '客PO#'),
           ('result', '验货结果'), ('remark', '备注'), ('photos', '照片'), ('improvement', '改进措施'), ('submit', '提交')]
SCHEMA = '''
CREATE TABLE IF NOT EXISTS entries (
 id TEXT PRIMARY KEY, factory TEXT NOT NULL, source_key TEXT NOT NULL,
 base TEXT NOT NULL, result TEXT NOT NULL CHECK(result IN ('','PASS','FAIL','PENDING','REJ','COND','HOLD','LG')),
 remark TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0, edited INTEGER NOT NULL DEFAULT 0,
 updated_at TEXT NOT NULL, UNIQUE(factory,source_key));
CREATE TABLE IF NOT EXISTS photos (
 id TEXT PRIMARY KEY, entry_id TEXT NOT NULL REFERENCES entries(id), name TEXT NOT NULL,
 content BLOB NOT NULL, digest TEXT NOT NULL, origin TEXT, removed INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, UNIQUE(entry_id,origin));
CREATE TABLE IF NOT EXISTS photo_annotations (
 photo_id TEXT PRIMARY KEY REFERENCES photos(id), version INTEGER NOT NULL, annotations TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cancelled_inspector_uploads (
 entry_id TEXT NOT NULL REFERENCES entries(id), origin TEXT NOT NULL, PRIMARY KEY(entry_id,origin));
CREATE TABLE IF NOT EXISTS changes (
  id INTEGER PRIMARY KEY, entry_id TEXT NOT NULL REFERENCES entries(id), revision INTEGER NOT NULL,
  action TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL, snapshot TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS legacy_delete_queue (
  entry_id TEXT PRIMARY KEY REFERENCES entries(id), factory TEXT NOT NULL,
  legacy_id INTEGER NOT NULL, version TEXT NOT NULL, actor TEXT NOT NULL,
  generation TEXT, status TEXT NOT NULL DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS exports (
 id TEXT PRIMARY KEY, factory TEXT NOT NULL, actor TEXT NOT NULL, expires INTEGER NOT NULL, content BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS review_reads (
 factory TEXT NOT NULL, actor_id TEXT NOT NULL, entry_id TEXT NOT NULL REFERENCES entries(id),
 revision INTEGER NOT NULL, read_at TEXT NOT NULL, PRIMARY KEY(factory,actor_id,entry_id));
'''


def database_path():
    return Path(settings.qc_department_data_dir).resolve() / '_inspection_sheet' / 'inspections.sqlite3'


@contextmanager
def store(write=False, review=False, *, archive_workflow=False):
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=20)
    conn.row_factory = sqlite3.Row
    new_files=[]
    file_token=photo_assets.created_files.set(new_files)
    try:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.executescript(SCHEMA + photo_assets.SCHEMA)
        migrate_pending(conn)
        conn.execute("CREATE TABLE IF NOT EXISTS entry_details (entry_id TEXT PRIMARY KEY REFERENCES entries(id), improvement TEXT NOT NULL DEFAULT '', submitted_at TEXT NOT NULL DEFAULT '', submitted_snapshot TEXT NOT NULL DEFAULT '');")
        migrate_review(conn)
        if review:
            from app.services import qc_inspection_summary as summary
            with summary.store():pass
            target=Path(settings.qc_department_data_dir).resolve() / '_summary' / 'summaries.sqlite3'
            conn.execute('ATTACH DATABASE ? AS qsum',(str(target),))
        if archive_workflow:
            with wf.store():
                pass
            target = Path(settings.qc_department_data_dir).resolve() / '_workflow' / 'workflow.sqlite3'
            conn.execute('ATTACH DATABASE ? AS qflow', (str(target),))
        conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        for file in new_files:file.unlink(missing_ok=True)
        raise
    finally:
        photo_assets.created_files.reset(file_token)
        conn.close()


REVIEW_FIELDS = {'responsible': ('responsible', 200), 'firstResponsible': ('first_responsible', 200),
    'secondResponsible': ('second_responsible', 200), 'otherRemark': ('other_remark', 20000),
    'inspectionFactory': ('inspection_factory', 200), 'reportStatus': ('report_status', 200), 'customerRequirements': ('customer_requirements', 20000), 'shipDate': ('ship_date', 10),
    'contractNo': ('contract_no', 200), 'customerCode': ('customer_code', 200), 'shippedQuantity': ('shipped_quantity', 32)}
REVIEW_EXECUTION_FIELDS = ('actualDate','actualQuantity','sampleQuantity','inspector','institution','reportNo',
    'reportMissingReason','resultExplanation','defects','measurements','inspectorId','institutionId','analysisReason')


def clean_review_execution(raw):
    if not isinstance(raw,dict) or set(raw)-set(REVIEW_EXECUTION_FIELDS):
        raise HTTPException(422,'验货补录字段不正确')
    # Reuse existing date, quantity and structured-detail validation. Only supplied
    # fields override the immutable source; result/remark have their own editors.
    extra={'inspectorId','institutionId','analysisReason'}
    defaults={k:[] if k in {'defects','measurements'} else '' for k in REVIEW_EXECUTION_FIELDS if k not in extra}
    clean=wf.clean_execution({**defaults,**{k:v for k,v in raw.items() if k not in extra},'result':'PENDING','remark':''})
    clean.update({k:wf.text(raw[k],4000 if k=='analysisReason' else 255) for k in extra if k in raw})
    return {k:clean[k] for k in raw}


def migrate_review(conn):
    # Additive migration: old submissions keep flow_version=0 and their original timestamps.
    # Serialize first-open additive DDL across concurrent requests.
    conn.execute('BEGIN IMMEDIATE')
    if 'locked' not in {r['name'] for r in conn.execute('PRAGMA table_info(photo_annotations)')}:
        conn.execute('ALTER TABLE photo_annotations ADD COLUMN locked INTEGER NOT NULL DEFAULT 0')
    fields={'flow_version':"INTEGER NOT NULL DEFAULT 0",'review_state':"TEXT NOT NULL DEFAULT ''",
        'inspection_problem':"TEXT DEFAULT NULL",'review_execution':"TEXT DEFAULT NULL",'confirmed_at':"TEXT NOT NULL DEFAULT ''",
        'confirmed_by':"TEXT NOT NULL DEFAULT ''",'approved_snapshot':"TEXT NOT NULL DEFAULT ''",
        'last_actor':"TEXT NOT NULL DEFAULT '{}'",'last_location':"TEXT NOT NULL DEFAULT ''",'last_changed_at':"TEXT NOT NULL DEFAULT ''",
        'deleted_at':"TEXT NOT NULL DEFAULT ''",'deleted_by':"TEXT NOT NULL DEFAULT ''",'delete_reason':"TEXT NOT NULL DEFAULT ''"}
    fields.update({column: 'TEXT DEFAULT NULL' for column, _ in REVIEW_FIELDS.values()})
    present={r['name'] for r in conn.execute('PRAGMA table_info(entry_details)')}
    for key,ddl in fields.items():
        if key not in present:conn.execute('ALTER TABLE entry_details ADD COLUMN '+key+' '+ddl)
    present={r['name'] for r in conn.execute('PRAGMA table_info(changes)')}
    for key,ddl in {'location':"TEXT NOT NULL DEFAULT ''",'diff':"TEXT NOT NULL DEFAULT '{}'",'request_key':"TEXT NOT NULL DEFAULT ''",'notification_seen_by':"TEXT NOT NULL DEFAULT '{}'"}.items():
        if key not in present:conn.execute('ALTER TABLE changes ADD COLUMN '+key+' '+ddl)
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS inspection_request_keys ON changes(entry_id,request_key) WHERE request_key<>''")
    present = {r['name'] for r in conn.execute('PRAGMA table_info(legacy_delete_queue)')}
    for key, ddl in {'generation': 'TEXT', 'status': "TEXT NOT NULL DEFAULT 'pending'"}.items():
        if key not in present:
            conn.execute('ALTER TABLE legacy_delete_queue ADD COLUMN ' + key + ' ' + ddl)
    conn.commit()


def scalar(value):
    return '' if value is None else str(value)


def base_fields(source):
    result = {key: source.get(key, '') for key, _ in COLUMNS if key not in {'date', 'remark', 'result', 'photos', 'submit', 'improvement'}}
    start, end = wf.source_date(source.get('dateFrom')), wf.source_date(source.get('dateTo'))
    result.update(dateFrom=start, dateTo=end or start, sourceRevision=source.get('sourceRevision'),
                  sourceNote=scalar(source.get('sourceRemark', source.get('remark', ''))))
    # Keep the captured source contract stable even though completion is no longer a display column.
    result['completion'] = source.get('completion', '')
    result['sourceRecord'] = {k:v for k,v in source.items() if k not in {'input','tasks'}}
    result['actualDate'] = wf.source_date(source.get('actualDate'))
    for key in ('inspectionProblem','otherRemark','inspectionFactory','reportStatus','responsible','firstResponsible','secondResponsible'):
        if key in source:result[key]=source[key]
    result['referenceData']=bool(source.get('reference'))
    return result


def legacy_fields(factory, record, examples):
    base = base_fields({'customer':record.get('client'), 'poNo':record.get('orderNo'),
        'productNo':record.get('productNo'), 'productName':record.get('productName'),
        'quantity':record.get('qty'), 'remark':record.get('remark'),'actualDate':record.get('inspDate')})
    # Exact saved provenance + allowlisted full snapshot; never join by name or row position.
    match = re.search(r'^来源：[^\n]*；(schedule-example-row-\d+)\s*$', record.get('remark') or '', re.M)
    source = examples.get(match.group(1)) if match and wf.test_entry_allowed(factory, record) else None
    if source and all(scalar(record.get(a)).strip() == scalar(source.get(b)).strip()
                      for a,b in [('client','customer'),('orderNo','poNo'),('productNo','productNo')]):
        base = base_fields(source)
        base['testData'] = True
    base['actualDate']=wf.source_date(record.get('inspDate'))
    base['testData']=bool(base.get('testData') or wf.test_entry_allowed(factory,record))
    return base


def candidates(factory, records, tasks, sources, examples=(), references=(), legacy_versions=None,
               legacy_generations=None, generation_starts=None):
    """Use explicit source IDs. Distinct batches and duplicate SKUs remain independent."""
    example_map = {r['id']:r for r in examples}
    source_map = {r['id']:r for r in sources}
    versions = legacy_versions or {}
    generations = legacy_generations or {}
    by_id = {record['id']: record for record in records}
    matching_tasks = set()
    linked = set()
    for task in tasks:
        legacy_id = task.get('legacyId')
        if legacy_id in by_id and wf.legacy_task_matches_generation(
                task, task.get('createdAt'), legacy_id, generations.get(str(legacy_id)), generation_starts,
                record=by_id[legacy_id]):
            matching_tasks.add(task['id'])
            linked.add(legacy_id)
    detached = []
    result = []
    for record in records:
        if record['id'] in linked:
            continue
        base = legacy_fields(factory, record, example_map)
        base['legacyId'] = record['id']
        base['legacyReviewState']=scalar(record.get('status')).strip() or 'approved'
        if version := wf.legacy_token(versions.get(str(record['id']))):
            base['_legacyVersion'] = version
        if generation := wf.legacy_token(generations.get(str(record['id']))):
            base['_legacyGeneration'] = generation
        base['legacySubmittedAt']=record.get('submittedAt','')
        base['legacyConfirmedAt']=record.get('reviewAt','')
        base['referenceData']=record['id'] in references
        result.append(('legacy:'+str(record['id']), base, record.get('result',''),
                       base['sourceNote'], []))
    for task in tasks:
        source = source_map.get(task['sourceId'], task['source'])
        base = base_fields(source)
        legacy_id = task.get('legacyId')
        matched = task['id'] in matching_tasks
        if legacy_id is not None:
            original = task.get('legacyOriginal') or {}
            base = legacy_fields(factory, original, example_map)
            base['legacyId'] = legacy_id
            generation = generations.get(str(legacy_id)) if matched else task.get('legacyGeneration')
            base['_legacyGeneration'] = wf.legacy_token(generation) or ''
        else:
            base['quantity'] = task.get('plannedQuantity') if task.get('plannedQuantity') is not None else base['quantity']
            if not base['dateFrom']:
                base['dateFrom'] = base['dateTo'] = wf.source_date(task.get('plannedDate'))
        base.update(workflowId=task['id'], batch=task['batch'], sourceId=task['sourceId'])
        execution = task['execution']
        if task.get('state') in {'pending','approved','returned'}:
            base['legacyReviewState']=task['state']
            base['legacySubmittedAt']=task.get('submittedAt','')
            base['legacyConfirmedAt']=task.get('approvedAt','')
        base['inspectionExecution']=execution
        base['actualQuantity']=execution.get('actualQuantity')
        base['inspector']=execution.get('inspector','')
        base['actualDate']=wf.source_date(execution.get('actualDate'))
        base['referenceData']=bool(task.get('reference') or (matched and legacy_id in references))
        remark = execution.get('remark','')
        if task.get('legacyId') is not None:
            if base.get('testData') and remark == (task.get('legacyOriginal') or {}).get('remark'):
                remark = base['sourceNote']
            remark = remark or base['sourceNote']
        base['testData'] = bool(base.get('testData') or task.get('testEntry'))
        key = f'legacy:{legacy_id}' if matched else 'workflow:'+task['id']
        rows = detached if legacy_id is not None and not matched else result
        rows.append((key,base,execution.get('result',''),remark,task['attachments']))
    # Sales schedules enter this journal only through an explicitly created task.
    # Move detached task mirrors before creating a replacement at the numeric key.
    return detached + result


def get(conn, factory, entry_id, *, include_deleted=False):
    row = conn.execute('SELECT * FROM entries WHERE id=? AND factory=?',(entry_id,factory)).fetchone()
    if row is None:
        raise HTTPException(404,'验货任务不存在')
    if not include_deleted:
        deleted = conn.execute("SELECT 1 FROM entry_details WHERE entry_id=? AND deleted_at<>''", (entry_id,)).fetchone()
        if deleted:
            raise HTTPException(404,'验货任务不存在或已删除')
    return row


def reversal_metadata(event):
    snapshot=json.loads(event['snapshot'])
    return {'eventId':event['id'],'entryId':event['entry_id'],'customer':snapshot.get('customer',''),'poNo':snapshot.get('poNo',''),
            'at':event['created_at'],'actor':json.loads(event['actor']),'location':event['location'],
            'reason':json.loads(event['diff']).get('reason','')}


def review_notifications(factory, actor, body=None, *, action):
    """Read unseen audit events for the destination page and authenticated user."""
    destination = {'revoke': 'pending', 'return-to-inspection': 'returned_to_inspection'}[action]
    user=str(actor['id'])
    if body is not None and (set(body)!={'eventIds'} or not isinstance(body['eventIds'],list)
            or any(type(i) is not int or i<1 for i in body['eventIds'])):
        raise HTTPException(422,'通知事件编号不正确')
    with store(body is not None) as conn:
        events = list(conn.execute("""
            SELECT c.* FROM changes c
            JOIN entries e ON e.id=c.entry_id
            JOIN entry_details d ON d.entry_id=e.id
            WHERE e.factory=? AND c.action=? AND d.review_state=? AND d.deleted_at=''
              AND (c.action='revoke' OR c.id=(
                  SELECT max(previous.id) FROM changes previous
                  WHERE previous.entry_id=c.entry_id AND previous.action=c.action))
            ORDER BY c.id
        """, (factory, action, destination)))
        if body is None:
            items = []
            for event in events:
                if user in json.loads(event['notification_seen_by']):
                    continue
                item = reversal_metadata(event)
                if action == 'return-to-inspection':
                    item['productNo'] = json.loads(event['snapshot']).get('productNo', '')
                items.append(item)
            return {'items': items}
        wanted=set(body['eventIds']);seen=[]
        # Only acknowledgment metadata changes; original event/snapshot stays immutable.
        for event in events:
            if event['id'] not in wanted:continue
            users=json.loads(event['notification_seen_by'])
            users.setdefault(user,wf.now())
            conn.execute('UPDATE changes SET notification_seen_by=? WHERE id=?',(wf.dump(users),event['id']))
            seen.append(event['id'])
        return {'shown':seen}


def reversal_notifications(factory, actor, body=None):
    return review_notifications(factory, actor, body, action='revoke')


def review_read_versions(factory, actor_id):
    with store() as conn:
        return dict(conn.execute('SELECT entry_id,revision FROM review_reads WHERE factory=? AND actor_id=?',
                                 (factory, actor_id)))


def review_classification(base, state, flow_version, submitted_at):
    # Older standalone mirrors may have a flow-v2 row with no local review state.
    standalone = type(base.get('legacyId')) is int and not base.get('workflowId') and not state and not submitted_at
    legacy_state = base.get('legacyReviewState')
    if standalone:
        legacy_state = scalar(legacy_state).strip() or 'approved'
    if not (standalone or not flow_version):
        return state, False
    if legacy_state in {'pending', 'returned'}:
        state = 'pending'
    return state, bool(submitted_at or legacy_state == 'approved')


def mark_review_read(factory, actor_id, body):
    ids, versions = body.get('entryIds'), body.get('revisions')
    if (set(body) != {'entryIds', 'revisions'} or not isinstance(ids, list) or not 1 <= len(ids) <= 500
            or any(not isinstance(i, str) or not re.fullmatch(r'[a-f0-9]{32}', i) for i in ids)
            or len(ids) != len(set(ids))
            or not isinstance(versions, dict) or set(versions) != set(ids)
            or any(type(v) is not int or v < 0 for v in versions.values())):
        raise HTTPException(422, '待审核记录或阅读版本不正确')
    saved = {}
    with store(True) as conn:
        placeholders = ','.join('?' for _ in ids)
        for row in conn.execute(f"""SELECT e.id,e.revision,e.base,d.review_state,d.flow_version,d.submitted_at
            FROM entries e
            LEFT JOIN entry_details d ON d.entry_id=e.id
            WHERE e.factory=? AND COALESCE(d.deleted_at,'')=''
              AND e.id IN ({placeholders})""", (factory, *ids)):
            if versions[row['id']] != row['revision']:
                continue
            state, _ = review_classification(json.loads(row['base']), row['review_state'] or '',
                                             row['flow_version'], row['submitted_at'])
            if state == 'pending':
                saved[row['id']] = row['revision']
        conn.executemany("""INSERT INTO review_reads VALUES(?,?,?,?,?)
            ON CONFLICT(factory,actor_id,entry_id) DO UPDATE SET revision=excluded.revision,read_at=excluded.read_at""",
            [(factory, actor_id, entry_id, version, wf.now()) for entry_id, version in saved.items()])
    return {'read': saved}


def unpack(conn, row, include_photos=True):
    photos = []
    if include_photos:
        for photo in conn.execute('''SELECT p.id,p.name,p.origin,m.version,m.annotations,m.locked FROM photos p
                LEFT JOIN photo_annotations m ON m.photo_id=p.id
                WHERE p.entry_id=? AND p.removed=0 ORDER BY p.created_at,p.id''',(row['id'],)):
            item = {'id':photo['id'],'name':photo['name']}
            if photo['locked']:
                item['annotationLocked'] = True
                if (photo['origin'] or '').startswith('inspector:'):
                    item['captureKey'] = photo['origin'].split(':', 1)[1]
            if photo['annotations'] is not None:
                item.update(annotations=json.loads(photo['annotations']),annotationVersion=photo['version'])
            photos.append(item)
    extension=conn.execute('SELECT * FROM entry_details WHERE entry_id=?',(row['id'],)).fetchone()
    base=json.loads(row['base'])
    base.pop('_legacyVersion', None)
    base.pop('_legacyGeneration', None)
    if row['source_key'].startswith('desk:excel:') and not base.get('inspectionMethod'):
        base['inspectionMethod'] = wf.template_inspection_method(base.get('agency'))
    base.update(improvement=extension['improvement'] if extension else '',submittedAt=extension['submitted_at'] if extension else '')
    base.update(flowVersion=extension['flow_version'] if extension else 0,
        reviewState=extension['review_state'] if extension else '',
        confirmedAt=extension['confirmed_at'] if extension else '',confirmedBy=extension['confirmed_by'] if extension else '',
        lastActor=json.loads(extension['last_actor']) if extension else {},
        lastLocation=extension['last_location'] if extension else '',lastChangedAt=extension['last_changed_at'] if extension else '')
    if extension and extension['inspection_problem'] is not None:base['inspectionProblem']=extension['inspection_problem']
    for key, (column, _) in REVIEW_FIELDS.items():
        if extension and extension[column] is not None:base[key]=extension[column]
    base['reviewState'], base['legacyCompleted'] = review_classification(
        base, base['reviewState'], base['flowVersion'], base['submittedAt'])
    if extension and extension['submitted_snapshot']:
        base['submittedBy']=json.loads(extension['submitted_snapshot']).get('submittedBy','')
    reversal=conn.execute("SELECT * FROM changes WHERE entry_id=? AND action='revoke' ORDER BY id DESC LIMIT 1",(row['id'],)).fetchone()
    base['lastReversal']=reversal_metadata(reversal) if reversal else None
    if extension and extension['review_execution'] is not None:
        base['inspectionExecution']={**(base.get('inspectionExecution') or {}),**json.loads(extension['review_execution'])}
        for key in ('actualDate','actualQuantity','inspector'):
            if key in json.loads(extension['review_execution']):base[key]=base['inspectionExecution'][key]
    if extension and base['reviewState']=='approved' and extension['approved_snapshot']:
        confirmed=json.loads(extension['approved_snapshot'])
        if 'inspectionDateSource' in confirmed:
            # Only expose the already-confirmed decision; reads never resolve a date.
            from app.services.qc_inspection_summary import confirmed_date
            base.update(inspectionDate=confirmed_date(confirmed),inspectionDateSource=confirmed['inspectionDateSource'])
    if not extension or extension['ship_date'] is None:base['shipDate']=(base.get('sourceRecord') or {}).get('shipDate','')
    if not extension or extension['customer_requirements'] is None:base['customerRequirements']=(base.get('sourceRecord') or {}).get('customerRequirements','')
    # Review supplements never rewrite the captured upstream order identity.
    for key in ('contractNo','customerCode','shippedQuantity'):
        if not extension or extension[REVIEW_FIELDS[key][0]] is None:
            base[key]=scalar((base.get('sourceRecord') or {}).get(key))
    raw=base.get('sourceResult','')
    source_rejection = is_historical_rejection(raw)
    historical = raw in ('COND','HOLD') or source_rejection
    cumulative_result=raw if historical and not base.get('resultOverride') else row['result']
    result = row['result']
    if is_workbench_item(base) or base['reviewState'] == 'pending':
        # Older mirrors stored mixed-case REJ as blank. A later QC decision always wins.
        if result == '' and source_rejection and not base.get('resultOverride'):
            result = raw
        result = workbench_result(result)
    return {**base, 'id':row['id'], 'sourceKey':row['source_key'], 'cumulativeResult':cumulative_result,
            'result':result, 'completion':'已完成' if result=='PASS' else '未完成',
            'remark':row['remark'], 'revision':row['revision'],
            'updatedAt':row['updated_at'], 'photos':photos}


def legacy_isolation(conn, factory, generations, generation_starts):
    """Pin the first authoritative observation for tombstones created without an identity."""
    conn.execute("""
        INSERT OR IGNORE INTO legacy_delete_queue(entry_id,factory,legacy_id,version,actor,generation,status)
        SELECT e.id,e.factory,json_extract(e.base,'$.legacyId'),'',
               coalesce(json_extract(d.last_actor,'$.id'),''),
               json_extract(e.base,'$._legacyGeneration'),'retained'
        FROM entries e JOIN entry_details d ON d.entry_id=e.id
        WHERE e.factory=? AND d.deleted_at<>'' AND json_type(e.base,'$.legacyId')='integer'
    """, (factory,))
    pending = conn.execute("""SELECT entry_id,legacy_id FROM legacy_delete_queue
        WHERE factory=? AND generation IS NULL""", (factory,)).fetchall()
    for item in pending:
        legacy_id = str(item['legacy_id'])
        # A row inserted after Node began tracking generations is not an untracked original.
        generation = '' if generation_starts.get(legacy_id) else wf.legacy_token(generations.get(legacy_id)) or ''
        conn.execute('UPDATE legacy_delete_queue SET generation=? WHERE entry_id=?', (generation, item['entry_id']))
    return {(r['legacy_id'], r['generation']) for r in conn.execute(
        'SELECT legacy_id,generation FROM legacy_delete_queue WHERE factory=? AND generation IS NOT NULL', (factory,),
    )}


def has_deleted_legacy_records(factory):
    path = database_path()
    if not path.is_file():
        return False
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=20)) as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='legacy_delete_queue'").fetchone():
            if conn.execute('SELECT 1 FROM legacy_delete_queue WHERE factory=? LIMIT 1', (factory,)).fetchone():
                return True
        columns = {row[1] for row in conn.execute('PRAGMA table_info(entry_details)')}
        return 'deleted_at' in columns and conn.execute("""
            SELECT 1 FROM entries e JOIN entry_details d ON d.entry_id=e.id
            WHERE e.factory=? AND d.deleted_at<>'' AND json_type(e.base,'$.legacyId')='integer' LIMIT 1
        """, (factory,)).fetchone() is not None


def isolated_legacy_ids(factory, records, generations, generation_starts):
    if not records or not has_deleted_legacy_records(factory):
        return set()
    generations = generations or {}
    starts = generation_starts or {}
    with store(True) as conn:
        isolated = legacy_isolation(conn, factory, generations, starts)
    hidden = set()
    for record in records:
        legacy_id = record.get('id')
        if type(legacy_id) is not int:
            continue
        generation = wf.legacy_token(generations.get(str(legacy_id)))
        if (generation or not starts.get(str(legacy_id))) and (legacy_id, generation or '') in isolated:
            hidden.add(legacy_id)
    return hidden


def link_legacy_record(factory, body, actor, record, reference, generations, generation_starts):
    legacy_id = str(record['id'])
    starts = generation_starts or {}
    generation = wf.legacy_token((generations or {}).get(legacy_id))
    # Link and bind the existing mirror in the same attached transaction as sheet deletion uses.
    with store(True, archive_workflow=True) as conn:
        if generation:
            isolated = (record['id'], generation) in legacy_isolation(conn, factory, generations, starts)
        else:
            isolated = conn.execute("""SELECT 1 FROM entries e JOIN entry_details d ON e.id=d.entry_id
                WHERE e.factory=? AND d.deleted_at<>'' AND json_extract(e.base,'$.legacyId')=?""",
                (factory, record['id'])).fetchone()
        if isolated:
            raise HTTPException(409, '该历史原件已从 QC 撤出并保留待核对')
        mirrors = []
        for row in conn.execute("""SELECT e.id,e.base,d.submitted_at,d.review_state
            FROM entries e LEFT JOIN entry_details d ON d.entry_id=e.id
            WHERE e.factory=? AND coalesce(d.deleted_at,'')='' AND json_extract(e.base,'$.legacyId')=?""",
            (factory, record['id'])):
            base = json.loads(row['base'])
            known_generation = base.get('_legacyGeneration')
            matches_generation = ((known_generation or None) == generation if known_generation is not None
                                  else not starts.get(legacy_id))
            if not matches_generation or base.get('workflowId'):
                continue
            if row['submitted_at'] or row['review_state'] in {'pending', 'approved'}:
                raise HTTPException(409, '该记录已进入审核中心，请在审核中心处理')
            mirrors.append((row['id'], base))
        if len(mirrors) > 1:
            raise HTTPException(409, '该记录有多个验货表关联，请刷新核对')
        task = wf.create_entry(factory, body, actor, record, reference, connection=conn,
                               legacy_generation=generation, generation_starts=starts)
        bound = conn.execute("""SELECT e.base FROM entries e LEFT JOIN entry_details d ON d.entry_id=e.id
            WHERE e.factory=? AND coalesce(d.deleted_at,'')='' AND json_extract(e.base,'$.workflowId')=?""",
            (factory, task['id'])).fetchall()
        for row in bound:
            base = json.loads(row['base'])
            bound_generation = base.get('_legacyGeneration')
            if (mirrors or len(bound) > 1 or base.get('legacyId') != record['id']
                    or (bound_generation is not None and (bound_generation or None) != generation)):
                raise HTTPException(409, '该修订任务已关联另一条历史原件，请刷新核对')
        for entry_id, base in mirrors:
            base['workflowId'] = task['id']
            if generation:
                base['_legacyGeneration'] = generation
            conn.execute('UPDATE entries SET base=?,revision=revision+1 WHERE id=?', (wf.dump(base), entry_id))
        return task


def detach_conflicting_legacy_mirrors(conn, factory, rows, generations):
    """Repair only links disproved by the authoritative snapshot; retain all inspection evidence."""
    for key, base, _, _, _ in rows:
        legacy_id = base.get('legacyId')
        current = wf.legacy_token((generations or {}).get(str(legacy_id)))
        if not key.startswith('workflow:') or not current or current == base.get('_legacyGeneration'):
            continue
        wrong_mirrors = conn.execute("""SELECT e.id,e.source_key FROM entries e
            JOIN entry_details d ON d.entry_id=e.id AND d.deleted_at=''
            WHERE e.factory=? AND json_extract(e.base,'$.workflowId')=?
              AND json_extract(e.base,'$.legacyId')=? AND json_extract(e.base,'$._legacyGeneration')=?""",
            (factory, base['workflowId'], legacy_id, current)).fetchall()
        for mirror in wrong_mirrors:
            # A previous sync may have moved this mirror to the wrong task's key.
            target = mirror['source_key'] if mirror['source_key'] != key else f'legacy:{legacy_id}:{current}'
            if target != mirror['source_key'] and conn.execute(
                    'SELECT 1 FROM entries WHERE factory=? AND source_key=?', (factory, target)).fetchone():
                continue
            conn.execute("""UPDATE entries SET source_key=?,base=json_remove(base,'$.workflowId'),revision=revision+1
                WHERE id=?""", (target, mirror['id']))


def sync(factory, rows, copy_photos=True, legacy_generations=None, generation_starts=None):
    ids = [];photo_warnings=set()
    starts = generation_starts or {}
    with store(True) as conn:
        deleted_ids={r[0] for r in conn.execute("SELECT e.id FROM entries e JOIN entry_details d ON d.entry_id=e.id WHERE e.factory=? AND d.deleted_at<>''",(factory,))}
        isolated = legacy_isolation(conn, factory, legacy_generations, starts) if legacy_generations is not None and deleted_ids else set()
        detach_conflicting_legacy_mirrors(conn, factory, rows, legacy_generations)
        source_counts={}
        for _,base,_,_,_ in rows:
            if base.get('sourceId'):source_counts[base['sourceId']]=source_counts.get(base['sourceId'],0)+1
        for key,base,result,remark,attachments in rows:
            generation = base.get('_legacyGeneration') or ''
            numeric_legacy_key = key.startswith('legacy:') and type(base.get('legacyId')) is int
            if numeric_legacy_key and (base['legacyId'], generation) in isolated:
                continue
            previous = conn.execute('SELECT * FROM entries WHERE factory=? AND source_key=?',(factory,key)).fetchone()
            old_base = json.loads(previous['base']) if previous else {}
            current = wf.legacy_token((legacy_generations or {}).get(str(base.get('legacyId'))))
            if (previous and not numeric_legacy_key and current and current != generation
                    and old_base.get('_legacyGeneration') == current):
                # A conflicting historic mirror with an occupied recovery key cannot be merged safely.
                ids.append(previous['id'])
                continue
            if numeric_legacy_key and generation:
                if previous:
                    previous_generation = old_base.get('_legacyGeneration')
                    if previous_generation is None and starts.get(str(base['legacyId'])):
                        previous_generation = old_base['_legacyGeneration'] = ''
                        if previous['id'] not in deleted_ids:
                            conn.execute('UPDATE entries SET base=? WHERE id=?', (wf.dump(old_base), previous['id']))
                    split = previous['id'] in deleted_ids or (previous_generation is not None and previous_generation != generation)
                else:
                    # A detached workflow may have moved the numeric key while retaining its old entry ID.
                    numeric_id = sha256((factory+'\0'+key).encode()).hexdigest()[:32]
                    occupant = conn.execute('SELECT * FROM entries WHERE factory=? AND id=?', (factory, numeric_id)).fetchone()
                    occupant_base = json.loads(occupant['base']) if occupant else {}
                    split = occupant is not None and occupant_base.get('_legacyGeneration') != generation
                    if occupant and not split:
                        previous, old_base = occupant, occupant_base
                if split:
                    key += ':' + generation
                    previous = conn.execute('SELECT * FROM entries WHERE factory=? AND source_key=?',(factory,key)).fetchone()
                    old_base = json.loads(previous['base']) if previous else {}
            if (numeric_legacy_key and previous and base.get('workflowId') and old_base.get('workflowId')
                    and old_base['workflowId'] != base['workflowId']):
                # A workflow can only adopt its own mirror or an unbound original.
                key = 'workflow:' + base['workflowId']
                previous = conn.execute('SELECT * FROM entries WHERE factory=? AND source_key=?', (factory, key)).fetchone()
                old_base = json.loads(previous['base']) if previous else {}
            entry_id = sha256((factory+'\0'+key).encode()).hexdigest()[:32]
            if not previous and numeric_legacy_key:
                # A stale read can find the right generation's ID under its temporary workflow key.
                previous = conn.execute('SELECT * FROM entries WHERE factory=? AND id=?', (factory, entry_id)).fetchone()
                if previous:
                    old_base = json.loads(previous['base'])
                    owner, task = old_base.get('workflowId'), base.get('workflowId')
                    if (old_base.get('_legacyGeneration') or '') != generation or (owner and task and owner != task):
                        continue
            # A scheduled source becoming its first workflow keeps the same business identity.
            # Subsequent batches remain independent; never join on customer/PO/SKU.
            if not previous and base.get('workflowId'):
                linked=list(conn.execute("SELECT * FROM entries WHERE factory=? AND json_extract(base,'$.workflowId')=?",(factory,base['workflowId'])))
                if not numeric_legacy_key and current and current != generation:
                    linked = [item for item in linked if json.loads(item['base']).get('_legacyGeneration') != current]
                source=conn.execute('SELECT * FROM entries WHERE factory=? AND source_key=?',(factory,'source:'+str(base.get('sourceId','')))).fetchone()
                if not linked and source and source['id'] not in deleted_ids:
                    if source_counts.get(base.get('sourceId'))==1:linked=[source]
                    else:base['lineageConflict']='原排期已拆为多个批次，无法自动归属先前填写的验货记录'
                if len(linked)==1:
                    previous=linked[0]
                    old_base=json.loads(previous['base'])
                    if previous['id'] not in deleted_ids:
                        conn.execute('UPDATE entries SET source_key=? WHERE id=?',(key,previous['id']))
                elif len(linked)>1:base['lineageConflict']='同一流程关联了多个验货记录，需要核对'
            if previous:entry_id=previous['id']
            if entry_id in deleted_ids:
                continue  # Tombstoned deletions never resurrect during source refresh.
            ids.append(entry_id)
            if numeric_legacy_key and old_base.get('workflowId') and not base.get('workflowId'):
                # A list may have read its sources before link_legacy_record committed this binding.
                continue
            if previous and conn.execute("""SELECT 1 FROM entry_details WHERE entry_id=?
                    AND (submitted_at<>'' OR review_state IN ('pending','approved'))""",(entry_id,)).fetchone():
                # Generation identifies what to hide; it never authorizes Node removal.
                if '_legacyGeneration' not in old_base and '_legacyGeneration' in base:
                    old_base['_legacyGeneration'] = base['_legacyGeneration']
                    # The approved projection still refers to the same business revision.
                    conn.execute('UPDATE entries SET base=? WHERE id=?', (wf.dump(old_base),entry_id))
                continue  # Submitted fields/photos stay frozen.
            base['historicalResult'] = result if result not in (None,'',*RESULTS) else ''
            base['sourceResult']=result or ''
            base['resultOverride']=False
            if previous:
                if old_base.get('_legacyVersion'):
                    base['_legacyVersion'] = old_base['_legacyVersion']
                else:
                    base.pop('_legacyVersion', None)
                if '_legacyGeneration' in old_base:
                    base['_legacyGeneration'] = old_base['_legacyGeneration']
                if 'resultOverride' in old_base:base['resultOverride']=old_base['resultOverride']
                else:
                    # Old entries already have immutable save receipts; photo/remark-only saves do not change judgment.
                    prior='FAIL' if result in ('FAIL','REJ') else result if result in ('PASS','PENDING') else ''
                    for change in conn.execute("SELECT snapshot FROM changes WHERE entry_id=? AND action='save' ORDER BY revision",(entry_id,)):
                        value=json.loads(change['snapshot']).get('result','')
                        if value!=prior:base['resultOverride']=True
                        prior=value
                stale=isinstance(base.get('sourceRevision'),int) and isinstance(old_base.get('sourceRevision'),int) and base['sourceRevision']<old_base['sourceRevision']
                if previous['base'] != wf.dump(base) and not stale:
                    conn.execute('UPDATE entries SET base=?,revision=revision+1 WHERE id=?',(wf.dump(base),entry_id))
            else:
                initial = result if base.get('legacyReviewState') == 'approved' else workbench_result(result)
                normalized = initial if initial in RESULTS else ''
                conn.execute('INSERT INTO entries VALUES(?,?,?,?,?,?,0,0,?)',
                    (entry_id,factory,key,wf.dump(base),normalized,remark or '',wf.now()))
                conn.execute('INSERT INTO entry_details(entry_id,flow_version) VALUES(?,?)',(entry_id,0 if base.get('legacyReviewState') in {'pending','approved','returned'} else 2))
            # Preserve existing photos as independent copies. Original reviewed evidence is immutable.
            for attachment in attachments if copy_photos else []:
                origin = base.get('workflowId','')+':'+attachment['id']
                if not attachment['mime'].startswith('image/') or conn.execute('SELECT 1 FROM photos WHERE entry_id=? AND origin=?',(entry_id,origin)).fetchone():
                    continue
                try:
                    content = wf.read_file(factory,base['workflowId'],attachment['id'])['content']
                    details=photo_assets.inspect(content)
                except (HTTPException,OSError):
                    # Keep the original attachment untouched and retry on a later ordinary page refresh.
                    # An unavailable historical photo must not hide readable inspection text.
                    photo_warnings.add(entry_id);continue
                photo_id=uuid4().hex
                conn.execute('INSERT INTO photos VALUES(?,?,?,?,?,?,0,?)',
                    (photo_id,entry_id,attachment['name'],b'',sha256(content).hexdigest(),origin,wf.now()))
                photo_assets.save(conn,photo_id,content,details=details)
                conn.execute('UPDATE entries SET revision=revision+1 WHERE id=?',(entry_id,))
        # Preserve existing inspection history. Pre-push source caches stay hidden until
        # a confirmed task adopts them above, including any previously saved input.
        retained=[]
        for row in conn.execute('SELECT * FROM entries WHERE factory=?',(factory,)):
            if row['id'] in deleted_ids:
                continue
            if row['id'] in ids or row['source_key'].startswith('desk:'):
                item=unpack(conn,row,copy_photos)
                if row['id'] in photo_warnings:item['photoWarning']='来源照片暂不可用；刷新可重试，文字仍可保存和导入'
                retained.append(item)
            elif row['edited'] and not row['source_key'].startswith('source:'):
                item=unpack(conn,row,copy_photos)
                item['sourceWarning']='来源已移除、取消或生成了新批次；保留原验货记录，未自动合并。'
                retained.append(item)
        return {'items':retained, 'results':list(ALLOWED_INSPECTION_RESULTS), 'columns':[{'key':key,'label':label} for key,label in COLUMNS]}


def revision(row, body):
    if type(body.get('revision')) is not int or body['revision'] != row['revision']:
        raise HTTPException(409,'记录已更新，填写内容已保留；请重新读取服务器版本后重试')


def workbook_save_key(body):
    key=body.get('requestKey','')
    if 'requestKey' in body and (not isinstance(key,str) or not re.fullmatch(r'[a-f0-9-]{16,64}',key)):
        raise HTTPException(422,'保存编号不正确')
    fingerprint=sha256(json.dumps({k:v for k,v in body.items() if k!='requestKey'},ensure_ascii=False,sort_keys=True,
        separators=(',',':')).encode()).hexdigest() if key else ''
    return key,fingerprint


def workbook_saved(conn,row,key,fingerprint,actor,action):
    if not key:return None
    receipt=conn.execute('SELECT * FROM changes WHERE entry_id=? AND request_key=?',(row['id'],key)).fetchone()
    if not receipt:return None
    if (receipt['action']!=action or json.loads(receipt['actor']).get('id')!=actor.get('id')
        or json.loads(receipt['snapshot']).get('_saveRequestFingerprint')!=fingerprint):
        raise HTTPException(409,'同一保存编号不能用于不同操作')
    if receipt['revision']!=row['revision']:
        raise HTTPException(409,'记录已更新，填写内容已保留；请重新读取服务器版本后重试')
    return unpack(conn,row)


def changed(conn, row, action, actor, *, before=None, location='验货台', request_key='', extra=None, request_fingerprint=''):
    stamp=wf.now()
    conn.execute("INSERT INTO entry_details(entry_id,last_actor,last_location,last_changed_at) VALUES(?,?,?,?) ON CONFLICT(entry_id) DO UPDATE SET last_actor=excluded.last_actor,last_location=excluded.last_location,last_changed_at=excluded.last_changed_at",(row['id'],wf.dump(actor),location,stamp))
    conn.execute('UPDATE entries SET revision=revision+1,edited=1,updated_at=? WHERE id=?',(stamp,row['id']))
    current=get(conn,row['factory'],row['id']);item=unpack(conn,current)
    fields=('result','remark','improvement','inspectionProblem','photos','reviewState','submittedAt','confirmedAt','confirmedBy',*REVIEW_FIELDS)
    delta={k:{'before':before.get(k),'after':item.get(k)} for k in fields if before is not None and (before.get(k) or '')!=(item.get(k) or '')}
    if before is not None:
        for key in REVIEW_EXECUTION_FIELDS:
            old=(before.get('inspectionExecution') or {}).get(key)
            new=(item.get('inspectionExecution') or {}).get(key)
            if old!=new:delta['inspectionExecution.'+key]={'before':old,'after':new}
    if extra:delta.update(extra)
    if action=='revoke':
        item['lastReversal']={'entryId':row['id'],'customer':item.get('customer',''),'poNo':item.get('poNo',''),
            'at':stamp,'actor':actor,'location':location,'reason':(extra or {}).get('reason','')}
    snapshot={**item,'_saveRequestFingerprint':request_fingerprint} if request_fingerprint else item
    event=conn.execute('INSERT INTO changes(entry_id,revision,action,actor,created_at,snapshot,location,diff,request_key) VALUES(?,?,?,?,?,?,?,?,?)',
        (row['id'],current['revision'],action,wf.dump(actor),stamp,wf.dump(snapshot),location,wf.dump(delta),request_key))
    if action=='revoke':
        item['lastReversal']['eventId']=event.lastrowid
        conn.execute('UPDATE changes SET snapshot=? WHERE id=?',(wf.dump(item),event.lastrowid))
    return item


def save(factory, entry_id, body, actor, review=False):
    allowed={'revision','result','remark','improvement','inspectionProblem','inspectionExecution'} | (set(REVIEW_FIELDS) | {'requestKey','manualOrder'} if review else set())
    if not {'revision','result','remark'} <= set(body) or set(body)-allowed or body['result'] not in EDITABLE_RESULTS:
        raise HTTPException(422,'验货结果只接受空草稿、PASS、FAIL、PENDING、LG')
    request_key,fingerprint=workbook_save_key(body)
    for key in ('remark','improvement','inspectionProblem',*REVIEW_FIELDS):
        if key in body and (not isinstance(body[key],str) or len(body[key])>REVIEW_FIELDS.get(key, ('',20000))[1] or any(ord(c)<32 and c not in '\n\r\t' for c in body[key])):
            raise HTTPException(422,'文本过长或包含控制字符；责任人和验货工厂最多200字，备注最多20000字')
        if key in body and key in REVIEW_FIELDS and REVIEW_FIELDS[key][1]==200 and any(c in body[key] for c in '\n\r\t'):
            raise HTTPException(422,'此字段请填写单行文字')
    if 'shipDate' in body:wf.day(body['shipDate'])
    if 'shippedQuantity' in body:wf.number(body['shippedQuantity'])
    if not review and 'inspectionExecution' in body and (not isinstance(body['inspectionExecution'],dict) or set(body['inspectionExecution'])-{'actualDate','sampleQuantity','inspector','inspectorId'}):
        raise HTTPException(422,'验货台只允许填写实际日期、抽查数量和检验人员')
    execution_patch=clean_review_execution(body['inspectionExecution']) if 'inspectionExecution' in body else {}
    with store(True) as conn:
        row=get(conn,factory,entry_id);ensure_editable(conn,row,review)
        receipt=workbook_saved(conn,row,request_key,fingerprint,actor,'save')
        if receipt:return receipt
        revision(row,body)
        before=unpack(conn,row)
        order_changes = {}
        if 'manualOrder' in body:
            from app.services.qc_inspection_intake import manual_order_changes
            order_changes = manual_order_changes(before, body['manualOrder'])
        if review and row['source_key'].startswith('desk:manual:') and order_changes.get('agency', before.get('agency')) == '行验':
            if execution_patch.get('institution') or execution_patch.get('institutionId'):
                raise HTTPException(422, '行验不适用第三方机构')
            if 'agency' in order_changes:
                execution_patch.update(institution='', institutionId='')
        from app.services import qc_options
        for id_key, name_key, group in [('inspectorId','inspector','inspectors'),('institutionId','institution','institutions')]:
            old=before.get('inspectionExecution') or {}
            if id_key in execution_patch:
                identity=execution_patch[id_key]
                # An unlinked historical name may match a listed person or institution.
                if identity=='' and name_key in execution_patch:
                    continue
                execution_patch[name_key] = old.get(name_key,'') if identity and identity==old.get(id_key) else qc_options.selection(factory,actor,group,identity)
            elif name_key in execution_patch and execution_patch[name_key] != old.get(name_key):
                # Legacy text-only clients must not retain another person's stable ID.
                execution_patch[id_key]=''
        result_changed = body['result'] != before['result']
        if not result_changed and body['result']==row['result'] and not order_changes and all(body.get(k,before.get(k,''))==before.get(k,'') for k in ('remark','improvement','inspectionProblem',*REVIEW_FIELDS)) and all((before.get('inspectionExecution') or {}).get(k)==v for k,v in execution_patch.items()):return before
        conn.execute("INSERT INTO entry_details(entry_id,improvement,inspection_problem) VALUES(?,?,?) ON CONFLICT(entry_id) DO UPDATE SET improvement=excluded.improvement,inspection_problem=excluded.inspection_problem",
            (entry_id,body.get('improvement',before['improvement']),body.get('inspectionProblem',before.get('inspectionProblem'))))
        for key, (column, _) in REVIEW_FIELDS.items():
            if key in body:conn.execute('UPDATE entry_details SET '+column+'=? WHERE entry_id=?',(body[key],entry_id))
        if execution_patch:
            saved=conn.execute('SELECT review_execution FROM entry_details WHERE entry_id=?',(entry_id,)).fetchone()[0]
            merged={**json.loads(saved or '{}'),**execution_patch}
            conn.execute('UPDATE entry_details SET review_execution=? WHERE entry_id=?',(wf.dump(merged),entry_id))
        if order_changes or result_changed:
            base = {**json.loads(row['base']), **order_changes}
            if result_changed:
                base['resultOverride']=True
            conn.execute('UPDATE entries SET base=? WHERE id=?',(wf.dump(base),entry_id))
        conn.execute('UPDATE entries SET result=?,remark=? WHERE id=?',(body['result'],body['remark'],entry_id))
        if not result_changed:
            before['result'] = row['result']  # Record a storage-only normalization in the audit.
        return changed(conn,row,'save',actor,before=before,location='审核中心 · 待审核' if review else '验货台',
            request_key=request_key,request_fingerprint=fingerprint,
            extra={key: {'before': before.get(key), 'after': value} for key, value in order_changes.items()})


def normalize_photo(content):
    if not content or len(content)>10*1024*1024:
        raise HTTPException(413,'单张照片须为 10 MB 以内的图片')
    try:
        try:
            from pillow_heif import register_heif_opener
            register_heif_opener()
        except ImportError:
            pass
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as original:
                if original.format not in {'JPEG','PNG','WEBP','HEIF','HEIC'}:
                    raise ValueError()
                if original.width*original.height>40000000:
                    raise ValueError()
                original.load()
                photo=ImageOps.exif_transpose(original).convert('RGB')
                photo.thumbnail((2560,2560))
                output=BytesIO();photo.save(output,'JPEG',quality=90,optimize=True)
                return output.getvalue()
    except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning):
        raise HTTPException(422,'图片损坏或格式不支持，请选择 JPG、PNG、WebP，或将手机照片转为 JPEG 后重试') from None


def add_photo(factory, entry_id, body, actor, review=False, *, include_upload_id=False, capture=False):
    required = {'name', 'content', 'requestKey'}
    extra = {'annotations', 'problemTexts', 'result', 'expectedResult'} if capture else {'revision'}
    if not capture:
        required.add('revision')
    if not required <= body.keys() or body.keys() - required - extra or not isinstance(body['requestKey'], str) or not re.fullmatch(r'[a-f0-9-]{16,64}',body['requestKey']):
        raise HTTPException(422,'照片提交字段不正确')
    name=body['name']
    if not isinstance(name,str) or not 1<=len(name)<=255:
        raise HTTPException(422,'照片名称不正确')
    try:
        content=base64.b64decode(body['content'],validate=True)
    except (ValueError,TypeError,binascii.Error):
        raise HTTPException(422,'照片内容无效') from None
    details=photo_assets.inspect(content)
    digest=details['sha256']
    if capture:
        marks = normalize_marks(body.get('annotations', []))
        texts = [m['text'].strip() for m in marks if m['type'] == 'text']
        chosen = body.get('problemTexts', texts)
        if not isinstance(chosen, list) or any(text not in texts for text in chosen):
            raise HTTPException(422, '同步文字必须来自本张照片')
        wanted = body.get('result', '')
        if wanted not in ('', 'PASS', 'FAIL', 'PENDING', 'LG'):
            raise HTTPException(422, '验货结果不正确')
        fingerprint = sha256(wf.dump([name,digest,marks,chosen,wanted,body.get('expectedResult')]).encode()).hexdigest()
    with store(True) as conn:
        row=get(conn,factory,entry_id)
        origin=('inspector:' if capture else 'upload:')+body['requestKey']
        if capture and conn.execute('SELECT 1 FROM cancelled_inspector_uploads WHERE entry_id=? AND origin=?',(entry_id,origin)).fetchone():
            return {**unpack(conn,row),'captureCancelled':True}
        previous=conn.execute('SELECT id,digest FROM photos WHERE entry_id=? AND origin=?',(entry_id,origin)).fetchone()
        if previous:
            if previous['digest'] != digest and previous['digest'] != sha256(normalize_photo(content)).hexdigest():
                raise HTTPException(409,'同一上传编号不能用于不同照片')
            saved = unpack(conn,row)
            if capture:
                receipt = conn.execute('SELECT snapshot,diff FROM changes WHERE entry_id=? AND request_key=?',(entry_id,origin)).fetchone()
                if not receipt or json.loads(receipt['snapshot']).get('_saveRequestFingerprint') != fingerprint:
                    raise HTTPException(409,'同一拍图编号不能用于不同草稿')
                conflict = json.loads(receipt['diff']).get('resultConflict',{}).get('after')
                return {**saved,'uploadedPhotoId':previous['id'],'resultConflict':conflict}
            if include_upload_id:
                saved['uploadedPhotoId'] = previous['id']
            return saved
        ensure_editable(conn,row,review)
        before=unpack(conn,row)
        if not capture:
            revision(row,body)
        count,total=conn.execute('''SELECT count(*),coalesce(sum(coalesce(json_extract(a.metadata,'$.sourceSize'),
            json_extract(a.metadata,'$.original.size'),length(p.content))),0)
            FROM photos p LEFT JOIN photo_assets a ON a.photo_id=p.id WHERE p.entry_id=? AND p.removed=0''',(entry_id,)).fetchone()
        if count>=50 or total+len(content)>100*1024*1024:
            raise HTTPException(413,'每条任务最多 50 张、100 MB')
        photo_id=uuid4().hex
        conn.execute('INSERT INTO photos VALUES(?,?,?,?,?,?,0,?)',(photo_id,entry_id,name,b'',digest,origin,wf.now()))
        photo_assets.save(conn,photo_id,content,'available' if capture else 'preview-only',details=details)
        if capture:
            conn.execute('INSERT INTO photo_annotations(photo_id,version,annotations,locked) VALUES(?,1,?,1)', (photo_id,wf.dump(marks)))
            existing = before.get('inspectionProblem') or ''
            known = {line.strip() for line in existing.splitlines()}
            synced = list(dict.fromkeys(line.strip() for text in chosen for line in text.splitlines() if line.strip()))
            additions = [line for line in synced if line not in known]
            if additions:
                # Keep the previous field verbatim, including its trailing whitespace.
                # Do not turn a final lone CR into one CRLF with the new separator.
                separator = '\r' if existing.endswith('\r') else '\n'
                merged = (existing + separator if existing else '') + '\n'.join(additions)
                if len(merged)>20000:
                    raise HTTPException(422,'验货问题超过 20000 字')
                conn.execute('INSERT INTO entry_details(entry_id,inspection_problem) VALUES(?,?) ON CONFLICT(entry_id) DO UPDATE SET inspection_problem=excluded.inspection_problem',(entry_id,merged))
            conflict = None
            if wanted and wanted != before['result']:
                if before['result'] or body.get('expectedResult','') != before['result']:
                    conflict = {'serverResult':before['result'],'wantedResult':wanted}
                else:
                    write_inspector_result(conn,row,wanted)
            saved = changed(conn,row,'inspector-capture',actor,before=before,location='移动验货 · 验货人员',request_key=origin,request_fingerprint=fingerprint,extra={'resultConflict':{'after':conflict},'appendedProblem':{'after':additions},'syncedProblem':{'after':synced}})
            return {**saved,'uploadedPhotoId':photo_id,'resultConflict':conflict}
        saved=changed(conn,row,'upload',actor,before=before,location='审核中心 · 待审核' if review else '验货台')
        if include_upload_id:
            saved['uploadedPhotoId'] = photo_id
        return saved


def write_inspector_result(conn,row,value):
    base = {**json.loads(row['base']), 'resultOverride':True}
    conn.execute('UPDATE entries SET result=?,base=? WHERE id=?',(value,wf.dump(base),row['id']))


def inspector_result(factory,entry_id,body,actor):
    if body.keys()-{'result','expectedResult','force'} or body.get('result') not in ('PASS','FAIL','PENDING','LG'):
        raise HTTPException(422,'验货结果不正确')
    with store(True) as conn:
        row=get(conn,factory,entry_id)
        ensure_editable(conn,row)
        before=unpack(conn,row)
        current=before['result']
        if current==body['result']:
            return before
        if current!=body.get('expectedResult','') or (current and body.get('force') is not True):
            raise HTTPException(409,{'serverResult':current,'wantedResult':body['result']})
        write_inspector_result(conn,row,body['result'])
        return changed(conn,row,'save',actor,before=before,location='移动验货 · 验货人员')


def annotation_lines(photo):
    return {line.strip() for mark in photo.get('annotations', []) if mark.get('type') == 'text'
            for line in mark['text'].splitlines() if line.strip()}


def inserted_line_positions(old, new, reverse=False):
    """Locate the earliest/latest possible embedding of the previous lines."""
    positions = {}
    indices = iter(reversed(range(len(new))) if reverse else range(len(new)))
    for i in (reversed(range(len(old))) if reverse else range(len(old))):
        for j in indices:
            if old[i] == new[j]:
                positions[i] = j
                break
        else:
            return {}
    return positions


def anchored_occurrence(old, new, index, anchors):
    """Match equal occurrences between unchanged, uniquely named neighbors."""
    if not any(src != index for src, _ in anchors):
        return None
    old_lo, new_lo = 0, 0
    old_hi, new_hi = len(old), len(new)
    for src, dest in anchors:
        if src < index:
            old_lo, new_lo = src + 1, max(new_lo, dest + 1)
        elif src > index:
            old_hi, new_hi = min(old_hi, src), min(new_hi, dest)
    previous, current = old[old_lo:old_hi], new[new_lo:new_hi]
    offset = index - old_lo
    if len(previous) <= len(current):
        first = inserted_line_positions(previous, current)
        last = inserted_line_positions(previous, current, reverse=True)
    else:
        first = {src: dest for dest, src in inserted_line_positions(current, previous).items()}
        last = {src: dest for dest, src in inserted_line_positions(current, previous, reverse=True).items()}
    if offset in first and first[offset] == last.get(offset):
        return new_lo + first[offset]
    return None


def orphan_problem_lines(conn, entry_id, photos, removed):
    if not annotation_lines(removed):
        return {}
    events = conn.execute('SELECT action,request_key,diff FROM changes WHERE entry_id=? ORDER BY id', (entry_id,))
    refs = {}
    edits = []
    for event in events:
        diff = json.loads(event['diff'])
        if event['action'] == 'inspector-capture' and 'syncedProblem' in diff:
            refs[event['request_key']] = set(diff['syncedProblem']['after'])
        if 'inspectionProblem' in diff:
            edits.append((event['action'],diff['inspectionProblem'],diff.get('appendedProblem',{})))

    def synced_lines(photo):
        if not photo.get('captureKey'):
            return set()
        key = 'inspector:' + photo['captureKey']
        # Older receipts only recorded newly appended lines, not shared choices.
        return refs[key] if key in refs else annotation_lines(photo)

    candidates = synced_lines(removed).copy()
    for photo in photos:
        if photo['id'] != removed['id']:
            candidates.difference_update(synced_lines(photo))
    if not candidates:
        return {}
    # Track the occurrence actually inserted. A later handwritten duplicate
    # can sit before or after it; a removed and retyped line is no longer ours.
    automatic = {}
    for action, field, appended in edits:
        old = (field.get('before') or '').splitlines()
        new = (field.get('after') or '').splitlines()
        old_values, new_values = set(old), set(new)
        old_indices = [i for i, value in enumerate(old) if value in new_values]
        new_indices = [i for i, value in enumerate(new) if value in old_values]
        retained_old = [old[i] for i in old_indices]
        retained_new = [new[i] for i in new_indices]
        if len(retained_new) < len(retained_old):
            # The remaining lines may be an unambiguous subsequence after
            # another problem is removed. Map old indices to surviving ones.
            earliest = {old_indices[src]: new_indices[dest] for dest, src in inserted_line_positions(retained_new, retained_old).items()}
            latest = {old_indices[src]: new_indices[dest] for dest, src in inserted_line_positions(retained_new, retained_old, reverse=True).items()}
        else:
            earliest = {old_indices[src]: new_indices[dest] for src, dest in inserted_line_positions(retained_old, retained_new).items()}
            latest = {old_indices[src]: new_indices[dest] for src, dest in inserted_line_positions(retained_old, retained_new, reverse=True).items()}
        anchors = None
        for value, index in list(automatic.items()):
            del automatic[value]
            if index >= len(old) or old[index] != value or value not in new:
                continue
            if index in earliest and earliest[index] == latest.get(index):
                automatic[value] = earliest[index]
            elif not earliest and not latest:
                if anchors is None:
                    old_counts, new_counts = Counter(old), Counter(new)
                    unique_new = {v: i for i, v in enumerate(new) if new_counts[v] == 1}
                    anchors = [(i, unique_new[v]) for i, v in enumerate(old) if old_counts[v] == 1 and v in unique_new]
                position = anchored_occurrence(old, new, index, anchors)
                if position is not None:
                    automatic[value] = position
        if action == 'inspector-capture':
            added = appended.get('after', set(new) - set(old))
            for value in candidates.intersection(added):
                if value not in old and value in new:
                    automatic[value] = new.index(value)
    return automatic


def remove_entry_photo(conn, before, photo_id):
    photo = next((p for p in before['photos'] if p['id'] == photo_id), None)
    if photo is None:
        raise HTTPException(404, '照片不存在或已删除')
    entry_id = before['id']
    conn.execute('UPDATE photos SET removed=1 WHERE entry_id=? AND id=?', (entry_id,photo_id))
    if photo.get('captureKey'):
        orphaned = orphan_problem_lines(conn, entry_id, before['photos'], photo)
        problem = before.get('inspectionProblem') or ''
        lines = problem.splitlines(keepends=True)
        values = problem.splitlines()
        kept = [line for i,line in enumerate(lines) if orphaned.get(values[i]) != i]
        if len(kept) != len(lines):
            cleaned = ''.join(kept)
            if kept and orphaned.get(values[-1]) == len(lines)-1 and lines[-1] == values[-1]:
                kept[-1] = kept[-1].splitlines()[0]
                cleaned = ''.join(kept)
            conn.execute('UPDATE entry_details SET inspection_problem=? WHERE entry_id=?', (cleaned,entry_id))
    return photo


def inspector_remove_photo(factory, entry_id, body, actor):
    if set(body) != {'photoId'} or not isinstance(body['photoId'], str) or not body['photoId'].strip():
        raise HTTPException(422, '请选择要删除的照片')
    with store(True) as conn:
        row = get(conn, factory, entry_id)
        ensure_editable(conn, row)
        before = unpack(conn, row)
        photo_id = body['photoId']
        # A device may lose the upload receipt after the server commits. Its
        # scoped upload key identifies that photo without resending the image.
        if re.fullmatch(r'inspector:[a-f0-9-]{16,64}', photo_id):
            conn.execute('INSERT OR IGNORE INTO cancelled_inspector_uploads VALUES(?,?)', (entry_id,photo_id))
            pending = conn.execute('SELECT id FROM photos WHERE entry_id=? AND origin=? AND removed=0', (entry_id,photo_id)).fetchone()
            if pending is None:
                return before
            photo_id = pending['id']
        photo = remove_entry_photo(conn, before, photo_id)
        return changed(conn, row, 'remove-photo', actor, before=before, location='移动验货 · 验货人员',
                       extra={'photoName': {'after':photo['name']}})


def remove_photo(factory, entry_id, body, actor, review=False):
    if not {'revision','photoId'}<=set(body) or set(body)-({'revision','photoId','requestKey'} if review else {'revision','photoId'}):
        raise HTTPException(422,'删除字段不正确')
    key,fingerprint=workbook_save_key(body)
    with store(True) as conn:
        row=get(conn,factory,entry_id);ensure_editable(conn,row,review)
        receipt=workbook_saved(conn,row,key,fingerprint,actor,'remove-photo')
        if receipt:return receipt
        revision(row,body);before=unpack(conn,row)
        remove_entry_photo(conn, before, body['photoId'])
        return changed(conn,row,'remove-photo',actor,before=before,location='审核中心 · 待审核' if review else '验货台',
            request_key=key,request_fingerprint=fingerprint)


def photo_info(factory, entry_id):
    with store() as conn:
        get(conn,factory,entry_id)
        rows=conn.execute('''SELECT p.id,p.name,a.metadata,m.version,m.annotations,m.locked
            FROM photos p LEFT JOIN photo_assets a ON a.photo_id=p.id
            LEFT JOIN photo_annotations m ON m.photo_id=p.id
            WHERE p.entry_id=? AND p.removed=0 ORDER BY p.created_at,p.id''',(entry_id,))
        return {'items': [
            {'id':r['id'],'name':r['name'],'originalAvailable':bool(r['metadata'] and json.loads(r['metadata']).get('original')),
             **({'annotationLocked':True} if r['locked'] else {}),
             **({'annotationVersion':r['version'],'annotations':json.loads(r['annotations'])} if r['version'] is not None else {})}
            for r in rows
        ]}


def normalize_marks(raw):
    if not isinstance(raw, list) or len(raw)>40:
        raise HTTPException(422,'照片标记格式不正确，每张最多 40 笔')
    shapes = []
    for shape in raw:
        mark = photo_assets.normalize_annotation(shape, strict=True)
        if mark is None:
            raise HTTPException(422,'照片标记的文字、形状或坐标不正确')
        shapes.append(mark)
    return shapes


def save_photo_annotations(factory, entry_id, body, actor, review=False):
    if (set(body) != {'photoId','annotationVersion','annotations'} or not isinstance(body['photoId'], str)
            or type(body['annotationVersion']) is not int or body['annotationVersion'] < 0):
        raise HTTPException(422,'照片标记格式不正确')
    shapes=normalize_marks(body['annotations'])
    with store(True) as conn:
        row=get(conn,factory,entry_id)
        ensure_editable(conn,row,review)
        photo=conn.execute('''SELECT p.name,m.version,m.annotations,m.locked FROM photos p
            LEFT JOIN photo_annotations m ON m.photo_id=p.id
            WHERE p.id=? AND p.entry_id=? AND p.removed=0''',(body['photoId'],entry_id)).fetchone()
        if photo is None:
            raise HTTPException(404,'照片不存在或已删除')
        if photo['locked']:
            raise HTTPException(409,'验货照片标注已定稿，请重拍并由文员处理废图')
        version = photo['version'] or 0
        previous = json.loads(photo['annotations']) if version else []
        # An identical retry after a lost response must not create a second event.
        if previous == shapes:
            entry = unpack(conn,row)
        else:
            if body['annotationVersion'] != version:
                raise HTTPException(409,'照片标记已更新，请重新打开照片核对')
            version += 1
            conn.execute('''INSERT INTO photo_annotations(photo_id,version,annotations) VALUES(?,?,?)
                ON CONFLICT(photo_id) DO UPDATE SET version=excluded.version,annotations=excluded.annotations''',
                (body['photoId'],version,wf.dump(shapes)))
            entry = changed(conn,row,'photo-annotations',actor,location='审核中心 · 待审核' if review else '验货台',
                extra={'photoName':{'after':photo['name']},'photoMarks':{'before':len(previous),'after':len(shapes)}})
        return {'entry':entry,'photo':{'id':body['photoId'],'annotationVersion':version,'annotations':shapes}}


def read_photo_version(factory, entry_id, photo_id, variant='preview'):
    with store() as conn:
        get(conn,factory,entry_id)
        row=conn.execute('SELECT * FROM photos WHERE id=? AND entry_id=? AND removed=0',(photo_id,entry_id)).fetchone()
        if row is None:raise HTTPException(404,'照片不存在')
        return photo_assets.read(conn,row,variant)


def read_photo(factory, entry_id, photo_id):
    return read_photo_version(factory,entry_id,photo_id)[0]


def migrate_pending(conn):
    """Transactional CHECK expansion; retain row IDs and all child evidence."""
    if all("'"+value+"'" in conn.execute("SELECT sql FROM sqlite_master WHERE name='entries'").fetchone()[0] for value in RESULTS):return
    conn.execute('PRAGMA foreign_keys=OFF')
    try:
        conn.execute('BEGIN IMMEDIATE')
        if not all("'"+value+"'" in conn.execute("SELECT sql FROM sqlite_master WHERE name='entries'").fetchone()[0] for value in RESULTS):
            objects=[r[0] for r in conn.execute("SELECT sql FROM sqlite_master WHERE tbl_name='entries' AND type IN ('index','trigger') AND sql IS NOT NULL")]
            ddl=SCHEMA.split(';')[0].replace('IF NOT EXISTS entries','entries_pending_upgrade')
            conn.execute(ddl)
            conn.execute('INSERT INTO entries_pending_upgrade SELECT * FROM entries')
            conn.execute('DROP TABLE entries')
            conn.execute('ALTER TABLE entries_pending_upgrade RENAME TO entries')
            for sql in objects:conn.execute(sql)
            if conn.execute('PRAGMA foreign_key_check').fetchone():raise RuntimeError('Pending migration foreign-key validation failed')
        conn.commit()
    except Exception:conn.rollback();raise
    finally:conn.execute('PRAGMA foreign_keys=ON')


def is_workbench_item(item):
    return item.get('reviewState') == 'returned_to_inspection' or (
        item.get('reviewState') not in {'pending', 'approved', 'deleted'}
        and not item.get('submittedAt') and not item.get('legacyCompleted')
    )


def ensure_editable(conn, row, review=False):
    item=unpack(conn,row,False)
    if review:
        if item['reviewState']!='pending':raise HTTPException(409,'只有待审核记录可编辑，请刷新核对状态')
    elif not is_workbench_item(item):
        raise HTTPException(409,'记录已提交审核或已完成，请在审核中心核对状态')


def workbench_items(items):
    """Submission state, independent of cumulative workbook merge/undo state."""
    return [item for item in items if is_workbench_item(item)]


def freeze_result(conn, row, item):
    # A direct submit or confirmation must freeze the displayed value even without a prior save.
    if row['result'] != item['result']:
        conn.execute('UPDATE entries SET result=? WHERE id=?', (item['result'], row['id']))


def submit(factory, entry_id, body, actor):
    if set(body)!={'revision'}:raise HTTPException(422,'提交字段不正确')
    with store(True) as conn:
        row=get(conn,factory,entry_id);before=unpack(conn,row)
        if before['submittedAt'] and before['reviewState']!='returned_to_inspection':return before
        if before['legacyCompleted']:raise HTTPException(409,'历史已完成记录保持原状态，不能重复提交')
        if not is_workbench_item(before):raise HTTPException(409,'记录已进入审核中心，不能重复提交')
        revision(row,body)
        if before['result'] not in ALLOWED_INSPECTION_RESULTS:raise HTTPException(422,'请先选择 PASS、FAIL、PENDING 或 LG 并保存')
        previous=conn.execute('SELECT submitted_snapshot FROM entry_details WHERE entry_id=?',(entry_id,)).fetchone()
        previous_snapshot=json.loads(previous[0]) if previous and previous[0] and before['reviewState']=='returned_to_inspection' else None
        stamp=wf.now()
        freeze_result(conn, row, before)
        conn.execute("INSERT INTO entry_details(entry_id,submitted_at,flow_version,review_state) VALUES(?,?,2,'pending') ON CONFLICT(entry_id) DO UPDATE SET submitted_at=excluded.submitted_at,flow_version=2,review_state='pending'",(entry_id,stamp))
        item=changed(conn,row,'submit',actor,before={**before, 'result':row['result']},extra={'resubmission':before['reviewState']=='returned_to_inspection',**({'previousSubmissionSnapshot':previous_snapshot} if previous_snapshot else {})})
        item['submittedBy']=actor['name']
        conn.execute("UPDATE changes SET snapshot=? WHERE entry_id=? AND revision=? AND action='submit'",(wf.dump(item),entry_id,item['revision']))
        conn.execute('UPDATE entry_details SET submitted_snapshot=? WHERE entry_id=?',(wf.dump(item),entry_id))
        return item


def audit(factory, entry_id):
    with store() as conn:
        get(conn,factory,entry_id)
        return {'items':[{'id':r['id'],'revision':r['revision'],'action':r['action'],
            'actor':json.loads(r['actor']),'at':r['created_at'],'location':r['location'],
            'changes':json.loads(r['diff'])} for r in conn.execute('SELECT * FROM changes WHERE entry_id=? ORDER BY id DESC',(entry_id,))]}


def can_revoke_approved(item, *, allow_any_date: bool, today: str | None = None) -> bool:
    if item.get('legacyCompleted'):
        return allow_any_date
    if item.get('reviewState') != 'approved':
        return False
    if allow_any_date:
        return True
    today = today or business_today()
    if business_date_from_timestamp(item.get('confirmedAt')) == today:
        return True
    if 'inspectionDateSource' in item:
        return item.get('inspectionDate') == today
    inspection_day = wf.source_date(item.get('actualDate')) or wf.source_date(item.get('dateFrom'))
    return inspection_day == today


def review_batch(factory, action, body, actor, *, allow_any_date_revoke=True, today=None):
    if action not in {'confirm','revoke'} or set(body)-{'entries','requestKey','reason'} or not isinstance(body.get('entries'),list) or not 1<=len(body['entries'])<=500 or not re.fullmatch(r'[a-f0-9-]{16,64}',str(body.get('requestKey',''))):
        raise HTTPException(422,'审核范围或请求编号不正确')
    entries=body['entries'];reason=body.get('reason','')
    if any(not isinstance(x,dict) or set(x)!={'id','revision'} or not isinstance(x['id'],str) or type(x['revision']) is not int for x in entries) or len({x['id'] for x in entries})!=len(entries):raise HTTPException(422,'审核记录重复或版本不正确')
    if not isinstance(reason,str) or len(reason)>20000 or any(ord(c)<32 and c not in '\n\r\t' for c in reason):raise HTTPException(422,'反审核说明最多20000字')
    from app.services import qc_inspection_summary as summary
    results=[]
    with store(True,review=True) as conn:
        # A request may wait for this write lock across Beijing midnight.
        today_cn = today or business_today()
        for wanted in entries:
            conn.execute('SAVEPOINT review_item')
            try:
                row=get(conn,factory,wanted['id']);before=unpack(conn,row)
                receipt=conn.execute('SELECT * FROM changes WHERE entry_id=? AND request_key=?',(row['id'],body['requestKey'])).fetchone()
                if receipt:
                    previous=json.loads(receipt['diff'])
                    if json.loads(receipt['actor']).get('id')!=actor.get('id') or receipt['action']!=action or previous.get('reason','')!=reason or previous.get('expectedRevision')!=wanted['revision']:raise HTTPException(409,'同一请求编号不能用于不同操作')
                    item=before
                else:
                    revision(row,wanted)
                    expected='pending' if action=='confirm' else 'approved'
                    legacy_revoke=action=='revoke' and before['legacyCompleted']
                    if before['reviewState']!=expected and not legacy_revoke:raise HTTPException(409,'记录状态已变化，请刷新后重试')
                    if action == 'revoke' and not can_revoke_approved(before, allow_any_date=allow_any_date_revoke, today=today_cn):
                        message = ('历史已完成记录仅限本厂 QC 主管反审核' if legacy_revoke else
                                   '已过当天反审核期限（仅限验货日期或审核确认当天），请联系本厂 QC 主管处理')
                        raise HTTPException(403, message)
                    conn.execute('INSERT OR IGNORE INTO entry_details(entry_id) VALUES(?)',(row['id'],))
                    extra = {'reason':reason, 'expectedRevision':wanted['revision']}
                    if action=='confirm':
                        if before['result'] not in ALLOWED_INSPECTION_RESULTS:raise HTTPException(422,'请选择 PASS、FAIL、PENDING 或 LG 后重新审核')
                        freeze_result(conn, row, before)
                        previous = conn.execute('SELECT approved_snapshot FROM entry_details WHERE entry_id=?', (row['id'],)).fetchone()[0]
                        if previous:
                            snapshot = json.loads(previous)
                            raw = snapshot.get('result') or snapshot.get('sourceResult')
                            if is_historical_rejection(raw):
                                # Legacy confirmations may have no separate confirm event.
                                extra['previousApprovalSnapshot'] = snapshot
                        conn.execute("UPDATE entry_details SET flow_version=2,review_state='approved',confirmed_at=?,confirmed_by=? WHERE entry_id=?",(wf.now(),actor['name'],row['id']))
                    else:
                        # An explicit revoke adopts the new review flow; never invent a historical confirmation time.
                        if legacy_revoke:extra['legacyCompleted']=True
                        conn.execute("UPDATE entry_details SET flow_version=2,review_state='pending',approved_snapshot=CASE WHEN approved_snapshot='' THEN ? ELSE approved_snapshot END WHERE entry_id=?",(wf.dump(before),row['id']))
                    item=changed(conn,row,action,actor,before={**before, 'result':row['result']},
                        location='审核中心 · 待审核' if action=='confirm' else '审核中心 · 已审核',request_key=body['requestKey'],extra=extra)
                    if action=='confirm':
                        # Decide once in this confirmation transaction. Never fill the QC input.
                        # Old mirrors can have null order labels; summary indexes use empty text.
                        if item.get('legacyId') is not None:
                            for field in ('customer', 'poNo', 'productNo'):
                                if item.get(field) is None:
                                    item[field] = ''
                        item.update(summary.resolve_inspection_date(item))
                        conn.execute("UPDATE changes SET snapshot=? WHERE entry_id=? AND revision=? AND action='confirm'",(wf.dump(item),row['id'],item['revision']))
                        conn.execute('UPDATE entry_details SET approved_snapshot=? WHERE entry_id=?',(wf.dump(item),row['id']))
                        summary.upsert(conn,factory,'entry:'+row['id'],summary.review_item(item),schema='qsum.')
                    else:
                        identity=sha256((factory+'\0entry:'+row['id']).encode()).hexdigest()[:32]
                        conn.execute('INSERT INTO qsum.changes(record_id,created_at,payload) SELECT id,?,payload FROM qsum.records WHERE id=? AND factory=? AND active=1',(wf.now(),identity,factory))
                        conn.execute('UPDATE qsum.records SET active=0,updated_at=? WHERE id=? AND factory=?',(wf.now(),identity,factory))
                result={'id':row['id'],'ok':True,'item':item}
                if action=='revoke':
                    event=receipt or conn.execute('SELECT * FROM changes WHERE entry_id=? AND request_key=?',(row['id'],body['requestKey'])).fetchone()
                    result['reversal']=reversal_metadata(event)
                results.append(result)
                conn.execute('RELEASE review_item')
            except HTTPException as error:
                conn.execute('ROLLBACK TO review_item');conn.execute('RELEASE review_item')
                results.append({'id':wanted['id'],'ok':False,'status':error.status_code,'message':error.detail})
    return {'results':results,'succeeded':sum(r['ok'] for r in results),'failed':sum(not r['ok'] for r in results)}


def return_to_inspection(factory, entry_id, body, actor, sources=None):
    if not {'revision','requestKey'} <= set(body) or set(body)-{'revision','requestKey','reason'} or type(body['revision']) is not int or not re.fullmatch(r'[a-f0-9-]{16,64}',str(body['requestKey'])):
        raise HTTPException(422,'退回请求或版本不正确')
    reason = body.get('reason', '')
    if not isinstance(reason, str) or len(reason)>20000 or any(ord(c)<32 and c not in '\n\r\t' for c in reason):
        raise HTTPException(422,'退回原因最多20000字')
    with store(True,review=True) as conn:
        row=get(conn,factory,entry_id);before=unpack(conn,row)
        receipt=conn.execute('SELECT * FROM changes WHERE entry_id=? AND request_key=?',(entry_id,body['requestKey'])).fetchone()
        if receipt:
            previous = json.loads(receipt['diff'])
            if (receipt['action'] != 'return-to-inspection' or json.loads(receipt['actor']).get('id') != actor['id']
                    or previous.get('expectedRevision') != body['revision'] or previous.get('reason', '') != reason):
                raise HTTPException(409,'同一请求编号不能用于不同操作')
            return {'item':before,'eventId':receipt['id'],'replayed':True}
        revision(row,body)
        if before['reviewState']!='pending':raise HTTPException(409,'只有待审核记录可以退回验货台，请刷新核对')
        source=next((s for s in sources or [] if s['id']==before.get('sourceId')),before.get('sourceRecord') or {})
        if source.get('sourceStatus')=='cancelled':raise HTTPException(409,'来源订单已取消，不能退回重新验货')
        conn.execute("UPDATE entry_details SET review_state='returned_to_inspection',flow_version=2 WHERE entry_id=?",(entry_id,))
        item=changed(conn,row,'return-to-inspection',actor,before=before,location='审核中心 · 待审核',request_key=body['requestKey'],extra={'expectedRevision':body['revision'],'reason':reason})
        # Defensive deactivation preserves the existing archive and all past payloads.
        identity=sha256((factory+'\0entry:'+entry_id).encode()).hexdigest()[:32]
        conn.execute('INSERT INTO qsum.changes(record_id,created_at,payload) SELECT id,?,payload FROM qsum.records WHERE id=? AND factory=? AND active=1',(wf.now(),identity,factory))
        conn.execute('UPDATE qsum.records SET active=0,updated_at=? WHERE id=? AND factory=?',(wf.now(),identity,factory))
        event=conn.execute('SELECT id FROM changes WHERE entry_id=? AND request_key=?',(entry_id,body['requestKey'])).fetchone()
        return {'item':item,'eventId':event['id'],'replayed':False}


def record_legacy_delete(conn, row, snapshot, actor_id, *, verified):
    legacy_id = snapshot.get('legacyId')
    if type(legacy_id) is not int:
        return None
    base = json.loads(row['base'])
    version = wf.legacy_token(base.get('_legacyVersion')) if verified else None
    generation = '' if base.get('_legacyGeneration') == '' else wf.legacy_token(base.get('_legacyGeneration'))
    conn.execute("""
        INSERT OR IGNORE INTO legacy_delete_queue(entry_id,factory,legacy_id,version,actor,generation,status)
        VALUES (?,?,?,?,?,?,?)
    """, (row['id'], row['factory'], legacy_id, version or '', actor_id, generation,
          'pending' if version else 'retained'))
    return conn.execute('SELECT status FROM legacy_delete_queue WHERE entry_id=?', (row['id'],)).fetchone()[0]


def legacy_archive_needs_snapshot(factory, body):
    entries = body.get('entries')
    if not isinstance(entries, list) or not 1 <= len(entries) <= 500 or not database_path().is_file():
        return False
    ids = [item['id'] for item in entries if isinstance(item, dict) and isinstance(item.get('id'), str)]
    if not ids:
        return False
    placeholders = ','.join('?' for _ in ids)
    with store(archive_workflow=True) as conn:
        return conn.execute(f"""SELECT 1 FROM entries e
            JOIN entry_details d ON d.entry_id=e.id AND d.deleted_at=''
            JOIN qflow.tasks t ON t.factory=e.factory AND t.id=json_extract(e.base,'$.workflowId')
            WHERE e.factory=? AND e.id IN ({placeholders})
              AND length(json_extract(e.base,'$._legacyGeneration'))=32
              AND json_extract(t.payload,'$.legacyGeneration') IS NULL LIMIT 1""", (factory, *ids)).fetchone() is not None


def check_legacy_task_archive(conn, factory, row, before, task, snapshot):
    base = json.loads(row['base'])
    payload = json.loads(task['payload'])
    generation, task_generation = base.get('_legacyGeneration'), payload.get('legacyGeneration')
    original = {'client': base.get('customer'), 'orderNo': base.get('poNo'), 'productNo': base.get('productNo')}
    wrong_generation = generation is not None and task_generation is not None and generation != task_generation
    wrong_original = not (generation and task_generation) and not wf.legacy_original_matches(payload, original)
    duplicate = conn.execute("""SELECT 1 FROM entries e LEFT JOIN entry_details d ON d.entry_id=e.id
        WHERE e.factory=? AND e.id<>? AND coalesce(d.deleted_at,'')='' AND json_extract(e.base,'$.workflowId')=?
        LIMIT 1""", (factory, row['id'], before['workflowId'])).fetchone()
    if payload.get('legacyId') != before['legacyId'] or wrong_generation or wrong_original or duplicate:
        raise HTTPException(409, '历史原件与修订任务关联有冲突，核对后才能删除')
    if wf.legacy_token(generation) and task_generation is None:
        legacy_id = before['legacyId']
        current = (snapshot.get('recordGenerations') or {}).get(str(legacy_id))
        record = next((record for record in snapshot.get('records', []) if record['id'] == legacy_id), None)
        if current != generation or record is None or not wf.legacy_task_matches_generation(
                payload, task['created_at'], legacy_id, current, snapshot.get('recordGenerationStarts'), record=record):
            raise HTTPException(409, '无法核对历史原件与修订任务的代际，核对后才能删除')


def delete_batch(factory, scope, body, actor, *, legacy_snapshot=None):
    """Soft-delete inspection entries and withdraw their projections with an audit trail."""
    locations = {'workbench': '验货台', 'pending': '审核中心 · 待审核', 'approved': '审核中心 · 已审核'}
    if (scope not in locations or set(body) - {'entries', 'requestKey', 'reason'}
            or not isinstance(body.get('entries'), list) or not 1 <= len(body['entries']) <= 500
            or not re.fullmatch(r'[a-f0-9-]{16,64}', str(body.get('requestKey', '')))):
        raise HTTPException(422, '删除范围或请求编号不正确')
    entries = body['entries']
    reason = body.get('reason', '')
    if (any(not isinstance(x, dict) or set(x) != {'id', 'revision'} or not isinstance(x['id'], str)
            or type(x['revision']) is not int for x in entries)
            or len({x['id'] for x in entries}) != len(entries)):
        raise HTTPException(422, '删除记录重复或版本不正确')
    if not isinstance(reason, str) or len(reason) > 2000 or any(ord(c) < 32 and c not in '\n\r\t' for c in reason):
        raise HTTPException(422, '删除说明最多2000字且不能包含非法控制字符')
    reason = reason.strip()
    location = locations[scope]
    results = []
    with store(True, review=True, archive_workflow=True) as conn:
        for wanted in entries:
            conn.execute('SAVEPOINT delete_item')
            try:
                row = get(conn, factory, wanted['id'], include_deleted=True)
                receipt = conn.execute(
                    'SELECT * FROM changes WHERE entry_id=? AND request_key=?',
                    (row['id'], body['requestKey']),
                ).fetchone()
                if receipt:
                    previous = json.loads(receipt['diff'])
                    if (json.loads(receipt['actor']).get('id') != actor.get('id')
                            or receipt['action'] != 'delete'
                            or previous.get('reason', '') != reason
                            or previous.get('expectedRevision') != wanted['revision']
                            or previous.get('scope') != scope):
                        raise HTTPException(409, '同一请求编号不能用于不同操作')
                    snap = json.loads(receipt['snapshot'])
                    legacy_archive = record_legacy_delete(conn, row, snap, actor['id'], verified=False)
                    results.append({
                        'id': row['id'], 'ok': True, 'replayed': True,
                        'workflowId': snap.get('workflowId') or '',
                        'legacyId': snap.get('legacyId'),
                        'legacyArchive': legacy_archive,
                        'customer': snap.get('customer', ''),
                        'poNo': snap.get('poNo', ''),
                        'productNo': snap.get('productNo', ''),
                    })
                    conn.execute('RELEASE delete_item')
                    continue
                if conn.execute("SELECT 1 FROM entry_details WHERE entry_id=? AND deleted_at<>''", (row['id'],)).fetchone():
                    raise HTTPException(404, '验货任务不存在或已删除')
                before = unpack(conn, row)
                revision(row, wanted)
                was_approved = before['reviewState'] == 'approved' or before['legacyCompleted']
                task_id = before.get('workflowId')
                legacy_task = task_id and type(before.get('legacyId')) is int
                task = None
                if task_id and (scope in {'workbench', 'pending'} or legacy_task):
                    task = conn.execute('SELECT state,payload,created_at FROM qflow.tasks WHERE factory=? AND id=?',
                                        (factory, task_id)).fetchone()
                if scope == 'workbench':
                    if not workbench_items([before]):
                        raise HTTPException(409, '该记录已进入审核中心，请在审核中心处理')
                    # The sheet revision does not cover independent workflow approvals.
                    if task_id and (task is None or task['state'] not in wf.EDITABLE):
                        raise HTTPException(409, '关联任务已不在验货台可编辑队列，请刷新后核对')
                elif scope == 'pending':
                    if before['reviewState'] != 'pending' or was_approved:
                        raise HTTPException(409, '记录状态已变化，不再属于待审核队列，请刷新后重试')
                    # The sheet revision does not cover independent workflow approvals.
                    if task_id and (task is None or task['state'] not in (wf.EDITABLE | {'pending'})):
                        raise HTTPException(409, '关联任务已审核或已不在待审核队列，请先反审核退回后再删除')
                elif scope == 'approved' and not was_approved:
                    raise HTTPException(409, '记录状态已变化，不再属于已审核列表，请刷新后重试')
                if legacy_task and task is not None:
                    check_legacy_task_archive(conn, factory, row, before, task, legacy_snapshot or {})
                legacy_archive = record_legacy_delete(conn, row, before, actor['id'], verified=True)
                stamp = wf.now()
                wf.archive_deleted_task(conn, factory, before.get('workflowId'), actor, reason)
                conn.execute('INSERT OR IGNORE INTO entry_details(entry_id) VALUES(?)', (row['id'],))
                conn.execute(
                    """UPDATE entry_details
                       SET flow_version=2, review_state='deleted', deleted_at=?, deleted_by=?, delete_reason=?,
                           last_actor=?, last_location=?, last_changed_at=?
                       WHERE entry_id=?""",
                    (stamp, actor['name'], reason, wf.dump(actor), location, stamp, row['id']),
                )
                new_revision = row['revision'] + 1
                conn.execute('UPDATE entries SET revision=?, edited=1, updated_at=? WHERE id=?', (new_revision, stamp, row['id']))
                diff = {
                    'reason': reason,
                    'expectedRevision': wanted['revision'],
                    'previousReviewState': before['reviewState'],
                    'wasApproved': was_approved,
                    'scope': scope,
                }
                if legacy_archive:
                    diff['legacyArchive'] = legacy_archive
                conn.execute(
                    'INSERT INTO changes(entry_id,revision,action,actor,created_at,snapshot,location,diff,request_key) VALUES(?,?,?,?,?,?,?,?,?)',
                    (row['id'], new_revision, 'delete', wf.dump(actor), stamp, wf.dump(before), location, wf.dump(diff), body['requestKey']),
                )
                identity = sha256((factory + '\0entry:' + row['id']).encode()).hexdigest()[:32]
                conn.execute(
                    'INSERT INTO qsum.changes(record_id,created_at,payload) SELECT id,?,payload FROM qsum.records WHERE id=? AND factory=? AND active=1',
                    (stamp, identity, factory),
                )
                conn.execute(
                    "UPDATE qsum.records SET active=0, status='withdrawn', updated_at=? WHERE id=? AND factory=? AND active=1",
                    (stamp, identity, factory),
                )
                results.append({
                    'id': row['id'], 'ok': True, 'replayed': False,
                    'workflowId': before.get('workflowId') or '',
                    'legacyId': before.get('legacyId'),
                    'legacyArchive': legacy_archive,
                    'customer': before.get('customer', ''),
                    'poNo': before.get('poNo', ''),
                    'productNo': before.get('productNo', ''),
                })
                conn.execute('RELEASE delete_item')
            except HTTPException as error:
                conn.execute('ROLLBACK TO delete_item')
                conn.execute('RELEASE delete_item')
                results.append({'id': wanted['id'], 'ok': False, 'status': error.status_code, 'message': error.detail})
    return {'results': results, 'succeeded': sum(r['ok'] for r in results), 'failed': sum(not r['ok'] for r in results)}


def pending_legacy_deletes(factory, entry_ids=None):
    if not database_path().is_file():
        return []
    query = "SELECT entry_id,legacy_id,version,actor FROM legacy_delete_queue WHERE factory=? AND status='pending'"
    params = [factory]
    if entry_ids is not None:
        query += ' AND entry_id IN (' + ','.join('?' for _ in entry_ids) + ')'
        params.extend(entry_ids)
    with store() as conn:
        return [dict(row) for row in conn.execute(query + ' ORDER BY rowid LIMIT 500', params)]


def acknowledge_legacy_deletes(factory, outcomes):
    with store(True) as conn:
        conn.executemany("UPDATE legacy_delete_queue SET status=? WHERE factory=? AND entry_id=? AND status='pending'",
                         ((status, factory, entry_id) for entry_id, status in outcomes))


def legacy_delete_statuses(factory, entry_ids):
    placeholders = ','.join('?' for _ in entry_ids)
    with store() as conn:
        return dict(conn.execute(
            f'SELECT entry_id,status FROM legacy_delete_queue WHERE factory=? AND entry_id IN ({placeholders})',
            (factory, *entry_ids),
        ).fetchall())


def submitted_legacy_ids(factory, *, generations=None, generation_starts=None):
    """Direct legacy clears must not bypass a submission owned by the sheet."""
    if not database_path().is_file():
        return []
    with store() as conn:
        ids = set()
        for row in conn.execute(
            """SELECT json_extract(e.base,'$.legacyId') AS legacy_id,
                      json_extract(e.base,'$._legacyGeneration') AS generation,
                      coalesce(nullif(d.submitted_at,''),e.updated_at) AS observed_at
               FROM entries e JOIN entry_details d ON d.entry_id=e.id
               WHERE e.factory=? AND json_type(e.base,'$.legacyId')='integer'
                 AND (d.submitted_at<>'' OR d.review_state IN ('pending','approved'))""", (factory,)):
            key = str(row['legacy_id'])
            current = wf.legacy_token((generations or {}).get(key))
            if current:
                saved = row['generation']
                if saved is not None and saved != current:
                    continue
                if saved is None and (generation_starts or {}).get(key, '') > row['observed_at']:
                    continue
            ids.add(row['legacy_id'])
        return sorted(ids)


def referenced_defect_names(factory):
    """Archived inspection entries still reference their historical defect descriptions."""
    if not database_path().is_file():
        return set()
    names = set()
    with store() as conn:
        rows = conn.execute(
            """SELECT e.base, d.review_execution
               FROM entries e
               LEFT JOIN entry_details d ON d.entry_id=e.id
               WHERE e.factory=?""",
            (factory,),
        ).fetchall()
        names.update(row[0] for row in conn.execute(
            """SELECT DISTINCT trim(json_extract(defect.value,'$.desc')) FROM changes c
               JOIN entries e ON c.entry_id=e.id,
               json_each(c.snapshot,'$.inspectionExecution.defects') defect
               WHERE e.factory=? AND defect.type='object' AND json_type(defect.value,'$.desc')='text'""",
            (factory,),
        ))
    for row in rows:
        for raw_exec in (
            (json.loads(row['base'] or '{}').get('inspectionExecution') or {}),
            (json.loads(row['review_execution']) if row['review_execution'] else {}),
        ):
            if not isinstance(raw_exec, dict):
                continue
            for item in raw_exec.get('defects') or []:
                if isinstance(item, dict):
                    desc = str(item.get('desc') or '').strip()
                    if desc:
                        names.add(desc)
    return names
