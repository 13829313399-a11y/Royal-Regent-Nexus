'use strict';
// Documents, their outbox and newly acquired files are committed in one transaction.
// Revision checks also cover browsers without Web Locks and overlapping tabs.
const DraftStore = (() => {
  let opening,obsolete=false;
  function database(){
    if(obsolete)return Promise.reject(Error('本机存储已更新，请重新打开登记页'));
    if(!opening)opening=new Promise((resolve,reject)=>{
      const resetVersion=Session.trialResetVersion;
      // A different workspace on this origin can also open the existing, upgraded store.
      function open(version){
        const req=indexedDB.open('iqc-intake-files',version);
        req.onupgradeneeded=event=>{
          const db=req.result;
          for(const name of ['files','documents','photos','settings','branches']){
            if(!db.objectStoreNames.contains(name))db.createObjectStore(name);
          }
          if(resetVersion&&event.oldVersion){
            for(const name of ['documents','photos','settings','branches']){
              req.transaction.objectStore(name).delete(range(['phone-demo']));
            }
          }
        };
        req.onerror=()=>{
          if(!resetVersion&&version&&req.error.name==='VersionError')open();
          else reject(req.error);
        };
        req.onblocked=()=>reject(Error('请关闭其他旧版登记页，再重试保存'));
        req.onsuccess=()=>{
          const db=req.result;
          db.onversionchange=()=>{obsolete=true;db.close();opening=null};
          resolve(db);
        };
      }
      open(resetVersion||2);
    }).catch(e=>{opening=null;throw e});
    return opening;
  }
  async function transaction(names,mode,run){
    const db=await database();
    return new Promise((resolve,reject)=>{
      const tx=db.transaction(names,mode);
      let result,reason;
      const done=value=>{result=value},abort=error=>{reason=error;tx.abort()};
      tx.oncomplete=()=>resolve(result);
      tx.onabort=()=>reject(reason||tx.error||Error('本机存储事务未完成'));
      try{run(tx,done,abort)}catch(e){abort(e)}
    });
  }
  function range(prefix){return IDBKeyRange.bound(prefix,[...prefix,[]])}
  function read(store,key,many=false){
    return transaction([store],'readonly',(tx,done)=>{
      const req=tx.objectStore(store)[many?'getAll':'get'](key);req.onsuccess=()=>done(req.result);
    });
  }
  function save(space,record,expected,files){
    return transaction(['documents','photos'],'readwrite',(tx,done,abort)=>{
      const docs=tx.objectStore('documents'),key=[space,record.id],req=docs.get(key);
      req.onsuccess=()=>{
        if((req.result?._localRev||0)!==expected){
          const error=Error('另一窗口已保存此任务，本窗口的版本单独保留');error.localConflict=true;abort(error);return;
        }
        record._localRev=expected+1;docs.put(record,key);
        for(const [id,file] of files)tx.objectStore('photos').put(file,[...key,id]);
        done(record._localRev);
      };
    });
  }
  function branch(space,r,files,from){
    return transaction(['branches','photos'],'readwrite',(tx,done,abort)=>{
      const branches=tx.objectStore('branches'),photos=tx.objectStore('photos'),key=[space,r.id,r._branch];
      const request=branches.get(key);
      request.onsuccess=()=>{
        if((request.result?._branchRev||0)!==(r._branchRev||0)){
          abort(Object.assign(Error('保留版本已被另一窗口修改'),{localConflict:true}));return;
        }
        if(from&&from!==r._branch){
          const cursor=photos.openCursor(range([space,r.id]));
          cursor.onsuccess=()=>{
            const item=cursor.result;if(!item)return;
            if(item.key[3]===from&&!files.has(item.key[2]))photos.put(item.value,[space,r.id,item.key[2],r._branch]);
            item.continue();
          };
        }
        for(const [id,file] of files)photos.put(file,[space,r.id,id,r._branch]);
        r._branchRev=(r._branchRev||0)+1;branches.put(r,key);done(r._branchRev);
      };
    });
  }
  async function freeArchived(space,except){
    const docs=await read('documents',range([space]),true);
    for(const r of docs){
      if(r.id===except||!r._rev)continue;
      await transaction(['documents','photos','branches'],'readwrite',tx=>{
        const key=[space,r.id],req=tx.objectStore('documents').get(key);
        req.onsuccess=()=>{
          const current=req.result;
          if(!current||current._dirty||current._flight||current._jobs?.length)return;
          const archived=new Set(current._archiveBody?.photos?.map(p=>p.id));
          const branches=tx.objectStore('branches').count(range(key));
          branches.onsuccess=()=>{
            if(branches.result)return;
            const cursor=tx.objectStore('photos').openCursor(range(key));
            cursor.onsuccess=()=>{
              const item=cursor.result;if(!item)return;
              if(item.key.length===3&&item.value.sent&&archived.has(item.value.uploadId||item.key[2]))item.delete();
              item.continue();
            };
          };
        };
      });
    }
  }
  function adopt(space,b,main,backupId){
    return transaction(['documents','branches','photos'],'readwrite',(tx,done,abort)=>{
      const docs=tx.objectStore('documents'),copies=tx.objectStore('branches'),photos=tx.objectStore('photos');
      const key=[space,b.id],master=docs.get(key),source=copies.get([...key,b._branch]);
      source.onsuccess=()=>{
        const old=master.result,promoted=source.result;
        if(!old||!promoted||old._localRev!==main._localRev||promoted._branchRev!==b._branchRev){
          abort(Error('版本已改变，请重新核对'));return;
        }
        if(old._jobs?.length||old._flight||old._dirty||old._blocked){
          abort(Error('主版本仍有未确认的请求，请先处理主版本；此副本仍保留'));return;
        }
        const backup={...old,_branch:backupId,_branchRev:1};
        copies.put(backup,[...key,backupId]);
        const sourceId=promoted._branch;
        for(const field of ['_branch','_branchRev','_flight','_jobs','_blocked','_importKey'])delete promoted[field];
        Object.assign(promoted,{_localRev:old._localRev+1,_rev:old._rev,_draftRev:old._draftRev,
          _archiveBody:old._archiveBody,_officialRating:old._officialRating,_version:(old._version||0)+1,_dirty:true});
        if(old._officialRating?.state==='submitted'){
          const chosen=promoted._correction||promoted.rating;
          if(chosen&&(chosen.standard.version!==old._officialRating.standard.version||
             JSON.stringify(chosen.standard.items.map(f=>[f.key,f.max]))!==JSON.stringify(old._officialRating.standard.items.map(f=>[f.key,f.max])))){
            abort(Error('评分项目不兼容，原版本保留，请逐项核对'));return;
          }
           const issueIds=new Set(InspectionNotes.list(promoted).map(i=>i.id));
           if(Object.values(old._officialRating.items).some(i=>i.issueIds?.some(id=>!issueIds.has(id)))){
             abort(Error('此副本缺少正式扣分使用的问题，请保留副本并在主版本核对'));return;
           }
           if(chosen&&old._officialRating.standard.items.some(f=>{
             const official=old._officialRating.items[f.key],candidate=chosen.items[f.key];
              return official.score!==candidate.score||(official.reason||'')!==(candidate.reason||'')||
                JSON.stringify(official.issueIds||[])!==JSON.stringify(candidate.issueIds||[]);
           })){
            promoted._correction={...clone(old._officialRating),items:clone(chosen.items),state:'draft',
              total:chosen.total,subtotal:chosen.subtotal,passed:null};
          }else delete promoted._correction;
          promoted.rating=clone(old._officialRating);
        }
        const cursor=photos.openCursor(range(key));
        cursor.onsuccess=()=>{
          const item=cursor.result;if(!item)return;
          if(item.key[3]===sourceId){
            const baseKey=item.key.slice(0,3),existing=photos.get(baseKey),file=item.value;
            existing.onsuccess=()=>{
              if(existing.result)photos.put(existing.result,[...baseKey,backupId]);
              photos.put(file,baseKey);
            };
          }
          item.continue();
        };
        docs.put(promoted,key);done(promoted);
      };
    });
  }
  // Commit the cursor and its pending invalidations together. Reject stale tab writes.
  function checkpoint(space,previous,next){
    return transaction(['settings'],'readwrite',(tx,done,abort)=>{
      const store=tx.objectStore('settings'),key=[space,'sync-v2'],request=store.get(key);
      request.onsuccess=()=>{
        if(request.result?.cursor!==previous){abort(Error('另一窗口已刷新，请重试'));return}
        store.put(next,key);
      };
    });
  }
  function discard(space,{id,_branch:tab,_branchRev,_localRev}){
    return transaction(['documents','branches','photos','settings'],'readwrite',(tx,done,abort)=>{
      const key=[space,id],docs=tx.objectStore('documents'),copies=tx.objectStore('branches');
      const photos=tx.objectStore('photos'),store=tab?copies:docs,target=tab?[...key,tab]:key;
      const get=store.get(target);
      get.onsuccess=()=>{
        const current=get.result;
        if(current&&(tab?current._branchRev!==_branchRev:current._localRev!==_localRev)){
          abort(Error('另一窗口已修改这笔草稿，请刷新后核对'));return;
        }
        store.delete(target);
        // Copies may still read the main version's images as their fallback.
        const main=docs.count(key),remaining=copies.count(range(key));
        remaining.onsuccess=()=>{
          if(!main.result&&!remaining.result){photos.delete(range(key));return}
          if(!tab)return;
          const cursor=photos.openKeyCursor(range(key));
          cursor.onsuccess=()=>{
            const item=cursor.result;if(!item)return;
            if(item.key[3]===tab)photos.delete(item.key);
            item.continue();
          };
        };
        const settings=tx.objectStore('settings'),last=settings.get([space,'last']);
        last.onsuccess=()=>{
          const saved=last.result;
          if((!tab&&saved===id)||(saved?.id===id&&saved.copy===tab))settings.delete([space,'last']);
        };
      };
    });
  }
  return {save,branch,freeArchived,adopt,checkpoint,discard,
    hydrate:(space,rid,pid,data)=>transaction(['photos'],'readwrite',tx=>{
      const store=tx.objectStore('photos'),key=[space,rid,pid],req=store.count(key);
      req.onsuccess=()=>{if(!req.result)store.put(data,key)};
    }),
    list:space=>read('documents',range([space]),true),
    branches:space=>read('branches',range([space]),true),
    file:async(space,rid,pid,tab)=>(tab&&await read('photos',[space,rid,pid,tab]))||read('photos',[space,rid,pid]),
    legacyFile:id=>read('files',id),
    setting:(space,key)=>read('settings',[space,key]),
    initialSetting:(space,key,value)=>transaction(['settings'],'readwrite',(tx,done)=>{
      const store=tx.objectStore('settings'),id=[space,key],read=store.get(id);
      read.onsuccess=()=>{
        if(read.result===undefined)store.add(value,id);
        done(read.result??value);
      };
    }),
    set:(space,key,value)=>transaction(['settings'],'readwrite',tx=>tx.objectStore('settings').put(value,[space,key])),
    get:(space,id)=>read('documents',[space,id])};
})();
