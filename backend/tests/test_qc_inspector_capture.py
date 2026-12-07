"""Real scoped phone grants and the inspection sheet; all stores use temporary data."""
import base64
import importlib
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_molding_sample_api import make_client, login_as
from test_qc_department_gateway import install_upstream


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setenv('QC_DOSSIER_EMERGENCY_DISABLED','true')
    monkeypatch.setenv('QC_DEPARTMENT_DATA_DIR',str(tmp_path/'companies'))
    monkeypatch.setenv('QC_MOBILE_PUBLIC_ORIGIN','http://testserver')
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api,'TEST_TMP_DIR',tmp_path/'main')
    with make_client(monkeypatch) as client:
        install_upstream(monkeypatch)
        login_as(client,'qc_inspector')
        yield client


def pairing(desk,mode):
    r=desk.post('/api/qc-mobile/pairings',json={'factory':'huaxing','mode':mode})
    assert r.status_code==200,r.text
    return r.json()


def scan(desk, ticket):
    phone=TestClient(desk.app)
    r=phone.post('/api/qc-mobile/exchange',json={'ticket':ticket['url'].split('#pair=')[1]})
    return phone,r.status_code


def seed_rows():
    sheet=importlib.import_module('app.services.qc_inspection_sheet')
    return sheet.sync('huaxing',[
        ('desk:manual:'+key,dict(customer='测试',poNo=key,productNo='A',dateFrom='2026-12-07'),'','',[])
        for key in ('001','002')])['items']


def test_roles_and_device_lifetime(desk):
    code=pairing(desk,'inspector')
    clerk=pairing(desk,'clerk')
    phones=[scan(desk,code) for _ in range(10)]
    assert all(status==200 for _,status in phones)
    assert len({p.cookies.get('qc_mobile_session') for p,_ in phones})==10
    assert scan(desk,code)[1]==401
    assert scan(desk,clerk)[1]==200 and scan(desk,clerk)[1]==401
    phone=phones[0][0]
    assert phone.get('/api/qc-mobile/context').json()['mode']=='inspector'
    assert phone.get('/api/qc-mobile/sheet/entries',headers={'X-QC-Mobile-Scope':'previous-grant'}).status_code==409
    assert phone.post('/api/qc-mobile/pairings',json={'factory':'huaxing'}).status_code==401
    for op in ('save','remove-photo','photo-annotations','submit'):
        assert phone.post('/api/qc-mobile/sheet/entries/example/'+op,json={}).status_code==403
    assert phone.post('/api/qc-mobile/logout',json={}).status_code==200
    assert phones[1][0].get('/api/qc-mobile/context').status_code==200
    code=pairing(desk,'inspector')
    p,status=scan(desk,code)
    assert status==200
    assert desk.post('/api/qc-mobile/pairings/'+code['id']+'/revoke',json={}).status_code==200
    assert scan(desk,code)[1]==401 and p.get('/api/qc-mobile/context').status_code==200


