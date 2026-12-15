const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs');
const {JSDOM,VirtualConsole}=require('../../node_modules/jsdom');
const wait=ms=>new Promise(r=>setTimeout(r,ms||40));
test('live phone starts from server, switches fields with focus, saves locally and returns without submitting',async()=>{
 const folder=__dirname+'/mobile-inspection/',errors=[],vc=new VirtualConsole();vc.on('jsdomError',e=>errors.push(e.message));
 const dom=new JSDOM(fs.readFileSync(folder+'index.html','utf8'),{runScripts:'outside-only',url:'http://mobile/api/qc-mobile/app/',pretendToBeVisual:true,virtualConsole:vc});
 const w=dom.window,d=w.document,$=id=>d.getElementById(id),q=s=>d.querySelector(s),saved=new Map();
 w.HTMLElement.prototype.scrollIntoView=()=>{};w.HTMLElement.prototype.scrollTo=()=>{};
 w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'));};
 w.URL.createObjectURL=()=> 'blob:preview';w.URL.revokeObjectURL=()=>{};
 w.indexedDB={open(){const request={};queueMicrotask(()=>{request.result={close(){},transaction(name,mode){const tx={objectStore:()=>({getAll(){const r={result:[...saved.values()]};queueMicrotask(()=>r.onsuccess());return r;},get(id){const r={result:saved.get(id)};queueMicrotask(()=>r.onsuccess());return r;},put(row){saved.set(row.id,{...row});}})};if(mode==='readwrite')setTimeout(()=>tx.oncomplete(),0);return tx;}};request.onsuccess();});return request;}};
 let row={id:'real-entry',customer:'隔离客户',poNo:'PO-001',productNo:'SKU-1',productName:'测试产品',dateFrom:'2026-11-17',result:'',inspectionProblem:'',remark:'',improvement:'审核保留内容',inspectionExecution:{sampleQuantity:'',inspectorId:''},revision:0,photos:[{id:'photo-1',name:'照片'}]};
 const writes=[],annotationWrites=[];
 let pauseAnnotation;
 w.fetch=async(url,options={})=>{let result;
  if(url.endsWith('/context'))result={factory:'huaxing',actor:{id:'qc',name:'验货员'},scope:'one'};
  else if(url.endsWith('/options'))result={inspectors:[{id:'qc',name:'验货员'}]};
  else if(url.endsWith('/photo-annotations')&&options.body){
    const body=JSON.parse(options.body);
    assert.equal(body.photoId,'photo-1');
    assert.equal(body.annotationVersion,row.photos[0].annotationVersion||0);
    if(pauseAnnotation){const pause=pauseAnnotation;pauseAnnotation=null;await pause();}
    writes.push(url);annotationWrites.push(body.annotations);row.revision++;
    Object.assign(row.photos[0],{annotations:body.annotations,annotationVersion:body.annotationVersion+1});
    result={entry:row,photo:row.photos[0]};
  }
  else if(options.body){const body=JSON.parse(options.body);writes.push(url);assert.equal(body.revision,row.revision);if(url.endsWith('/save'))row={...row,...body,inspectionExecution:{...row.inspectionExecution,...body.inspectionExecution}};if(url.endsWith('/submit'))row={...row,submittedAt:'2026-11-17T00:00:00Z',reviewState:'pending'};row.revision++;result=row;}
  else result=url.endsWith('/entries')?{items:row.submittedAt?[]:[row]}:row;
  return {ok:true,json:async()=>JSON.parse(JSON.stringify(result))};};
 try{
  for(const file of ['../qc-photo-shapes.js','remote.js','../qc-layer-back.js','../photo-swipe.js','../qc-photo-annotation.js','photo-gallery.js','inspector.js','app.js'])w.eval(fs.readFileSync(folder+file,'utf8')+(file==='inspector.js'?'\nwindow.Inspector=Inspector;':''));await wait(100);
  assert.equal(d.querySelectorAll('#task-list .task').length,1);q('[data-task]').click();await wait();
  q('[data-result=PASS]').click();await wait();assert.equal(row.result,'PASS');
  const group=$('record-group');
  assert.deepEqual([...group.querySelectorAll('[data-note]')].map(note=>note.dataset.note),['problem','remark']);
  for (const [key,value] of [['problem','外箱压痕'],['remark','备注']]) {
    const note=q('[data-note="'+key+'"]');
    note.focus();
    assert.equal(d.activeElement,note);
    const parent=note.parentElement;
    note.dispatchEvent(new w.Event('compositionstart'));
    note.value='wai';note.dispatchEvent(new w.Event('input'));
    note.value=value;note.dispatchEvent(new w.Event('compositionend'));
    note.blur();
    assert.equal(note.parentElement,parent);
    assert.equal(group.contains(note),true);
    assert.equal($('composer').hidden,true);
  }
  await wait(750);
  assert.equal(row.inspectionProblem,'外箱压痕');assert.equal(row.improvement,'审核保留内容');assert.equal(row.remark,'备注');
  $('inspector').value='手填验货员';$('inspector').dispatchEvent(new w.Event('input'));await wait(600);assert.equal(row.inspectionExecution.inspector,'手填验货员');
  let online=false;
  Object.defineProperty(w.navigator,'onLine',{get:()=>online});
  const openPhoto=()=>{
    q('[data-photo]').click();
    const image=q('.photo-markup-image img');
    Object.defineProperties(image,{naturalWidth:{value:640},naturalHeight:{value:480}});
    image.getBoundingClientRect=()=>({left:10,top:30,width:320,height:240});
    image.onload();
    return image;
  };
  let image=openPhoto();
  const draw=(tool,x=170,y=150)=>{
    q('[data-mark-tool='+tool+']').click();
    for(const [type,clientX,clientY] of [['pointerdown',42,54],['pointermove',x,y],['pointerup',x,y]]){
      const event=new w.MouseEvent(type,{bubbles:true,cancelable:true,clientX,clientY});
      Object.defineProperty(event,'pointerId',{value:1});image.dispatchEvent(event);
    }
  };
  const arrow={type:'arrow',x1:.1,y1:.1,x2:.5,y2:.5};
  const circle={...arrow,type:'circle'};
  assert.equal(q('[data-close-photo]'),null);
  assert.equal(q('[data-mark-save]'),null);
  assert.equal(q('[data-mark-undo]').disabled,true);
  assert.equal(q('[data-mark-redo]').disabled,true);
  image.click();
  assert.equal($('sheet').open,true);
  draw('arrow');
  assert.ok(q('.photo-markup-image svg path'));
  q('[data-mark-undo]').click();
  assert.equal(q('.photo-markup-image svg path'),null);
  assert.equal(q('[data-mark-redo]').disabled,false);
  q('[data-mark-redo]').click();
  assert.ok(q('.photo-markup-image svg path'));
  q('.photo-markup-stage').click();
  assert.equal($('sheet').open,false);
  await wait();
  assert.equal(saved.get(row.id).photos[0]._annotationsPending,true);
  assert.deepEqual(Array.from(saved.get(row.id).photos[0].annotations,mark=>({...mark})),[arrow]);
  assert.equal(row.photos[0].annotations,undefined);
  image=openPhoto();
  assert.ok(q('.photo-markup-image svg path'));
  online=true;w.dispatchEvent(new w.Event('online'));await wait(100);
  assert.deepEqual(row.photos[0].annotations,[arrow]);
  assert.equal(saved.get(row.id)._pending,false);

  let resumeWrite;
  const started=new Promise(resolve=>{
    pauseAnnotation=()=>new Promise(resume=>{resumeWrite=resume;resolve();});
  });
  draw('circle');
  await started;
  q('[data-mark-undo]').click();
  await wait();
  q('[data-mark-redo]').click();
  await wait();
  assert.ok(q('.photo-markup-image svg ellipse'));
  resumeWrite();
  await wait(100);
  assert.deepEqual(annotationWrites.slice(1),[[arrow,circle],[arrow],[arrow,circle]]);
  assert.equal(saved.get(row.id)._pending,false);
  assert.equal($('sheet').open,true);

  q('[data-mark-undo]').click();
  assert.equal(q('[data-mark-redo]').disabled,false);
  draw('arrow',138,102);
  assert.equal(q('[data-mark-redo]').disabled,true);
  await wait(100);
  assert.deepEqual(row.photos[0].annotations,[arrow,{...arrow,x2:.4,y2:.3}]);

  q('[data-mark-text]').click();
  const input=q('.qc-photo-text-dialog textarea');
  assert.equal(d.activeElement,input);
  input.value='⚠️';input.dispatchEvent(new w.Event('input'));
  assert.equal(q('.qc-photo-text-dialog [data-text-done]').disabled,true);
  input.value='边角刮花';input.dispatchEvent(new w.Event('input'));
  q('.qc-photo-text-dialog [data-color=yellow]').click();
  q('.qc-photo-text-dialog [data-text-background]').click();
  q('.qc-photo-text-dialog form').dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
  await wait(100);
  const firstText=row.photos[0].annotations.at(-1);
  assert.equal(firstText.text,'边角刮花');assert.equal(firstText.background,true);
  // Adding a label must NOT suppress pinch-zoom on the mobile stage outside an active label gesture.
  assert.equal(q('.photo-markup-stage').classList.contains('qc-photo-text-touch'),false);
  const cssText=fs.readFileSync(__dirname+'/qc-photo-text.css','utf8');
  assert.match(cssText,/\[data-mark-text-index\][^}]*touch-action:\s*none/);
  const writeCount=annotationWrites.length;
  const frame=q('.photo-markup-image');
  const box=q('[data-mark-text-box]');
  const touch=(target,type,id,clientX,clientY)=>{
    const event=new w.MouseEvent(type,{bubbles:true,cancelable:true,clientX,clientY});
    Object.defineProperties(event,{pointerId:{value:id},pointerType:{value:'touch'}});
    target.dispatchEvent(event);
  };
  touch(box,'pointerdown',11,160,148);
  assert.equal(q('.photo-markup-stage').classList.contains('qc-photo-text-touch'),true);
  touch(q('.photo-markup-stage'),'pointerdown',12,187,150);
  touch(frame,'pointermove',12,208,158);
  await wait(40);
  assert.equal(annotationWrites.length,writeCount,'pinching must not save a partial gesture');
  touch(frame,'pointerup',12,208,158);
  await wait(40);
  assert.equal(annotationWrites.length,writeCount,'the remaining finger is still active');
  touch(frame,'pointermove',11,166,144);
  touch(frame,'pointerup',11,166,144);
  assert.equal(q('.photo-markup-stage').classList.contains('qc-photo-text-touch'),false);
  await wait(100);
  const adjusted=row.photos[0].annotations.at(-1);
  assert.equal(annotationWrites.length,writeCount+1);
  assert.ok(adjusted.size>firstText.size&&adjusted.rotation>firstText.rotation);
  // The first finger grabbed 10px left and 2px above center. Its grip stays
  // on the same part of the label through the pinch and the final one-finger drag.
  const scale=adjusted.size/firstText.size,angle=adjusted.rotation*Math.PI/180;
  const centerX=166+scale*(10*Math.cos(angle)-2*Math.sin(angle));
  const centerY=144+scale*(10*Math.sin(angle)+2*Math.cos(angle));
  assert.ok(Math.abs(10+320*adjusted.x-centerX)<.01);
  assert.ok(Math.abs(30+240*adjusted.y-centerY)<.01);
  assert.equal(q('[data-mark-text-box]')?.nextElementSibling?.textContent,'边角刮花');
  q('[data-mark-undo]').click();
  await wait(100);
  assert.deepEqual(row.photos[0].annotations.at(-1),firstText);
  q('[data-mark-redo]').click();
  await wait(100);
  assert.deepEqual(row.photos[0].annotations.at(-1),adjusted);

  // If an in-flight sync changes the photo annotations underneath the open text composer,
  // the rejected edit must keep the dialog open with the typed text intact for retry.
  const originalFetch=w.fetch;
  let resumeDiverged;
  const divergedStarted=new Promise(resolve=>{
    pauseAnnotation=()=>new Promise(resume=>{resumeDiverged=resume;resolve();});
  });
  w.fetch=async(url,options={})=>{
    if(url.endsWith('/photo-annotations')&&options.body){
      const body=JSON.parse(options.body);
      if(pauseAnnotation){const p=pauseAnnotation;pauseAnnotation=null;await p();}
      row.revision++;
      const serverMarks=[...body.annotations,{type:'arrow',x1:.2,y1:.2,x2:.8,y2:.8}];
      Object.assign(row.photos[0],{annotations:serverMarks,annotationVersion:(row.photos[0].annotationVersion||0)+1});
      return {ok:true,json:async()=>JSON.parse(JSON.stringify({entry:row,photo:row.photos[0]}))};
    }
    return originalFetch(url,options);
  };
  q('[data-mark-undo]').click();
  await divergedStarted;
  q('[data-mark-text]').click();
  const keptDialog=q('.qc-photo-text-dialog');
  const keptInput=keptDialog.querySelector('textarea');
  keptInput.value='不可丢失的现场批注';
  keptInput.dispatchEvent(new w.Event('input'));
  resumeDiverged();
  await wait(120);
  w.fetch=originalFetch;
  keptDialog.querySelector('form').dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
  assert.equal(keptDialog.open,true,'rejected mobile edit must keep text dialog open');
  assert.equal(keptInput.value,'不可丢失的现场批注','typed text must remain available for retry');
  assert.equal(keptDialog.querySelector('[role=status]').hidden,false);
  keptDialog.close();
  q('.photo-markup-stage').click();
  assert.equal($('sheet').open,false);
  assert.equal($('save-return').disabled,false);$('save-return').click();await wait(150);
  assert.equal(row.submittedAt,undefined);assert.equal(d.querySelectorAll('#task-list .task').length,1);assert.equal($('tasks').hidden,false);assert.equal($('list-notice').textContent,'');assert.match(q('.task-sync').textContent,/已同步/);
  assert.equal(writes.some(url=>url.endsWith('/submit')),false);assert.equal(saved.get('real-entry').remark,'备注');assert.equal(errors.length,0,errors.join('\n'));
 }finally{dom.window.close();}
});
test('desktop entry is immediately left of unified submit and cannot mutate records',async()=>{
 const dom=new JSDOM('<div id="page-records"><div class="qis-submit-actions"><button id="qis-record-batch">提交审核</button></div></div>',{runScripts:'outside-only'}),w=dom.window,d=w.document;
 w.__QC_NEXUS={factory:'huaxing',workflow:{edit:true}};w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'));};let fail=false;const calls=[];
 w.fetch=async(url,options)=>{calls.push([url,options?.body]);if(fail)return {ok:false,json:async()=>{throw Error('proxy');}};return {ok:true,json:async()=>({id:'ticket',url:'https://example.test/api/qc-mobile/app/#pair=test',qr:'data:image/png;base64,AA==',expiresAt:Date.now()/1000+300,maxClaims:1,claimCount:0})};};
 try{
  w.eval(fs.readFileSync(__dirname+'/qc-layer-back.js','utf8'));
  w.eval(fs.readFileSync(__dirname+'/qc-mobile-entry.js','utf8'));const entry=d.getElementById('qc-mobile-entry');assert.equal(d.getElementById('qis-record-batch').previousElementSibling,entry);entry.click();await wait();
  const dialog=d.querySelector('dialog');assert(dialog.open);assert.equal(dialog.querySelector('img').hidden,false);
  assert.equal(JSON.parse(calls[0][1]).mode,'inspector');
  dialog.querySelector('input[value=clerk]').click();await wait();assert.equal(JSON.parse(calls.at(-1)[1]).mode,'clerk');
  fail=true;dialog.querySelector('[data-new]').click();await wait();assert.equal(dialog.querySelector('img').hidden,true);assert.match(dialog.textContent,/移动验货服务暂时不可用/);
  fail=false;dialog.querySelector('[data-new]').click();await wait();assert.equal(dialog.querySelector('img').hidden,false);
  dialog.querySelector('[data-close]').click();assert.equal(d.querySelector('dialog'),null);assert.equal(d.activeElement,entry);
  assert(calls.every(([url])=>url.startsWith('/api/qc-mobile/pairings')));
 }finally{dom.window.close();}
});
test('授权失效隐藏旧码和试用入口，迟到的成功轮询不能恢复旧码，仍可停用',async t=>{
 const dom=new JSDOM('<div id="page-records"><button id="qis-record-batch"></button></div>',{runScripts:'outside-only'});
 const w=dom.window,q=s=>w.document.querySelector(s);
 t.after(()=>w.close());
 w.__QC_NEXUS={factory:'huaxing',workflow:{edit:true}};
 w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};
 let poll,finish,stopped=false,issued=0;
 const response=(body,ok=true)=>({ok,json:async()=>body});
 w.setInterval=(fn,ms)=>{if(ms===4000)poll=fn;};
 w.fetch=async(url,options)=>{
   if(url.endsWith('/status')){
     if(!finish)return new Promise(resolve=>{finish=()=>resolve(response({claimCount:0,revoked:false}));});
     return response({detail:'账号权限已变化，请换码'},false);
   }
   if(url.endsWith('/inspector/revoke')){
     stopped=true;
     return response({claimCount:0,revoked:true});
   }
   const {mode}=JSON.parse(options.body);
   issued++;
   return response({id:mode,url:'https://qc.example.test/#pair=test',qr:'data:image/png;base64,AA==',
     expiresAt:Date.now()/1000+300,maxClaims:1,claimCount:0});
 };
 const flush=()=>new Promise(setImmediate);
 w.eval(fs.readFileSync(__dirname+'/qc-mobile-entry.js','utf8'));
 q('#qc-mobile-entry').click();await flush();
 assert.equal(q('dialog img').hidden,false);
 poll();
 q('input[value=clerk]').click();await flush();
 q('input[value=inspector]').click();await flush();
 finish();await flush();
 assert.match(q('[role=status]').textContent,/权限已变化/);
 assert.equal(q('dialog img').hidden,true);
 assert.equal(q('[data-preview]').hasAttribute('href'),false);
 q('[data-more]').click();q('[data-stop]').click();await flush();
 assert.ok(stopped);
 assert.match(q('[role=status]').textContent,/已停用/);
 assert.equal(issued,2);
});
