'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {JSDOM}=require('jsdom');const tick=()=>new Promise(r=>setTimeout(r,10));
async function page(withWorkbook=false,withGuides=false){
 const dom=new JSDOM(fs.readFileSync(path.join(__dirname,'index.html'),'utf8'),{runScripts:'outside-only',url:'http://localhost/'}),w=dom.window,calls=[];
 w.requestAnimationFrame=fn=>w.setTimeout(fn,0);w.cancelAnimationFrame=id=>w.clearTimeout(id);Object.defineProperty(w.document,'hidden',{value:false});w.document.getElementById('page-review').classList.add('active');
  w.__QC_NEXUS={workflow:{edit:true},exportAllowed:false,...(withWorkbook?{factory:'huaxing',factoryLabel:'华兴'}:{})};w.showToast=()=>{};
  w.HTMLElement.prototype.scrollTo=function(){};
 w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'));};
 const rows=['a','b','c'].map((id,i)=>({id,customer:'客户'+i,poNo:'PO'+i,productNo:'ITEM'+i,dateFrom:'2026-11-03',dateTo:'2026-11-03',result:'PASS',remark:'原备注',improvement:'原措施',inspectionMethod:'internal',photos:[],revision:1,submittedAt:'2026-11-01T17:00:00Z',reviewState:'pending',flowVersion:2,lastActor:{name:'后台用户'},lastLocation:'验货台',lastChangedAt:'2026-11-01T17:00:00Z'}));
  if(withGuides){
    w.__QC_NEXUS.workflow.review=false;
    w.__QC_NEXUS.workflow.reviewReads=true;
    rows.forEach((row,i)=>row.reviewRead=i===2);
    w.eval(fs.readFileSync(path.join(__dirname,'qc-glass-guide.js'),'utf8'));
  }
  let failId='',eventId=0;const events=[],seen=new Set();w.fetch=async(url,opts={})=>{
  const body=opts.body?JSON.parse(opts.body):null;calls.push({url,body});let value;
  if(url.endsWith('/options'))return {ok:true,json:async()=>({inspectors:[{id:'qc-test',name:'测试检验员'}],institutions:[]})};
  if(url.endsWith('/notifications')){
   const workbench=url.includes('entries/notifications');
   value={items:events.filter(e=>!seen.has(e.eventId)&&Boolean(e.workbench)===workbench&&rows.find(r=>r.id===e.entryId)?.reviewState===(workbench?'returned_to_inspection':'pending'))};
  }
  else if(url.endsWith('/notifications/shown')){body.eventIds.forEach(id=>seen.add(id));value={shown:body.eventIds};}
  else if(url.endsWith('/entries'))value={results:['PASS','FAIL','PENDING','LG'],items:structuredClone(url.includes('review/')?rows:rows.filter(r=>r.reviewState==='returned_to_inspection')),columns:['date','customer','poNo','country','productNo','productName','quantity','unitsPerCarton','cartonCount','production','agency','customerPo','result','remark','photos','improvement','submit'].map(key=>({key,label:key}))};
   else if(url.endsWith('/mark-read')){
    const read={};for(const row of rows)if(body.revisions[row.id]===row.revision){row.reviewRead=true;read[row.id]=row.revision;}
    value={read};
   }else if(url.endsWith('/save')){const row=rows.find(r=>r.id===url.split('/').at(-2));assert.equal(row.revision,body.revision);Object.assign(row,{...body,...body.manualOrder,...(body.inspectionExecution?{inspectionExecution:{...row.inspectionExecution,...body.inspectionExecution}}:{})},{revision:row.revision+1,lastLocation:'审核中心 · 待审核'});value=structuredClone(row);}
  else if(url.endsWith('/photo-info')){const row=rows.find(r=>r.id===url.split('/').at(-2));value={items:structuredClone(row.photos)};}
  else if(url.endsWith('/photos')){const row=rows.find(r=>r.id===url.split('/').at(-2));assert.equal(row.revision,body.revision);row.photos.push({id:'p-'+row.photos.length,name:body.name});row.revision++;value=structuredClone(row);}
  else if(/review\/(confirm|revoke)$/.test(url)){
   const results=body.entries.map(e=>{if(e.id===failId)return{id:e.id,ok:false,message:'并发版本变化',status:409};const row=rows.find(r=>r.id===e.id);assert.equal(row.revision,e.revision);Object.assign(row,{revision:row.revision+1,reviewState:url.endsWith('confirm')?'approved':'pending',confirmedAt:'2026-11-01T17:25:00Z',lastActor:{name:'后台用户'},lastLocation:url.endsWith('confirm')?'审核中心 · 待审核':'审核中心 · 已审核'});if(url.endsWith('revoke'))row.lastReversal={eventId:++eventId,entryId:row.id,customer:row.customer,poNo:row.poNo,at:'2026-11-01T17:26:00Z',actor:{name:'后台用户'},location:'审核中心 · 已审核',reason:body.reason};if(url.endsWith('revoke'))events.push(structuredClone(row.lastReversal));return{id:e.id,ok:true,item:structuredClone(row),...(url.endsWith('revoke')?{reversal:structuredClone(row.lastReversal)}:{})};});value={results,succeeded:results.filter(r=>r.ok).length,failed:results.filter(r=>!r.ok).length};
  }else if(url.endsWith('/audit'))value={items:[]};else throw Error(url);
  return{ok:true,json:async()=>value};
 };
  for(const file of ['qc-schedule.js','qc-photo-paste.js','qc-inspection-audit.js','qc-inspection-sheet.js'])w.eval(fs.readFileSync(path.join(__dirname,file),'utf8'));
  if(withWorkbook)for(const file of ['qc-photo-shapes.js','qc-inspection-summary.js','qc-export-columns.js','qc-report-workbook.js','qc-review-workbook.js'])w.eval(fs.readFileSync(path.join(__dirname,file),'utf8'));
 await tick();await w.QcInspectionSheet.loadReview('pending');return{dom,w,d:w.document,rows,calls,events,set failId(v){failId=v;}};
}
function pointer(p,target,type,y){const e=new p.w.MouseEvent(type,{bubbles:true,cancelable:true,button:0,clientY:y});Object.defineProperties(e,{pointerId:{value:1},pointerType:{value:'mouse'}});target.dispatchEvent(e);}
function dragReview(p,from,to,cancel=false){
 const host=p.d.getElementById('reviewTableWrap'),nodes=[...host.querySelectorAll('[data-entry]')];
 host.getBoundingClientRect=()=>({top:60,bottom:600});nodes.forEach((n,i)=>n.getBoundingClientRect=()=>({top:100+i*64,bottom:164+i*64}));
 const a=nodes.findIndex(n=>n.dataset.entry===from),b=nodes.findIndex(n=>n.dataset.entry===to);
 pointer(p,nodes[a].querySelector('td'),'pointerdown',115+a*64);pointer(p,host,'pointermove',115+b*64);pointer(p,host,cancel?'pointercancel':'pointerup',115+b*64);
}
function confirmRow(p,id){dragReview(p,id,id);p.d.getElementById('qis-review-batch').click();}
test('approved selection respects server dates and shows a refusal after midnight',async()=>{
 const p=await page();
 try{
  p.rows.forEach((row,i)=>Object.assign(row,{reviewState:'approved',canRevoke:i===0,legacyCompleted:i===2}));
  await p.w.QcInspectionSheet.loadReview('approved');
  const q=selector=>p.d.querySelector(selector);
  for(const control of ['data-revoke','data-review-check']){
   assert.equal(q(`[${control}=a]`).disabled,false);
   for(const [id,reason] of [['b',/已过当天/],['c',/历史已完成/]]){
    const input=q(`[${control}=${id}]`);
    assert.ok(input.disabled);
    assert.match(input.title,reason);
   }
  }
  q('#qis-review-all').click();
  assert.deepEqual([...p.w.QcInspectionSheet.model.checked],['a']);
  assert.equal(q('#qis-review-batch').textContent,'反审核所选（1）');
  const fetch=p.w.fetch;
  let entries;
  p.w.fetch=async(url,options)=>{
   if(!url.endsWith('review/revoke'))return fetch(url,options);
   entries=JSON.parse(options.body).entries;
   return {ok:true,json:async()=>({succeeded:0,failed:1,results:[{id:'a',ok:false,status:403,message:'已过当天反审核期限'}]})};
  };
  q('#qis-review-batch').click();q('[data-execute]').click();await tick();await tick();
  assert.deepEqual(entries,[{id:'a',revision:1}]);
  assert.match(q('[data-feedback]').textContent,/成功 0 条，失败 1 条.*已过当天.*刷新/);
  q('[data-close]').click();
  p.rows[0].canRevoke=false;
  await p.w.QcInspectionSheet.loadReview('approved');
  assert.ok(q('#qis-review-all').disabled&&q('#qis-review-batch').disabled);
  assert.match(q('#qis-review-all').title,/没有当天可反审核/);
 }finally{p.dom.window.close();}
});
test('review guidance appears once on entering review, does not re-pop on row clicks, and marks displayed revisions after opening',async()=>{
 const p=await page(true,true);try{
  const q=s=>p.d.querySelector(s);
  const firstGuide=q('.qc-glass-guide');
  assert.match(q('.qc-guide-copy').textContent,/新上传 2 条.*已读 1 条/);
  assert.equal(q('.qc-guide-badge').textContent,'2');
  assert.equal(q('#qis-review-guide-slot'),null);
  assert.equal(q('.qc-glass-guide button'),null);
  assert.equal(firstGuide.parentElement,q('.qis-review-surface'));
  assert.equal(q('.qis-open-review-book').parentElement,q('.qis-review-batch-actions'));
  const resultFilter=q('#qis-review-controls [data-rfilter="result"]');
  resultFilter.value='PASS';resultFilter.dispatchEvent(new p.w.Event('input',{bubbles:true}));
  assert.equal(firstGuide.isConnected,false);
  resultFilter.value='';resultFilter.dispatchEvent(new p.w.Event('input',{bubbles:true}));
  confirmRow(p,'a');
  assert.equal(q('.qc-glass-guide'),null);
  assert.equal(q('.qc-guide-warning').textContent,'其中 1 条尚未展开查看照片与完整明细');
  q('[data-view-unread]').click();await tick();
  assert.equal(q('#wb-dialog').open,true);
  assert.deepEqual(p.calls.find(c=>c.url.endsWith('/mark-read')).body,{entryIds:['a','b'],revisions:{a:1,b:1}});
  q('#wb-close').click();await tick();
  assert.equal(q('.qc-guide-unread'),null);
  assert.equal(q('.qc-guide-badge').hidden,true);
  assert.equal(q('#qis-review-guide-slot'),null);
  assert.equal(p.calls.some(c=>c.url.endsWith('/confirm')),false);
  p.w.QcInspectionSheet.clearReviewDates();
  await p.w.QcInspectionSheet.loadReview('pending');
  assert.match(q('.qc-guide-copy').textContent,/新上传 0 条.*已读 3 条/);
  await p.w.QcInspectionSheet.loadReview('pending');
  assert.equal(q('.qc-glass-guide').classList.contains('qc-guide-out'),false);
 }finally{p.dom.window.close();}
});
test('pending preview updates the released range after a quick drag ending outside the table',async()=>{
  const p=await page(true);try{
    p.rows[1].result='';await p.w.QcInspectionSheet.loadReview('pending');
    const host=p.d.getElementById('reviewTableWrap'),nodes=[...host.querySelectorAll('[data-entry]')];
    nodes.forEach((node,i)=>node.getBoundingClientRect=()=>({bottom:164+i*64}));
    pointer(p,nodes[0].querySelector('[data-column=poNo] strong'),'pointerdown',118);
    pointer(p,host,'pointermove',193);
    pointer(p,p.d.body,'pointerup',260);
    assert.deepEqual([...p.w.QcInspectionSheet.model.checked],['a','c']);
    assert.equal(p.d.getElementById('qis-review-batch').textContent,'审核确认（2）');
    assert.equal(p.calls.some(c=>c.url.endsWith('/confirm')),false);
  }finally{p.dom.window.close();}
});
test('manual pending rows expose their original fields and save only explicitly',async()=>{
  const p=await page(true);try{
    Object.assign(p.rows[0],{sourceKey:'desk:manual:fixture:1',agency:'行验',inspectionMethod:'',quantity:'1'});
    p.rows[1].sourceKey='desk:excel:fixture:1';
    p.w.__QC_NEXUS.workflow.manual=true;
    await p.w.QcInspectionSheet.loadReview('pending');
    p.d.querySelector('#qis-review-controls .wb-open').click();await tick();
    const grid=p.d.getElementById('wb-grid').shadowRoot;
    const cell=(id,key)=>grid.querySelector(`[data-review-entry="${id}"] td[data-field="${key}"]`);
    for(const key of ['date','customer','productNo','poNo','quantity','agency']){
      assert.ok(cell('a',key).classList.contains('writable'),key);
      assert.ok(!cell('b',key).classList.contains('writable'),key);
    }
    const target=cell('a','date');target.click();
    const press=key=>grid.activeElement.dispatchEvent(new p.w.KeyboardEvent('keydown',{key,ctrlKey:key==='s',bubbles:true,composed:true,cancelable:true}));
    press('F2');const input=target.querySelector('textarea,input');
    input.value='2026-11-30 至 2026-12-01';input.dispatchEvent(new p.w.Event('input',{bubbles:true}));input.blur();
    assert.equal(p.calls.filter(c=>c.url.endsWith('/save')).length,0);
    target.click();press('s');await tick();
    assert.deepEqual(p.calls.find(c=>c.url.endsWith('/save')).body.manualOrder,{dateFrom:'2026-11-30',dateTo:'2026-12-01'});
    const edit=async(key,value)=>{
      const td=cell('a',key);td.click();press('F2');
      const editor=td.querySelector('.cell-editor');editor.value=value;
      editor.dispatchEvent(new p.w.Event('input',{bubbles:true}));editor.blur();
      td.click();press('s');await tick();
    };
    await edit('quantity','0001');
    assert.equal(cell('a','quantity').textContent,'1');
    assert.equal(p.calls.filter(c=>c.body?.manualOrder?.quantity).length,0);
    await edit('quantity','0002');
    assert.equal(p.rows[0].quantity,'2');
    assert.equal(cell('a','quantity').textContent,'2');
    await edit('agency','客验');
    assert.ok(cell('a','inspectionExecution.institution').classList.contains('writable'));
    await edit('agency','行验');
    assert.equal(cell('a','inspectionExecution.institution'),null);
    assert.equal(p.rows[0].reviewState,'pending');
  }finally{p.dom.window.close();}
});
test('pushed and imported inspections allow double-click corrections without editing order data',async()=>{
  const p=await page(true);try{
    p.rows[0].sourceKey='task:fixture';
    p.rows[1].sourceKey='desk:excel:fixture:1';
    for(const row of p.rows.slice(0,2))row.inspectionExecution={sampleQuantity:'0',inspector:'原检验员'};
    await p.w.QcInspectionSheet.loadReview('pending');
    p.d.querySelector('#qis-review-controls .wb-open').click();await tick();
    const grid=p.d.getElementById('wb-grid').shadowRoot;
    for(const id of ['a','b']){
      const cell=key=>grid.querySelector(`[data-review-entry="${id}"] td[data-field="${key}"]`);
      for(const key of ['customer','poNo','quantity'])assert.ok(!cell(key).classList.contains('writable'));
      for(const [field,value] of [['inspectionExecution.sampleQuantity','18'],['inspector','复检员']]){
        const td=cell(field);
        td.dispatchEvent(new p.w.MouseEvent('dblclick',{bubbles:true}));
        const input=td.querySelector('.cell-editor');assert.ok(input,field);
        input.value=value;input.dispatchEvent(new p.w.Event('input',{bubbles:true}));input.blur();td.click();
      }
    }
    assert.equal(p.calls.filter(c=>c.url.endsWith('/save')).length,0);
    grid.activeElement.dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'s',ctrlKey:true,bubbles:true,composed:true,cancelable:true}));
    await tick();
    for(const row of p.rows.slice(0,2)){
      assert.deepEqual(row.inspectionExecution,{sampleQuantity:'18',inspector:'复检员'});
      assert.equal(row.reviewState,'pending');
    }
    for(const call of p.calls.filter(c=>c.url.endsWith('/save')))assert.equal(call.body.manualOrder,undefined);
  }finally{p.dom.window.close();}
});
test('a saved method change updates the grid while a different row keeps its conflicting draft',async()=>{
  const p=await page(true);try{
    Object.assign(p.rows[0],{sourceKey:'desk:manual:fixture:1',agency:'行验',inspectionMethod:''});
    p.w.__QC_NEXUS.workflow.manual=true;
    await p.w.QcInspectionSheet.loadReview('pending');
    const fetch=p.w.fetch;
    p.w.fetch=(url,opts)=>url.endsWith('/b/save')?Promise.resolve({ok:false,status:409,json:async()=>({detail:'记录已更新'})}):fetch(url,opts);
    p.d.querySelector('#qis-review-controls .wb-open').click();await tick();
    const grid=p.d.getElementById('wb-grid').shadowRoot;
    const cell=(id,key)=>grid.querySelector(`[data-review-entry="${id}"] td[data-field="${key}"]`);
    const press=key=>grid.activeElement.dispatchEvent(new p.w.KeyboardEvent('keydown',{key,ctrlKey:key==='s'||key==='z',bubbles:true,composed:true,cancelable:true}));
    const stage=(id,key,value)=>{
      const td=cell(id,key);td.click();press('F2');
      const input=td.querySelector('.cell-editor');input.value=value;
      input.dispatchEvent(new p.w.Event('input',{bubbles:true}));input.blur();td.click();
    };
    stage('a','agency','客验');stage('b','remark','并发草稿');press('s');await tick();
    assert.equal(p.rows[0].agency,'客验');
    assert.ok(cell('a','inspectionExecution.institution').classList.contains('writable'));
    assert.match(cell('b','remark').textContent,/并发草稿/);
    cell('b','remark').click();press('z');
    assert.equal(cell('b','remark').textContent,'原备注');
    stage('a','inspectionExecution.institution','新客验机构');press('s');await tick();
    assert.equal(p.rows[0].inspectionExecution.institution,'新客验机构');
  }finally{p.dom.window.close();}
});
test('undo and redo a partially saved multirow paste touch only the remaining draft',async()=>{
  const p=await page(true);try{
    for(const row of p.rows.slice(0,2))Object.assign(row,{sourceKey:`desk:manual:${row.id}:1`,agency:'行验',inspectionMethod:''});
    p.w.__QC_NEXUS.workflow.manual=true;
    await p.w.QcInspectionSheet.loadReview('pending');
    const fetch=p.w.fetch;
    p.w.fetch=(url,opts)=>url.endsWith('/b/save')?Promise.resolve({ok:false,status:409,json:async()=>({detail:'版本冲突'})}):fetch(url,opts);
    p.d.querySelector('#qis-review-controls .wb-open').click();await tick();
    const grid=p.d.getElementById('wb-grid').shadowRoot;
    const method=id=>grid.querySelector(`[data-review-entry="${id}"] td[data-field="agency"]`);
    const press=(key,shiftKey=false)=>grid.activeElement.dispatchEvent(new p.w.KeyboardEvent('keydown',{key,ctrlKey:true,shiftKey,bubbles:true,composed:true,cancelable:true}));
    method('a').click();
    const paste=new p.w.Event('paste',{bubbles:true,composed:true,cancelable:true});
    Object.defineProperty(paste,'clipboardData',{value:{getData:()=>'客验\n客验',types:['text/plain']}});
    method('a').dispatchEvent(paste);
    press('s');await tick();
    assert.deepEqual(p.rows.slice(0,2).map(row=>row.agency),['客验','行验']);
    method('b').click();press('z');
    assert.deepEqual(['a','b'].map(id=>method(id).textContent),['客验','行验']);
    assert.equal(p.w.QcReportWorkbook.navigationState().dirty,false);
    press('z',true);
    assert.deepEqual(['a','b'].map(id=>method(id).textContent),['客验','客验']);
    assert.equal(p.w.QcReportWorkbook.navigationState().dirty,true);
  }finally{p.dom.window.close();}
});
test('formal pending preview keeps the B columns and uses the shared sheet with live rows and explicit save',async()=>{
  const p=await page(true);try{
    const get=id=>p.d.getElementById(id), grid=get('wb-grid').shadowRoot;
    const opener=p.d.querySelector('#qis-review-controls .wb-open');
    assert.equal(opener.textContent,'');
    assert.deepEqual([...p.d.querySelectorAll('#reviewTableWrap thead th')].map(el=>el.textContent),
      ['计划日期','客户','PO#','货号 / 品名','验货结果','验货问题','报告状态','备注']);
    opener.click();await tick();
    const t=(id,key)=>grid.querySelector(`tr[data-review-entry="${id}"] td[data-field="${key}"]`);
    assert.equal(t('a','poNo').textContent,'PO0');
    assert.equal(t('a','poNo').classList.contains('writable'),false);
    assert.equal(t('a','inspectionFactory'),null);
    assert.equal(t('a','photos').querySelector('button').textContent,'选照片 / 拍照');
    const target=t('a','inspectionProblem');target.click();
    const press=key=>grid.activeElement.dispatchEvent(new p.w.KeyboardEvent('keydown',{key,ctrlKey:key==='s',bubbles:true,composed:true,cancelable:true}));
    press('F2');
    const input=target.querySelector('textarea');input.value='工作簿实测';input.dispatchEvent(new p.w.Event('input',{bubbles:true}));input.blur();
    assert.equal(p.calls.filter(c=>c.url.endsWith('/save')).length,0);
    target.click();press('s');await tick();
    const [save]=p.calls.filter(c=>c.url.endsWith('/save'));
    assert.equal(save.url,'api/inspection-sheet/review/entries/a/save');
    assert.equal(save.body.inspectionProblem,'工作簿实测');assert.match(save.body.requestKey,/^[a-f0-9-]{16,64}$/);
    assert.equal(p.rows[0].revision,2);assert.ok(!p.w.QcReportWorkbook.navigationState().dirty);
    get('wb-close').click();await tick();
    assert.equal(p.d.querySelector('#reviewTableWrap [data-entry=a] [data-column=inspectionProblem]').textContent,'工作簿实测');
    await p.w.QcInspectionSheet.loadReview('approved');
    assert.ok(p.d.querySelector('#qis-review-controls .wb-open').closest('div').hidden);
  }finally{p.dom.window.close();}
});
test('internal improvements stay editable without the blank-cell hint in the pending workbook',async()=>{
  const p=await page(true);
  try{
    for(const row of p.rows)row.improvement='';
    p.rows[1].inspectionMethod='external';
    Object.assign(p.rows[2],{inspectionMethod:'',agency:'行验'});
    await p.w.QcInspectionSheet.loadReview('pending');
    p.d.querySelector('#qis-review-controls .wb-open').click();
    await tick();
    const grid=p.d.getElementById('wb-grid').shadowRoot;
    const cell=id=>grid.querySelector(`[data-review-entry="${id}"] [data-field="improvement"]`);
    for(const id of ['a','b','c']){
      assert.ok(cell(id).matches('.writable.blank'));
      assert.equal(cell(id).hasAttribute('data-no-blank-fill'),id!=='b');
    }
    for(const value of ['复核标签定位','']){
      const previous=p.rows[0].improvement;
      cell('a').dispatchEvent(new p.w.MouseEvent('dblclick',{bubbles:true}));
      const editor=cell('a').querySelector('.cell-editor');
      assert.equal(editor.value,previous);
      editor.value=value;
      editor.dispatchEvent(new p.w.Event('input',{bubbles:true}));
      editor.blur();
      assert.equal(p.rows[0].improvement,previous);
      cell('a').click();
      grid.activeElement.dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'s',ctrlKey:true,bubbles:true,composed:true,cancelable:true}));
      await tick();
      assert.equal(p.rows[0].improvement,value);
      assert.ok(cell('a').getAttribute('aria-label').endsWith('：'+(value||'空白')));
    }
    assert.deepEqual(p.calls.filter(c=>c.url.endsWith('/save')).map(c=>c.body.improvement),['复核标签定位','']);
    assert.ok(cell('a').matches('.writable.blank[data-no-blank-fill]'));
  }finally{p.dom.window.close();}
});
test('pending workbook opens the workbench photo editor directly and keeps attachment edits staged',async()=>{
  const p=await page(true);try{
    p.rows[0].photos=[{id:'p1',name:'第一张.jpg'},{id:'p2',name:'第二张.jpg'}];
    await p.w.QcInspectionSheet.loadReview('pending');
    const q=selector=>p.d.querySelector(selector);
    q('#qis-review-controls .wb-open').click();await tick();
    const grid=q('#wb-grid').shadowRoot;
    const photos=grid.querySelector('[data-review-entry=a] [data-field=photos]');
    const [open,manage]=photos.querySelectorAll('button');
    open.click();await tick();
    const viewer=q('#qis-photo-viewer[open]');
    assert.ok(viewer.querySelector('[data-mark-tool=arrow]'));
    assert.equal(viewer.querySelector('img').alt,'第一张.jpg');
    assert.equal(q('#wb-value').value,'2 张');
    assert.equal(q('.qis-workbook-photos'),null);
    q('#wb-close').click();await tick();
    assert.equal(q('#wb-dialog').open,true);
    viewer.dispatchEvent(new p.w.Event('cancel',{cancelable:true}));
    assert.equal(grid.activeElement,open);
    manage.click();
    const dialog=()=>q('dialog[aria-labelledby="qis-photo-manager-title"]');
    const control=label=>[...dialog().querySelectorAll('button')].find(button=>button.textContent===label);
    assert.equal(dialog().querySelectorAll('input[type=file]').length,2);
    assert.equal(control('应用到工作簿').disabled,true);
    control('移除').click();
    assert.equal(control('应用到工作簿').disabled,false);
    control('取消').click();
    assert.equal(p.w.QcReportWorkbook.navigationState().dirty,false);
    assert.equal(grid.activeElement,manage);
    manage.click();
    assert.equal(dialog().querySelectorAll('li').length,2);
    control('移除').click();
    control('应用到工作簿').click();
    assert.equal(p.w.QcReportWorkbook.navigationState().dirty,true);
    assert.equal(grid.activeElement,manage);
    open.click();await tick();
    assert.equal(q('#qis-photo-viewer img').alt,'第二张.jpg');
    assert.equal(q('#qis-photo-viewer [data-photo-prev]').hidden,true);
    assert.equal(p.rows[0].photos.length,2);
  }finally{p.dom.window.close();}
});
test('formal pending workbook preserves read-only permissions and filters without changing approval state',async()=>{
  const p=await page(true);try{
    p.rows[1].photos=[{id:'readonly',name:'只读.jpg'}];
    await p.w.QcInspectionSheet.loadReview('pending');
    const input=p.d.querySelector('[data-rfilter=search]');
    input.value='PO1';input.dispatchEvent(new p.w.Event('input',{bubbles:true}));
    p.w.__QC_NEXUS.workflow.edit=false;
    p.d.querySelector('#qis-review-controls .wb-open').click();await tick();
    const grid=p.d.getElementById('wb-grid').shadowRoot;
    assert.deepEqual([...grid.querySelectorAll('tr[data-review-entry]')].map(row=>row.dataset.reviewEntry),['b']);
    assert.equal(grid.querySelector('.writable'),null);
    assert.equal(p.d.getElementById('wb-next').disabled,true);
    assert.equal(p.d.getElementById('wb-export').hidden,true);
    const td=grid.querySelector('[data-field=inspectionProblem]');td.click();
    td.dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'F2',bubbles:true,composed:true,cancelable:true}));
    assert.equal(grid.querySelector('.cell-editor'),null);
    const photos=grid.querySelector('[data-field=photos]');
    assert.equal(photos.querySelectorAll('button').length,1);
    photos.querySelector('button').click();await tick();
    const viewer=p.d.querySelector('#qis-photo-viewer[open]');
    assert.equal(viewer.querySelector('img').alt,'只读.jpg');
    assert.equal(viewer.querySelector('[data-mark-tool]'),null);
    assert.equal(p.calls.some(c=>c.url.endsWith('/save')||c.url.endsWith('/confirm')),false);
    assert.equal(p.rows[1].reviewState,'pending');
  }finally{p.dom.window.close();}
});
test('pending workbook pins the three identity columns and jumps to a writable field in the active row',async()=>{
  const p=await page(true);try{
    p.d.querySelector('#qis-review-controls .wb-open').click();await tick();
    const grid=p.d.getElementById('wb-grid').shadowRoot, locate=p.d.getElementById('wb-next');
    const row=id=>grid.querySelector(`tr[data-review-entry="${id}"]`);
    const td=(id,field)=>row(id).querySelector(`[data-field="${field}"]`);
    assert.deepEqual([...row('b').querySelectorAll('td[data-review-pin]')].map(el=>el.dataset.field),['date','customer','poNo']);
    assert.equal(grid.querySelector('thead [data-addr=C2]').textContent,'poNo');
    assert.equal(locate.disabled,false);
    assert.equal(p.d.querySelector('.wb-head select'),null);
    row('b').querySelector('[data-review-row]').click();
    assert.equal(grid.activeElement,td('b','date'));
    assert.equal(grid.querySelector('[data-review-active]'),row('b'));
    assert.equal(row('b').querySelector('button').getAttribute('aria-pressed'),'true');
    locate.click();
    assert.equal(grid.activeElement,td('b','result'));
    td('b','remark').click();
    locate.click();
    assert.equal(grid.activeElement,td('b','photos').querySelector('.wb-review-action'));
    assert.equal(p.d.querySelector('dialog.qis-workbook-photos'),null);
    td('b','firstResponsible').click();
    locate.click();
    assert.equal(grid.activeElement,td('b','secondResponsible'));
    assert.equal(p.d.getElementById('wb-address').textContent,td('b','secondResponsible').dataset.addr);
    assert.equal(grid.querySelector('thead .wb-review-column').textContent,'第二责任人');
    assert.equal(p.w.QcReportWorkbook.navigationState().dirty,false);
    row('c').querySelector('[data-review-row]').click();
    assert.equal(grid.activeElement,td('c','secondResponsible'));
    assert.equal(grid.querySelector('[data-review-active]'),row('c'));
    assert.equal(row('b').hasAttribute('data-review-active'),false);
    const press=(key,ctrlKey=false)=>grid.activeElement.dispatchEvent(new p.w.KeyboardEvent('keydown',{key,ctrlKey,bubbles:true,composed:true,cancelable:true}));
    press('F2');
    const editor=td('c','secondResponsible').querySelector('.cell-editor');assert.equal(grid.activeElement,editor);
    editor.value='测试责任人';
    editor.dispatchEvent(new p.w.Event('input',{bubbles:true}));press('Enter');
    assert.equal(p.calls.filter(c=>c.url.endsWith('/save')).length,0);
    press('s',true);await tick();
    const [save]=p.calls.filter(c=>c.url.endsWith('/save'));
    assert.equal(save.url,'api/inspection-sheet/review/entries/c/save');
    assert.equal(save.body.secondResponsible,'测试责任人');
    assert.equal(Object.hasOwn(save.body,'inspectionFactory'),false);
    assert.equal(locate.disabled,false);
  }finally{p.dom.window.close();}
});
test('review uses the fixed workbench order followed by supplements for every row, retaining frozen actions',async()=>{
 const p=await page();try{
  p.rows[1].inspectionExecution={defects:[{desc:'标签错位',qty:'0'}]};p.rows[2].remark='长备注';await p.w.QcInspectionSheet.loadReview('pending');
  const expected=['date','customer','poNo','country','productNo','productName','quantity','unitsPerCarton','cartonCount','production','agency','customerPo','result','inspectionExecution.sampleQuantity','remark','photos','inspector','inspectionProblem','inspectionExecution.analysisReason','improvement','firstResponsible','secondResponsible','reportStatus','otherRemark','inspectionExecution.defects','submittedAt','confirmedAt','reviewState','lastChangedAt','lastLocation','lastActor.name'];
  assert.deepEqual([...p.d.querySelectorAll('#reviewTableWrap table:first-of-type th[data-column]')].map(c=>c.dataset.column),expected);
  for(const row of p.d.querySelectorAll('#reviewTableWrap tr[data-entry]'))assert.deepEqual([...row.querySelectorAll('td[data-column]')].map(c=>c.dataset.column),expected);
  assert.equal(p.d.querySelector('[data-confirm]'),null);assert.equal(p.d.querySelector('[data-audit=a]').closest('td').dataset.column,'customer');
  assert.equal(p.d.querySelector('[data-column=actualDate],[data-column=completion],[data-execution-field=actualDate]'),null);
  assert.equal(p.d.querySelector('[data-entry=a] [data-column=inspectionProblem]').nextElementSibling.dataset.column,'inspectionExecution.analysisReason');
 }finally{p.dom.window.close();}
});
test('active-only, technical-only and repeated main content hide source entrance without deleting audit or source data',async()=>{
 const p=await page();try{
  p.rows[0].sourceRecord={sourceStatus:'active',sourceId:'technical',customer:'客户0',poNo:'PO0'};p.rows[0].sourceNote=' 原备注 ';
  p.rows[1].sourceRecord={sourceStatus:' ACTIVE ',id:'system-id'};p.rows[2].sourceRecord={sourceStatus:'',customerCode:'  '};
  const before=structuredClone(p.rows);await p.w.QcInspectionSheet.loadReview('pending');assert.equal(p.d.querySelector('[data-review-info]'),null);
  assert.equal(p.d.querySelectorAll('[data-audit]').length,3);p.d.querySelector('[data-audit=a]').click();await tick();assert.ok(p.calls.some(c=>c.url.endsWith('/audit')));assert.deepEqual(p.rows,before);
 }finally{p.dom.window.close();}
});
test('source entrance is removed even for meaningful history, while pending and approved data and audit remain',async()=>{
 const p=await page();try{
  Object.assign(p.rows[0],{sourceRecord:{sourceStatus:'active',customerCode:'00042',shipDate:'2026-11-20',shippedQuantity:0},sourceNote:'原始业务备注',customerCode:'旧编码',customerRequirements:'历史客户要求'});
  p.rows[1].sourceRecord={sourceStatus:'cancelled'};p.rows[2].inspectionExecution={reportMissingReason:'等待报告'};
  const before=structuredClone(p.rows);await p.w.QcInspectionSheet.loadReview('pending');
  assert.equal(p.d.querySelector('[data-review-info]'),null);assert.equal(p.d.querySelectorAll('[data-audit]').length,3);
  p.d.querySelector('[data-audit=a]').click();await tick();assert.ok(p.calls.some(c=>c.url.endsWith('/audit')));assert.deepEqual(p.rows,before);
  p.d.querySelector('dialog [data-close]').click();p.rows[0].reviewState='approved';await p.w.QcInspectionSheet.loadReview('approved');
  assert.equal(p.d.querySelector('[data-review-info]'),null);assert.ok(p.d.querySelector('[data-audit=a]'));assert.ok(p.d.querySelector('[data-revoke=a]'));assert.equal(p.d.querySelector('[data-entry=a] [data-column=remark]').textContent,'原备注');
  assert.deepEqual(p.rows[0].sourceRecord,before[0].sourceRecord);assert.equal(p.rows[0].customerCode,'旧编码');assert.equal(p.rows[0].customerRequirements,'历史客户要求');
 }finally{p.dom.window.close();}
});
test('two tabs, full fields, server audit hints and read-only confirmed rows',async()=>{
 const p=await page();try{
  const toolbar=p.d.getElementById('qis-review-controls');
  const categories=toolbar.querySelector('.qis-review-tabs');
  const pressed=()=>Array.from(categories.querySelectorAll('button[aria-pressed="true"]'),button=>button.id);
  assert.deepEqual(pressed(),['reviewTabPending']);
  assert.equal(toolbar.nextElementSibling.id,'reviewTableWrap');
  assert.equal(toolbar.querySelector('#qis-review-batch').previousElementSibling.getAttribute('aria-label'),'刷新审核列表');
  assert.equal(toolbar.querySelector('#qis-review-context,.qis-review-context'),null);
  assert.equal(p.d.getElementById('reviewTabRejected'),null);assert.equal(p.d.querySelectorAll('#reviewTableWrap tbody tr[data-entry]').length,3);
  for(const field of ['submittedAt','confirmedAt','lastChangedAt','lastActor.name','inspectionExecution.analysisReason'])assert.ok(p.d.querySelector('th[data-column="'+field+'"]'));
  assert.match(p.d.querySelector('[data-audit]').title,/后台用户/);assert.match(p.d.querySelector('[data-audit]').title,/2026\/11\/02 01:00/);
  p.rows[0].reviewState='approved';await p.w.QcInspectionSheet.loadReview('approved');assert.equal(p.d.querySelectorAll('#reviewTableWrap tbody tr[data-entry]').length,1);
  assert.deepEqual(pressed(),['reviewTabApproved']);
  const row=p.d.querySelector('#reviewTableWrap tbody tr[data-entry]');
  assert.equal(row.querySelector('textarea,select,input:not([type=checkbox])'),null);assert.equal(row.querySelector('td[data-column=result] .qis-review-value').textContent,'PASS');assert.ok(p.d.querySelector('[data-revoke]'));
 }finally{p.dom.window.close();}
});
test('batch confirmation flushes text, uses explicit selection and reports partial failure',async()=>{
 const p=await page();try{
  dragReview(p,'a','b');p.failId='b';
  p.w.QcInspectionSheet.edit('a','remark','还未防抖的备注');p.d.getElementById('qis-review-batch').click();
  assert.match(p.d.querySelector('dialog').textContent,/2 条/);p.d.querySelector('[data-execute]').click();await tick();await tick();
  const req=p.calls.find(c=>c.url.endsWith('review/confirm'));assert.deepEqual(req.body.entries.map(e=>e.id),['a','b']);assert.equal(req.body.entries[0].revision,2);
  assert.equal(p.rows[0].remark,'还未防抖的备注');assert.equal(p.rows[0].reviewState,'approved');assert.equal(p.rows[1].reviewState,'pending');assert.equal(p.rows[2].reviewState,'pending');
  assert.match(p.d.querySelector('[data-feedback]').textContent,/成功 1 条，失败 1 条/);assert.ok(p.w.QcInspectionSheet.model.checked.has('b'));
 }finally{p.dom.window.close();}
});
test('changing filter clears selection; all means only visible rows',async()=>{
 const p=await page();try{
  dragReview(p,'a','c');assert.equal(p.w.QcInspectionSheet.model.checked.size,3);
  const search=p.d.querySelector('[data-rfilter=search]');search.value='PO1';search.dispatchEvent(new p.w.Event('input'));assert.equal(p.w.QcInspectionSheet.model.checked.size,0);
  dragReview(p,'b','b');assert.deepEqual([...p.w.QcInspectionSheet.model.checked],['b']);
 }finally{p.dom.window.close();}
});