def test_shared_delete_preserves_manual_and_shared_lines(desk):
    inspector,_=scan(desk,pairing(desk,'inspector'))
    row=seed_rows()[0]
    clerk,_=scan(desk,pairing(desk,'clerk'))
    path='/api/qc-mobile/sheet/entries/'+row['id']
    image=BytesIO()
    Image.new('RGB',(24,16),'blue').save(image,'PNG')

    def write(problem):
        response=clerk.post(path+'/save',json={'revision':clerk.get(path).json()['revision'],
            'result':'FAIL','remark':'独有','inspectionProblem':problem})
        assert response.status_code==200,response.text

    def capture(key,labels,sync):
        marks=[dict(type='text',text=t,x=.2,y=.2,size=.06,rotation=0,color='red',background=False) for t in labels]
        r=inspector.post('/api/qc-mobile/sheet/entries/'+row['id']+'/inspector-capture',json={
            'requestKey':key*24,'content':base64.b64encode(image.getvalue()).decode(),
            'name':key+'.png','annotations':marks,'problemTexts':sync})
        assert r.status_code==200,r.text
        return r.json()['uploadedPhotoId']

    def remove(photo_id):
        r=clerk.post(path+'/remove-photo',json={'revision':clerk.get(path).json()['revision'],'photoId':photo_id})
        assert r.status_code==200,r.text
        return clerk.get(path).json()

    manual='先手写\n原有空格  \n'
    write(manual)
    labels=['先手写','共有','独有','图内同文','后来手写']
    a=capture('a',labels,labels)
    b=capture('b',['共有','图内同文'],['共有'])
    before=clerk.get(path).json()
    # Place an identical handwritten line BEFORE the generated occurrence.
    write('后来手写\n'+before['inspectionProblem'])
    stale=clerk.post(path+'/remove-photo',json={'revision':before['revision'],'photoId':a})
    assert stale.status_code==409 and len(clerk.get(path).json()['photos'])==2
    left=remove(a)
    assert left['inspectionProblem']=='后来手写\n'+manual+'\n共有'
    assert left['remark']=='独有' and left['result']=='FAIL'
    assert [m['text'] for m in left['photos'][0]['annotations']]==['共有','图内同文']
    assert remove(b)['inspectionProblem']=='后来手写\n'+manual
    write('')
    ambiguous=capture('c',['划痕'],['划痕'])
    write('划痕\n检查包装\n划痕')
    assert remove(ambiguous)['inspectionProblem']=='划痕\n检查包装\n划痕'
    write('包装\n保留文字')
    moved=capture('d',['划痕'],['划痕'])
    write('划痕\n保留文字\n标签凹陷')
    assert remove(moved)['inspectionProblem']=='划痕\n保留文字\n标签凹陷'
    write('包装')
    stable=capture('e',['划痕'],['划痕'])
    write('划痕\n包装\n划痕')
    write('包装\n划痕')
    write('包装已检查\n划痕\u2028其他手写')
    assert remove(stable)['inspectionProblem']=='包装已检查\n其他手写'
    write('包装\n标签')
    mixed=capture('f',['划痕'],['划痕'])
    write('划痕\n包装\n标签\n划痕')
    write('包装\n标签\n标签\n划痕')
    assert remove(mixed)['inspectionProblem']=='包装\n标签\n标签'
    write('包装\n标签\n标签')
    crossed=capture('1',['划痕'],['划痕'])
    write('包装\n划痕\n标签\n标签\n划痕')
    write('包装\n划痕\n划痕\n标签\n标签')
    assert remove(crossed)['inspectionProblem']=='包装\n划痕\n划痕\n标签\n标签'


def test_parallel_capture_and_clerk(desk):
    code=pairing(desk,'inspector')
    phones=[scan(desk,code)[0] for _ in range(2)]
    clerk=scan(desk,pairing(desk,'clerk'))[0]
    root='/api/qc-mobile/sheet/entries'
    entry=seed_rows()[0]
    path=root+'/'+entry['id']
    r=clerk.post(path+'/save',json={'revision':entry['revision'],'result':'FAIL','remark':'文员备注','inspectionProblem':'原有问题'})
    assert r.status_code==200,r.text
    buf=BytesIO();Image.new('RGB',(80,60),'blue').save(buf,'PNG')
    def upload(i):
        mark={'type':'text','text':'刮痕'+str(i),'color':'red','background':False,'x':.5,'y':.5,'size':.06,'rotation':0}
        body={'requestKey':str(i)*24,'content':base64.b64encode(buf.getvalue()).decode(),'name':'test.png',
              'annotations':[mark,{**mark,'text':'位置'}],'problemTexts':[mark['text']],'result':'PASS','expectedResult':'FAIL'}
        response=phones[i].post(path+'/inspector-capture',json=body)
        assert response.status_code==200,response.text
        again=phones[i].post(path+'/inspector-capture',json=body)
        assert again.json()['resultConflict']==response.json()['resultConflict']=={'serverResult':'FAIL','wantedResult':'PASS'}
        assert again.json()['uploadedPhotoId']==response.json()['uploadedPhotoId']
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(upload,range(2)))
    saved=clerk.get(path).json()
    assert set(saved['inspectionProblem'].splitlines())=={'原有问题','刮痕0','刮痕1'}
    assert saved['result']=='FAIL' and saved['remark']=='文员备注' and len(saved['photos'])==2
    p=saved['photos'][0]
    assert p['annotationLocked'] and len(p['annotations'])==2
    assert clerk.post(path+'/photo-annotations',json={'photoId':p['id'],'annotations':[],'annotationVersion':1}).status_code==409
    assert phones[0].post(path+'/inspector-result',json={'expectedResult':'FAIL','force':True,'result':'PASS'}).json()['result']=='PASS'
    assert phones[1].post(path+'/inspector-result',json={'expectedResult':'FAIL','force':True,'result':'LG'}).status_code==409
    now=clerk.get(path).json()
    removed=clerk.post(path+'/remove-photo',json={'photoId':p['id'],'revision':now['revision']})
    left=clerk.get(path).json()
    assert removed.status_code==200 and len(left['photos'])==1
    assert left['inspectionProblem']=='原有问题\n'+left['photos'][0]['annotations'][0]['text']
    assert left['remark']=='文员备注'


