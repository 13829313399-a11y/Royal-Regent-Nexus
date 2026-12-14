'use strict';
const cachedPrefix='iqc-intake-v2:',legacyPrefix='hx-score-arrival-v1:';
const previewURLs=new Set();
let suppliers=[],branches=[],workPage=null,refreshTask;
function storeSuppliers(){
  suppliers.sort((a,b)=>b.used.localeCompare(a.used)||a.id-b.id);
  DraftStore.set(deviceSpace,'suppliers',suppliers).catch(()=>{});
}
function rememberSupplier(s){
  suppliers=suppliers.filter(item=>item.id!==s.id);suppliers.push(s);storeSuppliers();
}
const viewPhoto=createViewer((r,p)=>r.id===active?.id?getFile(active,p):null);
let page='entry',busy=false,processing=false,photoTarget=null,renderVersion=0,archiveOrigin=null;
const uid=()=>Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-');
function today(){
  const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
}
function fresh(){return {id:uid(),createdAt:new Date().toISOString(),supplier:'',factory:Session.factory,date:today(),note:'',issues:[],photos:[],_rev:0}}
function button(text,fn){
  const b=document.createElement('button');b.type='button';b.textContent=text;b.onclick=fn;return b;
}
function tell(text,action,fn){
  const box=$('feedback'),actions=$(page)?.querySelector('.flow-actions');
  if(actions)actions.prepend(box);else $('scorePaging').before(box);
  box.replaceChildren(document.createTextNode(text));box.hidden=!text;
  if(action)box.append(button(action,fn));
}
function normalize(r){r.photos??=[];r.note??='';r._rev??=0;return r}
async function migrateLegacy(){
  if(!Session.legacy||await DraftStore.setting(deviceSpace,'migrationComplete'))return [];
  const failed=[],keys=Object.keys(localStorage);
  // Prefer the actively used v2 record. Preserve a divergent v1 copy under the
  // same business ID for review, without enqueuing a duplicate archive.
  for(const key of [...keys.filter(k=>k.startsWith(cachedPrefix)),...keys.filter(k=>k.startsWith(legacyPrefix))]){
    if(await DraftStore.setting(deviceSpace,'import:'+key))continue;
    let r;
    try{
      r=normalize(JSON.parse(localStorage.getItem(key)));
      if(!r.id||!Array.isArray(r.photos))throw Error();
    }catch{failed.push(key);continue}
    r._version=1;
    const files=[];
    for(const p of r.photos){
      const file=await DraftStore.legacyFile(p.id);
      if(file)files.push([p.id,file]);
    }
    // The old retake is authoritative only when its replacement bytes exist locally.
    for(const p of [...r.photos])if(p.replaceId&&files.some(([id])=>id===p.id)){
      r.photos=r.photos.filter(item=>item.id!==p.replaceId);delete p.replaceId;
    }
    const existing=records.get(r.id);
    if(!existing){
      r._importKey=key;cache(r,!!r._dirty||!r._rev,files);await persist(r);
    }else if(existing._importKey!==key&&JSON.stringify(business(existing))!==JSON.stringify(business(r))){
      r._branch=key.startsWith(legacyPrefix)?'旧表备份':'旧草稿备份';
      if(!(await DraftStore.branches(deviceSpace)).some(b=>b.id===r.id&&b._branch===r._branch))
        await DraftStore.branch(deviceSpace,r,new Map(files));
    }
    await DraftStore.set(deviceSpace,'import:'+key,true);
  }
  if(!await DraftStore.setting(deviceSpace,'last'))
    await DraftStore.set(deviceSpace,'last',localStorage.getItem('iqc-last-work'));
  if(!failed.length)await DraftStore.set(deviceSpace,'migrationComplete',true);
  return failed;
}
function legacy(r){return !!(r.items?.length||r.parts?.length)}
function summary(r){return `${r.supplier||'未填供应商'} · ${r.date||'日期未记录'}${r.orderNo?' · '+r.orderNo:''}`}
function hasIntakeEdits(r){
  const saved=r._archiveBody;
  if(!saved)return false;
  if(r.date!==saved.date||(r.note||'')!==(saved.note||''))return true;
  // Compare business fields only. Local photo IDs and upload states can change during sync.
  const issues=doc=>(doc.issues||[]).map(i=>[i.id,i.note,i.materialNo,i.productName,i.description]);
  const photos=doc=>(doc.photos||[]).map(p=>[p.remoteId||p.id,p.kind,p.issueId,p.caption,p.marks||[]]);
  return JSON.stringify(issues(r))!==JSON.stringify(issues(saved))||
    JSON.stringify(photos(r))!==JSON.stringify(photos(saved));
}
function pendingStatus(r){
  if(r._blocked?.code==='draft_deleted')return '其他设备已删除 · 仅存本机';
  if(r._dismissed)return '';
  if(r._blocked||r._branch||localState(r).error)return '保存失败，待核对';
  if(r._correction)return '修分待保存';
  if(queuedRating(r))return '等待提交回执';
  if(r._jobs?.length||r._flight?.archive)return '等待同步';
  if(r.rating?.state==='draft')return r._review?'待核对提交':'评分未提交';
  if(!r._rev)return r._page==='memo'?'验货记录填写中':'基本信息填写中';
  if(r._dirty)return '待同步';
  if(r.rating?.state==='submitted'&&hasIntakeEdits(r))return '验货记录待保存';
  if(r.rating)return {partial:'待补评',submitted:confirmedRating(r,r.rating)?'':'评分待提交确认'}[r.rating.state];
  const ss=Object.values(r.sessions||{});
  if(ss.some(s=>s.finished))return '';
  return ss.some(s=>s.scores.some(v=>v!==null))?'评分中':'待评分';
}
function remoteRecords(archived,drafts){
  const rows=new Map(archived.map(({record,rev,supplierId})=>[record.id,normalize({...record,_rev:rev,_supplierId:supplierId,
    _archiveBody:clone(record),_officialRating:clone(record.rating||null)})]));
  for(const {draft,rev} of drafts){
    const saved=rows.get(draft.record.id);
    if((saved?._rev||0)===draft.baseRev){
      const r=normalize({...draft.record,_rev:draft.baseRev,_draftRev:rev,
        _archiveBody:saved?._archiveBody,_officialRating:saved?._officialRating||null,_supplierId:saved?._supplierId});
      restoreProgress(r,draft.progress);rows.set(r.id,r);
    }else if(saved)saved._draftRev=rev;
  }
  return rows;
}
async function fetchVersion(id){
  const row=await Session.record(id);
  if(!row.editable)throw Error('此记录仅供查阅');
  const record=remoteRecords(row.record?[row]:[],row.draft?[row.draft]:[]).get(id);
  if(row.dismissed)Object.assign(record,{_draftRev:row.draftRev,_dismissed:true});
  return record;
}
// Serialize version reads and removals per ID, including work started by a
// background refresh. A rejected operation must not consume the next event.
const draftTasks=new Map();
function withDraftLock(id,action){
  const previous=draftTasks.get(id)||Promise.resolve();
  const task=previous.catch(()=>{}).then(action).finally(()=>{
    if(draftTasks.get(id)===task){draftTasks.delete(id);updatePendingWork()}
  });
  draftTasks.set(id,task);updatePendingWork();
  return task;
}
function reconcile(id){
  return withDraftLock(id,()=>loadVersion(id));
}
async function loadVersion(id){
  const r=await fetchVersion(id),local=records.get(id);
  if(!local){records.set(id,r);return r}
  if((local._rev||0)>=(r._rev||0)&&(local._draftRev||0)>=(r._draftRev||0))return local;
  if(local._flight||writes.has(id)||localState(local).error||local._blocked)return local;
  if(local._dirty||local._jobs?.length||local._correction||local===active&&page!=='home'){
    local._blocked={status:409,message:'服务器版本已改变，本机修改已保留，请核对'};
    cache(local,false);drawSaveState();return local;
  }
  r._localRev=local._localRev;records.set(id,r);cache(r,false);return r;
}
function applyDeletion(id,rev){
  return withDraftLock(id,async()=>{
    await writes.get(id)?.catch(()=>{});
    const r=records.get(id);
    if(!r||rev<=(r._draftRev||0))return;
    const state=localState(r);
    if(r!==active&&!r._dirty&&!r._flight&&!r._jobs?.length&&!r._blocked&&!state.error&&!state.pending&&
        !state.files.size&&!state.preparing?.size&&state.saved===state.ticket){
      state.discarding=true;
      try{await forgetDraft(r)}catch(error){state.discarding=false;throw error}
      return;
    }
    // An in-memory conflict flag is not an acknowledgement: a prior write
    // may have failed. Retry persistence before advancing the checkpoint.
    if(r._blocked?.code!=='draft_deleted'||r._blocked.rev<rev){
      r._blocked={status:409,code:'draft_deleted',rev,message:'其他设备已删除这份草稿，本机内容已保留'};
      cache(r,false);
    }
    await persist(r);
    if(records.has(id)&&records.get(id)!==r)throw Error('另一窗口已修改草稿，请重新核对');
  });
}
async function checkCachedDrafts(ids){
  for(let i=0;i<ids.length;i+=20){
    const {deleted}=await Session.read('work?checkDrafts='+encodeURIComponent(ids.slice(i,i+20).join(',')));
    for(const {id,rev} of deleted)await applyDeletion(id,rev);
  }
}
async function syncSummary(){
  const space=Session.requireScope();
  let saved=await DraftStore.setting(space,'sync-v2');
  const scope=location.pathname.split('/mobile/')[0];
  const commit=async next=>{
    if(space!==Session.requireScope())throw Error('账号已切换');
    await DraftStore.checkpoint(space,saved?.cursor,next);saved=next;
  };
  if(saved?.scope===scope&&saved.format===4){
    let more=true,expired=false;
    while(more){
      const known=new Map([...saved.summary.items,...saved.summary.directory.items].map(r=>[r.tag,r]));
      let delta;
      try{delta=await Session.read('changes?cursor='+encodeURIComponent(saved.cursor)+'&known='+[...known.keys()].join(','))}
      catch(e){if(e.status!==410)throw e;expired=true;break}
      more=delta.hasMore;
      const pending=new Map((saved.pending||[]).map(v=>[v.kind+':'+v.id,v]));
      for(const change of delta.items){
        const key=change.kind+':'+change.id;
        if((pending.get(key)?.rev||0)<change.rev)pending.set(key,change);
      }
      const summary=delta.summary||{...saved.summary,cursor:delta.cursor};
      if(delta.summary){
        for(const group of [summary,summary.directory]){
          group.items=group.items.map(r=>typeof r==='string'?known.get(r):r);
          if(group.items.some(r=>!r))throw Error('本机摘要不完整，请重新读取');
        }
      }
      if(delta.cursor!==saved.cursor)await commit({...saved,summary,cursor:delta.cursor,pending:[...pending.values()]});
      if(!more&&!pending.size)return saved.summary;
    }
    const changes=saved.pending||[],drafts=new Map();
    for(const change of changes){
      if((change.kind==='draft'||change.kind==='draft_deleted')&&change.rev>(drafts.get(change.id)?.rev||0)){
        drafts.set(change.id,change);
      }
    }
    for(const id of new Set(changes.map(v=>v.id))){
      const local=records.get(id);
      if(!local&&!draftTasks.has(id))continue;
      const draft=drafts.get(id);
      if(draft?.kind==='draft_deleted'){
        await applyDeletion(id,draft.rev);
        continue;
      }
      if(local&&(local===active||pendingStatus(local)||local._dismissed))await reconcile(id);
    }
    if(!expired){
      await commit({...saved,pending:[]});
      return saved.summary;
    }
  }
  const summary=await Session.read('work?initial=1');
  const ids=[...records.values()].filter(r=>!r._branch&&pendingStatus(r)&&(r._draftRev||r._rev||r._flight))
    .map(r=>r.id);
  await checkCachedDrafts(ids);
  await commit({scope,format:4,summary,cursor:summary.cursor,pending:[]});
  return summary;
}
let refreshErrorNode;
function refresh(){
  if(refreshTask)return refreshTask;
  refreshTask=syncSummary().then(summary=>{
    workPage=summary;serviceOffline=false;
    if(refreshErrorNode&&$('feedback').firstChild===refreshErrorNode)tell('');
    refreshErrorNode=null;
    if(document.activeElement!==$('supplier')){suppliers=summary.directory.items;storeSuppliers()}
    choices();updatePendingWork();if($('rateDialog').open)showRateArchive(active);
  }).catch(error=>{
    const unsaved=[...records.values(),...branches,active].some(r=>r&&localState(r).error);
    if(!unsaved)serviceOffline=true;
    if(Session.workspace){
      tell(unsaved?'最新修改尚未保存，请保持页面打开并重试。':'摘要刷新失败，请联网后重试。','重试',()=>refresh().catch(()=>{}));
      refreshErrorNode=$('feedback').firstChild;
    }
    throw error;
  }).finally(()=>{refreshTask=null});
  return refreshTask;
}
window.addEventListener('online',()=>{if(Session.workspace&&active)refresh().catch(()=>{})});
const supplierChoiceBatch=20;
let supplierChoiceLimit=supplierChoiceBatch,choiceNext,choiceTimer,choiceRequest=0;
function choices(){
  const out=$('suggestions'),input=$('supplier');
  if(page!=='entry'||input.readOnly||!input.parentElement.contains(document.activeElement))return;
  const scope=supplierScope(active),query=supplierStem(supplierKey(input.value)),names=new Set();
  for(const s of suppliers){
    if(s.scope!==scope||(query&&!supplierKey(s.name).includes(query)))continue;
    names.add(s.name);
    if(names.size===supplierChoiceLimit)break;
  }
  // A directory refresh or IME input can run between pressing an option and its click.
  const existing=new Map();
  for(const option of Array.from(out.children)){
    if(names.has(option.textContent))existing.set(option.textContent,option);
    else option.remove();
  }
  let next=out.firstElementChild;
  for(const name of names){
    const option=existing.get(name)||button(name,()=>{
      // Finish any in-progress text composition before writing the selected full name.
      input.blur();active._supplierEdited=true;useSupplier(name);out.replaceChildren();
    });
    if(option!==next)out.insertBefore(option,next);
    next=option.nextElementSibling;
  }
}
function scopedSuppliers(){
  if(!active)return [];
  const scope=supplierScope(active);
  return suppliers.filter(s=>s.scope===scope);
}
function useSupplier(name){
  $('supplier').value=active.supplier=name;delete active._newSupplier;cache(active);
}
async function resolveSupplier({requireDirectory=false}={}){
  const record=active,name=record.supplier,key=supplierKey(name),scope=supplierScope(record);
  const state=localState(record),distinct=state.distinctSupplier;
  delete state.distinctSupplier;
  if(!key){tell('请输入供应商全称，不能只有空格或标点。');return false}
  if(record._archiveBody?.supplier===name&&supplierScope(record._archiveBody)===scope)return true;
  const lease=Session.lease,stage=page;
  const current=()=>Session.requireScope()===deviceSpace&&Session.lease===lease&&active===record&&
    page===stage&&record.supplier===name&&supplierScope(record)===scope;
  let directory;
  try{
    directory=await Session.directory(name);
    if(!Array.isArray(directory.items))throw Error('供应商库响应无效');
  }catch(e){
    if(!current())return false;
    if(e.status===401||e.status===403)throw e;
    if(requireDirectory)throw Error('暂时查不到供应商库，请稍后重试。');
    return 'unverified';
  }
  if(!current())return false;
  suppliers=directory.items;choices();
  const exact=directory.exact;
  if(exact){
    // Existing arrivals keep the original spelling, including on later score corrections.
    if(!record._rev||record._supplierEdited)useSupplier(exact.name);
    else delete record._newSupplier;
    return true;
  }
  const byStem=directory.similar;
  if(byStem.length===1){useSupplier(byStem[0].name);return true}
  if(byStem.length>1){
    show('entry');$('supplier').focus();tell('这个简称对应多家供应商，请选择全称。');return false;
  }
  if(supplierStem(key)===key&&directory.total>0&&
     !(distinct?.name===name&&distinct.scope===scope)&&!confirmedNewSupplier(record)){
    show('entry');$('supplier').focus();
    tell('找到相近名称，请选择供应商或补全名称。','这是另一家，已填全称',()=>{
      if(active!==record||record.supplier!==name||supplierScope(record)!==scope)return;
      state.distinctSupplier={name,scope};
      if(requireDirectory)retrySave();else $('toNotes').click();
    });
    return false;
  }
  if(confirmedNewSupplier(record))return true;
  const dialog=$('supplierDialog');
  $('supplierFullName').textContent=name;dialog.returnValue='edit';
  dialog.showModal();
  await new Promise(resolve=>dialog.addEventListener('close',resolve,{once:true}));
  if(!current())return false;
  if(dialog.returnValue!=='confirm'){
    show('entry');$('supplier').focus();choices();return false;
  }
  record._newSupplier=name;record._newSupplierScope=scope;cache(record);return true;
}
let draftMessageTimer;
function draftMessage(text){
  const box=$('draftMessage');
  clearTimeout(draftMessageTimer);box.textContent=text;
  draftMessageTimer=setTimeout(()=>{box.textContent=''},3500);
}
async function forgetDraft(r){
  const state=localState(r);
  await DraftStore.discard(deviceSpace,r);
  state.discarded=true;state.discarding=true;
  clearTimeout(state.scrollTimer);clearTimeout(timers.get(r.id));timers.delete(r.id);
  records.delete(r.id);
  if(homeReceipt?.record===r){homeReceipt=null;tell('')}
}
async function discardDraft(item){
  const id=item.id;
  if(page!=='home'||draftTasks.has(id)||localState(item).discarded)return;
  const stale=await withDraftLock(id,()=>removeDraft(item));
  if(stale){
    // Another device may have updated and then deleted this draft. Recheck
    // ownership and revision independently of the current summary cursor.
    try{await checkCachedDrafts([id])}
    catch{draftMessage('删除状态未核实，请联网后重试')}
  }
}
async function removeDraft(item){
  const id=item.id;
  const r=item._branch?item:records.get(id)||item,state=localState(r);
  try{
    if(item._branch){
      await DraftStore.discard(deviceSpace,item);
      branches=branches.filter(b=>b.id!==id||b._branch!==item._branch);
      draftMessage('已删除本机副本');return;
    }
    state.discarding=true;
    clearTimeout(timers.get(id));clearTimeout(state.scrollTimer);
    await writes.get(id)?.catch(()=>{});
    await Promise.allSettled(state.preparing?.values()||[]);
    await state.pending;
    if(r._blocked?.code==='draft_deleted'){
      if(!confirm('其他设备已删除此草稿。移除本机副本及其未同步内容？正式档案不受影响。')){
        state.discarding=false;return;
      }
      await forgetDraft(r);
      draftMessage('已移除本机副本');return;
    }
    if(r._branch||r._flight&&!r._blocked?.rejectedFlight)throw Error('正在核对提交结果，请同步后再删除');
    const base=r._rev||r.rev||0,rev=r._draftRev||r.draftRev||0;
    if(base||rev){
      const ack=await Session.api(`./api/drafts/${encodeURIComponent(id)}`,{method:'DELETE',
        headers:{'If-Match':String(rev),'X-IQC-Record-Revision':String(base)}});
      if(ack.id!==id||!ack.discarded||ack.rev!==rev+1)throw Error('未收到删除回执，请刷新后核对');
    }
    await forgetDraft(r);
    if(workPage?.items.some(v=>v.id===id)){
      workPage={...workPage,total:workPage.total-1,items:workPage.items.filter(v=>v.id!==id)};
    }
    draftMessage(base?'已移出草稿箱，正式档案保留':'已删除草稿');
    if(base||rev)refresh().catch(()=>{});
  }catch(error){
    state.discarding=false;
    if(r._dirty||r._flight||r._jobs?.length)setTimer(r,1500);
    draftMessage(error.status===409?'版本已更新，请刷新后核对':
      error instanceof TypeError||error.name==='AbortError'?'删除未确认，请联网后重试':error.message||'删除失败，请重试');
    return error.status===409||error.status===404;
  }
}
function draftRow(r,status,open){
  const {element}=SupplierDetail,wrap=element('div','','draft-row'),row=button('',open);
  row.className='draft-open';
  row.append(element('strong',r.supplier||'尚未填写供应商'),
    element('span',status,'draft-status'),
    element('small',[r.date||'未填日期',r.orderNo?`来料单 ${r.orderNo}`:`记录尾号 ${r.id.slice(-5)}`].join(' · ')));
  const remove=button('',()=>discardDraft(r));
  remove.className='draft-delete';
  remove.setAttribute('aria-label',`删除${r._branch?'副本':'草稿'}：${r.supplier||'未填供应商'}，尾号 ${r.id.slice(-5)}`);
  remove.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M3.5 6.5h17M9 6.5V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2.5M6 7l.9 12.2A2 2 0 0 0 9 21h6a2 2 0 0 0 2.1-1.8L18 7M10 10.5v6M14 10.5v6"/></svg>';
  row.disabled=remove.disabled=draftTasks.has(r.id);
  wrap.append(row,remove);return wrap;
}
function updatePendingWork(){
  if(page!=='home')return;
  const panel=$('pendingWork'),out=$('pendingList');out.replaceChildren();
  const rows=[...records.values()].filter(r=>r!==active&&pendingStatus(r));
  const copies=branches.filter(r=>r.id!==active?.id||r._branch!==active?._branch);
  const remote=(workPage?.items||[]).filter(item=>{
    const local=records.get(item.id);
    if(!local)return true;
    // A newer draft from another device can supersede a completed local copy.
    return !pendingStatus(local)&&(item.rev>(local._rev||0)||item.draftRev>(local._draftRev||0));
  });
  const count=rows.length+copies.length+remote.length+(workPage?workPage.total-workPage.items.length:0);
  panel.hidden=count===0;$('draftCount').textContent=`${count} 笔`;
  if(!count){panel.open=false;return}
  if(!panel.open)return;
  rows.sort((a,b)=>(b.date||'').localeCompare(a.date||'')||(b.createdAt||'').localeCompare(a.createdAt||''));
  for(const r of rows)out.append(draftRow(r,pendingStatus(r),async()=>{
    if(processing||busy||draftTasks.has(r.id)||records.get(r.id)!==r)return;
    const remoteVersion=workPage?.items.find(item=>item.id===r.id);
    let current=r;
    if(remoteVersion&&(remoteVersion.rev>(r._rev||0)||remoteVersion.draftRev>(r._draftRev||0))){
      try{current=await reconcile(r.id)}catch{tell('未能核对版本，已保留本机内容')}
    }
    if(page==='home'&&records.get(r.id)===current&&!draftTasks.has(r.id))
      openRecord(current,current._page||(!current._rev&&!legacy(current)?'entry':'memo'));
  }));
  for(const r of copies)out.append(draftRow(r,'核对保留的版本',async()=>{
    const copy=(await DraftStore.branches(deviceSpace)).find(b=>b.id===r.id&&b._branch===r._branch);
    if(page==='home'&&copy&&branches.some(b=>b.id===r.id&&b._branch===r._branch))openRecord(copy,copy._page||'entry');
  }));
  for(const item of remote)out.append(draftRow(item,!item.rev?'草稿':item.state==='partial'?'待补评':'待处理',async()=>{
    if(draftTasks.has(item.id)||!workPage?.items.includes(item))return;
    try{
      const r=await reconcile(item.id);
      if(page==='home'&&records.get(item.id)===r&&!r._dismissed)openRecord(r,r._page||(r._rev?'memo':'entry'));
    }catch(e){tell(e.message||'读取失败，请重试')}
  }));
  if(workPage?.nextPage)out.append(button('加载更多待办',async()=>{
    const old=workPage;
    try{
      const next=await Session.read('work?page='+old.nextPage);
      if(old!==workPage)return;
      if(next.cursor!==old.cursor){await refresh();return}
      workPage={...next,items:[...old.items,...next.items]};updatePendingWork();
    }catch{tell('待办读取失败，请重试')}
  }));
}
function recordPath(r){
  const params=new URLSearchParams({record:r.id,space:deviceSpace});
  if(r._branch)params.set('copy',r._branch);
  if(archiveOrigin?.id===r.id){
    params.set('fromSupplier',archiveOrigin.supplier);
    if(archiveOrigin.direct&&page==='score'&&r._rateBase!==undefined)params.set('view','rate');
  }
  return './?'+params;
}
function show(next,saveProgress=true){
  if($('rateDialog').open)$('rateDialog').close();
  $('memoMore').open=false;
  const leavingScore=page==='score'&&next==='memo';
  page=next;
  setWriting(false);
  document.documentElement.classList.toggle('intake-open',next==='entry'||next==='memo');
  fitIntakeToKeyboard();
  tell('');
  for(const id of ['home','entry','memo','scoreArchive','scorePaging','top','question','results'])$(id).hidden=true;
  $('flowNav').hidden=next==='home';
  if(next==='home'){
    $('home').hidden=false;updatePendingWork();window.scrollTo(0,0);return;
  }
  if(next==='score'){
    const final=active.rating.state==='submitted';
    if(!final&&active._rateBase===undefined)active._rateBase=clone(active.rating);
    if(!final&&active._rateBase?.state==='partial'&&!active._review)openSupplementDialog();
    else enterRating();
  }else{
    if(next==='memo'){
      $('stepTitle').replaceChildren(SupplierDetail.element('span','2 / 4','memo-step'),' 验货记录');
    }else $('stepTitle').textContent='1 / 4　基本信息';
    $(next).hidden=false;
    $('supplier').value=active.supplier;$('arrivalDate').value=active.date||'';
    $('supplier').readOnly=active._officialRating?.state==='submitted'||
      (active.rating?.state==='submitted'&&active._blocked?.code!=='supplier_confirmation_required');
    if(next==='memo')openNoteEditor();
    const historical=active.items?.map(i=>`${i.name} × ${i.qty}`)||active.parts||[];
    $('memoSupplier').textContent=active.supplier||'未填供应商';
    $('memoDate').textContent=active.orderNo?`来料单 ${active.orderNo}`:`记录 #${active.id.slice(-8)}`;
    $('memoItems').textContent=historical.join('、');
    const complete=active.rating?.state==='submitted';
    showLegacy(active.sessions);
    $('saveMemo').textContent=complete?'保存记录':'稍后评分';
    $('scoreNow').textContent=complete?'查看评分':active.rating?.state==='partial'?'补评':'下一步：快速评分';
    choices();updatePendingWork();paintPhotos();
    if(next==='memo'&&active._writing){
      setWriting(true);
      if(active._selection)$('noteText').setSelectionRange(...active._selection);
    }
    $(next).querySelector('.intake-scroll').scrollTop=active._scroll?.[next]||0;
  }
  if(next==='score'||leavingScore)history.replaceState(null,'',recordPath(active));
  if(saveProgress&&active._page!==next&&substantive(active)){
    active._page=next;cache(active,!active._dismissed);
  }
  drawSaveState();
  window.scrollTo(0,0);
}
// Track the visible area throughout the keyboard animation, even when a button takes focus.
function fitIntakeToKeyboard(){
  const viewport=window.visualViewport,style=document.documentElement.style;
  if(viewport&&viewport.scale===1&&(page==='entry'||page==='memo')){
    style.setProperty('--intake-height',`${viewport.height}px`);
    style.setProperty('--intake-top',`${viewport.offsetTop}px`);
  }else{
    style.removeProperty('--intake-height');style.removeProperty('--intake-top');
  }
}
let viewportFrame=0;
function scheduleIntakeFit(){
  if(viewportFrame||(page!=='entry'&&page!=='memo'))return;
  viewportFrame=requestAnimationFrame(()=>{
    viewportFrame=0;
    fitIntakeToKeyboard();
  });
}
window.visualViewport?.addEventListener('resize',()=>{scheduleIntakeFit();scheduleNoteReveal()});
window.visualViewport?.addEventListener('scroll',scheduleIntakeFit);
function rememberRecord(r){
  if(substantive(r))history.replaceState(null,'',recordPath(r));
  DraftStore.set(deviceSpace,'last',{id:r.id,copy:r._branch}).catch(()=>{});
}
function openRecord(r,stage,{remember=true}={}){
  if(draftTasks.has(r.id)||localState(r).discarding||localState(r).discarded)return;
  // Early archived images predate the phone's local upload-state field.
  const published=new Set(r._archiveBody?.photos?.map(p=>p.id));
  for(const photo of r.photos){
    if(!photo.state&&published.has(photo.remoteId||photo.id))photo.state='ready';
  }
  active=r;
  if(stage==='score'&&!r.rating)stage='memo';
  if(remember)rememberRecord(r);
  show(stage);
  if(substantive(r)&&!r._localRev&&!r._branch)cache(r,false);
  cacheEvidence(r);
}
async function cacheEvidence(r){
  const s=localState(r);
  if(s.hydrating||r._branch||!Session.workspace)return;
  s.hydrating=true;
  try{
    for(const p of r.photos){
      if(active!==r||!Session.workspace)return;
      if(p.state!=='ready'||await getFile(r,p))continue;
      const id=p.remoteId||p.id;
      const archive=await readMedia(r.id,id),thumb=await readMedia(r.id,id,true);
      if(active!==r||s.discarding||!Session.workspace)return;
      await DraftStore.hydrate(deviceSpace,r.id,p.id,{archive,thumb,sent:true,uploadId:id,w:p.w,h:p.h});
    }
  }catch(e){
    if(active===r&&Session.workspace)tell('历史照片未全部缓存，联网并确认本机空间后可重试。','重试缓存',()=>cacheEvidence(r));
  }finally{s.hydrating=false}
}
window.addEventListener('online',()=>{if(active)cacheEvidence(active)});
const statusIcons={
  saved:'M4 12l5 5L20 6',local:'M3 3l18 18M8 8a5 5 0 0 0-2 9h9M10 5a6 6 0 0 1 9 5 4 4 0 0 1 2 6',
  sync:'M20 5v5h-5M4 19v-5h5M5 9a8 8 0 0 1 14-3M19 15a8 8 0 0 1-14 3',
  saving:'M12 4v8l5 3',failed:'M12 4l9 16H3zM12 9v4m0 3v1'
};
function drawSaveState(){
  if(!active||page==='home'||!Session.workspace)return;
  const r=active,s=localState(r),el=$('saveState');
  const parent=$('rateDialog').open?$('rateDialog'):page==='score'?(reviewing?$('results').querySelector('header'):$('top')):$(page).querySelector('header');
  if(el.parentNode!==parent){
    if(parent===$('rateDialog'))$('finishScore').before(el);else parent.append(el);
  }
  let state='saved',text='已保存';
  if(s.error||r._blocked||r._branch){state='failed';text='保存失败，请重试'}
  else if(s.pending||s.ticket!==s.saved){state='saving';text='正在保存'}
  else if(writes.has(r.id)){state='sync';text='正在同步'}
  else if(r._dirty||r._jobs?.length||r._flight){state='local';text='已保存至本机，'+(serviceOffline?'等待联网':'等待同步')}
  if(r._blocked?.code==='supplier_confirmation_required')text='待确认供应商全称';
  const conflict=r._branch||r._blocked?.status===409;
  if(conflict&&!s.error)text=r._blocked?.code==='rule_review'?'评分标准待核':
    s.pending||s.saved!==s.ticket?'正在保存本机版本':'版本冲突，本机已保留';
  el.hidden=false;el.style.visibility=!substantive(r)&&!s.error?'hidden':'visible';el.dataset.state=state;
  el.classList.toggle('offline',serviceOffline);
  if(el.querySelector('span').textContent!==text)el.querySelector('span').textContent=text;
  el.querySelector('path').setAttribute('d',statusIcons[state]);
  el.querySelector('button').hidden=state!=='failed';
  el.querySelector('button').textContent=s.error?'重试':conflict?'核对':r._blocked?.code==='supplier_confirmation_required'?'确认供应商':'重试';
}
async function retrySave(){
  const r=active,s=localState(r);
  try{
    if(writes.has(r.id))await writes.get(r.id).catch(()=>{});
    if(s.error?.name==='QuotaExceededError'&&confirm('释放其他已归档照片的手机缓存（含拍摄原图）？之后只能读取归档版。尚未另存的原图细节无法恢复。本笔、待提交和冲突记录保留。'))
      await DraftStore.freeArchived(deviceSpace,r.id);
    if(!r._branch&&r._blocked?.code==='draft_deleted'){
      await persist(r);
      if(refreshErrorNode&&$('feedback').firstChild===refreshErrorNode)await refresh();
      return tell('其他设备已删除这份草稿。本机修改仍在，核对后可从首页草稿箱移除本机副本。');
    }
    if(!r._branch&&r._blocked?.code==='rule_review'&&r._flight){
      const f=r._flight,rule=(f.archive?f.body:f.body.record).rating?.standard;
      if(!rule?.version||f.reviewedRule)return tell('标准无法核实，请保留本机草稿，联系负责人核对。');
      if(!confirm(`请核对旧版 ${rule.version}，合格线 ${rule.passScore} 分。确认沿用原版和原分值提交服务器复核？`))return;
      f.reviewedRule=rule.version;delete r._blocked;cache(r,false);await persist(r);await sync(r);return;
    }
    if(r._branch||(r._blocked?.status===409&&!r._blocked.photo)){
      const other=r._branch?await DraftStore.get(deviceSpace,r.id):await fetchVersion(r.id);
      if(!other)throw Error('未读取到可核对的版本，本机修改仍保留');
      const describe=v=>`${summary(v)}\n${v.note||'无异常文字'}\n${v.photos.length} 张照片；评分 ${v._correction?.subtotal??v.rating?.subtotal??'未评'}`;
      if(r._branch){
        tell(`保留副本：${describe(r)}\n主版本：${describe(other)}`,'采用此副本为工作草稿',async()=>{
          try{
            await persist(r);
            const promoted=await DraftStore.adopt(deviceSpace,r,other,uid());
            branches=await DraftStore.branches(deviceSpace);records.set(promoted.id,promoted);
            openRecord(promoted,promoted._page||'entry');wakeQueue();
          }catch(e){tell(e.message)}
        });
        $('feedback').append(button('查看主版本',()=>openRecord(other,other._page||'entry')));
        $('feedback').append(button('移除此副本',async()=>{
          if(!confirm('移除此保留副本？主版本保留。'))return;
          try{
            await persist(r);await DraftStore.discard(deviceSpace,r);
            branches=await DraftStore.branches(deviceSpace);openRecord(other,other._page||'entry');
          }catch(e){tell(e.message)}
        }));
        return;
      }
      if(!confirm(`本机：${describe(r)}\n\n服务器：${describe(other)}\n\n采用服务器版本？本机版本将另存为可核对的副本。`))return;
      const backup={...clone(r),_branch:uid(),_branchRev:0};
      await DraftStore.branch(deviceSpace,backup,new Map(s.files));
      branches=await DraftStore.branches(deviceSpace);
      for(const k of Object.keys(r))if(k!=='_localRev')delete r[k];
      Object.assign(r,other);cache(r,false);await persist(r);openRecord(r,r._page||'memo');return;
    }
    if(r._blocked){
      const flight=r._flight;
      if(r._blocked.code==='supplier_confirmation_required'&&flight?.archive&&
         flight.body.supplier===r.supplier&&supplierScope(flight.body)===supplierScope(r)){
        if(busy)return;
        await proceeding(async()=>{
          if(!await resolveSupplier({requireDirectory:true}))return;
          // The server rejected this snapshot before committing. Retry that same
          // archive, changing only the explicitly resolved supplier.
          flight.body.supplier=r.supplier;flight.newSupplier=confirmedNewSupplier(r);
          delete r._blocked;cache(r,false);await persist(r);await sync(r);
          if(active===r&&page==='score'&&confirmedRating(r,r.rating))
            returnToIntake(r,'score',submissionMessage(r));
        });
        return;
      }
      // A rejected validation did not apply. Edits can repair the draft; a rejected
      // archive must be explicitly requested again, never silently resubmitted.
      const rejected=r._blocked.rejectedFlight&&r._flight?.archive||
        !r._flight&&r._blocked.photo&&r._jobs?.[0]?.record.photos.some(p=>p.id===r._blocked.photo)&&!r.photos.some(p=>p.id===r._blocked.photo);
      if(rejected){
        if(!confirm('这次归档未成功。取消这次归档请求并保留当前工作草稿，供核对后重新提交？'))return;
        r._jobs.shift();
      }
      if(r._blocked.rejectedFlight)delete r._flight;
      delete r._blocked;r._dirty=true;
      tell(rejected?'归档请求已撤回。当前工作草稿会同步，请核对后重新确认。':'');
    }else tell('');
    s.error=null;cache(r,false);await persist(r);await sync(r);
  }catch(e){tell(e.message||'请检查本机存储或网络后重试')}
}
$('saveState').querySelector('button').onclick=retrySave;
function picker(kind,camera,replaceId=null){
  if(busy||processing)return;
  const issueId=replaceId?active.photos.find(p=>p.id===replaceId)?.issueId:active._issueId;
  photoTarget={kind,replaceId,r:active,issueId:kind==='issue'?issueId:null};
  if($('photoSource').open)$('photoSource').close();
  const input=$(camera?'cameraFile':'albumFiles');input.multiple=!camera&&!replaceId;input.value='';input.click();
}
// A web camera input uses the phone's own capture/album settings. Only offer a
// second destination on browsers that can remember a user-selected directory.
const folderButton=$('photoFolder'),folderStatus=$('folderStatus'),folderKey='camera-originals-folder';
folderButton.hidden=!(window.isSecureContext&&typeof window.showDirectoryPicker==='function');
$('attachIssue').onclick=async()=>{
  const space=Session.requireScope();
  $('photoSource').showModal();folderStatus.textContent='';$('stopPhotoFolder').hidden=true;
  if(folderButton.hidden)return;
  try{
    const dir=await DraftStore.setting(space,folderKey);
    if(dir&&$('photoSource').open&&Session.workspace===space){
      const granted=await dir.queryPermission({mode:'readwrite'})==='granted';
      $('stopPhotoFolder').hidden=false;
      folderStatus.textContent=granted?`新拍原图也会存入「${dir.name}」。`:'原图另存授权已失效，可重新选择文件夹。';
    }
  }catch{/* The normal camera does not require folder access. */}
};
folderButton.onclick=async()=>{
  const space=Session.requireScope();
  try{
    const dir=await window.showDirectoryPicker({id:'iqc-original-photos',mode:'readwrite',startIn:'pictures'});
    if(Session.requireScope()!==space)return;
    await DraftStore.set(space,folderKey,dir);
    $('stopPhotoFolder').hidden=false;
    folderStatus.textContent=`以后新拍的问题原图也会存入「${dir.name}」。`;
  }catch(e){
    if(e.name!=='AbortError')folderStatus.textContent='不能写入所选文件夹，仍会保留验货原图。';
  }
};
$('stopPhotoFolder').onclick=async()=>{
  try{
    await DraftStore.set(Session.requireScope(),folderKey,null);
    $('stopPhotoFolder').hidden=true;folderStatus.textContent='已停止另存，已有文件保留。';
  }catch{folderStatus.textContent='设置未保存，请重试。'}
};
async function copyCameraOriginal(space,id,original){
  if(folderButton.hidden)return;
  const dir=await DraftStore.setting(space,folderKey);
  if(!dir)return;
  await Session.api('./api/report-permission');
  if(await dir.queryPermission({mode:'readwrite'})!=='granted')throw Error('原图文件夹未授权');
  if(Session.requireScope()!==space)return;
  const name=(original.name||'photo').replace(/[/\\:*?"<>|\x00-\x1f]/g,'_').slice(-70);
  const file=await dir.getFileHandle(`IQC-${id}-${name}`,{create:true});
  const stream=await file.createWritable();
  try{await stream.write(original);await stream.close()}catch(e){await stream.abort().catch(()=>{});throw e}
}
for(const [id,kind,camera] of [['takeReceipt','receipt',true],['pickReceipt','receipt',false],['takeIssue','issue',true],['pickIssue','issue',false]]){
  $(id).onclick=()=>{
    if(kind==='receipt'&&document.activeElement===$('supplier'))$('supplier').blur();
    picker(kind,camera);
  };
}
function lock(){
  for(const id of ['toNotes','saveMemo','scoreNow','takeReceipt','pickReceipt','takeIssue','pickIssue','attachIssue','nextIssue','toReceipt','endWriting','openReport']){
    $(id).disabled=busy||processing;
  }
}
async function picked(e){
  if(!photoTarget||!e.target.files.length)return;
  const {r,kind,replaceId,issueId}=photoTarget;processing=true;lock();
  const files=[],added=[];
  for(const original of e.target.files){
    const p={id:uid(),kind,state:'pending'};
    if(issueId)p.issueId=issueId;
    files.push([p.id,{original}]);added.push(p);
  }
  const index=r.photos.findIndex(p=>p.id===replaceId);
  if(index===-1)r.photos.push(...added);
  else r.photos.splice(index,1,...added);
  if(issueId)updateIssue(r,issueId);
  cache(r,true,files);
  const fromCamera=e.target===$('cameraFile'),space=deviceSpace;
  try{
    try{await persist(r)}
    catch{
      tell('照片尚未写入本机。请保持页面打开，腾出空间后点重试。','查看照片',()=>inspectPhoto(r,added[0]));
      if(fromCamera&&kind==='issue')await copyCameraOriginal(space,added[0].id,files[0][1].original).catch(()=>{});
      return;
    }
    tell('');
    if(kind==='issue'){
      r._writing=false;setWriting(false);
      if(fromCamera){
        const [id,{original}]=files[0];
        copyCameraOriginal(space,id,original).catch(()=>{
          if(active===r&&Session.workspace===space)tell('原图已保存在验货记录中，未另存到所选文件夹。');
        });
        await inspectPhoto(r,added[0]);
      }
    }
  }catch{tell('原图已保存在验货记录中，可重新打开预览。')}
  finally{
    processing=false;lock();e.target.value='';photoTarget=null;paintPhotos();
  }
}
$('cameraFile').onchange=$('albumFiles').onchange=picked;
function removePhoto(r,p){
  if(busy||processing)return;
  const issue=InspectionNotes.list(r).find(i=>i.id===p.issueId);
  if(p.state==='ready'&&!confirm('从这笔记录移除照片？保存记录后生效。'))return;
  r.photos=r.photos.filter(item=>item.id!==p.id);
  if(issue)pruneEmptyIssue(r,issue.id);
  cache(r);
  paintPhotos();
}
function inspectPhoto(r,p){
  const tools=$('photoTools');
  tools.replaceChildren();
  function action(label,fn){
    tools.append(button(label,()=>{$('viewer').close();fn()}));
  }
  if(!busy){
    action('重拍',()=>picker(p.kind,true,p.id));
    action('删除',()=>removePhoto(r,p));
  }
  return viewPhoto(r,p,{onEdit:marks=>{
    p.marks=marks;cache(r);
    const preview=$('preview-'+p.id);
    if(preview){
      preview.querySelector('.mark-layer')?.remove();
      if(marks.length)preview.append(QcPhotoShapes.thumbnail(p));
    }
  }});
}
function paintPhotos(){
  const generation=++renderVersion;
  for(const url of previewURLs)URL.revokeObjectURL(url);previewURLs.clear();
  const sections=[['receipt','receiptList'],['issue','issueList'],['issue','ungroupedPhotos']];
  for(const [kind,id] of sections){
    const out=$(id);out.replaceChildren();
    if((page==='entry')!==(kind==='receipt'))continue;
    const photos=kind==='receipt'?active.photos.filter(p=>p.kind===kind):InspectionNotes.photos(active,id==='issueList'?active._issueId:null);
    if(id==='issueList'){
      $('issueCount').textContent=photos.length?`· ${photos.length} 张`:'';
      $('deleteIssue').hidden=$('nextIssue').hidden=!InspectionNotes.list(active).some(i=>i.id===active._issueId);
    }
    if(id==='ungroupedPhotos')$('ungrouped').hidden=!photos.length;
    for(const [i,p] of photos.entries()){
      const r=active,image=document.createElement('img'),status=document.createElement('small');
      image.alt=`${kind==='receipt'?'来料单':'异常照片'} ${i+1}`;image.loading='lazy';
      const preview=button('',()=>inspectPhoto(r,p));preview.id='preview-'+p.id;preview.className='preview';preview.append(image);
      if(p.marks?.length)preview.append(QcPhotoShapes.thumbnail(p));
      const file=p.state==='ready'?getFile(r,p):preparedFile(r,p);
      Promise.resolve(file).then(data=>{
        if(generation!==renderVersion||!Session.workspace)return;
        if(!data){if(p.state==='ready')showThumbnail(image,r.id,p.remoteId||p.id);return}
        const url=URL.createObjectURL(data.thumb||data.archive);previewURLs.add(url);image.src=url;
      }).catch(e=>{
        image.alt+=' · 本机暂不可读';
        if(e.photoProblem&&!r._blocked&&r.photos.some(item=>item.id===p.id)){
          r._blocked={photo:p.id,message:e.message};cache(r,false);
        }
      });
      if(p.state!=='ready'){
        status.id='progress-'+p.id;
        status.textContent='待同步';
        preview.append(status);
      }
      out.append(preview);
    }
  }
}
async function proceeding(action){
  if(busy||processing)return;busy=true;lock();
  try{await action()}catch(e){tell(e.message||'未保存，请重试。')}
  finally{busy=false;lock()}
}
function basicValid(){
  if(!active.supplier.trim()){tell('请先选择或填写供应商。');$('supplier').focus();return false}
  if(!active.date&&!legacy(active)){tell('请选择来料日期。');$('arrivalDate').focus();return false}
  if(!active.photos.some(p=>p.kind==='receipt')&&!legacy(active)){tell('请先拍摄或选择一张来料单。');return false}
  return true;
}
$('toNotes').onclick=()=>proceeding(async()=>{
  if(!basicValid())return;
  const match=await resolveSupplier();if(!match)return;
  await persist(active);show('memo');
  if(match==='unverified')tell('供应商库暂不可用，可继续填写，联网后核对。');
});
async function finish(score){
  if(!$('writingActions').hidden)return;
  for(const issue of [...InspectionNotes.list(active)])pruneEmptyIssue(active,issue.id);
  // Legacy arrivals remain readable with their original item/order information.
  if(!basicValid()){show('entry');tell('请核对基本信息和来料单照片。');return}
  if(!await resolveSupplier())return;
  const r=active;
  if(score){
    if(r.rating?.state==='submitted')await queueArchive(r);
    await startRating();show('score');return;
  }
  await queueArchive(r);sync(r).catch(()=>{});
  returnToIntake(r,'memo',arrivalMessage(r));
  homeReceipt={record:r,text:$('feedback').firstChild,message:arrivalMessage};
}
function arrivalMessage(record){
  if(record._blocked||record._branch||localState(record).error)return '验货记录未提交，请核对后重试。';
  if(record._jobs?.length)return serviceOffline?'验货记录已存本机，联网后自动提交。':'正在保存验货记录…';
  return record._officialRating?.state==='submitted'?'验货记录已保存。':'验货记录已保存，可稍后评分。';
}
function returnToIntake(record,stage,message){
  openHome();
  tell(message,'查看上一笔',()=>openRecord(record,stage));
}
$('saveMemo').onclick=()=>proceeding(()=>finish(false));
$('scoreNow').onclick=()=>proceeding(()=>finish(true));
function openHome(){
  history.replaceState(null,'','./?view=entry');archiveOrigin=null;
  $('pendingWork').open=false;openRecord(fresh(),'home',{remember:false});
}
$('newEvaluation').onclick=()=>{history.replaceState(null,'','./?view=new');openRecord(fresh(),'entry')};
$('flowHome').onclick=()=>proceeding(async()=>{
  if(submitting)return;
  const keep=substantive(active);
  if(keep&&!confirm('返回首页？本笔进度会保留。'))return;
  await persist(active);openHome();
  if(keep)tell('已返回首页，本笔记录已保留。');
});
$('toReceipt').onclick=()=>{pruneEmptyIssue(active,active._issueId);show('entry')};
$('chooseArrival').onclick=()=>show('memo');
function resetSupplierChoices(){
  supplierChoiceLimit=supplierChoiceBatch;
  choices();$('suggestions').scrollTop=0;
  clearTimeout(choiceTimer);choiceNext=null;choiceRequest++;
  choiceTimer=setTimeout(()=>loadChoices(1),180);
}
async function loadChoices(number){
  const name=$('supplier').value,request=++choiceRequest;
  choiceNext=null;
  try{
    const result=await Session.directory(name,number);
    if(request!==choiceRequest||name!==$('supplier').value)return;
    suppliers=number===1?result.items:[...suppliers,...result.items];
    choiceNext=result.nextPage;supplierChoiceLimit=number*supplierChoiceBatch;choices();
  }catch{if(request===choiceRequest)choiceNext=number}
}
$('supplier').onfocus=resetSupplierChoices;
$('suggestions').onscroll=({currentTarget:list})=>{
  if(choiceNext&&list.scrollTop+list.clientHeight>=list.scrollHeight-48)loadChoices(choiceNext);
};
$('suggestions').addEventListener(window.PointerEvent?'pointerdown':'mousedown',e=>{
  // Keep the keyboard and focus-within list in place through the tap. A pan is not a selection.
  if(e.button===0&&e.target.closest('button'))e.preventDefault();
});
// Keep the button under the finger until click opens the native picker, even if the
// suggestions would collapse and the viewport would expand on blur.
$('entry').querySelector('.photo-actions').addEventListener(window.PointerEvent?'pointerdown':'mousedown',e=>{
  if(e.button===0&&document.activeElement===$('supplier'))e.preventDefault();
});
let composingSupplier=false;
$('supplier').addEventListener('compositionstart',()=>{composingSupplier=true});
function supplierInput(e){
  const name=e.target.value.trim();
  const changed=active.supplier!==name;
  if(changed){
    active.supplier=name;active._supplierEdited=true;delete active._newSupplier;cache(active);
  }
  if(!composingSupplier&&!e.isComposing&&(changed||e.type==='compositionend'))resetSupplierChoices();
}
$('supplier').oninput=supplierInput;
$('supplier').addEventListener('compositionend',e=>{composingSupplier=false;supplierInput(e)});
$('supplier').onkeydown=e=>{
  if(e.key!=='Enter'||composingSupplier||e.isComposing||e.keyCode===229)return;
  e.preventDefault();
  if($('takeReceipt').disabled)e.currentTarget.blur();
  else $('takeReceipt').focus({preventScroll:true});
};
$('arrivalDate').oninput=e=>{active.date=e.target.value;cache(active)};
function unlinkMissingIssues(r,rating){
  const ids=new Set(InspectionNotes.list(r).map(i=>i.id));
  for(const item of Object.values(rating?.items||{})){
    if(item.issueIds)item.issueIds=item.issueIds.filter(id=>ids.has(id));
  }
}
function updateIssue(r,id,text){
  const issues=r.issues??=InspectionNotes.list(r);
  let issue=issues.find(i=>i.id===id);
  if(!issue){issue={id,materialNo:'',productName:'',description:'',note:''};issues.push(issue)}
  if(text!==undefined){
    const previousProduct=[issue.productName,issue.materialNo].filter(Boolean).join(' / ');
    issue.note=InspectionNotes.hasText(text)?text:'';
    const parsed=InspectionNotes.present({note:issue.note});
    const heading=parsed.product||/^\s*品名\s*\/\s*(?:货号|料号)/.test(issue.note);
    const product=parsed.product;
    // Editing a description must not erase the old record's searchable name and code.
    if(!heading||product!==previousProduct){
      const pair=product?.split(' / ');
      issue.productName=pair?.length===2?pair[0].trim():'';
      issue.materialNo=pair?.length===2?pair[1].trim():'';
    }
    const description=[];
    const body=parsed.description;
    for(const line of body.split('\n')){
      const field=line.match(/^\s*(料号|品名)\s*[:：](.*)$/);
      if(field){
        const key=field[1]==='料号'?'materialNo':'productName';
        if(!issue[key]){issue[key]=field[2].trim();continue}
      }
      description.push(line);
    }
    issue.description=description.join('\n');
  }
  r.note=issues.map(i=>i.note).filter(Boolean).join('\n\n');
}
function pruneEmptyIssue(r,id){
  const index=r.issues?.findIndex(i=>i.id===id&&!i.note);
  if(index>=0&&!InspectionNotes.photos(r,id).length){
    r.issues.splice(index,1);
    for(const rating of [r.rating,r._correction,r._rateBase])unlinkMissingIssues(r,rating);
    cache(r);
  }
}
function openNoteEditor(){
  const list=InspectionNotes.list(active);
  active._issueId??=list[0]?.id||uid();
  const current=list.find(i=>i.id===active._issueId);
  const editor=$('noteText');
  editor.value=InspectionNotes.editorNote(current);
  if(!current?.note){
    const start=InspectionNotes.template.indexOf('\n');
    editor.setSelectionRange(start,start);
  }
  $('deleteIssue').hidden=$('nextIssue').hidden=!current;
  renderSavedNotes();
}
function renderSavedNotes(){
  const list=InspectionNotes.list(active),current=list.find(i=>i.id===active._issueId);
  const folded=$('issueNotebook'),following=$('followingIssues');folded.replaceChildren();following.replaceChildren();
  const index=current?list.indexOf(current):list.length;
  const {element}=SupplierDetail;
  for(const [n,i] of list.entries()){
    if(i===current)continue;
    const row=element('div','','saved-note'),edit=button('',()=>{if(!busy&&!processing)switchIssue(i.id)});
    const {product,description}=InspectionNotes.present(i),count=InspectionNotes.photos(active,i.id).length;
    const number=`第 ${n+1} 条`;
    edit.className='saved-note-body';
    const text=description||product||'现场照片';
    const reference=description?product:'',photos=count?`${count} 张照片`:'';
    const preview=element('span',text,'saved-note-preview');
    if(reference)preview.append(element('small',` · ${reference}`));
    edit.append(element('small',String(n+1).padStart(2,'0')),preview);
    if(count)edit.append(element('small',`${count} 张`));
    edit.setAttribute('aria-label',`编辑${number}随手记：${[text,reference,photos].filter(Boolean).join('，')}`);
    const actions=element('details','','saved-note-actions'),more=element('summary','⋯');
    actions.setAttribute('name','saved-note-actions');
    more.setAttribute('aria-label',`${number}随手记的更多操作`);
    const remove=button('删除',()=>{
      actions.open=false;more.focus({preventScroll:true});removeIssue(i.id);
    });
    remove.setAttribute('aria-label',`删除${number}随手记`);
    actions.append(more,remove);row.append(edit,actions);
    (n<index?folded:following).append(row);
  }
  $('noteLabel').textContent=list.length?`随手记 · 第 ${index+1} 条`:'验货随手记（选填）';
}
document.addEventListener('click',e=>{
  const actions=document.querySelector('.saved-note-actions[open]');
  if(actions&&!actions.contains(e.target))actions.open=false;
});
$('memo').addEventListener('keydown',e=>{
  const actions=e.target.closest('.saved-note-actions[open]');
  if(e.key==='Escape'&&actions){actions.open=false;actions.querySelector('summary').focus()}
});
function switchIssue(id){
  const editor=$('noteText');
  if(noteComposing)editor.blur();
  pruneEmptyIssue(active,active._issueId);
  active._issueId=id;delete active._selection;
  openNoteEditor();editor.focus({preventScroll:true});
  paintPhotos();cache(active,false);scheduleNoteReveal();
}
let noteComposing=false;
$('noteText').oncompositionstart=()=>{noteComposing=true};
$('noteText').oncompositionend=()=>{noteComposing=false};
$('memo').addEventListener(window.PointerEvent?'pointerdown':'mousedown',e=>{
  if(e.button===0&&!noteComposing&&document.activeElement===$('noteText')&&e.target.closest('#nextIssue,.saved-note-body'))
    e.preventDefault();
});
$('nextIssue').onclick=()=>switchIssue(uid());
function removeIssue(id){
  if(busy||processing)return;
  const index=InspectionNotes.list(active).findIndex(i=>i.id===id);
  if(index<0)return;
  $('memoMore').open=false;
  if(!confirm(`删除第 ${index+1} 条随手记？所属照片和评分项对它的引用也会移除。`))return;
  active.photos=active.photos.filter(p=>p.issueId!==id);
  updateIssue(active,id,'');
  pruneEmptyIssue(active,id);
  if(active._issueId!==id){renderSavedNotes();return}
  delete active._issueId;active._writing=false;setWriting(false);
  openNoteEditor();paintPhotos();cache(active);
}
$('deleteIssue').onclick=()=>removeIssue(active._issueId);
// Keep submit actions out of reach while editing, including after keyboard dismissal.
const mobileIntake=matchMedia('(max-width:600px), (hover:none) and (max-height:520px)');
const noteTools=$('attachIssue').parentElement;
function placeNoteTools(){
  const actions=$('writingActions');
  if(mobileIntake.matches&&!actions.hidden){
    if(noteTools.parentElement!==actions)actions.prepend(noteTools);
  }else if(noteTools.parentElement!==$('notePaper'))$('notePaper').append(noteTools);
}
mobileIntake.addEventListener('change',placeNoteTools);
let noteRevealFrame=0;
function scheduleNoteReveal(){
  if(noteRevealFrame||!mobileIntake.matches||document.activeElement!==$('noteText'))return;
  noteRevealFrame=requestAnimationFrame(()=>{
    noteRevealFrame=0;
    if(page!=='memo'||document.activeElement!==$('noteText')||(window.visualViewport?.scale??1)!==1)return;
    const area=$('memo').querySelector('.intake-scroll'),bounds=area.getBoundingClientRect();
    const field=$('noteText').getBoundingClientRect();
    // Scroll the notebook only, by just enough to reveal the active editor.
    if(field.top<bounds.top+4||field.height>bounds.height-8)area.scrollTop+=field.top-bounds.top-4;
    else if(field.bottom>bounds.bottom-4)area.scrollTop+=field.bottom-bounds.bottom+4;
  });
}
function setWriting(writing){
  if(!writing&&document.activeElement===$('noteText'))$('noteText').blur();
  $('memoSubmit').hidden=writing;
  $('writingActions').hidden=!writing;
  placeNoteTools();
}
$('noteText').onfocus=()=>{
  setWriting(true);scheduleNoteReveal();
  if(!active._writing){active._writing=true;cache(active,false)}
};
$('endWriting').onclick=()=>{
  pruneEmptyIssue(active,active._issueId);
  openNoteEditor();
  active._writing=false;cache(active,false);setWriting(false);$('attachIssue').focus({preventScroll:true});
};
$('noteText').oninput=e=>{
  updateIssue(active,active._issueId,e.target.value);
  $('deleteIssue').hidden=$('nextIssue').hidden=!InspectionNotes.list(active).some(i=>i.id===active._issueId);
  active._selection=[e.target.selectionStart,e.target.selectionEnd];
  cache(active);
};
for(const stage of ['entry','memo']){
  const area=$(stage).querySelector('.intake-scroll');
  area.addEventListener('scroll',()=>{
    if(page!==stage||!active||!substantive(active))return;
    const r=active;r._scroll??={};
    if(r._scroll[stage]===area.scrollTop)return;
    r._scroll[stage]=area.scrollTop;
    const s=localState(r);clearTimeout(s.scrollTimer);
    s.scrollTimer=setTimeout(()=>{s.scrollTimer=null;cache(r,false)},180);
  },{passive:true});
}
$('pendingWork').ontoggle=()=>{
  updatePendingWork();
  if($('pendingWork').open)refresh().catch(()=>{});
};
function checkpoint(){
  if(active&&Session.workspace&&substantive(active)){
    const s=localState(active);
    if(s.scrollTimer){clearTimeout(s.scrollTimer);s.scrollTimer=null;cache(active,false)}
    persist(active).catch(()=>{});
  }
}
window.iqcCanLeave=()=>{
  if(!Session.workspace)return true;
  checkpoint();
  const documents=new Set([...records.values(),...branches,active].filter(Boolean));
  if(processing||busy||submitting||[...documents].some(r=>{
    const s=localState(r);return s.error||s.pending||s.saved!==s.ticket;
  })){
    tell('本机尚未保存完整，请先完成保存或重试。');
    return false;
  }
  return true;
};
document.addEventListener('visibilitychange',()=>{if(document.hidden)checkpoint();else wakeQueue()});
window.addEventListener('pagehide',checkpoint);
window.addEventListener('beforeunload',e=>{
  if(!active||page==='home')return;
  const s=localState(active);
  if(processing||s.pending||s.error||s.saved!==s.ticket){e.preventDefault();e.returnValue=''}
});
window.addEventListener('pageshow',wakeQueue);
document.addEventListener('pointerdown',()=>{
  navigator.storage?.persist?.().catch(()=>{});
},{once:true});
async function startIntake(){
  await Session.start();deviceSpace=Session.workspace;
  const params=new URLSearchParams(location.search),id=params.get('record'),photoId=params.get('photo');
  if(params.has('space')&&params.get('space')!==deviceSpace)throw Error('此账号无权打开这条记录链接');
  let last,localError,migrationErrors=[];
  try{
    for(const r of await DraftStore.list(deviceSpace))records.set(r.id,r);
    migrationErrors=await migrateLegacy();
    branches=await DraftStore.branches(deviceSpace);
    suppliers=await DraftStore.setting(deviceSpace,'suppliers')||[];
    last=await DraftStore.setting(deviceSpace,'last');
  }catch(e){localError=e}
  warmStandard().catch(()=>{});
  if(id&&(!records.has(id)||(!params.get('copy')&&!pendingStatus(records.get(id))))){
    const notice=document.createElement('p');notice.id='recordNotice';notice.setAttribute('role','status');
    document.querySelector('main').hidden=true;document.body.prepend(notice);notice.textContent='正在读取指定记录…';
    let unavailable=false;
    try{await reconcile(id)}catch{unavailable=true;serviceOffline=true}
    if(!records.has(id)){
      notice.textContent=unavailable?'本机没有这笔记录，联网后可重试。':'此账号没有这笔记录。';
      const back=document.createElement('a');back.href='./?view=entry';back.textContent='返回登记';
      notice.append(button('重试',()=>location.reload()),back);wakeQueue();return;
    }
    notice.remove();document.querySelector('main').hidden=false;
  }
  const lastId=typeof last==='string'?last:last?.id,copy=params.get('copy')||(!id&&last?.copy);
  const newSupplier=!id&&params.get('newArrival');
  const newEntry=!id&&!newSupplier&&params.get('view')==='new';
  const home=!id&&!newSupplier&&!newEntry;
  let initial;
  if(home||newEntry)initial=fresh();
  else if(newSupplier){
    initial=fresh();
    try{rememberSupplier((await Session.arrivals(newSupplier)).supplier)}catch{serviceOffline=true}
    const supplier=suppliers.find(s=>String(s.id)===newSupplier);
    if(supplier){initial.supplier=supplier.name;if(supplier.scope)initial.factory=supplier.scope}
    else history.replaceState(null,'','./');
  }else initial=copy?branches.find(r=>r.id===(id||lastId)&&r._branch===copy):records.get(id||lastId)||fresh();
  if(!initial)throw Error('本机没有此保留副本，请从登记页核对主版本');
  const view=id&&params.get('view');
  const origin=params.get('fromSupplier')||newSupplier;
  if(origin)archiveOrigin={id:initial.id,supplier:origin,direct:view==='rate'};
  let stage=initial._page||(initial._rev?'memo':'entry');
  if(['entry','memo','score'].includes(view))stage=view;
  if(view==='rate')stage=initial._rateBase!==undefined?'score':'memo';
  openRecord(initial,home?'home':photoId?'memo':stage,{remember:!home});
  document.querySelector('main').inert=false;
  if(localError){localState(active).error=localError;drawSaveState();tell('本机存储未能读取，请检查可用空间和浏览器权限。')}
  if(migrationErrors?.length)tell(`${migrationErrors.length} 条旧缓存无法解析，原数据已保留；其他记录可继续使用。`);
  try{
    await refresh();
    if(id&&records.has(id)&&active===initial&&!substantive(initial))openRecord(records.get(id),'memo');
  }catch{serviceOffline=true;if($('rateDialog').open)showRateArchive(active)}
  const photo=active.photos.find(p=>(p.remoteId||p.id)===photoId);
  if(photo&&Session.workspace)await inspectPhoto(active,photo);
  if(view==='rate'&&active===initial&&!photoId&&page==='memo'){
    active._writing=false;setWriting(false);
    await proceeding(()=>finish(true));
  }
  wakeQueue();drawSaveState();
}
startIntake().catch(e=>Session.lock(e.message));