test('confirmation active class and count follow zero, one, two, three and cancelled selections',async()=>{
 const p=await page();try{
  const button=p.d.getElementById('qis-review-batch');assert.ok(button.disabled);assert.ok(!button.classList.contains('qis-confirm-ready'));
  for(const [i,id] of ['a','b','c'].entries()){dragReview(p,'a',id);assert.equal(button.disabled,false);assert.ok(button.classList.contains('qis-confirm-ready'));assert.equal(button.textContent,'审核确认（'+(i+1)+'）');}
  p.d.getElementById('reviewTableWrap').dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));assert.ok(button.disabled);assert.ok(!button.classList.contains('qis-confirm-ready'));
 }finally{p.dom.window.close();}
});
test('Beijing cross-day timestamps have no current-time fallback',async()=>{
 const p=await page();try{assert.equal(p.w.QcInspectionAudit.time('2026-11-01T17:05:00Z'),'2026/11/02 01:05:00');assert.equal(p.w.QcInspectionAudit.time(''),'暂无记录');assert.equal(p.w.QcInspectionAudit.time('bad'),'暂无记录');}finally{p.dom.window.close();}
});

test('LG uses server result contract and legacy completed rows expose both revoke entrances',async()=>{
 const p=await page();try{
  assert.deepEqual([...p.d.querySelector('[data-result]').options].map(o=>o.value),['','PASS','FAIL','PENDING','LG']);
  p.w.QcInspectionSheet.edit('a','result','LG');await p.w.QcInspectionSheet.flush();assert.equal(p.rows[0].result,'LG');
  p.rows[0].legacyCompleted=true;p.rows[0].reviewState='';await p.w.QcInspectionSheet.loadReview('approved');
  p.d.querySelector('[data-review-check=a]').click();assert.equal(p.d.getElementById('qis-review-batch').disabled,false);
  p.d.querySelector('[data-revoke=a]').click();const dialog=p.d.querySelector('dialog');assert.match(dialog.textContent,/PO0.*LG/);assert.ok(dialog.querySelector('[data-cancel]'));
  dialog.querySelector('[data-cancel]').click();assert.equal(p.calls.filter(c=>c.url.endsWith('/revoke')).length,0);
 }finally{p.dom.window.close();}
});

