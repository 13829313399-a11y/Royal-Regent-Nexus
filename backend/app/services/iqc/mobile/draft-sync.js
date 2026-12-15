'use strict';
const records=new Map(), writes=new Map(), timers=new Map(), memory=new WeakMap();
const clone=value=>JSON.parse(JSON.stringify(value));
let deviceSpace='',serviceOffline=false;
function localState(r){
  if(!memory.has(r))memory.set(r,{ticket:0,saved:0,files:new Map(),attempt:0});
  return memory.get(r);
}
function substantive(r){
  return !!(r._version||r._rev||r._draftRev||r.supplier||r.note||r.photos.length||r.rating||r.sessions);
}
function setTimer(r,delay){
  clearTimeout(timers.get(r.id));
  if(!Session.workspace||r._blocked||r._branch||localState(r).error||localState(r).discarding)return;
  timers.set(r.id,setTimeout(()=>sync(r).catch(()=>{}),delay));
}
function cache(r,changed=true,files=[]){
  const s=localState(r);
  if(s.discarded)return;
  if(changed){delete r._dismissed;r._dirty=true;r._version=(r._version||0)+1}
  if(!r._branch)records.set(r.id,r);
  s.ticket++;
  for(const [id,data] of files)s.files.set(id,data);
  if(s.error&&s.files.size){
    const keep=new Set([...r.photos,...(r._jobs||[]).flatMap(job=>job.record.photos)].map(p=>p.id));
    for(const id of s.files.keys())if(!keep.has(id))s.files.delete(id);
  }
  persist(r).catch(()=>{});
  if(changed)setTimer(r,700);
  drawSaveState();
}
async function persist(r){
  const s=localState(r);
  if(s.pending)return s.pending;
  if(s.saved===s.ticket)return;
  const space=deviceSpace;
  s.pending=(async()=>{
    while(s.saved!==s.ticket){
      const ticket=s.ticket,files=new Map(s.files),snapshot=clone(r);
      const firstSave=!r._localRev&&!r._branch;
      try{
        if(r._branch)r._branchRev=await DraftStore.branch(space,snapshot,files);
        else r._localRev=await DraftStore.save(space,snapshot,r._localRev||0,files);
      }catch(e){
        if(!e.localConflict)throw e;
        const prior=r._branch;
        snapshot._branch=uid();snapshot._branchRev=0;
        const rev=await DraftStore.branch(space,snapshot,files,prior);
        r._branch=snapshot._branch;r._branchRev=rev;
        const main=await DraftStore.get(space,r.id);
        if(main)records.set(r.id,main);else records.delete(r.id);
        branches=await DraftStore.branches(space);
      }
      if(firstSave&&active===r&&Session.workspace===space)rememberRecord(r);
      for(const [id,data] of files)if(s.files.get(id)===data)s.files.delete(id);
      if(s.error&&(r._dirty||r._jobs?.length)){s.error=null;setTimer(r,700)}
      s.saved=ticket;s.error=null;
    }
  })().catch(e=>{s.error=e;throw e}).finally(()=>{s.pending=null;drawSaveState()});
  drawSaveState();
  return s.pending;
}
function getFile(r,p){
  return localState(r).files.get(p.id)||DraftStore.file(deviceSpace,r.id,p.id,r._branch);
}
function preparedFile(r,p){
  const s=localState(r);s.preparing??=new Map();
  if(s.preparing.has(p.id))return s.preparing.get(p.id);
  const task=(async()=>{
    await persist(r);
    const data=await getFile(r,p);
    if(!data){
      if(p.state==='ready')return;
      throw Object.assign(Error('本机缺少待传照片，请重拍或移除此张'),{photoProblem:p.id});
    }
    if(data.sent||data.archive?.size<PHOTO_BYTE_LIMIT)return data;
    const original=data.original||data.archive;
    let prepared;
    try{prepared=await preparePhoto(original)}catch(e){
      throw Object.assign(Error(`${original?.name||'照片'} 未能处理，请重试或重拍：${e.message}`),{photoProblem:p.id});
    }
    const result={...prepared,original,uploadId:data.uploadId||(data.archive?uid():p.id)};
    const live=r.photos.find(item=>item.id===p.id);
    if(live)Object.assign(live,{w:result.w,h:result.h,size:result.archive.size});
    cache(r,false,[[p.id,result]]);await persist(r);return result;
  })().finally(()=>s.preparing.delete(p.id));
  s.preparing.set(p.id,task);return task;
}
function business(r){
  return clone(Object.fromEntries(Object.entries(r).filter(([key])=>!key.startsWith('_'))));
}
function progress(r){
  return {page:r._page,index:r._index,review:r._review,correction:r._correction,rateBase:r._rateBase,
    issueId:r._issueId,writing:r._writing,
    newSupplier:r._newSupplier,newSupplierScope:r._newSupplierScope,supplierEdited:r._supplierEdited};
}
function restoreProgress(r,p){
  Object.assign(r,{_page:p.page,_index:p.index,_review:p.review,_correction:p.correction,_rateBase:p.rateBase,
    _issueId:p.issueId,_writing:p.writing,
    _newSupplier:p.newSupplier,_newSupplierScope:p.newSupplierScope,_supplierEdited:p.supplierEdited});
}
function queueArchive(r,intent='intake'){
  if(r._branch||r._blocked)throw Error('请先核对冲突或修复失败项，再提交归档');
  const record=business(r);
  const job={record,correct:intent==='correction',newSupplier:confirmedNewSupplier(r)};
  if(intent==='intake'){
    const previous=r._jobs?.at(-1)?.record||r._archiveBody;
    const rating=previous?previous.rating:r._officialRating;
    if(rating){record.rating=clone(rating);unlinkMissingIssues(record,record.rating)}else delete record.rating;
    // Older offline drafts may know the official revision but lack its rating snapshot.
    if(r._rev&&!r._archiveBody&&r._officialRating===undefined)job.keepArchivedRating=true;
  }
  r._jobs??=[];
  if(JSON.stringify(r._jobs.at(-1))!==JSON.stringify(job))r._jobs.push(job);
  cache(r);
  return persist(r);
}
async function materialize(r,record){
  const result=clone(record),photos=[];
  for(const p of result.photos){
    let data=await preparedFile(r,p);
    if(data&&!data.sent){
      const id=data.uploadId||p.id;
      try{
        await uploadBinary(mediaURL(r.id,id),data.archive,percent=>{
          const el=$('progress-'+p.id);if(el)el.textContent=`上传 ${percent}%`;
        });
      }catch(e){if([400,409,413,415].includes(e.status))e.photoProblem=p.id;throw e}
      data={...data,sent:true};
      const live=r.photos.find(item=>item.id===p.id);
      if(live)Object.assign(live,{state:'ready',remoteId:id,w:data.w,h:data.h,size:data.archive.size});
      cache(r,false,[[p.id,data]]);await persist(r);
    }
    const photo={...p,id:data?.uploadId||p.remoteId||p.id,state:'ready'};
    delete photo.remoteId;delete photo.replaceId;delete photo.error;
    if(data?.archive)Object.assign(photo,{size:data.archive.size,w:data.w??p.w,h:data.h??p.h});
    photos.push(photo);
  }
  result.photos=photos;return result;
}
async function drain(r){
  const s=localState(r);
  // The exact request and its precondition go to disk BEFORE it goes on the wire.
  // A lost response is replayed before taking a snapshot of any later edits.
  while(r._dirty||r._jobs?.length||r._flight){
    await persist(r);
    if(r._branch||s.discarding)return;
    if(deviceSpace!==Session.requireScope())throw Error('账号已切换');
    if(!r._flight){
      const job=r._jobs?.[0],version=r._version||0;
      const view=clone(progress(r)),source=job?.record||business(r);
      let record,localIds;
      if((job?.correct||job?.keepArchivedRating)&&!r._archiveBody){
        const row=await Session.record(r.id);
        if(!row.editable||row.rev!==r._rev)throw Object.assign(Error('正式版本已改变，请先核对'),{status:409});
        r._archiveBody=row.record;
      }
      if(job?.correct){
        // A correction updates only the score; the official notes and photos stay together.
        record={...clone(r._archiveBody),rating:source.rating};
        localIds=Object.fromEntries(r.photos.map(p=>[p.remoteId||p.id,p.id]));
      }else{
        record=await materialize(r,source);
        if(job?.keepArchivedRating){
          if(r._archiveBody.rating){record.rating=clone(r._archiveBody.rating);unlinkMissingIssues(record,record.rating)}else delete record.rating;
        }
        localIds=Object.fromEntries(record.photos.map((p,i)=>[p.id,source.photos[i].id]));
      }
      if(r._branch||s.discarding)return;
      const body=job?record:{record,progress:view,baseRev:r._rev||0};
      r._flight={archive:!!job,correct:job?.correct,newSupplier:job?.newSupplier,
        rev:(job?r._rev:r._draftRev)||0,draftRev:r._draftRev||0,version,body,localIds};
      cache(r,false);await persist(r);
    }
    if(r._branch)return;
    const f=r._flight,path=f.archive?'records':'drafts';
    const headers={'If-Match':String(f.rev),'Content-Type':'application/json'};
    if(f.archive&&f.draftRev!==undefined)headers['X-IQC-Draft-Revision']=String(f.draftRev);
    if(f.correct)headers['X-IQC-Correct-Score']='1';
    if(f.reviewedRule)headers['X-IQC-Reviewed-Rule']=encodeURIComponent(f.reviewedRule);
    if(f.newSupplier)headers['X-IQC-New-Supplier']='1';
    let ack;
    try{ack=await Session.api(`./api/${path}/${r.id}`,{method:'PUT',headers,body:JSON.stringify(f.body)})}
    catch(e){
      if(e.code!=='missing_media'){e.rejectedFlight=[400,409,413,415].includes(e.status);throw e}
      const localId=f.localIds?.[e.photo]||e.photo,file=await getFile(r,{id:localId});
      if(!file?.archive||file.archive.size>=PHOTO_BYTE_LIMIT)throw Object.assign(e,{photoProblem:localId,rejectedFlight:true});
      try{await uploadBinary(mediaURL(r.id,e.photo),file.archive,()=>{})}catch(repair){
        if([400,409,413,415].includes(repair.status))Object.assign(repair,{photoProblem:localId,rejectedFlight:true});
        throw repair;
      }
      continue;
    }
    if(ack.id!==r.id||!Number.isSafeInteger(ack.rev)||ack.rev<1||ack.rev<f.rev)throw Error('服务未确认这笔完整记录');
    serviceOffline=false;
    if(f.archive){
      r._rev=ack.rev;r._officialRating=ack.rating??null;r._jobs.shift();r._dirty=true;
      r._archiveBody=clone(f.body);
      if(ack.rating)r._archiveBody.rating=clone(ack.rating);
      if(ack.supplier){r._supplierId=ack.supplier.id;rememberSupplier(ack.supplier)}
    }else{
      r._draftRev=ack.rev;r._dirty=f.version!==r._version;
    }
    delete r._flight;delete r._blocked;
    cache(r,false);await persist(r);
  }
  s.attempt=0;
}
function sync(r){
  if(writes.has(r.id))return writes.get(r.id);
  if(!Session.workspace||r._blocked||r._branch||localState(r).error||localState(r).discarding)return Promise.resolve();
  const task=drain(r).catch(async e=>{
    const s=localState(r);
    if(!s.error&&Session.workspace){
      if([400,409,413,415].includes(e.status)||e.photoProblem){
        r._blocked={status:e.status,code:e.code,message:e.message,photo:e.photoProblem,rejectedFlight:e.rejectedFlight};cache(r,false);await persist(r);
      }else{
        serviceOffline=true;
        setTimer(r,Math.min(60000,1500*2**Math.min(6,s.attempt++))+Math.random()*500);
      }
    }
    throw e;
  }).finally(()=>{
    writes.delete(r.id);drawSaveState();updatePendingWork();updateHomeReceipt(r);
    if(active===r&&Session.workspace){
      if(page==='score')drawRating();
      else paintPhotos();
    }
  });
  writes.set(r.id,task);drawSaveState();return task;
}
function wakeQueue(){
  if(!Session.workspace)return;
  for(const r of records.values())if(r._dirty||r._jobs?.length||r._flight)setTimer(r,0);
}
window.addEventListener('online',wakeQueue);
window.addEventListener('iqc-locked',()=>{for(const timer of timers.values())clearTimeout(timer)});
