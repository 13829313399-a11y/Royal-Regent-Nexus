'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const project=process.env.QC_TEST_PROJECT||path.resolve(__dirname,'../..');
const {JSDOM}=require(path.join(project,'node_modules/jsdom'));
const sourceRoot=process.env.QC_TEST_SOURCE||project;
const html=fs.readFileSync(path.join(sourceRoot,'services/qc-department/index.html'),'utf8');
const script=fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-inspection-sheet.js'),'utf8');
const columns=['date','customer','poNo','country','productNo','productName','quantity','unitsPerCarton','cartonCount','production','agency','customerPo','completion','result','remark','photos','improvement','submit'].map((key,index)=>({key,label:['日期','客户','PO#','出口国','货号','产品名称','数量','装箱','箱数','生产','机构','客PO#','完成情况','验货结果','备注','照片','改进措施','提交'][index]}));
const copy=x=>JSON.parse(JSON.stringify(x)),tick=()=>new Promise(resolve=>setTimeout(resolve,5));
const choose=(p,id,value)=>{const select=p.d.getElementById(id);select.value=value;select.dispatchEvent(new p.w.Event('change'));};
const visibleIds=p=>[...p.d.querySelectorAll('[data-entry]')].map(r=>r.dataset.entry);
const optionValues=(p,id)=>[...p.d.getElementById(id).options].map(o=>o.value);
const customerKey=(code,name)=>JSON.stringify([code,name]);
async function page(){
 const dom=new JSDOM(html,{runScripts:'outside-only',url:'http://localhost/api/qc-department/huaxing/u-test/'}),w=dom.window,calls=[];
 let rows=['a','b','c'].map((id,i)=>({id,sourceKey:'source:'+id,customer:'客户中文',poNo:'0000'+i,productNo:'0001',productName:'同款产品',result:'',remark:'',photos:[],revision:0,dateFrom:'2026-10-29',dateTo:'2026-10-29',updatedAt:'',quantity:10}));
 let fail=false,delay=0,active=0,maxActive=0,loseAnnotationResponse=false;
 w.requestAnimationFrame=fn=>w.setTimeout(fn,16);w.cancelAnimationFrame=id=>w.clearTimeout(id);
 w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'));};
 w.__QC_NEXUS={exportAllowed:true,workflow:{edit:true}};w.confirm=()=>true;w.showToast=(msg)=>calls.push({toast:msg});
 w.HTMLAnchorElement.prototype.click=function() {calls.push({download:this.href});};
 w.URL.createObjectURL=()=> 'blob:test';w.URL.revokeObjectURL=()=>{};
 w.fetch=async(url,options={})=>{
  const body=options.body?JSON.parse(options.body):null;calls.push({url,body});
  if(url.endsWith('/options'))return {ok:true,json:async()=>({inspectors:[{id:'qc-test',name:'测试检验员'}],institutions:[]})};
  if(url.endsWith('/entries'))return {ok:true,json:async()=>({items:copy(rows),columns})};
  if(url.endsWith('/photo-info')){
   const row=rows.find(r=>r.id===url.split('/').at(-2));
   return {ok:true,json:async()=>({items:row.photos.map(photo=>({...photo,originalAvailable:true}))})};
  }
  if(fail)return {ok:false,status:503,json:async()=>({detail:'网络断开，未保存'})};
  if(url.endsWith('/photo-annotations')){
   const row=rows.find(r=>r.id===url.split('/').at(-2)),photo=row.photos.find(p=>p.id===body.photoId);
   if(delay)await new Promise(resolve=>setTimeout(resolve,delay));
   if(JSON.stringify(photo.annotations||[])===JSON.stringify(body.annotations)){
    return {ok:true,json:async()=>({entry:copy(row),photo:copy(photo)})};
   }
   assert.equal(body.annotationVersion,photo.annotationVersion||0);
   Object.assign(photo,{annotations:body.annotations,annotationVersion:body.annotationVersion+1});
   row.revision++;
   if(loseAnnotationResponse){loseAnnotationResponse=false;return {ok:false,status:503,json:async()=>({detail:'未收到保存确认'})};}
   return {ok:true,json:async()=>({entry:copy(row),photo:copy(photo)})};
  }
  if(url.endsWith('/photos')&&body.name==='corrupt.jpg')return {ok:false,status:422,json:async()=>({detail:'图片损坏或格式不支持'})};
  const id=url.split('/').at(-2),row=rows.find(r=>r.id===id);
  assert.ok(row,'stable entry identity');active++;maxActive=Math.max(maxActive,active);
  if(delay)await new Promise(resolve=>setTimeout(resolve,delay));
  assert.equal(body.revision,row.revision,'serialized requests use latest revision');
  if(url.endsWith('/save')){Object.assign(row,{result:body.result,remark:body.remark,...(Object.hasOwn(body,'improvement')?{improvement:body.improvement}:{}),inspectionProblem:body.inspectionProblem});if(body.inspectionExecution){row.inspectionExecution={...row.inspectionExecution,...body.inspectionExecution};row.actualDate=row.inspectionExecution.actualDate;if(body.inspectionExecution.inspectorId==='qc-test')row.inspectionExecution.inspector='测试检验员';}}
  if(url.endsWith('/photos'))row.photos.push({id:'photo-'+row.photos.length,name:body.name});
  if(url.endsWith('/remove-photo'))row.photos=row.photos.filter(p=>p.id!==body.photoId);
  row.revision++;active--;
  return {ok:true,json:async()=>url.endsWith('/photos')?{...copy(row),uploadedPhotoId:row.photos.at(-1).id}:copy(row)};
 };
 const schedule={};require('node:vm').runInNewContext(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-schedule.js'),'utf8'),schedule);w.QcSchedule=schedule.QcSchedule;
 w.eval(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-inspection-audit.js'),'utf8'));w.eval(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-photo-paste.js'),'utf8'));w.eval(script);await tick();if(!w.QcInspectionSheet.model.loaded)await w.QcInspectionSheet.load();
 return {dom,w,d:w.document,calls,get rows(){return rows;},set fail(value){fail=value;},set delay(value){delay=value;},loseAnnotationResponse(){loseAnnotationResponse=true;},get maxActive(){return maxActive;}};
}
test('desktop opens the acknowledged first single or camera upload, but not a multi-file batch',async()=>{
  const p=await page();try{
    const {w,d}=p,opened=[];
    d.getElementById('page-records').classList.add('active');
    w.QcPhotoAnnotation={open:({entryId,photos,currentIndex})=>opened.push([entryId,photos[currentIndex].name])};
    const upload=async(selector,names)=>{
      const control=d.querySelector(selector);
      Object.defineProperty(control,'files',{configurable:true,value:names.map(name=>new w.File(['photo'],name,{type:'image/png'}))});
      await w.QcInspectionSheet.upload(control.dataset.files||control.dataset.camera,control);
      await tick();
    };
    await upload('[data-files=a]',['first.png']);
    await upload('[data-files=a]',['second.png']);
    await upload('[data-files=b]',['batch-a.png','batch-b.png']);
    await upload('[data-camera=a]',['camera.png']);
    assert.deepEqual(opened,[['a','first.png'],['a','camera.png']]);
  }finally{p.dom.window.close();}
});
test('18 business display columns without actual date or completion, inline four-result controls, reused remarks, real camera/file inputs and no drawer',async()=>{
 const p=await page();try{
  assert.equal(p.d.querySelectorAll('.qis-table thead th').length,18);
  assert.deepEqual([...p.d.querySelector('[data-result]').options].map(x=>x.value),['','PASS','FAIL','PENDING','LG']);
  assert.equal(p.d.querySelector('[data-result] option[value=""]').disabled,false);
  assert.equal(p.d.querySelector('[data-result]').value,'');assert.equal(p.d.querySelectorAll('[data-remark]').length,3);
  assert.equal(p.d.querySelector('[data-camera]').getAttribute('capture'),'environment');assert.ok(p.d.querySelector('[data-files]').multiple);
  assert.equal(p.d.querySelector('.qwf-dialog'),null);assert.ok(p.d.getElementById('page-review'));
 }finally{p.dom.window.close();}
});
test('the desktop timer polls without touching an unchanged table, scroll or controls',async()=>{
 const p=await page();
 try{
  p.d.getElementById('page-records').classList.add('active');Object.defineProperty(p.d,'hidden',{value:false});
  const sheet=p.w.QcInspectionSheet,host=p.d.getElementById('recordsTableWrap'),table=host.firstElementChild;
  const row=host.querySelector('[data-entry="a"]');
  const search=p.d.getElementById('searchInput');search.focus();host.scrollTop=42;host.scrollLeft=80;
  const changes=[];const mutations=new p.w.MutationObserver(records=>changes.push(...records));mutations.observe(host,{childList:true,subtree:true});
  let poll;p.w.setInterval=(fn,ms)=>{assert.equal(ms,10000);poll=fn;};
  p.w.eval(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-mobile-entry.js'),'utf8'));
  const reads=()=>p.calls.filter(c=>c.url?.endsWith('/entries')).length,initial=reads();
  poll();poll();await tick();
  assert.equal(reads(),initial+1);
  assert.equal(sheet.model.loading,false);
  assert.equal(host.firstElementChild,table);assert.equal(row,host.querySelector('[data-entry="a"]'));
  assert.equal(host.scrollTop,42);assert.equal(host.scrollLeft,80);assert.equal(p.d.activeElement,search);
  assert.deepEqual(changes,[]);
 }finally{p.dom.window.close();}
});
test('a background change patches only affected desktop rows, respecting filter and sort',async()=>{
 const p=await page();try{
  p.d.getElementById('page-records').classList.add('active');Object.defineProperty(p.d,'hidden',{value:false});
  const sheet=p.w.QcInspectionSheet,host=p.d.getElementById('recordsTableWrap');
  const find=id=>host.querySelector('[data-entry="'+id+'"]');
  host.querySelector('.qis-date-sort').click();p.d.activeElement.blur();
  choose(p,'qisTaskCustomer',customerKey('','客户中文'));
  const table=host.querySelector('table'),a=find('a'),b=find('b');
  host.scrollLeft=50;host.scrollTop=20;
  Object.assign(p.rows[1],{result:'FAIL',remark:'手机同步',revision:1,dateFrom:'2026-11-03',dateTo:'2026-11-03'});
  p.rows.splice(2,1);p.rows.push({...p.rows[0],id:'d',customer:'其他客户'});
  await sheet.refreshRecords();
  assert.deepEqual(visibleIds(p),['b','a']);
  assert.equal(host.querySelector('table'),table);assert.equal(find('a'),a);assert.notEqual(find('b'),b);
  assert.equal(find('b').querySelector('[data-result]').value,'FAIL');assert.equal(find('b').querySelector('[data-remark]').value,'手机同步');
  assert.equal(p.d.getElementById('qisTaskCustomer').value,customerKey('','客户中文'));
  assert.equal(host.scrollLeft,50);assert.equal(host.scrollTop,20);
 }finally{p.dom.window.close();}
});
test('slow or failed desktop polls cannot interrupt editing or overwrite a newer manual read',async()=>{
 const p=await page();try{
  const doc=p.d,s=p.w.QcInspectionSheet,fetch=p.w.fetch;
  doc.getElementById('page-records').classList.add('active');Object.defineProperty(doc,'hidden',{value:false});
  const editor=doc.querySelector('[data-remark="a"]'),response=remark=>({ok:true,json:async()=>({items:copy(p.rows).map(r=>r.id==='a'?{...r,remark}:r),columns})});
  let finish;
  const delayPoll=()=>{p.w.fetch=(url,opts)=>url.endsWith('/entries')?new Promise(resolve=>{finish=resolve;}):fetch(url,opts);return s.refreshRecords();};
  const first=delayPoll();
  editor.focus();editor.value='现场正在输入';editor.dispatchEvent(new p.w.Event('input'));
  finish(response('背景旧内容'));await first;
  assert.equal(doc.activeElement,editor);assert.equal(editor.value,'现场正在输入');
  p.w.fetch=fetch;editor.blur();await s.flush();
  const second=delayPoll();p.w.fetch=fetch;p.rows[0].remark='手动读取新内容';
  await s.load();finish(response('过时响应'));await second;
  const latest=doc.querySelector('[data-remark="a"]');
  assert.equal(latest.value,'手动读取新内容');
  p.w.fetch=(url,opts)=>url.endsWith('/entries')?Promise.resolve({ok:false,status:503,json:async()=>({})}):fetch(url,opts);
  await s.refreshRecords();
  assert.equal(doc.querySelector('[data-remark="a"]'),latest);
  assert.equal(doc.querySelector('#recordsTableWrap [role="alert"]'),null);
 }finally{p.dom.window.close();}
});
test('workbench opens the fitted photo overlay and loads metadata only when clicked',async()=>{
 const p=await page();
 try{
  p.rows[0].photos=[{id:'p1',name:'手机照片.JPG'},{id:'p2',name:'现场照片.JPG'}];
  const frames=[];
  p.w.requestAnimationFrame=fn=>frames.push(fn);
  p.w.cancelAnimationFrame=()=>{};
  p.w.eval(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-photo-shapes.js'),'utf8'));
  p.w.eval(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-photo-annotation.js'),'utf8'));
  await p.w.QcInspectionSheet.load();
  assert.equal(p.calls.filter(c=>c.url?.endsWith('/photo-info')).length,0);
  const preview=p.d.querySelector('[data-view-photo="p1"]');
  assert.ok(preview.querySelector('img').src.endsWith('/entries/a/photos/p1'));
  assert.match(p.d.querySelector('[data-files]').accept,/image\/avif/);
  await preview.onclick(new p.w.MouseEvent('click',{cancelable:true}));
  assert.equal(p.calls.at(-1).url,'api/inspection-sheet/entries/a/photo-info');
  const overlay=p.d.querySelector('#qis-photo-viewer[open]');
  const actions=overlay.querySelector('.qis-photo-viewer-actions');
  const image=overlay.querySelector('img');
  const viewport=overlay.querySelector('.qsum-lightbox-viewport');
  Object.defineProperties(image,{naturalWidth:{value:1200},naturalHeight:{value:1600}});
  Object.defineProperties(viewport,{clientWidth:{value:400},clientHeight:{value:640}});
  image.onload();
  frames.shift()();
  const scale=Number(image.style.transform.match(/scale\(([^)]+)\)/)?.[1]);
  assert.equal(scale,(400-32)/1200);
  assert.ok(image.src.endsWith('/entries/a/photos/p1'));
  assert.equal(overlay.querySelector('[data-photo-close]'),null);
  assert.equal(actions.querySelector('[data-photo-plus],[data-photo-minus]'),null);
  actions.querySelector('[data-photo-next]').click();
  assert.ok(image.src.endsWith('/entries/a/photos/p2'));
  actions.querySelector('[data-photo-original]').click();
  assert.ok(image.src.endsWith('/photos/p2?variant=original-display'));
  assert.ok(actions.querySelector('[data-photo-download]').href.endsWith('/photos/p2?variant=original'));
  image.onerror();
  assert.equal(actions.querySelector('[data-photo-retry]').hidden,false);
  actions.querySelector('[data-photo-retry]').click();
  assert.equal(actions.querySelector('[data-photo-retry]').hidden,true);
  const shade=viewport.querySelector('.qsum-lightbox-canvas');
  shade.dispatchEvent(new p.w.MouseEvent('pointerdown',{bubbles:true,button:0}));
  shade.click();
  assert.equal(overlay.isConnected,false);
  assert.equal(p.d.activeElement,preview);

  p.w.QcPhotoAnnotation.open({entryId:'a',photos:[{id:'p1',name:'手机照片.JPG'}],trigger:preview});
  const single=p.d.querySelector('#qis-photo-viewer[open]');
  const singleActions=single.querySelector('.qis-photo-viewer-actions');
  assert.equal(singleActions.hidden,true);
  single.querySelector('img').onerror();
  assert.equal(singleActions.hidden,false);
  single.querySelector('[data-photo-retry]').click();
  assert.equal(singleActions.hidden,true);
  single.dispatchEvent(new p.w.Event('cancel',{cancelable:true}));
  assert.equal(single.isConnected,false);
 }finally{p.dom.window.close();}
});
test('workbench marks follow the image and autosave drawing, undo and redo without stale acknowledgements',async()=>{
 const p=await page();
 try{
  p.rows[0].photos=[{id:'p1',name:'第一张'},{id:'p2',name:'第二张'}];
  const frames=[];
  p.w.requestAnimationFrame=fn=>frames.push(fn);
  p.w.cancelAnimationFrame=()=>{};
  p.w.eval(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-photo-shapes.js'),'utf8'));
  p.w.eval(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-photo-annotation.js'),'utf8'));
  await p.w.QcInspectionSheet.load();
  const thumbnail=p.d.querySelector('[data-view-photo="p1"]');
  const open=()=>thumbnail.onclick(new p.w.MouseEvent('click',{cancelable:true}));
  await open();
  let overlay=p.d.querySelector('#qis-photo-viewer');
  const load=()=>{
   const img=overlay.querySelector('img'),viewport=overlay.querySelector('.qsum-lightbox-viewport');
   if(!img.naturalWidth)Object.defineProperties(img,{naturalWidth:{value:1200},naturalHeight:{value:800}});
   if(!viewport.clientWidth)Object.defineProperties(viewport,{clientWidth:{value:400},clientHeight:{value:640}});
   img.getBoundingClientRect=()=>({left:20,top:140,width:360,height:240});
   img.onload();
   frames.splice(0).forEach(frame=>frame());
   return img;
  };
  let image=load(),layer=overlay.querySelector('.qsum-photo-annotations');
  const pointer=(type,x,y)=>{
   const event=new p.w.MouseEvent(type,{bubbles:true,cancelable:true,clientX:x,clientY:y});
   Object.defineProperty(event,'pointerId',{value:1});
   image.dispatchEvent(event);
  };
  const draw=(tool,end)=>{
   overlay.querySelector('[data-mark-tool="'+tool+'"]').click();
   pointer('pointerdown',56,164);pointer('pointermove',200,260);pointer(end,200,260);
  };
  const posts=()=>p.calls.filter(call=>call.url?.endsWith('/photo-annotations')).map(call=>call.body);
  const undo=overlay.querySelector('[data-mark-undo]'),redo=overlay.querySelector('[data-mark-redo]');
  assert.equal(overlay.querySelector('[data-mark-save]'),null);
  assert.equal(undo.disabled,true);assert.equal(redo.disabled,true);
  p.delay=30;
  draw('arrow','pointerup');
  draw('circle','pointercancel');
  assert.equal(layer.querySelectorAll('path').length,1);
  assert.equal(layer.querySelector('ellipse'),null);
  draw('circle','pointerup');
  assert.ok(layer.querySelector('ellipse'));
  undo.click();assert.equal(layer.querySelector('ellipse'),null);
  redo.click();assert.ok(layer.querySelector('ellipse'));
  assert.equal(posts().length,1);
  const viewport=overlay.querySelector('.qsum-lightbox-viewport');
  const initialTransform=image.style.transform;
  viewport.dispatchEvent(new p.w.WheelEvent('wheel',{deltaY:-80,cancelable:true}));
  frames.splice(0).forEach(frame=>frame());
  assert.notEqual(image.style.transform,initialTransform);
  assert.equal(layer.style.transform,image.style.transform);
  assert.equal(p.rows[0].photos[0].annotations,undefined);
  const arrow={type:'arrow',x1:.1,y1:.1,x2:.5,y2:.5},circle={...arrow,type:'circle'};
  overlay.click();
  assert.equal(overlay.open,true);
  await new Promise(resolve=>setTimeout(resolve,100));
  assert.equal(overlay.isConnected,false);
  assert.deepEqual(posts().map(body=>[body.annotationVersion,body.annotations]),[[0,[arrow]],[1,[arrow,circle]]]);
  assert.deepEqual(p.rows[0].photos[0].annotations,[arrow,circle]);
  assert.equal(p.w.QcInspectionSheet.model.items[0].revision,2);
  assert.equal(p.d.activeElement,thumbnail);

  await open();overlay=p.d.querySelector('#qis-photo-viewer');image=load();
  overlay.querySelector('[data-photo-next]').click();load();
  assert.equal(overlay.querySelector('.qsum-photo-annotations').children.length,0);
  overlay.click();
  p.w.__QC_NEXUS.workflow.edit=false;
  await open();overlay=p.d.querySelector('#qis-photo-viewer');image=load();
  assert.equal(overlay.querySelector('[data-mark-undo], [data-mark-redo]'),null);
  assert.equal(overlay.querySelector('.qsum-photo-annotations').children.length,2);
  assert.ok(image.src.endsWith('/p1'));
 }finally{p.dom.window.close();}
});
test('review replays an unacknowledged undo before autosaving a redo',async()=>{
 const p=await page();
 try{
  const arrow={type:'arrow',x1:.1,y1:.1,x2:.5,y2:.5};
  Object.assign(p.rows[0],{reviewState:'pending',submittedAt:'2026-10-29T09:00:00Z',photos:[{id:'p1',name:'审核照片',annotations:[arrow],annotationVersion:1}]});
  p.w.eval(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-schedule.js'),'utf8'));
  p.w.eval(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-photo-shapes.js'),'utf8'));
  p.w.eval(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-photo-annotation.js'),'utf8'));
  await p.w.QcInspectionSheet.load('review','pending');
  const thumb=p.d.querySelector('#page-review [data-view-photo="p1"]');
  await thumb.onclick(new p.w.MouseEvent('click',{cancelable:true}));
  const overlay=p.d.querySelector('#qis-photo-viewer'),image=overlay.querySelector('img');
  Object.defineProperties(image,{naturalWidth:{value:1200},naturalHeight:{value:800}});
  image.onload();
  const undo=overlay.querySelector('[data-mark-undo]'),redo=overlay.querySelector('[data-mark-redo]');
  p.loseAnnotationResponse();undo.click();
  await tick();
  const feedback=overlay.querySelector('.qis-photo-markup-feedback');
  assert.match(feedback.textContent,/未收到保存确认/);
  assert.equal(feedback.querySelector('[data-mark-retry]').hidden,false);
  p.w.confirm=()=>false;
  overlay.click();assert.equal(overlay.open,true);
  assert.deepEqual(p.rows[0].photos[0].annotations,[]);
  redo.click();await tick();
  assert.deepEqual(p.rows[0].photos[0].annotations,[arrow]);
  assert.equal(feedback.hidden,true);
  const posts=p.calls.filter(call=>call.url?.endsWith('/photo-annotations'));
  assert.deepEqual(posts.map(call=>call.url),Array(3).fill('api/inspection-sheet/review/entries/a/photo-annotations'));
  assert.deepEqual(posts.map(({body})=>[body.annotationVersion,body.annotations]),[[1,[]],[1,[]],[2,[arrow]]]);
  assert.equal(p.rows[0].photos[0].annotationVersion,3);
 }finally{p.dom.window.close();}
});
test('LAN HTTP camera and album attach without randomUUID, retain secure keys on retry, and show feedback beside photos',async()=>{
 const p=await page();try{
  Object.defineProperty(p.w.crypto,'randomUUID',{value:undefined,configurable:true});
  const camera=p.d.querySelector('[data-camera="a"]'),album=p.d.querySelector('[data-files="b"]');
  Object.defineProperty(camera,'files',{value:[new p.w.File(['camera'],'现场拍照.jpg',{type:'image/jpeg'})]});
  await camera.onchange();
  assert.equal(p.rows[0].photos.length,1,'camera selection uploads on an HTTP LAN origin');
  assert.ok(p.d.querySelector('[data-photo-list="a"] img'));
  assert.match(p.d.querySelector('[data-photo-status="a"]').textContent,/1 张/);
  Object.defineProperty(album,'files',{value:[new p.w.File(['album'],'相册照片.jpg',{type:'image/jpeg'})]});
  p.fail=true;await album.onchange();
  assert.match(p.d.querySelector('[data-photo-status="b"]').textContent,/网络断开/);
  const retry=p.d.querySelector('[data-photo-retry="b"]');assert.equal(retry.hidden,false);
  const sent=p.calls.filter(c=>c.url?.endsWith('/photos'));
  const firstKey=sent[0].body.requestKey,failedKey=sent[1].body.requestKey;
  assert.match(firstKey,/^[a-f0-9-]{16,64}$/);assert.match(failedKey,/^[a-f0-9-]{16,64}$/);assert.notEqual(firstKey,failedKey);
  p.fail=false;retry.click();await tick();await p.w.QcInspectionSheet.flush();
  assert.equal(p.rows[1].photos.length,1);assert.equal(p.calls.filter(c=>c.url?.endsWith('/photos')).at(-1).body.requestKey,failedKey);
  assert.equal(retry.hidden,true);assert.equal(camera.disabled,false);assert.equal(album.disabled,false);
 }finally{p.w.close();}
});
test('task dates deduplicate full years and use valid planned start only, never actual dates or range expansion',async()=>{
 const p=await page();try{
  const base=copy(p.rows[0]);p.rows.splice(0,p.rows.length,...[
   ['a','2026-11-04','2026-11-04'],['b','2026-11-04','2026-11-04'],['c','2027-11-04','2027-11-04'],['d','2026-11-05','2026-11-07'],['e','',''],['f','2026-02-29','2026-03-01'],['g','2028-02-29','2028-02-29']
  ].map(([id,dateFrom,dateTo])=>({...base,id,dateFrom,dateTo,actualDate:'2029-01-01',inspectionExecution:{actualDate:'2029-01-01'}})));
  await p.w.QcInspectionSheet.load();assert.equal(p.d.getElementById('qisTaskDate').value,'');
  assert.deepEqual(optionValues(p,'qisTaskDate'),['','2026-11-04','2026-11-05','2027-11-04','2028-02-29']);
  assert.deepEqual([...p.d.getElementById('qisTaskDate').options].slice(1).map(o=>o.textContent),['2026年11月4日','2026年11月5日','2027年11月4日','2028年2月29日']);
  choose(p,'qisTaskDate','2026-11-04');assert.deepEqual(visibleIds(p),['a','b']);
  choose(p,'qisTaskDate','2027-11-04');assert.deepEqual(visibleIds(p),['c']);
  choose(p,'qisTaskDate','2026-11-05');assert.deepEqual(visibleIds(p),['d']);
  choose(p,'qisTaskDate','');assert.equal(visibleIds(p).length,7);assert.ok(visibleIds(p).includes('e')&&visibleIds(p).includes('f'));
  assert.equal(p.calls.filter(c=>c.body).length,0);assert.equal(p.rows[3].dateTo,'2026-11-07');
 }finally{p.dom.window.close();}
});
test('customer identities use current source codes and names, preserving same-name entities without fuzzy merging',async()=>{
 const p=await page();try{
  const base=copy(p.rows[0]);p.rows.splice(0,p.rows.length,...[
   ['a','ZURU','00042'],['b','ZURU','00042'],['c','ZURU','00043'],['d','ZURU',''],['e',' ZURU ',''],['f','Zuru',''],['g','Dickie','D'],['h','', 'X']
  ].map(([id,customer,customerCode])=>({...base,id,customer,sourceRecord:{customerCode},customerCode:'legacy-override',agency:'不应成为客户',sourceId:'order-'+id})));
  await p.w.QcInspectionSheet.load();assert.equal(p.d.getElementById('qisTaskCustomer').value,'');
  assert.equal(optionValues(p,'qisTaskCustomer').length,6);
  for(const [code,ids] of [['00042',['a','b']],['00043',['c']],['',['d','e']]]){choose(p,'qisTaskCustomer',customerKey(code,'ZURU'));assert.deepEqual(visibleIds(p),ids);}
  assert.match(p.d.getElementById('qisTaskCustomer').textContent,/客户编码：00042/);assert.match(p.d.getElementById('qisTaskCustomer').textContent,/未提供客户编码/);
  assert.doesNotMatch(p.d.getElementById('qisTaskCustomer').textContent,/legacy-override|不应成为客户|order-/);
  p.rows.splice(0,p.rows.length,{...base,id:'other-factory',customer:'独立厂区客户',sourceRecord:{customerCode:'002'}});
  await p.w.QcInspectionSheet.load();assert.deepEqual(optionValues(p,'qisTaskCustomer'),['',customerKey('002','独立厂区客户')]);assert.equal(p.d.getElementById('qisTaskCustomer').value,'');
  assert.ok(p.calls.some(c=>c.toast?.includes('全部客户')));assert.equal(p.calls.filter(c=>c.body).length,0);
 }finally{p.dom.window.close();}
});
test('date, customer and search filters keep stable options, matching rows and empty state',async()=>{
 const p=await page();try{
  Object.assign(p.rows[0],{dateFrom:'2026-11-05',dateTo:'2026-11-07',customer:'ZURU',sourceRecord:{customerCode:'01'},result:'PASS'});
  Object.assign(p.rows[1],{dateFrom:'2026-11-05',dateTo:'2026-11-05',customer:'Dickie',result:'FAIL'});
  Object.assign(p.rows[2],{dateFrom:'2026-11-04',dateTo:'2026-11-04',customer:'ZURU',sourceRecord:{customerCode:'01'},result:'PASS'});
  await p.w.QcInspectionSheet.load();const dates=optionValues(p,'qisTaskDate'),customers=optionValues(p,'qisTaskCustomer');
  choose(p,'qisTaskDate','2026-11-05');choose(p,'qisTaskCustomer',customerKey('01','ZURU'));
  const search=p.d.getElementById('searchInput');search.value='00000';p.w.QcInspectionSheet.render();assert.deepEqual(visibleIds(p),['a']);
  assert.equal(p.d.querySelectorAll('[data-entry]').length,1);
  assert.deepEqual(optionValues(p,'qisTaskDate'),dates);assert.deepEqual(optionValues(p,'qisTaskCustomer'),customers);
  search.value='不存在';p.w.QcInspectionSheet.render();assert.deepEqual(visibleIds(p),[]);assert.match(p.d.getElementById('recordsTableWrap').textContent,/没有|暂无/);
  search.value='';p.w.QcInspectionSheet.render();assert.deepEqual(visibleIds(p),['a']);assert.equal(p.d.getElementById('qisTaskDate').value,'2026-11-05');assert.equal(p.d.getElementById('qisTaskCustomer').value,customerKey('01','ZURU'));
  assert.equal(p.calls.filter(c=>c.body).length,0);
 }finally{p.dom.window.close();}
});
test('refresh adds task choices, retains valid choices, and resets removed choices with notice',async()=>{
 const p=await page();try{
  choose(p,'qisTaskDate','2026-10-29');choose(p,'qisTaskCustomer',customerKey('','客户中文'));
  p.rows.push({...copy(p.rows[0]),id:'new',dateFrom:'2026-11-07',dateTo:'2026-11-07',customer:'新增客户'});
  await p.w.QcInspectionSheet.load();assert.deepEqual(optionValues(p,'qisTaskDate'),['','2026-10-29','2026-11-07']);assert.equal(p.d.getElementById('qisTaskDate').value,'2026-10-29');assert.equal(visibleIds(p).length,3);
  assert.match(p.d.getElementById('qisTaskDate').textContent,/11月7日/);assert.doesNotMatch(p.d.getElementById('qisTaskDate').textContent,/2026年/);
  p.rows.splice(0,3);await p.w.QcInspectionSheet.load();assert.equal(p.d.getElementById('qisTaskDate').value,'');assert.equal(p.d.getElementById('filterDateFrom').value,'');assert.equal(p.d.getElementById('filterDateTo').value,'');assert.equal(p.d.getElementById('qisTaskCustomer').value,'');assert.deepEqual(visibleIds(p),['new']);
  assert.ok(p.calls.some(c=>c.toast?.includes('全部日期、全部客户')));
  p.rows.splice(0);await p.w.QcInspectionSheet.load();assert.deepEqual(optionValues(p,'qisTaskDate'),['']);assert.deepEqual(optionValues(p,'qisTaskCustomer'),['']);
 }finally{p.dom.window.close();}
});
test('date and customer precede search, print stays last, and reset clears task filters and restores date order',async()=>{
 const p=await page();try{
  const input=p.d.getElementById('searchInput'),toolbar=p.d.querySelector('#page-records .records-toolbar-inner');
  assert.equal(input.type,'search');assert.equal(input.getAttribute('oninput'),'filterRecords()');assert.ok(p.d.getElementById('recordsDateFilter').hidden);
  assert.deepEqual([...toolbar.querySelectorAll('select, #searchInput, .records-reset, #qcInspectionPrint')].map(el=>el.id||el.textContent),['qisTaskDate','qisTaskCustomer','searchInput','重置筛选','qcInspectionPrint']);
  choose(p,'qisTaskDate','2026-10-29');choose(p,'qisTaskCustomer',customerKey('','客户中文'));input.value='长PO-0123456789'.repeat(15);p.w.QcInspectionSheet.render();assert.equal(input.value,'长PO-0123456789'.repeat(15));
  const app=fs.readFileSync(path.join(sourceRoot,'services/qc-department/app.js'),'utf8');const start=app.indexOf('function resetRecordsFilters()'),end=app.indexOf('\nfunction ',start+1);p.w.filterRecords=()=>p.w.QcInspectionSheet.render();p.w.closeRecordsDateFilter=()=>{};p.w.syncRecordsDateFilter=()=>{};p.w.eval(app.slice(start,end));p.d.querySelector('.qis-date-sort').click();p.w.resetRecordsFilters();assert.equal(p.w.QcInspectionSheet.model.recordsSort,'date-asc');
  assert.equal(input.value,'');assert.equal(p.d.getElementById('qisTaskDate').value,'');assert.equal(p.d.getElementById('qisTaskCustomer').value,'');assert.equal(p.d.getElementById('filterDateFrom').value,'');assert.equal(visibleIds(p).length,3);
  assert.equal(p.calls.filter(c=>c.body).length,0);
 }finally{p.dom.window.close();}
});
test('moved business inputs preserve result, problem, improvement, photo and remark values through refresh',async()=>{
 const p=await page();try{
  p.rows[0].improvement='重新定位';await p.w.QcInspectionSheet.load();const s=p.w.QcInspectionSheet;s.edit('a','result','FAIL');s.edit('a','inspectionProblem','标签偏移');assert.equal(p.d.querySelector('[data-improvement]'),null);s.edit('a','remark','保留备注');await s.flush();
  const control=p.d.querySelector('[data-files=a]');Object.defineProperty(control,'files',{value:[new p.w.File(['evidence'],'proof.png',{type:'image/png'})]});await s.upload('a',control);await s.load();
  assert.equal(p.rows[0].result,'FAIL');assert.equal(p.rows[0].inspectionProblem,'标签偏移');assert.equal(p.rows[0].improvement,'重新定位');assert.equal(p.rows[0].remark,'保留备注');assert.equal(p.rows[0].photos.length,1);
  assert.deepEqual([...p.d.querySelectorAll('#recordsTableWrap thead th')].map(c=>c.dataset.column),['date','customer','poNo','country','productNo','productName','quantity','unitsPerCarton','cartonCount','production','agency','customerPo','result','inspectionExecution.sampleQuantity','inspectionProblem','remark','photos','inspector']);
  assert.deepEqual(p.rows.slice(1).map(r=>r.photos.length),[0,0]);
 }finally{p.dom.window.close();}
});
test('rapid PASS to FAIL and long bilingual remarks save in order, reload and other rows stay independent',async()=>{
 const p=await page();try{
  p.delay=20;p.w.QcInspectionSheet.edit('a','result','PASS',true);
  p.w.QcInspectionSheet.edit('a','result','FAIL',true);p.w.QcInspectionSheet.edit('a','remark','中文 English 0123 !\n'.repeat(100));
  await p.w.QcInspectionSheet.flush();assert.equal(p.maxActive,1);
  assert.equal(p.rows[0].result,'FAIL');assert.equal(p.rows[1].result,'');
  await p.w.QcInspectionSheet.load();assert.equal(p.d.querySelector('[data-result="a"]').value,'FAIL');
  assert.equal(p.d.querySelector('[data-remark="a"]').value,'中文 English 0123 !\n'.repeat(100));
  assert.equal(p.d.querySelector('[data-save-status="a"]').textContent,'');
  assert.equal(p.d.querySelector('[data-save-status="a"]').closest('.qis-save-feedback').hidden,true);
  assert.equal(p.d.querySelector('[data-review-status="a"]').textContent,'');
 }finally{p.dom.window.close();}
});
test('failed saves keep draft through filtering, block reload and can retry without loss',async()=>{
 const p=await page();try{
  p.fail=true;p.w.QcInspectionSheet.edit('a','remark','不能丢失的现场备注',true);await tick();
  assert.match(p.d.querySelector('[data-save-status="a"]').textContent,/保存失败/);
  await p.w.QcInspectionSheet.load();assert.equal(p.w.QcInspectionSheet.model.drafts.get('a').remark,'不能丢失的现场备注');
  p.d.getElementById('searchInput').value='00001';p.w.QcInspectionSheet.render();assert.equal(p.d.querySelectorAll('[data-entry]').length,1);
  p.d.getElementById('searchInput').value='';p.w.QcInspectionSheet.render();assert.equal(p.d.querySelector('[data-remark="a"]').value,'不能丢失的现场备注');
  p.fail=false;await p.w.QcInspectionSheet.retry('a');assert.equal(p.rows[0].remark,'不能丢失的现场备注');
 }finally{p.dom.window.close();}
});
test('photo upload failure is visible, retry persists multiple photos on the same task, and remove',async()=>{
 const p=await page();try{
  const control=p.d.querySelector('[data-files="b"]');
  Object.defineProperty(control,'files',{value:[new p.w.File(['image1'],'照片一.png',{type:'image/png'}),new p.w.File(['image2'],'照片二.png',{type:'image/png'})]});
  p.fail=true;await p.w.QcInspectionSheet.upload('b',control);assert.equal(p.rows[1].photos.length,0);
  assert.match(p.d.querySelector('[data-save-status="b"]').textContent,/保存失败/);
  p.fail=false;await p.w.QcInspectionSheet.retry('b');assert.equal(p.rows[1].photos.length,2);assert.equal(p.rows[0].photos.length,0);
  await p.w.QcInspectionSheet.load();assert.equal(p.d.querySelectorAll('[data-photo-list="b"] img').length,2);
  p.w.confirm=()=>false;p.d.querySelector('[data-entry="b"] [data-remove-photo]').click();await tick();assert.equal(p.rows[1].photos.length,2);
  p.w.confirm=()=>true;
  p.d.querySelector('[data-entry="b"] [data-remove-photo]').click();await tick();assert.equal(p.rows[1].photos.length,1);
  await p.w.QcInspectionSheet.flush();
 }finally{p.dom.window.close();}
});
test('mixed oversized photo selection cannot silently upload a subset or report success',async()=>{
 const p=await page();try{
  const control=p.d.querySelector('[data-files="a"]');
  Object.defineProperty(control,'files',{value:[new p.w.File(['ok'],'正常.png'),{name:'过大.jpg',size:11*1024*1024}]});
  await p.w.QcInspectionSheet.upload('a',control);
  assert.equal(p.rows[0].photos.length,0);assert.equal(p.w.QcInspectionSheet.model.drafts.get('a').queue.length,0);
  assert.match(p.d.querySelector('[data-save-status="a"]').textContent,/过大.jpg/);
  assert.equal(p.d.querySelector('[data-retry="a"]').textContent,'清除失败选择');
  await p.w.QcInspectionSheet.retry('a');assert.equal(p.w.QcInspectionSheet.navigationState().dirty,false);
 }finally{p.dom.window.close();}
});
test('discarding a rejected photo preserves saved photos, queued good files and unsaved notes',async()=>{
 const p=await page();try{
  const control=p.d.querySelector('[data-files="b"]');
  Object.defineProperty(control,'files',{configurable:true,value:[new p.w.File(['saved'],'saved.jpg')]});
  await p.w.QcInspectionSheet.upload('b',control);
  Object.defineProperty(control,'files',{value:[new p.w.File(['bad'],'corrupt.jpg'),new p.w.File(['good'],'good.jpg')]});
  await p.w.QcInspectionSheet.upload('b',control);
  assert.match(p.d.querySelector('[data-save-status="b"]').textContent,/corrupt.jpg.*图片损坏/);
  assert.equal(p.d.querySelector('[data-retry="b"]').textContent,'清除失败照片');
  assert.equal(p.rows[1].photos.length,1);
  p.w.QcInspectionSheet.edit('b','remark','失败时保留的备注');
  await p.w.QcInspectionSheet.retry('b');
  assert.deepEqual(p.rows[1].photos.map(photo=>photo.name),['saved.jpg','good.jpg']);
  assert.equal(p.rows[1].remark,'失败时保留的备注');assert.equal(p.rows[0].photos.length,0);
  assert.equal(p.w.QcInspectionSheet.navigationState().dirty,false);
 }finally{p.dom.window.close();}
});
test('unavailable historical photo warning stays visible while text remains editable',async()=>{
 const p=await page();try{
  p.rows[0].photoWarning='来源照片暂不可用；刷新重试';
  p.w.QcInspectionSheet.model.items[0].photoWarning=p.rows[0].photoWarning;p.w.QcInspectionSheet.render();
  assert.match(p.d.querySelector('[data-photo-list="a"]').textContent,/来源照片暂不可用/);
  p.w.QcInspectionSheet.edit('a','remark','仍可录入');await p.w.QcInspectionSheet.flush();
  assert.equal(p.rows[0].remark,'仍可录入');assert.match(p.d.querySelector('[data-photo-list="a"]').textContent,/来源照片暂不可用/);
 }finally{p.dom.window.close();}
});
test('PENDING persists independently through reload',async()=>{
 const p=await page();try{
  const q=p.w.QcInspectionSheet;
  q.edit('a','result','PENDING',true);await q.flush();await q.load();
  assert.equal(p.d.querySelector('[data-result="a"]').value,'PENDING');
 }finally{p.dom.window.close();}
});

test('dates keep their year and a filled result clears the historical blank warning',async()=>{
 const p=await page();try{
  const row=p.w.QcInspectionSheet.model.items[0];
  row.dateFrom='2025-12-30';row.dateTo='2026-01-03';row.historicalResult='COND';row.result='PASS';
  p.w.QcInspectionSheet.model.drafts.delete('a');p.w.QcInspectionSheet.render();
  assert.match(p.d.querySelector('[data-entry="a"] td[data-column="date"]').textContent,/2025-12-30 至 2026-01-03/);
  assert.equal(p.d.querySelector('[data-entry="a"] .qis-error'),null);
  row.dateTo='2025-12-30';row.result='';
  p.w.QcInspectionSheet.model.drafts.delete('a');p.w.QcInspectionSheet.render();
  assert.match(p.d.querySelector('[data-entry="a"] td[data-column="date"]').textContent,/2025年12月30日/);
  assert.match(p.d.querySelector('[data-entry="a"]').textContent,/原历史结论：COND/);
 }finally{p.dom.window.close();}
});
test('date header toggles planned order, preserves customer groups and missing dates last, and review sorting remains independent',async()=>{
 const p=await page();try{
  assert.equal(p.d.getElementById('filterSort'),null);assert.equal(p.w.QcInspectionSheet.model.recordsSort,'date-asc');
  const seed=p.w.QcInspectionSheet.model.items[0];
  const rows=[
   {id:'e',dateFrom:'2026-10-29',customer:'EDU',updatedAt:'6'},
   {id:'b',dateFrom:'2026-10-27',dateTo:'2026-10-29',customer:'Dickie',updatedAt:'5'},
   {id:'c',dateFrom:'2026-10-27',customer:'BUZZBEE',updatedAt:'4'},
   {id:'a',dateFrom:'2026-10-27',customer:'Dickie',updatedAt:'3'},
   {id:'d',dateFrom:'2026-10-28',customer:'EDU',updatedAt:'2'},
   {id:'z',dateFrom:'',customer:'BUZZBEE',updatedAt:'1'}
  ].map(row=>({...seed,...row}));
  p.w.QcInspectionSheet.model.items=rows;
  const ids=()=>Array.from(p.w.QcInspectionSheet.filtered(),r=>r.id);
  assert.deepEqual(ids(),['c','a','b','d','e','z']);
  p.w.QcInspectionSheet.render();
  const header=()=>p.d.querySelector('#recordsTableWrap th[data-column=date]'),button=()=>p.d.querySelector('.qis-date-sort');
  assert.equal(header().getAttribute('aria-sort'),'ascending');assert.match(button().title,/倒序/);
  button().focus();button().click();
  assert.deepEqual(ids(),['e','d','c','a','b','z']);assert.deepEqual(visibleIds(p),ids());
  assert.equal(header().getAttribute('aria-sort'),'descending');assert.match(button().title,/正序/);assert.equal(p.d.activeElement,button());
  button().click();assert.deepEqual(ids(),['c','a','b','d','e','z']);assert.equal(header().getAttribute('aria-sort'),'ascending');
  p.d.getElementById('searchInput').value='不匹配';p.w.QcInspectionSheet.render();button().click();assert.deepEqual(visibleIds(p),[]);
  p.d.getElementById('searchInput').value='';p.w.QcInspectionSheet.render();assert.deepEqual(visibleIds(p),['e','d','c','a','b','z']);
  assert.equal(p.calls.filter(c=>c.body).length,0);
  rows.forEach(r=>r.reviewState='pending');p.w.QcInspectionSheet.model.view='review';
  assert.deepEqual(ids(),['c','a','b','d','e','z']);p.w.QcInspectionSheet.render();assert.equal(p.d.querySelector('#reviewTableWrap .qis-date-sort'),null);
  assert.deepEqual(rows.map(r=>r.id),['e','b','c','a','d','z']);
 }finally{p.dom.window.close();}
});
test('input events debounce independently and stable row selection survives rerender and sort',async()=>{
 const p=await page();try{
  const row=p.d.querySelector('[data-entry="b"]');row.click();assert.equal(p.d.querySelectorAll('.qis-selected').length,1);assert.equal(row.getAttribute('aria-selected'),'false','an unfinished row is a paste target, not a submission selection');
  const input=row.querySelector('[data-remark]');input.focus();assert.equal(p.w.QcInspectionSheet.model.selectedId,'b');input.value='真实输入事件自动保存';input.dispatchEvent(new p.w.Event('input'));
  assert.equal(p.rows[1].remark,'');await new Promise(r=>setTimeout(r,720));assert.equal(p.rows[1].remark,'真实输入事件自动保存');
  p.w.QcInspectionSheet.render();assert.equal(p.d.querySelector('.qis-selected').dataset.entry,'b');
  p.d.querySelector('.qis-date-sort').click();assert.equal(p.d.querySelector('.qis-selected').dataset.entry,'b');
  assert.deepEqual([...p.d.querySelectorAll('#recordsTableWrap thead th')].map(e=>e.dataset.column).filter(k=>k!=='selection').slice(0,3),['date','customer','poNo']);
 }finally{p.dom.window.close();}
});
test('timed out autosave retains input and retry uses CAS without pretending success',async()=>{
 const p=await page();try{
  const fetch=p.w.fetch,timer=p.w.setTimeout.bind(p.w);
  p.w.setTimeout=(fn,ms,...args)=>timer(fn,ms===20000?5:ms,...args);
  p.w.fetch=(url,options={})=>url.endsWith('/save')?new Promise((_,reject)=>options.signal.addEventListener('abort',()=>reject(new p.w.DOMException('aborted','AbortError')))):fetch(url,options);
  p.w.QcInspectionSheet.edit('a','remark','超时保留输入',true);
  await new Promise(resolve=>setTimeout(resolve,25));
  assert.match(p.d.querySelector('[data-save-status="a"]').textContent,/保存失败.*请求超时/);
  assert.equal(p.rows[0].remark,'');assert.equal(p.w.QcInspectionSheet.model.drafts.get('a').remark,'超时保留输入');
  p.w.fetch=fetch;await p.w.QcInspectionSheet.retry('a');assert.equal(p.rows[0].remark,'超时保留输入');
 }finally{p.dom.window.close();}
});

function pointer(p,target,type,y){const e=new p.w.MouseEvent(type,{bubbles:true,cancelable:true,button:0,clientY:y});Object.defineProperties(e,{pointerId:{value:1},pointerType:{value:'mouse'}});target.dispatchEvent(e);}
function dragRecords(p,from,to,cancel=false){const host=p.d.getElementById('recordsTableWrap'),nodes=[...host.querySelectorAll('[data-entry]')];host.getBoundingClientRect=()=>({top:60,bottom:600});nodes.forEach((n,i)=>n.getBoundingClientRect=()=>({top:100+i*64,bottom:164+i*64}));const a=nodes.findIndex(n=>n.dataset.entry===from),b=nodes.findIndex(n=>n.dataset.entry===to);pointer(p,nodes[a].querySelector('td'),'pointerdown',115+a*64);pointer(p,host,'pointermove',115+b*64);pointer(p,host,cancel?'pointercancel':'pointerup',115+b*64);}
const selectRecord=(p,id)=>{const ids=[...p.w.QcInspectionSheet.model.recordChecked,id],ordered=visibleIds(p).filter(x=>ids.includes(x));dragRecords(p,ordered[0],ordered.at(-1));};
const openBatch=p=>{p.d.getElementById('qis-record-batch').click();return p.d.querySelector('dialog');};
const ready=async(p,ids=['a','b'])=>{for(const id of ids)p.w.QcInspectionSheet.edit(id,'result',id==='b'?'FAIL':'PASS',true);await p.w.QcInspectionSheet.flush();};
test('fast workbench drag uses the release row even when capture fails and no move event arrives',async()=>{
  const p=await page();try{
    await ready(p,['a','c']);
    const host=p.d.getElementById('recordsTableWrap'),nodes=[...host.querySelectorAll('[data-entry]')];
    nodes.forEach((node,i)=>node.getBoundingClientRect=()=>({bottom:164+i*64}));
    host.setPointerCapture=()=>{throw new p.w.DOMException('capture lost','NotFoundError');};
    pointer(p,nodes[0].querySelector('td'),'pointerdown',118);
    pointer(p,p.d.body,'pointerup',260);
    assert.deepEqual([...p.w.QcInspectionSheet.model.recordChecked],['a','c']);
    assert.equal(p.d.getElementById('qis-record-batch').textContent,'提交审核（2）');
    assert.equal(host.classList.contains('qis-drag-selecting'),false);
    assert.equal(p.calls.some(c=>c.url?.endsWith('/submit')),false);
  }finally{p.dom.window.close();}
});
test('batch selection rejects incomplete and unsaved rows without posting; sorting preserves selection and filters clear it',async()=>{
 const p=await page();try{
  assert.equal(p.d.querySelector('[data-record-check]'),null);assert.equal(p.d.getElementById('qis-record-batch').disabled,true);assert.equal(p.d.querySelector('[data-submit]'),null);
  await ready(p);selectRecord(p,'a');p.d.querySelector('.qis-date-sort').click();assert.equal(p.w.QcInspectionSheet.model.recordChecked.has('a'),true);
  p.d.getElementById('searchInput').value='00001';p.w.QcInspectionSheet.render();assert.equal(p.w.QcInspectionSheet.model.recordChecked.size,0);
  p.d.getElementById('searchInput').value='';p.w.QcInspectionSheet.render();dragRecords(p,'a','c');
  assert.deepEqual([...p.w.QcInspectionSheet.model.recordChecked].sort(),['a','b']);
  p.fail=true;p.w.QcInspectionSheet.edit('a','remark','保留未保存文字',true);await p.w.QcInspectionSheet.flush().catch(()=>{});
  assert.equal(p.d.getElementById('qis-record-batch').disabled,true);assert.equal(p.d.getElementById('qis-record-blocked'),null);
  assert.equal(p.calls.filter(c=>c.url?.endsWith('/submit')).length,0);
 }finally{p.dom.window.close();}
});
test('batch confirmation cancellation makes no requests and successful submit only removes the explicit selection',async()=>{
 const p=await page();try{
  await ready(p);selectRecord(p,'a');selectRecord(p,'b');let dialog=openBatch(p);assert.match(dialog.textContent,/确认提交 2 条/);dialog.querySelector('[data-cancel]').click();assert.equal(p.calls.filter(c=>c.url?.endsWith('/submit')).length,0);
  dialog=openBatch(p);await dialog.querySelector('[data-execute]').onclick();
  assert.deepEqual(visibleIds(p),['c']);assert.equal(p.w.QcInspectionSheet.model.recordChecked.size,0);
  assert.equal(p.calls.filter(c=>c.url?.endsWith('/submit')).length,2);assert.equal(p.d.querySelector('dialog'),null);
 }finally{p.dom.window.close();}
});
test('partial failure retains failed selection and retry never resubmits successful rows',async()=>{
 const p=await page();try{
  await ready(p);selectRecord(p,'a');selectRecord(p,'b');const original=p.w.fetch;let failOnce=true;const sent=[];
  p.w.fetch=async(url,opts)=>{if(url.endsWith('/submit')){sent.push(url);if(url.includes('/b/')&&failOnce){failOnce=false;return {ok:false,status:409,json:async()=>({detail:'记录状态已变化'})};}}return original(url,opts);};
  let dialog=openBatch(p);await dialog.querySelector('[data-execute]').onclick();assert.match(dialog.textContent,/成功 1 条，失败 1 条/);assert.match(dialog.textContent,/记录状态已变化/);assert.deepEqual(visibleIds(p),['b','c']);assert.equal(p.w.QcInspectionSheet.model.recordChecked.has('b'),true);
  dialog.querySelector('[data-cancel]').click();dialog=openBatch(p);await dialog.querySelector('[data-execute]').onclick();
  assert.equal(sent.filter(url=>url.includes('/a/')).length,1);assert.equal(sent.filter(url=>url.includes('/b/')).length,2);assert.deepEqual(visibleIds(p),['c']);
 }finally{p.dom.window.close();}
});
test('in-flight batch blocks duplicate clicks, navigation and editing; network failure preserves the row',async()=>{
 const p=await page();try{
  await ready(p,['a']);selectRecord(p,'a');const original=p.w.fetch;let requests=0,release;
  p.w.fetch=async(url,opts)=>{if(url.endsWith('/submit')){requests++;await new Promise(resolve=>release=resolve);throw new p.w.TypeError('Failed to fetch');}return original(url,opts);};
  const dialog=openBatch(p),button=dialog.querySelector('[data-execute]');const pending=button.onclick();await tick();button.onclick();
  assert.equal(requests,1);assert.equal(p.w.QcInspectionSheet.navigationState().busy,true);assert.equal(p.d.querySelector('[data-result=a]').disabled,true);
  p.w.QcInspectionSheet.edit('a','remark','should not edit');assert.notEqual(p.w.QcInspectionSheet.model.drafts.get('a').remark,'should not edit');
  await p.w.QcInspectionSheet.loadReview();assert.equal(p.w.QcInspectionSheet.model.view,'records');release();await pending;
  assert.equal(p.w.QcInspectionSheet.navigationState().busy,false);assert.match(dialog.textContent,/网络连接异常/);assert.ok(p.d.querySelector('[data-entry=a]'));assert.equal(p.w.QcInspectionSheet.model.recordChecked.has('a'),true);
 }finally{p.dom.window.close();}
});
test('read-only permissions and stale loads never permit batch submission',async()=>{
 const p=await page();try{await ready(p);p.w.__QC_NEXUS.workflow.edit=false;p.w.QcInspectionSheet.render();dragRecords(p,'a','c');assert.equal(p.w.QcInspectionSheet.model.recordChecked.size,0);assert.equal(p.d.querySelector('[data-record-check]'),null);assert.equal(p.d.getElementById('qis-record-batch').disabled,true);p.w.__QC_NEXUS.workflow.edit=true;p.w.QcInspectionSheet.render();selectRecord(p,'a');p.w.QcInspectionSheet.model.error='stale';p.w.QcInspectionSheet.render();assert.equal(p.d.getElementById('qis-record-batch').disabled,true);}finally{p.dom.window.close();}
});

function pasteEvent(p,target,files=[],items=null){const event=new p.w.Event('paste',{bubbles:true,cancelable:true});Object.defineProperty(event,'clipboardData',{value:{files,items:items||files.map(file=>({kind:'file',type:file.type,getAsFile:()=>file}))}});target.dispatchEvent(event);return event;}
test('horizontal pan restores the photo paste destination independently of checked rows',async t=>{
  const p=await page();t.after(()=>p.dom.window.close());
  const {w,d}=p,sheet=w.QcInspectionSheet,host=d.getElementById('recordsTableWrap');
  d.getElementById('page-records').classList.add('active');
  await ready(p,['a','b','c']);selectRecord(p,'a');
  d.querySelector('[data-remark=b]').focus();
  assert.equal(sheet.model.selectedId,'b');
  w.eval(fs.readFileSync(path.join(sourceRoot,'services/qc-department/qc-mouse-pan.js'),'utf8'));
  host.style.overflowX='auto';
  host.getBoundingClientRect=()=>({left:0,top:60,bottom:600});
  for(const [name,value] of Object.entries({clientWidth:300,scrollWidth:800,clientHeight:540}))
    Object.defineProperty(host,name,{value});
  const cell=host.querySelector('[data-entry=c] td[data-column=productNo]');
  for(const [type,x] of [['pointerdown',160],['pointermove',110],['pointerup',110]]){
    const event=new w.MouseEvent(type,{bubbles:true,cancelable:true,clientX:x,clientY:245,button:0,buttons:type==='pointerup'?0:1});
    Object.assign(event,{pointerType:'mouse',pointerId:1});cell.dispatchEvent(event);
  }
  assert.equal(host.scrollLeft,50);
  assert.deepEqual([...sheet.model.recordChecked],['a']);
  pasteEvent(p,host,[new w.File(['fixture'],'paste.png',{type:'image/png'})]);
  await sheet.flush();
  assert.deepEqual(p.calls.filter(c=>c.url?.endsWith('/photos')).map(c=>c.url),['api/inspection-sheet/entries/b/photos']);
  assert.deepEqual(p.rows.map(r=>r.photos.length),[0,1,0]);
});
test('native image paste follows the highlighted row, keeps burst order and survives reload',async()=>{
 const p=await page();try{
  p.d.getElementById('page-records').classList.add('active');const image=name=>new p.w.File([name],name,{type:'image/png'});
  assert.equal(pasteEvent(p,p.d.body,[image('unselected.png')]).defaultPrevented,false);assert.equal(p.calls.filter(c=>c.url?.endsWith('/photos')).length,0);
  const row=p.d.querySelector('[data-entry="b"]');row.click();
  assert.ok(pasteEvent(p,row,[image('first.png'),image('second.png')]).defaultPrevented);
  pasteEvent(p,row,[image('third.png')]);p.d.querySelector('[data-entry="c"]').click();pasteEvent(p,p.d.body,[image('other.png')]);
  assert.equal(p.w.QcInspectionSheet.navigationState().busy,true);await p.w.QcInspectionSheet.flush();
  assert.deepEqual(p.rows[1].photos.map(f=>f.name),['first.png','second.png','third.png']);assert.deepEqual(p.rows[2].photos.map(f=>f.name),['other.png']);assert.equal(p.rows[0].photos.length,0);
  await p.w.QcInspectionSheet.load();assert.equal(p.d.querySelectorAll('[data-photo-list="b"] img').length,3);
  const text=p.d.querySelector('[data-remark="b"]');assert.equal(pasteEvent(p,text).defaultPrevented,false);
 }finally{p.dom.window.close();}
});
test('paste ignores hidden rows, other pages, unrelated dialogs and image URLs; locked rows stay readonly',async()=>{
 const p=await page();try{
  const image=new p.w.File(['x'],'file.png',{type:'image/png'});p.d.getElementById('page-records').classList.add('active');p.d.querySelector('[data-entry="b"]').click();
  p.d.getElementById('searchInput').value='00000';p.w.QcInspectionSheet.render();pasteEvent(p,p.d.body,[image]);assert.equal(p.calls.filter(c=>c.url?.endsWith('/photos')).length,0);
  p.d.getElementById('searchInput').value='';p.w.QcInspectionSheet.render();p.d.querySelector('[data-entry="b"]').click();
  const dialog=p.d.createElement('dialog');dialog.open=true;p.d.body.append(dialog);assert.equal(pasteEvent(p,dialog,[image]).defaultPrevented,false);dialog.remove();
  p.d.getElementById('page-records').classList.remove('active');pasteEvent(p,p.d.body,[image]);p.d.getElementById('page-records').classList.add('active');
  pasteEvent(p,p.d.body,[],[{kind:'string',type:'text/html',getAsString:cb=>cb('<img src="https://example.com/private.png">')}]);
  p.w.QcInspectionSheet.model.items.find(r=>r.id==='b').submittedAt='2026-11-03T00:00:00Z';assert.ok(pasteEvent(p,p.d.body,[image]).defaultPrevented);await tick();
  assert.equal(p.calls.filter(c=>c.url?.endsWith('/photos')).length,0);
 }finally{p.dom.window.close();}
});
test('pasted upload failure retains the same retry job; fallback files and oversize validation reuse normal path',async()=>{
 const p=await page();try{
  p.d.getElementById('page-records').classList.add('active');const row=p.d.querySelector('[data-entry="a"]');row.click();const file=new p.w.File(['x'],'retry.png',{type:'image/png'});
  p.fail=true;pasteEvent(p,row,[file],[]);await assert.rejects(p.w.QcInspectionSheet.flush());const first=p.calls.find(c=>c.url?.endsWith('/photos'));
  p.fail=false;await p.w.QcInspectionSheet.retry('a');const sent=p.calls.filter(c=>c.url?.endsWith('/photos'));assert.equal(sent.length,2);assert.equal(sent[1].body.requestKey,first.body.requestKey);assert.equal(p.rows[0].photos.length,1);
  const big=new p.w.File(['x'],'oversize.png',{type:'image/png'});Object.defineProperty(big,'size',{value:11*1024*1024});pasteEvent(p,row,[big]);await assert.rejects(p.w.QcInspectionSheet.flush());assert.match(p.d.querySelector('[data-save-status="a"]').textContent,/10 MB/);assert.equal(p.calls.filter(c=>c.url?.endsWith('/photos')).length,2);
 }finally{p.dom.window.close();}
});


test('workbench omits actual date and completion without clearing historical dates on save',async()=>{
 const p=await page();try{
  p.rows[0].actualDate='2026-11-06';p.rows[0].inspectionExecution={actualDate:'2026-11-06',reportNo:'KEEP',sampleQuantity:'0'};
  await p.w.QcInspectionSheet.load();
  assert.equal(p.d.querySelector('[data-column=actualDate],[data-column=completion],[data-execution-field=actualDate]'),null);
  const input=p.d.querySelector('[data-entry=a] [data-execution-field=sampleQuantity]');
  input.value='12';input.dispatchEvent(new p.w.Event('input'));await p.w.QcInspectionSheet.flush();
  const call=p.calls.find(c=>c.url==='api/inspection-sheet/entries/a/save');
  assert.deepEqual(call.body.inspectionExecution,{sampleQuantity:'12'});
  assert.equal(p.rows[0].inspectionExecution.actualDate,'2026-11-06');assert.equal(p.rows[0].inspectionExecution.reportNo,'KEEP');
  await p.w.QcInspectionSheet.load();assert.equal(p.d.querySelector('[data-execution-field=actualDate]'),null);
 }finally{p.dom.window.close();}
});

test('failed and conflicting sample saves retain input, compare revisions and keep later edits in the queue',async()=>{
 const p=await page();try{
  const input=()=>p.d.querySelector('[data-entry="a"] [data-execution-field="sampleQuantity"]');
  p.fail=true;input().value='6';input().dispatchEvent(new p.w.Event('input'));await p.w.QcInspectionSheet.flush().catch(()=>{});
  assert.equal(input().value,'6');assert.match(p.d.querySelector('[data-save-status="a"]').textContent,/保存失败/);
  await p.w.QcInspectionSheet.load();assert.equal(input().value,'6');
  p.fail=false;const realFetch=p.w.fetch;let conflict=true;
  p.w.fetch=async(url,options)=>{if(conflict&&url.endsWith('/save')){conflict=false;p.rows[0].revision++;return {ok:false,status:409,json:async()=>({detail:'记录已更新'})};}return realFetch(url,options);};
  await p.w.QcInspectionSheet.retry('a');assert.equal(input().value,'6');
  assert.equal(p.w.QcInspectionSheet.model.drafts.get('a').conflict,true);
  p.w.confirm=()=>false;await p.w.QcInspectionSheet.retry('a');assert.equal(p.rows[0].inspectionExecution?.sampleQuantity,undefined);
  p.w.confirm=()=>true;await p.w.QcInspectionSheet.retry('a');assert.equal(p.rows[0].inspectionExecution?.sampleQuantity,'6');
  p.delay=40;input().value='7';input().dispatchEvent(new p.w.Event('input'));input().dispatchEvent(new p.w.Event('blur'));
  await tick();input().value='8';input().dispatchEvent(new p.w.Event('input'));await p.w.QcInspectionSheet.flush();
  assert.equal(p.rows[0].inspectionExecution?.sampleQuantity,'8');assert.equal(p.maxActive,1);
 }finally{p.dom.window.close();}
});

test('batch selection waits for the latest sample quantity and queued photo before sending its revision',async()=>{
 const p=await page();try{
  p.delay=40;p.w.QcInspectionSheet.edit('a','result','PASS',true);
  const input=p.d.querySelector('[data-entry="a"] [data-execution-field="sampleQuantity"]');
  input.value='9';input.dispatchEvent(new p.w.Event('input'));
  const row=p.d.querySelector('[data-entry="a"]');p.d.getElementById('page-records').classList.add('active');row.click();
  pasteEvent(p,row,[new p.w.File(['test'],'sample-queue.png',{type:'image/png'})]);
  const original=p.w.fetch;let complete;
  const submittedRequest=new Promise(resolve=>complete=resolve);
  p.w.fetch=async(url,opts)=>{const response=await original(url,opts);if(url.endsWith('/submit'))complete();return response;};
  assert.equal(p.d.querySelector('[data-record-check]'),null);
  await p.w.QcInspectionSheet.flush();selectRecord(p,'a');openBatch(p).querySelector('[data-execute]').click();
  let timeout;try{await Promise.race([submittedRequest,new Promise((_,reject)=>timeout=setTimeout(()=>reject(new Error('Sample/photo queue did not submit')),3000))]);}finally{clearTimeout(timeout);}
  await tick();assert.equal(p.d.querySelector('[data-entry="a"]'),null);
  const requests=p.calls.filter(c=>c.url?.includes('/entries/a/'));
  const submitted=requests.findIndex(c=>c.url.endsWith('/submit'));
  assert.ok(submitted>0);assert.ok(requests.findIndex(c=>c.url.endsWith('/photos'))<submitted);
  assert.equal(p.rows[0].inspectionExecution?.sampleQuantity,'9');assert.equal(p.rows[0].photos.length,1);
  assert.equal(requests[submitted].body.revision,p.rows[0].revision-1);
 }finally{p.dom.window.close();}
});

test('sample quantity and manually entered inspector persist without editing old measures',async()=>{
 const p=await page();try{
  p.rows[0].improvement='历史措施';await p.w.QcInspectionSheet.load();
  const sample=p.d.querySelector('[data-entry=a] [data-execution-field=sampleQuantity]');sample.value='0';sample.dispatchEvent(new p.w.Event('input'));
  const person=p.d.querySelector('[data-entry=a] input[data-execution-field=inspector]');assert.equal(person.type,'text');person.value='手动检验员';person.dispatchEvent(new p.w.Event('input'));
  await p.w.QcInspectionSheet.flush();await p.w.QcInspectionSheet.load();
  assert.equal(p.rows[0].inspectionExecution.sampleQuantity,'0');assert.equal(p.rows[0].inspectionExecution.inspector,'手动检验员');
  assert.equal(p.d.querySelector('input[data-execution-field=inspector]').value,'手动检验员');assert.equal(p.rows[0].improvement,'历史措施');
  assert.ok(p.calls.filter(c=>c.url?.endsWith('/save')).every(c=>!Object.hasOwn(c.body,'improvement')));
 }finally{p.dom.window.close();}
});

test('drag selects both directions, skips unfinished rows, cancels safely and excludes input controls',async()=>{
 const p=await page();try{
  await ready(p,['a','c']);dragRecords(p,'c','a');assert.deepEqual([...p.w.QcInspectionSheet.model.recordChecked].sort(),['a','c']);assert.equal(p.w.QcInspectionSheet.model.selectedId,'','multiple rows are not an implicit paste destination');
  dragRecords(p,'a','a',true);assert.deepEqual([...p.w.QcInspectionSheet.model.recordChecked].sort(),['a','c']);
  const input=p.d.querySelector('[data-remark=b]');pointer(p,input,'pointerdown',180);pointer(p,p.d.getElementById('recordsTableWrap'),'pointermove',260);pointer(p,p.d.getElementById('recordsTableWrap'),'pointerup',260);assert.deepEqual([...p.w.QcInspectionSheet.model.recordChecked].sort(),['a','c']);
  assert.equal(p.d.querySelector('[data-column=selection]'),null);assert.equal(p.d.getElementById('recordsTableWrap').style.getPropertyValue('--qis-frozen-width'),'0px','no retired checkbox width is reserved');assert.equal(p.d.getElementById('qis-record-controls'),null);assert.equal(p.d.querySelector('.qis-submit-actions').children.length,1);
  assert.equal(p.d.querySelector('.qis-submit-actions').textContent,'提交审核（2）');
  p.d.getElementById('recordsTableWrap').dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));assert.equal(p.w.QcInspectionSheet.model.recordChecked.size,0);
 }finally{p.dom.window.close();}
});
test('keyboard range selection and changed filters share the same eligibility and no hidden selections',async()=>{
 const p=await page();try{
  await ready(p,['a','c']);const host=p.d.getElementById('recordsTableWrap');
  for(const shiftKey of [false,true,true])host.dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'ArrowDown',shiftKey,bubbles:true}));
  assert.deepEqual([...p.w.QcInspectionSheet.model.recordChecked].sort(),['a','c']);
  p.d.getElementById('searchInput').value='00001';p.w.QcInspectionSheet.render();assert.equal(p.w.QcInspectionSheet.model.recordChecked.size,0);assert.equal(p.d.getElementById('qis-record-batch').disabled,true);
 }finally{p.dom.window.close();}
});

test('inspector fill previews editable rows, cancels, then saves the source name and identity',async()=>{
  const p=await page();
  try{
    p.rows[0].inspectionExecution={inspector:'测试检验员',inspectorId:'qc-test'};
    p.rows[1].legacyCompleted=true;
    p.rows[2].inspectionExecution={inspector:'原姓名'};
    await p.w.QcInspectionSheet.load();
    const host=p.d.getElementById('recordsTableWrap');
    const nodes=[...host.querySelectorAll('[data-entry]')];
    nodes.forEach((n,i)=>n.getBoundingClientRect=()=>({bottom:164+i*64}));
    const handle=nodes[0].querySelector('[data-fill-name=inspector]');
    assert.equal(nodes[1].querySelector('[data-fill-name]'),null);
    const preview=()=>{
      pointer(p,handle,'pointerdown',132);
      pointer(p,host,'pointermove',280);
      assert.equal(host.querySelectorAll('.qis-fill-target').length,1);
      assert.equal(nodes[2].querySelector('input[data-execution-field=inspector]').value,'原姓名');
    };
    preview();
    pointer(p,host,'pointercancel',280);
    assert.equal(host.querySelector('.qis-fill-target'),null);
    assert.equal(p.w.QcInspectionSheet.navigationState().dirty,false);
    preview();
    pointer(p,host,'pointerup',280);
    await p.w.QcInspectionSheet.flush();
    const saves=p.calls.filter(c=>c.url?.endsWith('/save'));
    assert.equal(saves.length,1);
    assert.equal(saves[0].url,'api/inspection-sheet/entries/c/save');
    assert.deepEqual(saves[0].body.inspectionExecution,{inspector:'测试检验员',inspectorId:'qc-test'});
    assert.equal(p.w.QcInspectionSheet.model.recordChecked.size,0);
    const input=nodes[2].querySelector('[data-execution-field=inspector]');
    input.value='手填姓名';
    input.dispatchEvent(new p.w.Event('input'));
    await p.w.QcInspectionSheet.flush();
    assert.deepEqual(p.calls.filter(c=>c.url?.endsWith('/save')).at(-1).body.inspectionExecution,{inspector:'手填姓名'});
  }finally{p.dom.window.close();}
});

test('inspector name history restores verified identity and redoes a manual IME name',async()=>{
  const p=await page();
  try{
    p.rows[0].inspectionExecution={inspector:'测试检验员',inspectorId:'qc-test'};
    await p.w.QcInspectionSheet.load();
    const input=p.d.querySelector('[data-entry=a] [data-execution-field=inspector]');
    input.dispatchEvent(new p.w.Event('compositionstart'));
    input.value='陈';
    input.dispatchEvent(new p.w.Event('input'));
    input.value='陈明';
    input.dispatchEvent(new p.w.Event('compositionend'));
    await p.w.QcInspectionSheet.flush();
    const toolbar=p.d.querySelector('#page-records .records-actions');
    assert.doesNotMatch(toolbar.textContent,/撤销|重做/);
    input.dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'z',ctrlKey:true,bubbles:true}));
    await p.w.QcInspectionSheet.flush();
    assert.equal(p.rows[0].inspectionExecution.inspectorId,'qc-test');
    assert.equal(input.value,'测试检验员');
    input.dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'Z',ctrlKey:true,shiftKey:true,bubbles:true}));
    await p.w.QcInspectionSheet.flush();
    assert.deepEqual(p.rows[0].inspectionExecution,{inspector:'陈明',inspectorId:''});
    await p.w.QcInspectionSheet.load();
    const host=p.d.getElementById('recordsTableWrap');
    assert.ok(host.dispatchEvent(new p.w.KeyboardEvent('keydown',{key:'z',ctrlKey:true,bubbles:true,cancelable:true})));
  }finally{p.dom.window.close();}
});

test('workbench quantity supports undo and redo without a fill target',async()=>{
 const p=await page();
 try{
  p.rows[0].inspectionExecution={sampleQuantity:'0'};
  await p.w.QcInspectionSheet.load();
  const input=p.d.querySelector('[data-entry=a] [data-execution-field=sampleQuantity]');
  assert.equal(input.closest('td').querySelector('[data-fill-name]'),null);
  input.value='17';input.dispatchEvent(new p.w.Event('input'));await p.w.QcInspectionSheet.flush();
  for(const [key,value] of [['z','0'],['y','17']]){
   input.dispatchEvent(new p.w.KeyboardEvent('keydown',{key,ctrlKey:true,bubbles:true,cancelable:true}));
   await p.w.QcInspectionSheet.flush();assert.equal(input.value,value);assert.equal(p.rows[0].inspectionExecution.sampleQuantity,value);
  }
 }finally{p.dom.window.close();}
});