test('row actions stay under frozen PO and retain the original confirmation flow',async()=>{
 const p=await page();try{
  assert.equal(p.d.querySelector('th[data-column=submit]'),null);
  const pending=p.d.getElementById('qis-review-batch');assert.equal(pending.closest('#qis-review-controls')?.id,'qis-review-controls');dragReview(p,'a','a');
  assert.equal(p.d.querySelector('[data-audit]').closest('td').dataset.column,'customer');
  pending.click();p.d.querySelector('[data-execute]').click();await tick();await tick();
  const confirm=p.calls.find(c=>c.url.endsWith('review/confirm'));assert.deepEqual(confirm.body.entries.map(x=>x.id),['a']);
  await p.w.QcInspectionSheet.loadReview('approved');
  const revoke=p.d.querySelector('[data-revoke=a]');assert.equal(revoke.closest('td').dataset.column,'poNo');assert.equal(p.d.querySelectorAll('[data-revoke=a]').length,1);
  revoke.click();p.d.querySelector('[data-reason]').value='可见入口\n保留原流程';p.d.querySelector('[data-execute]').click();await tick();await tick();
  const req=p.calls.find(c=>c.url.endsWith('review/revoke'));assert.equal(req.body.reason,'可见入口\n保留原流程');assert.equal(p.rows[0].reviewState,'pending');
 }finally{p.dom.window.close();}
});