@pytest.mark.parametrize('legacy', [False, True])
def test_inspector_remove_photo(desk,legacy):
    inspector=scan(desk,pairing(desk,'inspector'))[0]
    clerk=scan(desk,pairing(desk,'clerk'))[0]
    root='/api/qc-mobile/sheet/entries'
    entry,other=seed_rows()
    sheet=importlib.import_module('app.services.qc_inspection_sheet')
    path=root+'/'+entry['id']
    image=BytesIO()
    Image.new('RGB',(24,16),'blue').save(image,'PNG')

    def write_problem(value):
        revision=clerk.get(path).json()['revision']
        response=clerk.post(path+'/save',json={'revision':revision,'result':'PASS','remark':'文员备注','inspectionProblem':value})
        assert response.status_code==200,response.text

    def capture(key, texts):
        marks=[dict(type='text',text=t,x=.2,y=.2,size=.06,rotation=0,color='red',background=False) for t in texts]
        response=inspector.post(path+'/inspector-capture',json={
            'requestKey':key*24,'content':base64.b64encode(image.getvalue()).decode(),
            'name':'sample.png','annotations':marks,'problemTexts':texts})
        assert response.status_code==200,response.text
        return response.json()['uploadedPhotoId']

    write_problem('手写')
    a=capture('a',['手写','两图共有','第一张独有','文员重填'])
    b=capture('b',['两图共有'])
    events=sheet.audit('huaxing',entry['id'])['items']
    added=[e['changes']['appendedProblem']['after'] for e in events if e['action']=='inspector-capture']
    assert ['两图共有','第一张独有','文员重填'] in added and [] in added
    if legacy:
        with sheet.store(True) as conn:
            conn.execute("""UPDATE changes SET diff=json_remove(diff,'$.syncedProblem','$.appendedProblem')
                WHERE entry_id=? AND action='inspector-capture'""",(entry['id'],))
    write_problem('手写\n两图共有\n第一张独有')
    write_problem('手写\n两图共有\n第一张独有\n文员重填')
    api=path+'/inspector-remove-photo'
    assert inspector.post(api,json={'photoId':''}).status_code==422
    assert inspector.post(root+'/'+other['id']+'/inspector-remove-photo',json={'photoId':a}).status_code==404
    first=inspector.post(api,json={'photoId':a})
    assert first.status_code==200,first.text
    assert first.json()['inspectionProblem']=='手写\n两图共有\n文员重填'
    assert first.json()['result']=='PASS' and first.json()['remark']=='文员备注'
    assert inspector.post(api,json={'photoId':a}).status_code==404
    assert inspector.post(api,json={'photoId':b}).json()['inspectionProblem']=='手写\n文员重填'
    # Cancellation racing with upload, in both orders, must not revive a
    # discarded offline frame or depend on re-sending its bytes.
    for key in ('d','e'):
        if key=='d':
            capture(key,['待传废图'])
        alias='inspector:'+key*24
        for _ in range(2):
            cancelled=inspector.post(api,json={'photoId':alias}).json()
            assert not cancelled['photos'] and cancelled['inspectionProblem']=='手写\n文员重填'
        late=inspector.post(path+'/inspector-capture',json={
            'requestKey':key*24,'content':base64.b64encode(image.getvalue()).decode(),'name':'sample.png'})
        assert late.json()['captureCancelled'] and not late.json()['photos']
    c=capture('c',['最后一张'])
    assert clerk.post(path+'/submit',json={'revision':clerk.get(path).json()['revision']}).status_code==200
    assert inspector.post(api,json={'photoId':c}).status_code==409
    assert clerk.get(path).json()['photos'][0]['id']==c
