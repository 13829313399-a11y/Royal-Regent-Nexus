const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {JSDOM} = require('../../node_modules/jsdom');
const base = path.join(__dirname,'mobile-inspection');
const android = 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36';

// Run the actual inspector UI in a disconnected phone with an in-memory outbox.
async function phone(userAgent, pending=[]) {
  const dom=new JSDOM(fs.readFileSync(path.join(base,'index.html'),'utf8'),{
    url:'http://fixture.test/api/qc-mobile/app/',runScripts:'outside-only'
  });
  const w=dom.window, doc=w.document;
  Object.defineProperty(w.navigator,'userAgent',{value:userAgent});
  Object.defineProperty(w.navigator,'onLine',{value:false});
  const jobs=new Map(pending.map(job=>[job.id,job]));
  let downloads=0;
  w.HTMLAnchorElement.prototype.click=function(){if(this.download)downloads++;};
  w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};
  w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'));};
  w.URL.createObjectURL=()=>'blob:fixture';
  w.URL.revokeObjectURL=()=>{};
  const $=id=>doc.getElementById(id);
  const row={id:'test',po:'QA',sku:'01',photos:[],result:'',customer:'合成客户'};
  const request=result=>{
    const req={result};queueMicrotask(()=>req.onsuccess());return req;
  };
  Object.assign(w,{$,app:$('app'),sheet:$('sheet'),rows:[row],resultValues:['PASS','FAIL','PENDING','LG'],
    maxPhotoBytes:10*1024*1024,newPhotoId:()=> 'fixture-id',escapeHtml:x=>String(x),icon:()=>'',renderList:()=>{},
    photoUrl:photo=>w.URL.createObjectURL(photo.blob),releasePhotoUrls:()=>{},closeSheet:()=>$('sheet').close(),
    showSheet:(title,html)=>{ $('sheet-content').innerHTML=html;$('sheet').showModal(); },
    showPhoto:()=>{ $('sheet-content').innerHTML='<div class="photo-markup-stage"></div>';$('sheet').showModal(); },
    db:{transaction(){
      const tx={objectStore:()=>({
        getAll:()=>request([...jobs.values()]), get:id=>request(jobs.get(id)),
        put:job=>jobs.set(job.id,job),delete:id=>jobs.delete(id)
      })};
      setImmediate(()=>tx.oncomplete?.());return tx;
    }}
  });
  w.eval(fs.readFileSync(path.join(base,'../photo-swipe.js'),'utf8'));
  w.eval(fs.readFileSync(path.join(base,'photo-gallery.js'),'utf8'));
  w.eval(fs.readFileSync(path.join(base,'inspector.js'),'utf8')+'\nwindow.ui=Inspector;');
  await w.ui.init();
  const shoot=async()=>{
    w.ui.start(row,false);
    const camera=$('inspector-camera');
    Object.defineProperty(camera,'files',{configurable:true,value:[new w.File(['a'],'test.jpg',{type:'image/jpeg'})]});
    await camera.onchange({currentTarget:camera});
  };
  return {w,doc,row,jobs,shoot,downloads:()=>downloads,close:()=>dom.window.close()};
}

for(const preview of [true,false]){
  test(`标注初始化失败，${preview?'仍可预览':'预览也失败'}时保留本单照片，确认后仅入队一次`,async()=>{
    const p=await phone(android);
    try{
      const {w,doc,jobs}=p;
      w.showPhoto=()=>{throw Error('editor unavailable');};
      if(!preview)w.URL.createObjectURL=()=>{throw Error('preview unavailable');};
      await p.shoot();
      const file=doc.querySelector('#inspector-camera').files[0];
      assert.equal(w.ui.mode,'edit');
      assert.equal(!!doc.querySelector('.photo-markup-stage img'),preview);
      assert.match(doc.querySelector('#sheet-content [role=status]').textContent,/保存原照片/);
      assert.equal(jobs.size,0);
      assert.equal(w.ui.hasDraft,true);
      doc.querySelector('[data-choice="FAIL"]').click();
      w.sheet.close();
      w.ui.start({...p.row,id:'another'},false);
      assert.ok(w.sheet.open);
      const finish=doc.querySelector('[data-finish]');
      finish.click();finish.click();
      await new Promise(resolve=>setImmediate(resolve));
      assert.equal(jobs.size,1);
      const [job]=jobs.values();
      assert.equal(job.blob,file);
      assert.equal(job.entry,p.row.id);
      assert.equal(job.result,'FAIL');
      assert.equal(w.ui.hasDraft,false);
    }finally{p.close();}
  });
}