test('revoke receipt is centered, lists successes and failures, and return badge survives reload',async()=>{
 const p=await page();try{
  p.rows.forEach(r=>r.reviewState='approved');await p.w.QcInspectionSheet.loadReview('approved');p.failId='c';
  p.d.getElementById('qis-review-all').click();p.d.getElementById('qis-review-batch').click();p.d.querySelector('[data-execute]').click();await tick();await tick();
  assert.equal(p.d.querySelector('.qis-reversal-notice'),null);assert.match(p.d.querySelector('dialog').textContent,/失败 1 条/);p.d.querySelector('dialog [data-close]')?.click();await p.w.QcInspectionSheet.loadReview('pending');await tick();await tick();
  const dialog=p.d.querySelector('.qis-reversal-notice');assert.ok(dialog);assert.equal(dialog.querySelectorAll('.qis-reversal-item').length,2);assert.match(dialog.textContent,/成功退回待审核 2 条/);
  assert.match(dialog.textContent,/2026\/11\/02 01:26:00/);assert.doesNotMatch(dialog.textContent,/反审核说明|未填写/);
  dialog.querySelector('[data-close]').click();await new Promise(resolve=>setTimeout(resolve,150));await p.w.QcInspectionSheet.loadReview('pending');assert.equal(p.d.querySelectorAll('[data-reversal]').length,2);assert.equal(p.d.querySelector('.qis-reversal-notice'),null);
  p.d.querySelector('[data-reversal=a]').click();assert.match(p.d.querySelector('dialog').textContent,/后台用户.*审核中心/s);p.d.querySelector('[data-close]').click();
  p.rows[0].reviewState='approved';await p.w.QcInspectionSheet.loadReview('approved');assert.equal(p.d.querySelector('[data-reversal=a]'),null);
 }finally{p.dom.window.close();}
});

test('returned inspection rows show reasons on entering the workbench and can be located',async()=>{
 const p=await page();try{
  // Historical returned rows and their unseen notices remain readable after retiring the action.
  p.rows[0].reviewState='returned_to_inspection';
  p.events.push({eventId:1,entryId:'a',customer:'客户0',poNo:'PO0',productNo:'ITEM0',reason:'重验标签\n<包装>',at:'2026-11-01T17:26:00Z',workbench:true});
  assert.equal(p.d.querySelector('.qis-reversal-notice'),null);
  p.d.getElementById('page-review').classList.remove('active');
  p.d.getElementById('page-records').classList.add('active');
  await p.w.QcInspectionSheet.load();await tick();await tick();
  const notice=p.d.querySelector('#qis-central-notifications .qis-reversal-notice');
  assert.ok(notice);
  assert.match(notice.textContent,/审核中心退回提醒.*客户0 · PO0 · ITEM0.*退回原因：重验标签\n<包装>/s);
  assert.match(notice.textContent,/2026\/11\/02 01:26:00/);
  assert.deepEqual(p.calls.find(c=>c.url.endsWith('entries/notifications/shown')).body.eventIds,[1]);
  notice.querySelector('[data-view-entry]').click();await tick();
  assert.equal(p.w.QcInspectionSheet.model.selectedId,'a');
  assert.equal(p.d.querySelector('.qis-reversal-notice'),null);
  await p.w.QcInspectionSheet.load();await tick();
  assert.equal(p.d.querySelector('.qis-reversal-notice'),null);
 }finally{p.dom.window.close();}
});

test('nonempty reversal reason is escaped and displayed without trusting browser time',async()=>{
 const p=await page();try{
  p.rows[0].reviewState='approved';await p.w.QcInspectionSheet.loadReview('approved');p.d.querySelector('[data-revoke=a]').click();
  p.d.querySelector('[data-reason]').value='复核 <img src=x onerror=alert(1)>';p.d.querySelector('[data-execute]').click();await tick();await tick();
  assert.equal(p.d.querySelector('.qis-reversal-notice'),null);await p.w.QcInspectionSheet.loadReview('pending');await tick();await tick();const dialog=p.d.querySelector('.qis-reversal-notice');assert.match(dialog.textContent,/反审核说明：复核 <img/);assert.equal(dialog.querySelector('img'),null);
 }finally{p.dom.window.close();}
});

test('manual responsibility names retain history, save independently, and become readonly after confirmation',async()=>{
 const p=await page();try{
  p.rows[0].secondResponsible='历史责任人';
  await p.w.QcInspectionSheet.loadReview('pending');
  const field=name=>p.d.querySelector('[data-entry=a] input[data-review-field="'+name+'"]');
  const first=field('firstResponsible'),second=field('secondResponsible');
  assert.equal(first.type,'text');assert.equal(first.maxLength,200);
  assert.equal(second.value,'历史责任人');
  first.value='手动填写甲';first.dispatchEvent(new p.w.Event('input'));
  await p.w.QcInspectionSheet.flush();
  const save=p.calls.find(c=>c.url.endsWith('/save'));
  assert.equal(save.body.firstResponsible,'手动填写甲');assert.equal(save.body.secondResponsible,'历史责任人');
  assert.equal(save.body.remark,'原备注');assert.equal(save.body.improvement,'原措施');assert.ok(!('poNo' in save.body));
  second.value='';second.dispatchEvent(new p.w.Event('input'));
  await p.w.QcInspectionSheet.flush();await p.w.QcInspectionSheet.loadReview('pending');
  assert.equal(field('firstResponsible').value,'手动填写甲');assert.equal(field('secondResponsible').value,'');
  confirmRow(p,'a');p.d.querySelector('[data-execute]').click();await tick();await tick();
  await p.w.QcInspectionSheet.loadReview('approved');assert.equal(field('firstResponsible'),null);
  assert.equal(p.d.querySelector('[data-entry=a] [data-column=firstResponsible]').textContent,'手动填写甲');
 }finally{p.dom.window.close();}
});

test('pending review inherits editable sample and inspector and only saves changed execution fields',async()=>{
 const p=await page();try{
  p.rows[0].inspectionExecution={sampleQuantity:0,inspector:'历史检验员'};p.rows[0].inspector='历史检验员';await p.w.QcInspectionSheet.loadReview('pending');
  const row=p.d.querySelector('[data-entry=a]');
  for(const key of ['actualQuantity','reportNo'])assert.equal(row.querySelector('[data-execution-field="'+key+'"]'),null);
  assert.equal(row.querySelector('[data-execution-field=sampleQuantity]').value,'0');
  assert.equal(row.querySelector('[data-execution-field=inspector]').value,'历史检验员');
  const input=row.querySelector('[data-execution-field=analysisReason]');input.value='设备参数未校正\n待复核';input.dispatchEvent(new p.w.Event('input'));await p.w.QcInspectionSheet.flush();
  assert.deepEqual(p.calls.find(c=>c.url.endsWith('/save')).body.inspectionExecution,{analysisReason:'设备参数未校正\n待复核'});
  await p.w.QcInspectionSheet.loadReview('pending');assert.equal(p.d.querySelector('[data-execution-field=analysisReason]').value,'设备参数未校正\n待复核');
  assert.equal(p.rows[0].inspectionExecution.sampleQuantity,0);
  p.rows[0].reviewState='approved';await p.w.QcInspectionSheet.loadReview('approved');assert.equal(p.d.querySelector('[data-execution-field]'),null);
 }finally{p.dom.window.close();}
});
test('pending inspection text can be edited in place and returns to plain display after saving',async()=>{
 const p=await page();try{
  const cell=()=>p.d.querySelector('[data-entry=a] [data-column=remark]');
  const preview=()=>cell().querySelector('button');
  assert.equal(preview().textContent,'原备注');
  preview().click();
  const input=p.d.activeElement;assert.equal(input.dataset.remark,'a');
  input.value='复核后的备注\n第二行';input.dispatchEvent(new p.w.Event('input'));input.blur();
  await p.w.QcInspectionSheet.flush();
  assert.equal(p.rows[0].remark,'复核后的备注\n第二行');
  assert.equal(preview().textContent,p.rows[0].remark);
  await p.w.QcInspectionSheet.loadReview('pending');
  assert.equal(preview().textContent,p.rows[0].remark);
 }finally{p.dom.window.close();}
});
test('structured details add/remove/save and cancel keep their own row and revision queue',async()=>{
 const p=await page();try{
  p.rows[0].inspectionExecution={defects:[{desc:'原不良',qty:'0',level:'',remark:''}],measurements:[{item:'原项目',standard:'',values:'',result:'',remark:''}]};await p.w.QcInspectionSheet.loadReview('pending');
  p.d.querySelector('[data-entry=a] [data-detail=defects]').click();
  const set=(k,value)=>{const n=p.d.querySelector('[data-detail-row="0"][data-detail-key="'+k+'"]');n.value=value;n.dispatchEvent(new p.w.Event('input'));};
  set('desc','包装压痕');set('qty','2');set('level','MIN 2.5');set('remark','测试明细');
  p.d.querySelector('[data-detail-add]').click();p.d.querySelector('[data-detail-remove="1"]').click();assert.equal(p.d.querySelectorAll('[data-detail-remove]').length,1);
  p.d.querySelector('[data-detail-save]').click();await tick();await tick();assert.equal(p.d.querySelector('dialog'),null);
  assert.equal(p.rows[0].inspectionExecution.defects[0].qty,'2');assert.equal(p.rows[1].inspectionExecution,undefined);
  await p.w.QcInspectionSheet.loadReview('pending');p.d.querySelector('[data-entry=a] [data-detail=defects]').click();assert.equal(p.d.querySelector('[data-detail-key=desc]').value,'包装压痕');
  p.d.querySelector('[data-detail-remove]').click();p.d.querySelector('[data-close]').click();assert.equal(p.rows[0].inspectionExecution.defects.length,1);
  p.d.querySelector('[data-entry=a] [data-detail=defects]').click();p.d.querySelector('[data-detail-remove]').click();p.d.querySelector('[data-detail-save]').click();await tick();await tick();assert.equal(p.rows[0].inspectionExecution.defects.length,0);
  assert.equal(p.d.querySelector('[data-entry=a] [data-detail=defects]'),null);p.d.querySelector('[data-entry=a] [data-detail=measurements]').click();set('item','长度');set('standard','100±1 mm');set('values','100.2 mm');set('result','PASS');set('remark','测量备注');p.d.querySelector('[data-detail-save]').click();await tick();await tick();assert.equal(p.rows[0].inspectionExecution.measurements[0].values,'100.2 mm');
  assert.equal(p.rows[0].reviewState,'pending');assert.ok(!p.calls.some(c=>/review\/(confirm|revoke)$/.test(c.url)));
 }finally{p.dom.window.close();}
});
test('review image paste uses the pending endpoint and never changes approved rows',async()=>{
 const p=await page();try{
  p.d.getElementById('page-review').classList.add('active');const paste=target=>{const event=new p.w.Event('paste',{bubbles:true,cancelable:true});Object.defineProperty(event,'clipboardData',{value:{files:[new p.w.File(['x'],'review.png',{type:'image/png'})]}});target.dispatchEvent(event);return event;};
  p.d.querySelector('[data-entry="b"]').click();paste(p.d.body);await p.w.QcInspectionSheet.flush();assert.equal(p.rows[1].photos.length,1);assert.ok(p.calls.some(c=>c.url==='api/inspection-sheet/review/entries/b/photos'));assert.equal(p.rows[0].photos.length,0);
  p.rows[1].reviewState='approved';await p.w.QcInspectionSheet.loadReview('approved');p.d.querySelector('[data-entry="b"]').click();paste(p.d.body);await tick();assert.equal(p.calls.filter(c=>c.url.endsWith('/photos')).length,1);assert.equal(p.rows[1].reviewState,'approved');
 }finally{p.dom.window.close();}
});