test('保留已关闭任务的草稿后，仍能处理另一单的判定冲突',async()=>{
  const p=await phone(android,[{id:'one',closed:true,error:'已关闭',time:1},{id:'two',conflict:{serverResult:'PASS',wantedResult:'FAIL'},time:2}]);
  try{
    await p.doc.querySelector('#sync-summary').onclick();
    const content=p.doc.querySelector('#sheet-content');
    await content.onclick({target:content.querySelector('[data-hold]')});
    assert.equal(p.jobs.get('one').deferred,true);
    await p.doc.querySelector('#sync-summary').onclick();
    assert.match(content.querySelector('[data-force]').textContent,/FAIL/);
  }finally{p.close();}
});

test('浏览器后退先取消删图确认，再关回看，不离开任务列表',async()=>{
  const p=await phone(android);
  try{
    const w=p.w, history=w.history;
    w.eval(fs.readFileSync(path.join(base,'../qc-layer-back.js'),'utf8')+'\nbindLayerBack();');
    p.row.photos.push({id:'local',blob:new w.Blob(['photo']),annotations:[]});
    w.ui.start(p.row,true);
    p.doc.querySelector('#sheet').addEventListener('cancel',event=>{
      event.preventDefault();w.ui.closeView();
    });
    p.doc.querySelector('[data-remove]').click();
    await new Promise(resolve=>setImmediate(resolve));
    const back=()=>{
      const popped=new Promise(resolve=>w.addEventListener('popstate',resolve,{once:true}));
      history.back();
      return popped;
    };
    await back();
    assert.equal(p.doc.querySelector('.inspector-confirm'),null);
    assert.equal(w.sheet.open,true);
    await back();
    assert.equal(w.sheet.open,false);
    assert.equal(history.state,null);
    assert.match(w.ui.card(p.row,''),/查看 1 张照片/);
  }finally{p.close();}
});

test('原生滚动回看：提前加载同单邻图，来回翻页不重建图片、不重复请求',async()=>{
  const p=await phone(android);
  try{
    let reads=0;
    p.w.fetch=async()=>{reads++;return {ok:true,blob:async()=>new p.w.Blob(['saved'])};};
    p.row.photos.push({id:'saved',url:'/fixture',annotations:[]});
    await p.shoot();
    await p.w.ui.finish();
    await new Promise(resolve=>setImmediate(resolve));
    await new Promise(resolve=>setImmediate(resolve));
    p.w.ui.start(p.row,true);
    const track=p.doc.querySelector('.gallery-track');
    Object.defineProperty(track,'clientWidth',{value:390});
    const first=track.children[1].querySelector('img');
    assert.ok(first&&track.children[0].querySelector('img')&&track.children[2].querySelector('img'));
    for(const [slot,label] of [[0,'2 / 2'],[1,'1 / 2'],[2,'2 / 2']]){
      track.scrollLeft=slot*390;track.onscroll();track.onscrollend();
      assert.equal(p.doc.querySelector('.inspector-top-bar span').textContent,label);
      assert.equal(track.children[1].querySelector('img'),first);
    }
    assert.equal(reads,1);
    assert.equal(p.jobs.size,1);
  }finally{p.close();}
});

for(const [name,ua,expected] of [
  ['iPhone','Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) Mobile Safari/604.1',0],
  ['微信',android+' MicroMessenger/8',0],['Android Firefox','Mozilla/5.0 (Android 13) Firefox/121',0],
  ['Android Chrome',android,1],['华为','Mozilla/5.0 (HarmonyOS) HuaweiBrowser/15.0',1],
  ['Android Edge',android+' EdgA/130.0',1]
]){
  test(`${name}：退出编辑保留草稿，按浏览器规则下载`,async()=>{
    const p=await phone(ua);
    try{
      const card='<button>验货单</button>';
      assert.equal(p.w.ui.card(p.row,card),card);
      await p.shoot();
      p.doc.querySelector('[data-pick]').click();
      assert.equal(p.downloads(),0);
      p.doc.querySelector('.inspector-top-bar button').click();
      await new Promise(resolve=>setImmediate(resolve));
      assert.equal(p.downloads(),expected);
      assert.equal(p.jobs.size,1);
      assert.match(p.w.ui.card(p.row,card),/查看 1 张照片/);
      p.w.ui.start(p.row,true);
      const content=p.doc.querySelector('#sheet-content');
      assert.deepEqual([...content.querySelectorAll('button')].map(b=>b.getAttribute('aria-label')||b.textContent),['关闭','删除照片']);
      assert.equal(content.querySelector('[data-choice],.photo-markup-tools'),null);
      content.querySelector('[data-remove]').click();
      const confirm=p.doc.querySelector('.inspector-confirm');
      confirm.returnValue='remove';confirm.close();
      await new Promise(resolve=>setImmediate(resolve));
      await new Promise(resolve=>setImmediate(resolve));
      assert.equal(p.jobs.size,0);
      assert.equal(p.w.ui.card(p.row,card),card);
      assert.equal(p.downloads(),expected);
    }finally{p.close();}
  });
}