test('pending review has only the original upper toolbar confirmation button and no selection or return controls',async()=>{
 const p=await page();try{
  assert.equal(p.d.querySelector('[data-confirm],[data-return],[data-return-confirm],[data-review-check]'),null);
  const button=p.d.getElementById('qis-review-batch'),actions=button.parentElement;
  assert.ok(actions.classList.contains('qis-review-batch-actions'));
  assert.equal(button.closest('#qis-review-controls')?.id,'qis-review-controls');assert.ok(p.d.getElementById('qis-review-controls').classList.contains('qis-pending-review'));
  assert.equal(p.d.getElementById('qis-review-submit-actions'),null);
  confirmRow(p,'a');const before=p.calls.length;p.d.querySelector('[data-cancel]').click();assert.equal(p.calls.length,before);assert.equal(p.rows[0].reviewState,'pending');
  assert.ok(!fs.readFileSync(path.join(__dirname,'qc-inspection-sheet.js'),'utf8').includes('return-to-inspection'));
 }finally{p.dom.window.close();}
});
test('protected source and historical fields are readonly and absent from every review save',async()=>{
 const p=await page();try{
  Object.assign(p.rows[0],{customerRequirements:'历史客户要求',customerCode:'旧补录编码',shipDate:'2026-12-20',shippedQuantity:'9',sourceRecord:{customerCode:'0007',shipDate:'2026-11-20',shippedQuantity:0},inspectionExecution:{reportMissingReason:'待补原件',resultExplanation:'历史解释'}});
  const before=structuredClone(p.rows[0]);await p.w.QcInspectionSheet.loadReview('pending');
  for(const key of ['customerRequirements','customerCode','shipDate','shippedQuantity'])assert.equal(p.d.querySelector('[data-review-field='+key+']'),null);
  for(const key of ['reportMissingReason','resultExplanation'])assert.equal(p.d.querySelector('[data-execution-field='+key+']'),null);
  assert.equal(p.d.querySelector('[data-review-info]'),null);assert.ok(p.d.querySelector('[data-audit=a]'));
  p.w.QcInspectionSheet.edit('a','remark','只修改备注');await p.w.QcInspectionSheet.flush();
  const save=p.calls.filter(c=>c.url.endsWith('/save')).at(-1).body;
  for(const key of ['customerRequirements','customerCode','shipDate','shippedQuantity','sourceRecord','inspectionExecution'])assert.equal(key in save,false,key);
  for(const key of ['customerRequirements','customerCode','shipDate','shippedQuantity','sourceRecord','inspectionExecution'])assert.deepEqual(p.rows[0][key],before[key]);
  assert.equal(p.d.querySelector('[data-entry=b] [data-review-info]'),null);
 }finally{p.dom.window.close();}
});
test('retired review contract column preserves leading-zero history through other edits',async()=>{
 const p=await page();try{
  p.rows[0].contractNo='000012';p.rows[0].responsible='历史责任人';p.rows[0].inspectionFactory='历史工厂';p.rows[0].actualQuantity=0;
  await p.w.QcInspectionSheet.loadReview('pending');
  for(const field of ['contractNo','responsible','inspectionFactory','actualQuantity','inspectionExecution.reportNo'])assert.equal(p.d.querySelector('th[data-column="'+field+'"]'),null);
  const input=p.d.querySelector('[data-entry=a] [data-review-field=otherRemark]');input.value='补充';input.dispatchEvent(new p.w.Event('input'));await p.w.QcInspectionSheet.flush();
  assert.equal(Object.hasOwn(p.calls.filter(c=>c.url.endsWith('/save')).at(-1).body,'inspectionFactory'),false);
  assert.equal(p.rows[0].contractNo,'000012');assert.equal(p.rows[0].responsible,'历史责任人');assert.equal(p.rows[0].actualQuantity,0);assert.equal(p.rows[0].inspectionFactory,'历史工厂');
 }finally{p.dom.window.close();}
});
test('order supplement audit uses business labels and keeps before and after values',async()=>{
 const p=await page();try{
  p.w.fetch=async()=>({ok:true,json:async()=>({items:[{id:1,action:'save',at:'2026-11-03T01:00:00Z',actor:{name:'测试用户'},location:'审核中心 · 待审核',changes:{contractNo:{before:'SRC',after:'001'},customerCode:{before:'0007',after:'00042'},shippedQuantity:{before:'12.5',after:'0'}}}]})});
  await p.w.QcInspectionAudit.show('a');const history=p.d.querySelector('.qia-event').textContent;
  assert.match(history,/合同号：SRC → 001/);assert.match(history,/客户编码：0007 → 00042/);assert.match(history,/已出货数量：12.5 → 0/);
 }finally{p.dom.window.close();}
});

test('report status uses observed choices, preserves legacy text and never derives from PASS',async()=>{
 const p=await page();try{
  let input=p.d.querySelector('[data-entry=a] [data-review-field=reportStatus]');assert.equal(input.tagName,'SELECT');assert.equal(input.value,'');assert.deepEqual([...input.options].map(o=>o.value),['','有','无']);
  p.rows[0].reportStatus='客户待签收';await p.w.QcInspectionSheet.loadReview('pending');input=p.d.querySelector('[data-entry=a] [data-review-field=reportStatus]');assert.equal(input.value,'客户待签收');assert.deepEqual([...input.options].map(o=>o.value),['','有','无','客户待签收']);
  input.value='有';input.dispatchEvent(new p.w.Event('change'));await p.w.QcInspectionSheet.flush();assert.equal(p.rows[0].reportStatus,'有');assert.equal(p.rows[1].reportStatus,undefined);
  await p.w.QcInspectionSheet.loadReview('pending');input=p.d.querySelector('[data-entry=a] [data-review-field=reportStatus]');input.value='';input.dispatchEvent(new p.w.Event('change'));await p.w.QcInspectionSheet.flush();assert.equal(p.rows[0].reportStatus,'');
 }finally{p.dom.window.close();}
});

test('detail entrances count valid business rows, disappear after empty save, and readonly approval stays readonly',async()=>{
 const p=await page();try{
  p.rows[0].inspectionExecution={defects:[null,{}, {desc:'  '},{id:'technical'}],measurements:[]};
  p.rows[1].inspectionExecution={defects:[{desc:'真实缺陷',qty:'0',level:'',remark:''}],measurements:[{item:'厚度',standard:'',values:'0',result:'PASS',remark:''}]};
  await p.w.QcInspectionSheet.loadReview('pending');assert.equal(p.d.querySelector('[data-entry=a] [data-detail]'),null);assert.equal(p.d.querySelector('[data-entry=c] [data-detail]'),null);assert.match(p.d.querySelector('[data-entry=b] [data-detail=defects]').textContent,/（1）/);
  p.rows[1].reviewState='approved';await p.w.QcInspectionSheet.loadReview('approved');p.d.querySelector('[data-detail=measurements]').click();assert.equal(p.d.querySelector('[data-detail-save]'),null);assert.equal(p.d.querySelector('[data-detail-key=values]').value,'0');assert.ok(p.d.querySelector('[data-detail-key=values]').disabled);
 }finally{p.dom.window.close();}
});

test('review autosaves stay silent in flight while failures and conflicts remain visible',async()=>{
 const p=await page();try{
  const label=()=>p.d.querySelector('[data-save-status=a]');assert.equal(label().textContent,'');assert.equal(p.d.querySelector('[data-review-status]'),null);
  let release;const fetch=p.w.fetch;p.w.fetch=async(url,opts)=>url.endsWith('/save')?new Promise(resolve=>{release=()=>fetch(url,opts).then(resolve);}):fetch(url,opts);
  p.w.QcInspectionSheet.edit('a','remark','正在保存',true);assert.equal(label().textContent,'');assert.ok(label().hidden);assert.equal(p.w.QcInspectionSheet.navigationState().busy,true);release();await p.w.QcInspectionSheet.flush();assert.equal(label().textContent,'');assert.ok(label().hidden);
  p.w.fetch=async(url,opts)=>url.endsWith('/save')?{ok:false,status:409,json:async()=>({detail:'记录已更新，请核对版本'})}:fetch(url,opts);
  p.w.QcInspectionSheet.edit('a','remark','冲突输入',true);await tick();assert.match(label().textContent,/保存失败.*记录已更新/);assert.equal(p.d.querySelector('[data-retry=a]').textContent,'核对版本并重试');assert.equal(p.w.QcInspectionSheet.model.drafts.get('a').remark,'冲突输入');
  assert.match(label().textContent,/保存失败/);assert.equal(label().hidden,false);
 }finally{p.dom.window.close();}
});

for(const state of ['approved','returned_to_inspection'])test('stale review '+state+' keeps cancelled input and releases only the explicitly discarded row without retrying a locked save',async()=>{
 const p=await page();try{
  const fetch=p.w.fetch;p.w.fetch=async(url,opts)=>url.endsWith('/save')?{ok:false,status:409,json:async()=>({detail:'只有待审核记录可编辑，请刷新核对状态'})}:fetch(url,opts);
  p.rows[0].reviewState=state;p.rows[0].revision++;p.rows[0].inspectionExecution={analysisReason:'原分析原因'};
  const analysis=p.d.querySelector('[data-entry=a] [data-execution-field=analysisReason]');analysis.value='需保留分析';analysis.dispatchEvent(new p.w.Event('input'));await p.w.QcInspectionSheet.pump('a');
  const draft=p.w.QcInspectionSheet.model.drafts.get('a');assert.equal(draft.conflict,true);
  let prompt='';p.w.confirm=text=>{prompt=text;return false;};await p.w.QcInspectionSheet.retry('a');
  assert.match(prompt,/分析原因.*需保留分析/);assert.equal(p.w.QcInspectionSheet.model.drafts.get('a'),draft);assert.equal(p.w.QcInspectionSheet.navigationState().dirty,true);
  const other=p.w.QcInspectionSheet.model.drafts.get('b');other.dirty=true;other.error='其他行网络失败';other.remark='其他行输入';
  const writes=p.calls.filter(c=>c.body).length;p.w.confirm=()=>true;await p.w.QcInspectionSheet.retry('a');
  assert.equal(p.calls.filter(c=>c.body).length,writes);assert.equal(p.d.querySelector('[data-entry=a]'),null);assert.equal(p.w.QcInspectionSheet.model.drafts.has('a'),false);
  assert.equal(other.remark,'其他行输入');assert.equal(other.error,'其他行网络失败');assert.equal(p.w.QcInspectionSheet.navigationState().dirty,true);
  other.dirty=false;other.error='';assert.equal(p.w.QcInspectionSheet.navigationState().dirty,false);
  assert.equal(p.rows[0].reviewState,state);assert.equal(p.rows[0].inspectionExecution.analysisReason,'原分析原因');
 }finally{p.dom.window.close();}
});

test('module navigation offers an actionable state-conflict choice instead of an endless toast',async()=>{
 const p=await page();try{
  const app=fs.readFileSync(path.join(__dirname,'app.js'),'utf8'),start=app.indexOf('function showPage(');p.w.eval(app.slice(start,app.indexOf('\nfunction ',start+1)));
  p.rows[0].reviewState='approved';p.rows[0].revision++;
  const d=p.w.QcInspectionSheet.model.drafts.get('a');d.dirty=true;d.error='只有待审核记录可编辑';d.conflict=true;d.remark='需保留的未保存输入';
  let prompts=0;p.w.confirm=text=>{prompts++;assert.match(text,/已审核/);assert.match(text,/需保留的未保存输入/);return false;};
  p.w.showPage('records');await tick();assert.equal(prompts,1);assert.equal(d.remark,'需保留的未保存输入');assert.equal(p.w.QcInspectionSheet.navigationState().dirty,true);
  p.w.confirm=()=>true;p.w.showPage('records');await tick();assert.equal(p.w.QcInspectionSheet.navigationState().dirty,false);assert.equal(p.rows[0].reviewState,'approved');
 }finally{p.dom.window.close();}
});

test('review uses one header, internal-first ordering and a yellow first customer row, retaining unclassified records',async()=>{
 const p=await page();try{
  p.rows[0].inspectionMethod='external';p.rows[1].inspectionMethod='internal';p.rows[2].inspectionMethod='';p.rows[2].agency='某某检验公司';
  await p.w.QcInspectionSheet.loadReview('pending');
  const table=p.d.querySelector('#reviewTableWrap table');
  assert.equal(p.d.querySelectorAll('#reviewTableWrap table').length,1);
  assert.equal(table.tHead.rows.length,1);
  assert.equal(table.tBodies.length,1);
  assert.equal(table.querySelector('.qis-review-group'),null);
  const columnOrder=[...table.querySelectorAll('tr[data-entry="b"] td')].map(cell=>cell.dataset.column);
  assert.deepEqual([...table.tHead.rows[0].cells].map(cell=>cell.dataset.column),columnOrder);
  const marker=table.querySelector('.qis-review-customer-start');
  assert.equal(table.querySelectorAll('.qis-review-customer-start').length,1);
  assert.equal(marker.dataset.entry,'a');
  assert.equal(table.tBodies[0].rows.length,3);
  assert.equal(marker.previousElementSibling.dataset.entry,'b');
  assert.deepEqual([...p.d.querySelectorAll('tr[data-entry]')].map(x=>x.dataset.entry),['b','a','c']);
  assert.ok(p.d.querySelector('[data-entry=a] [data-execution-field=institution]'));
  assert.equal(p.d.querySelector('[data-entry=b] [data-execution-field=institution]'),null);
  assert.equal(p.d.querySelector('[data-entry=c] [data-execution-field=institution]'),null);
  assert.equal(p.d.querySelector('[data-entry=b] [data-column="inspectionExecution.institution"]').textContent,'—');
  dragReview(p,'b','c');
  assert.equal(p.w.QcInspectionSheet.model.checked.size,3);
  const search=p.d.querySelector('[data-rfilter=search]');
  search.value='PO2';search.dispatchEvent(new p.w.Event('input'));
  assert.deepEqual([...p.d.querySelectorAll('#reviewTableWrap tr[data-entry]')].map(x=>x.dataset.entry),['c']);
  assert.equal(p.d.querySelector('#reviewTableWrap .qis-review-group'),null);
  assert.ok(p.d.querySelector('thead th[data-column="poNo"]'));
  assert.equal(p.d.querySelector('.qis-review-customer-start'),null);
  assert.equal(p.d.querySelector('#reviewTableWrap th[data-column="inspectionExecution.institution"]'),null);
 }finally{p.dom.window.close();}
});


test('pending uses task start days and approved retains its independent range calendar',async()=>{
 const p=await page();
 try {
  Object.assign(p.rows[0],{dateFrom:'2020-01-01',dateTo:'2020-01-03'});
  Object.assign(p.rows[1],{dateFrom:'2021-01-02',dateTo:'2021-01-02'});
  p.rows.push({...p.rows[0],id:'undated',dateFrom:'',dateTo:''});
  Object.assign(p.rows[2],{dateFrom:'2019-12-01',dateTo:'2019-12-01',reviewState:'approved'});
  const sheet=p.w.QcInspectionSheet;
  await sheet.loadReview('pending');
  const ids=()=>Array.from(sheet.filtered(),r=>r.id);
  const el=name=>p.d.getElementById('qisReview'+name);
  const select=p.d.getElementById('qisPendingDate'),calendar=p.d.getElementById('qis-review-date');
  const choose=day=>{select.value=day;select.dispatchEvent(new p.w.Event('change'));};
  assert.equal(calendar.hidden,true);
  assert.equal(select.hidden,false);
  assert.deepEqual(Array.from(select.options,o=>o.textContent),['全部日期','2020年1月1日','2021年1月2日']);
  assert.deepEqual(ids(),['a','b','undated']);
  sheet.model.checked.add('b');choose('2020-01-01');
  assert.deepEqual(ids(),['a']);assert.equal(sheet.model.checked.size,0);
  await sheet.loadReview('approved');
  assert.equal(select.hidden,true);assert.equal(calendar.hidden,false);
  assert.deepEqual(ids(),['c']);
  el('DateToggle').click();
  const today=el('CalendarDays').querySelector('[aria-current=date]').dataset.qsDay;
  const clickToday=()=>el('CalendarDays').querySelector('[data-qs-day="'+today+'"]').click();
  clickToday();assert.equal(el('ApplyDates').disabled,true);
  clickToday();el('ApplyDates').click();assert.deepEqual(ids(),[]);
  await sheet.loadReview('pending');assert.deepEqual(ids(),['a']);
  p.d.querySelector('[data-reset-review]').click();
  assert.deepEqual(ids(),['a','b','undated']);
  await sheet.loadReview('approved');
  assert.equal(el('DateFrom').value,today);assert.deepEqual(ids(),[]);
  p.d.querySelector('[data-reset-review]').click();assert.deepEqual(ids(),['c']);
  await sheet.loadReview('pending');choose('2021-01-02');
  p.rows[1].reviewState='approved';
  await sheet.loadReview('pending');
  assert.equal(select.value,'');assert.deepEqual(ids(),['a','undated']);
 }finally{p.dom.window.close();}
});

test('customer boundary follows filtered sorting and confirmed method takes precedence over agency',async()=>{
 const p=await page();try{
  Object.assign(p.rows[0],{inspectionMethod:'external',agency:'行验',dateFrom:'2026-11-01'});
  Object.assign(p.rows[1],{inspectionMethod:'internal',agency:'客验',dateFrom:'2026-11-02'});
  Object.assign(p.rows[2],{inspectionMethod:'',agency:'客验',dateFrom:'2026-11-03'});
  await p.w.QcInspectionSheet.loadReview('pending');
  const ids=()=>[...p.d.querySelectorAll('#reviewTableWrap [data-entry]')].map(x=>x.dataset.entry);
  assert.deepEqual(Array.from(p.d.querySelectorAll('#qis-review-controls select'),select=>select.getAttribute('aria-label')),['计划验货日期筛选','判定结果']);
  assert.deepEqual(ids(),['b','a','c']);
  assert.equal(p.d.querySelector('.qis-review-customer-start').dataset.entry,'a');
  const search=p.d.querySelector('[data-rfilter=search]');search.value='PO2';search.dispatchEvent(new p.w.Event('input'));
  assert.deepEqual(ids(),['c']);assert.equal(p.d.querySelector('.qis-review-customer-start').dataset.entry,'c');
  search.value='PO1';search.dispatchEvent(new p.w.Event('input'));assert.equal(p.d.querySelector('.qis-review-customer-start'),null);
 }finally{p.dom.window.close();}
});

test('customer institution allows manual entry without options and keeps configured selection and approved values',async()=>{
 const p=await page();try{
  p.rows[0].inspectionMethod='external';
  await p.w.QcInspectionSheet.loadReview('pending');
  const input=p.d.querySelector('[data-entry=a] [data-execution-field=institution]');
  assert.equal(input.tagName,'INPUT');assert.equal(input.maxLength,255);
  input.value='手动测试机构';input.dispatchEvent(new p.w.Event('input'));await p.w.QcInspectionSheet.pump('a');
  assert.equal(p.rows[0].inspectionExecution.institution,'手动测试机构');
  const fetch=p.w.fetch;p.w.fetch=async(url,opts)=>url.endsWith('/options')?{ok:true,json:async()=>({inspectors:[],institutions:[{id:'agency-1',name:'配置测试机构'}]})}:fetch(url,opts);
  await p.w.QcInspectionSheet.loadReview('pending');
  const select=p.d.querySelector('[data-entry=a] [data-person-field=institution]');
  assert.equal(select.tagName,'SELECT');assert.match(select.textContent,/手动测试机构（历史）/);
  select.value='agency-1';select.dispatchEvent(new p.w.Event('change'));await tick();await p.w.QcInspectionSheet.pump('a');
  assert.equal(p.rows[0].inspectionExecution.institutionId,'agency-1');
  assert.equal(p.rows[0].inspectionExecution.institution,'配置测试机构');
  p.rows[0].reviewState='approved';await p.w.QcInspectionSheet.loadReview('approved');
  const cell=p.d.querySelector('[data-entry=a] [data-column="inspectionExecution.institution"]');
  assert.equal(cell.textContent,'配置测试机构');assert.equal(cell.querySelector('input,select'),null);
 }finally{p.dom.window.close();}
});

test('review drag follows displayed groups both ways, cancellation restores selection and editors do not start a range',async()=>{
 const p=await page();try{
  p.rows[0].inspectionMethod='external';p.rows[2].inspectionMethod='';p.rows[2].agency='';await p.w.QcInspectionSheet.loadReview('pending');
  dragReview(p,'b','a');assert.deepEqual([...p.w.QcInspectionSheet.model.checked],['b','a']);
  dragReview(p,'c','a');assert.deepEqual([...p.w.QcInspectionSheet.model.checked],['a','c']);
  dragReview(p,'b','b',true);assert.deepEqual([...p.w.QcInspectionSheet.model.checked],['a','c']);
  assert.equal(p.w.QcInspectionSheet.model.selectedId,'');
  const host=p.d.getElementById('reviewTableWrap'),input=p.d.querySelector('[data-remark=b]');
  pointer(p,input,'pointerdown',115);pointer(p,host,'pointermove',260);pointer(p,host,'pointerup',260);assert.deepEqual([...p.w.QcInspectionSheet.model.checked],['a','c']);
  host.dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));assert.equal(p.w.QcInspectionSheet.model.checked.size,0);
  host.dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}));
  host.dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'ArrowDown',shiftKey:true,bubbles:true}));assert.ok(p.w.QcInspectionSheet.model.checked.size>=1);
 }finally{p.dom.window.close();}
});
test('review drag refuses readonly, stale and loading pages, clears filtered selection and cannot confirm blanks',async()=>{
 const p=await page();try{
  const m=p.w.QcInspectionSheet.model,button=p.d.getElementById('qis-review-batch');
  for(const field of ['loading','error']){m[field]=field==='error'?'读取失败':true;dragReview(p,'a','c');assert.equal(m.checked.size,0);m[field]=field==='error'?'':false;}
  p.w.__QC_NEXUS.workflow.edit=false;dragReview(p,'a','c');assert.equal(m.checked.size,0);p.w.__QC_NEXUS.workflow.edit=true;
  p.rows[1].result='';await p.w.QcInspectionSheet.loadReview('pending');dragReview(p,'a','c');assert.deepEqual([...m.checked],['a','c']);
  m.error='网络失败';p.w.QcInspectionSheet.render();assert.ok(button.disabled);m.error='';
  p.rows[0].reviewState='approved';await p.w.QcInspectionSheet.loadReview('approved');dragReview(p,'a','a');assert.equal(m.checked.size,0);assert.ok(p.d.querySelector('[data-review-check=a]'));assert.ok(p.d.querySelector('[data-revoke=a]'));
  assert.equal(p.d.getElementById('qis-review-submit-actions'),null);assert.equal(p.d.getElementById('qis-review-controls').classList.contains('qis-pending-review'),false);assert.equal(button.closest('#qis-review-controls')?.id,'qis-review-controls');
 }finally{p.dom.window.close();}
});
test('confirm freezes edits and duplicate execution, flushes latest revision, and preserves failed-save drafts',async()=>{
 const p=await page();try{
  confirmRow(p,'a');const fetch=p.w.fetch;let release;
  p.w.fetch=async(url,opts)=>url.endsWith('/confirm')?new Promise(resolve=>{release=()=>fetch(url,opts).then(resolve);}):fetch(url,opts);
  const execute=p.d.querySelector('[data-execute]');execute.click();await tick();
  assert.ok(p.d.querySelector('[data-remark=a]').disabled);assert.ok(p.d.querySelector('[data-rfilter=search]').disabled);assert.ok(p.d.getElementById('qis-review-batch').disabled);
  p.w.QcInspectionSheet.edit('a','remark','不能写入');execute.click();release();await tick();await tick();
  assert.equal(p.rows[0].remark,'原备注');assert.equal(p.calls.filter(c=>c.url.endsWith('/confirm')).length,1);
  p.w.fetch=async(url,opts)=>url.endsWith('/save')?{ok:false,status:409,json:async()=>({detail:'版本冲突'})}:fetch(url,opts);
  dragReview(p,'b','b');p.w.QcInspectionSheet.edit('b','remark','保留草稿');p.d.getElementById('qis-review-batch').click();p.d.querySelector('[data-execute]').click();await tick();await tick();
  assert.equal(p.calls.filter(c=>c.url.endsWith('/confirm')).length,1);assert.equal(p.rows[1].reviewState,'pending');assert.equal(p.w.QcInspectionSheet.model.drafts.get('b').remark,'保留草稿');assert.ok(p.w.QcInspectionSheet.model.checked.has('b'));assert.match(p.d.querySelector('[data-feedback]').textContent,/版本冲突/);
 }finally{p.dom.window.close();}
});

test('responsibility fill follows the displayed filtered rows and only writes the dragged column',async()=>{
  const p=await page();
  try{
    p.rows[0].firstResponsible='王一';
    p.rows[0].secondResponsible='李二';
    p.rows[1].reviewState='approved';
    p.rows[2].firstResponsible='原第一人';
    p.rows[2].secondResponsible='原第二人';
    await p.w.QcInspectionSheet.loadReview('pending');
    const host=p.d.getElementById('reviewTableWrap');
    const nodes=[...host.querySelectorAll('[data-entry]')];
    assert.deepEqual(nodes.map(n=>n.dataset.entry),['a','c']);
    nodes.forEach((n,i)=>n.getBoundingClientRect=()=>({bottom:164+i*64}));
    for(const field of ['firstResponsible','secondResponsible']){
      pointer(p,nodes[0].querySelector('[data-fill-name="'+field+'"]'),'pointerdown',132);
      pointer(p,host,'pointermove',196);
      assert.equal(host.querySelector('.qis-fill-target').dataset.column,field);
      pointer(p,host,'pointerup',196);
      await p.w.QcInspectionSheet.flush();
      assert.equal(p.rows[2][field],p.rows[0][field]);
      if(field==='firstResponsible')assert.equal(p.rows[2].secondResponsible,'原第二人');
    }
    assert.equal(p.rows[1].firstResponsible,undefined);
    assert.equal(p.w.QcInspectionSheet.model.checked.size,0);
    await p.w.QcInspectionSheet.loadReview('approved');
    assert.equal(host.querySelector('[data-fill-name]'),null);
  }finally{p.dom.window.close();}
});

test('review name history groups a whole fill, restores distinct names and branches on new typing',async()=>{
  const p=await page();
  try{
    for(const [i,row] of p.rows.entries())row.firstResponsible=['林青','陈明',''][i];
    await p.w.QcInspectionSheet.loadReview('pending');
    const host=p.d.getElementById('reviewTableWrap');
    const nodes=[...host.querySelectorAll('[data-entry]')];
    nodes.forEach((n,i)=>n.getBoundingClientRect=()=>({bottom:164+i*64}));
    const names=()=>p.rows.map(r=>r.firstResponsible);
    const key=(target,key,mods)=>target.dispatchEvent(new p.w.KeyboardEvent('keydown',{key,bubbles:true,cancelable:true,...mods}));
    pointer(p,nodes[0].querySelector('[data-fill-name=firstResponsible]'),'pointerdown',132);
    pointer(p,host,'pointerup',270);
    await p.w.QcInspectionSheet.flush();
    assert.deepEqual(names(),['林青','林青','林青']);
    key(host,'z',{metaKey:true});
    await p.w.QcInspectionSheet.flush();
    assert.deepEqual(names(),['林青','陈明','']);
    key(host,'Z',{metaKey:true,shiftKey:true});
    await p.w.QcInspectionSheet.flush();
    assert.deepEqual(names(),['林青','林青','林青']);
    assert.doesNotMatch(p.d.getElementById('qis-review-controls').textContent,/撤销|重做/);
    key(host,'z',{ctrlKey:true});
    const input=nodes[1].querySelector('[data-review-field=firstResponsible]');
    for(const value of ['王','王宁']){input.value=value;input.dispatchEvent(new p.w.Event('input',{bubbles:true}));}
    assert.ok(key(host,'y',{metaKey:true}));
    await p.w.QcInspectionSheet.flush();
    assert.deepEqual(names(),['林青','王宁','']);
    key(input,'z',{ctrlKey:true});
    await p.w.QcInspectionSheet.flush();
    assert.deepEqual(names(),['林青','陈明','']);
    key(input,'y',{ctrlKey:true});
    await p.w.QcInspectionSheet.flush();
    assert.deepEqual(names(),['林青','王宁','']);
    assert.ok(key(p.d.querySelector('[data-rfilter=search]'),'z',{ctrlKey:true}));
    assert.equal(p.w.QcInspectionSheet.model.checked.size,0);
  }finally{p.dom.window.close();}
});

test('fill starts on an unselected cell, ignores a stationary grid click, and restores each remark',async()=>{
 const p=await page();
 try{
  for(const [i,row] of p.rows.entries())row.remark=['首行备注','另一条备注',''][i];
  await p.w.QcInspectionSheet.loadReview('pending');
  const host=p.d.getElementById('reviewTableWrap'),nodes=[...host.querySelectorAll('[data-entry]')];
  nodes.forEach((node,i)=>node.getBoundingClientRect=()=>({bottom:164+i*64}));
  const source=nodes[0].querySelector('[data-fill-name=remark]');
  assert.equal(source.parentElement.tagName,'TD');
  assert.equal(source.closest('tr').getAttribute('aria-selected'),'false');
   for(const key of ['firstResponsible','secondResponsible','remark','otherRemark','inspectionProblem','analysisReason','improvement']){
   assert.ok(nodes[0].querySelector('[data-fill-name="'+key+'"]'),key);
  }
  for(const key of ['result','sampleQuantity','reportStatus'])assert.equal(host.querySelector('[data-fill-name="'+key+'"]'),null);
  pointer(p,source,'pointerdown',165);pointer(p,host,'pointerup',165);
  assert.equal(p.calls.filter(call=>call.url.endsWith('/save')).length,0);
  pointer(p,source,'pointerdown',165);pointer(p,host,'pointerup',270);
  await p.w.QcInspectionSheet.flush();
  assert.deepEqual(p.rows.map(row=>row.remark),Array(3).fill('首行备注'));
  const shortcut=(key,mods)=>host.dispatchEvent(new p.w.KeyboardEvent('keydown',{key,bubbles:true,cancelable:true,...mods}));
  shortcut('z',{metaKey:true});await p.w.QcInspectionSheet.flush();
  assert.deepEqual(p.rows.map(row=>row.remark),['首行备注','另一条备注','']);
  assert.equal(nodes[1].querySelector('[data-column=remark] button').textContent,'另一条备注');
  shortcut('y',{metaKey:true});await p.w.QcInspectionSheet.flush();
  assert.deepEqual(p.rows.map(row=>row.remark),Array(3).fill('首行备注'));
  const select=nodes[0].querySelector('[data-result]');
  select.value='FAIL';select.dispatchEvent(new p.w.Event('change'));await p.w.QcInspectionSheet.flush();
  shortcut('z',{ctrlKey:true});await p.w.QcInspectionSheet.flush();assert.equal(p.rows[0].result,'PASS');
  shortcut('Z',{ctrlKey:true,shiftKey:true});await p.w.QcInspectionSheet.flush();assert.equal(p.rows[0].result,'FAIL');
 }finally{p.dom.window.close();}
});

test('detail edits support local shortcuts and a saved detail change is one sheet history step',async()=>{
 const p=await page();
 try{
  p.rows[0].inspectionExecution={defects:[{desc:'旧描述',qty:'1',remark:'',level:''}]};
  await p.w.QcInspectionSheet.loadReview('pending');
  p.d.querySelector('[data-detail=defects]').click();
  const field=()=>p.d.querySelector('[data-detail-key=desc]');
  const shortcut=(target,key,mods)=>target.dispatchEvent(new p.w.KeyboardEvent('keydown',{key,bubbles:true,cancelable:true,...mods}));
  field().value='新描述';field().dispatchEvent(new p.w.Event('input'));
  shortcut(field(),'z',{metaKey:true});assert.equal(field().value,'旧描述');
  shortcut(field(),'y',{metaKey:true});assert.equal(field().value,'新描述');
  p.d.querySelector('[data-detail-save]').click();await tick();await tick();
  assert.equal(p.rows[0].inspectionExecution.defects[0].desc,'新描述');
  const host=p.d.getElementById('reviewTableWrap');
  shortcut(host,'z',{ctrlKey:true});await p.w.QcInspectionSheet.flush();
  assert.equal(p.rows[0].inspectionExecution.defects[0].desc,'旧描述');
  shortcut(host,'y',{ctrlKey:true});await p.w.QcInspectionSheet.flush();
  assert.equal(p.rows[0].inspectionExecution.defects[0].desc,'新描述');
 }finally{p.dom.window.close();}
});

test('institution fill and history preserve identities for listed and historical names',async()=>{
 const p=await page();
 try{
  p.rows[0].inspectionMethod=p.rows[1].inspectionMethod='external';
  p.rows[0].inspectionExecution={institution:'机构甲',institutionId:'listed'};
  p.rows[1].inspectionExecution={institution:'机构乙',institutionId:''};
  const fetch=p.w.fetch;
  p.w.fetch=(url,opts)=>url.endsWith('/options')?Promise.resolve({ok:true,json:async()=>({institutions:[{id:'listed',name:'机构甲'}],inspectors:[]})}):fetch(url,opts);
  await p.w.QcInspectionSheet.loadReview('pending');
  const host=p.d.getElementById('reviewTableWrap'),nodes=[...host.querySelectorAll('[data-entry]')];
  nodes.forEach((n,i)=>n.getBoundingClientRect=()=>({bottom:164+i*64}));
  const from=host.querySelector('[data-entry=a] [data-fill-name=institution]');
  pointer(p,from,'pointerdown',228);pointer(p,host,'pointerup',260);
  await p.w.QcInspectionSheet.flush();
  const selected=host.querySelector('[data-entry=b] [data-person-field=institution]');
  assert.equal(selected.value,'listed');assert.equal(p.rows[1].inspectionExecution.institution,'机构甲');
  host.dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'z',metaKey:true,bubbles:true}));
  await p.w.QcInspectionSheet.flush();
  assert.equal(selected.value,'__history__');assert.equal(p.rows[1].inspectionExecution.institution,'机构乙');
  assert.equal(p.rows[1].inspectionExecution.institutionId,'');assert.equal(p.rows[2].inspectionExecution,undefined);
 }finally{p.dom.window.close();}
});
