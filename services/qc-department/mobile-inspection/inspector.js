/* Inspector drafts share the existing markup canvas. Only confirmed frames enter the outbox. */
const Inspector = (() => {
  let session, committing, syncing=false, syncRequested=false, jobs=[];
  const ua=navigator.userAgent || '';
  const ios=/iP(?:hone|ad|od)/i.test(ua)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1);
  const embedded=/MicroMessenger|wxwork|DingTalk|QQ\/|MQQBrowser|;\s*wv\)|FxiOS|Firefox/i.test(ua);
  const androidChromium=/\) Chrome\/[\d.]+ (?:Mobile )?Safari\/[\d.]+(?: EdgA\/[\d.]+)?$/i;
  const backupBrowser=!ios&&!embedded && /Android|HarmonyOS|OpenHarmony|HuaweiBrowser/i.test(ua)
    && (androidChromium.test(ua)||/HuaweiBrowser\//i.test(ua));
  function transact(fn){
    return new Promise((resolve,reject)=>{
      const tx=db.transaction('inspector_queue','readwrite');
      fn(tx.objectStore('inspector_queue'));
      tx.oncomplete=resolve;tx.onabort=()=>reject(tx.error||Error('手机存储空间不足'));
    });
  }
  async function reload(){
    const req=db.transaction('inspector_queue').objectStore('inspector_queue').getAll();
    jobs=await new Promise((resolve,reject)=>{req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error);});
    jobs.sort((a,b)=>a.time-b.time);
    renderList();
  }
  function galleryFrames(row){
    const queue=jobs.filter(j=>j.entry===row.id);
    const hidden=new Set(queue.filter(j=>j.cancelUpload&&!j.error).map(j=>j.id));
    const saved=row.photos.filter(p=>!hidden.has(p.captureKey));
    const known=new Set(saved.map(p=>p.captureKey));
    return [...saved,...queue.filter(j=>j.blob&&!hidden.has(j.id)&&!known.has(j.id)).map(j=>({...j,queued:true}))];
  }
  function card(row,html){
    const count=galleryFrames(row).length;
    if(!count)return html;
    return `<div class="capture-card">${html}<button data-gallery="${escapeHtml(row.id)}" aria-label="查看 ${count} 张照片">${icon('images')} ${count}</button></div>`;
  }
  function status(row){
    const pending=jobs.filter(j=>j.entry===row.id);
    if(!pending.length)return {kind:'ok',text:'已同步'};
    if(pending.some(j=>j.error||j.conflict))return {kind:'error',text:'待处理'};
    return {kind:'busy',text:`待同步 ${pending.length}`};
  }
  function summary(){
    $('sync-summary').hidden=!jobs.length;
    $('sync-summary').textContent=jobs.length?`${jobs.length} 项待处理 · ${jobs.find(j=>j.error)?.error || (jobs.some(j=>j.conflict)?'点此确认验货结果':'点此重试同步')}`:'';
  }
  function backup(p,row){
    if(!backupBrowser||p.source!=='camera'||p.downloadAttempted)return;
    try{
      const a=document.createElement('a'),url=URL.createObjectURL(p.blob);
      const safe=value=>String(value||'').replace(/[^\w\u4e00-\u9fa5-]+/g,'_').slice(0,24);
      const ext=p.blob.type.split('/')[1]?.replace('jpeg','jpg');
      a.href=url;a.rel='noopener';a.download=`QC_${safe(row.po)}_${safe(row.sku)}_${p.id.slice(0,8)}.${safe(ext||'jpg')}`;
      document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);
      p.downloadAttempted=true;
    }catch{/* A rejected download must never block the inspection save. */}
  }
  function start(row,gallery){
    if(committing)return;
    // A failed or interrupted editor must not let another task replace an unconfirmed capture.
    if(session?.frames.some(p=>p.draft)){
      if(!sheet.open)drawEditor();
      return;
    }
    const frames=gallery?galleryFrames(row):[];
    if(gallery&&!frames.length)return;
    session={row,frames,index:0,mode:gallery?'view':'edit',result:row.result,expected:row.result,changed:false};
    if(gallery){
      drawViewer();
    }else $('inspector-camera').click();
  }
  function topBar(title,detail,close){
    const bar=document.createElement('header');
    bar.className='inspector-top-bar';
    bar.innerHTML='<div><strong></strong><small></small></div><span></span><button type="button" aria-label="关闭">×</button>';
    bar.querySelector('strong').textContent=title;
    bar.querySelector('small').textContent=detail;
    bar.querySelector('button').onclick=close;
    $('sheet-content').prepend(bar);
    return bar;
  }
  function drawEditor(){
    const s=session,p=s.frames[s.index],row=s.row;
    try{
      showPhoto(p,row);
    }catch{
      // The original File can still be confirmed even if markup or preview failed to load.
      showSheet(p.name,`<p class="photo-markup-status" role="status">标注暂不可用，点“完成”可保存原照片。</p>
        <div class="photo-markup-stage"><img class="photo-preview" alt="验货照片"></div>`);
      sheet.classList.add('photo-markup-sheet');
      const image=$('sheet-content').querySelector('img');
      const unavailable=()=>{
        image.closest('#sheet-content')?.querySelector('[role=status]')?.replaceChildren('无法预览，点“完成”可保存原照片。');
        image.remove();
      };
      image.onerror=unavailable;
      try{image.src=photoUrl(p);}catch{unavailable();}
    }
    sheet.classList.add('inspector-edit-sheet');
    const title=[row.customer,row.po,row.sku,row.returned].filter(Boolean).join(' · ');
    $('sheet-title').textContent=title;
    topBar(row.customer,[row.po,row.sku,row.returned].filter(Boolean).join(' · '),()=>finish());
    const content=$('sheet-content');
    const tools=content.querySelector('.photo-markup-tools');
    if(tools)content.append(tools);
    const controls=document.createElement('section');
    controls.className='inspector-edit-dock';
    controls.innerHTML=`<div class="inspector-result-line"><small>验货结果</small><div class="results" role="group" aria-label="验货结果">${resultValues.map(value=>`<button data-choice="${value}" data-judgment="${value}" aria-pressed="${s.result===value}">${value}</button>`).join('')}</div></div>
      <div class="capture-actions"><button class="secondary" data-pick>重拍</button><button class="secondary" data-next>继续拍</button><button class="primary" data-finish>完成</button></div>`;
    content.append(controls);
    controls.onclick=e=>{
      const b=e.target.closest('button');
      if(!b||committing)return;
      if(b.dataset.choice){
        s.result=b.dataset.choice;s.changed=true;
        controls.querySelectorAll('[data-choice]').forEach(el=>el.setAttribute('aria-pressed',String(el===b)));
      }
      if(b.hasAttribute('data-pick')){
        s.replace=p.id;$('inspector-camera').click();
      }
      if(b.hasAttribute('data-next'))finish(true);
      if(b.hasAttribute('data-finish'))finish();
    };
  }
  function closeView(){
    if(session?.mode!=='view')return;
    session.gallery?.destroy();
    session=null;
    closeSheet();
    releasePhotoUrls();
    sheet.classList.remove('inspector-view-sheet');
  }
  function drawViewer(){
    const s=session;
    s.gallery?.destroy();
    showSheet('验货照片','<div class="photo-markup-stage"><div class="gallery-track"></div></div>');
    sheet.classList.add('photo-markup-sheet','inspector-view-sheet');
    const bar=topBar('验货照片',[s.row.customer,s.row.po,s.row.sku].filter(Boolean).join(' · '),()=>closeView());
    const content=$('sheet-content'),stage=content.querySelector('.photo-markup-stage');
    const count=bar.querySelector('span');
    s.gallery=mountPhotoGallery(stage.firstChild,s.frames,s.index,index=>{
      s.index=index;
      count.textContent=`${index+1} / ${s.frames.length}`;
    });
    const footer=document.createElement('footer');
    footer.className='viewer-footer';
    if(s.frames.length>1){
      for(const [step,label] of [[-1,'上一张'],[1,'下一张']]){
        const button=document.createElement('button');
        button.type='button';button.className='viewer-step';button.dataset.step=step;
        button.setAttribute('aria-label',label);button.textContent=step<0?'‹':'›';
        button.onclick=()=>s.gallery.turn(step);
        footer.append(button);
      }
    }
    if(!s.row.submittedAt){
      footer.insertAdjacentHTML('beforeend','<button type="button" data-remove>删除照片</button>');
      footer.querySelector('[data-remove]').onclick=()=>confirmRemoval(s,s.frames[s.index]);
    }
    if(footer.childElementCount)content.append(footer);
  }
  function confirmRemoval(s,p){
    const dialog=document.createElement('dialog');
    dialog.className='inspector-confirm';dialog.setAttribute('aria-label','确认删除这张照片？');
    dialog.innerHTML='<form method="dialog"><strong>确认删除这张照片？</strong><div><button value="cancel" autofocus>取消</button><button value="remove">删除</button></div></form>';
    sheet.append(dialog);
    dialog.addEventListener('close',async()=>{
      dialog.remove();
      if(dialog.returnValue!=='remove'||session!==s)return;
      const content=$('sheet-content');content.inert=true;
      try{
        await removeFrame(s.row,p);
        if(session!==s)return;
        s.frames=galleryFrames(s.row);
        if(!s.frames.length)closeView();
        else{s.index=Math.min(s.index,s.frames.length-1);drawViewer();}
      }catch(e){alert('未能删除，请核对照片后重试：'+e.message);}
      finally{content.inert=false;}
    },{once:true});
    dialog.showModal();
  }
  async function cacheEntry(result){
    const row=rows.find(r=>r.id===result.id);
    if(row&&row.revision<=result.revision){
      Object.assign(row,remote.convert(result));localUpdate++;await localWriteRows([row]);
    }
  }
  async function removeFrame(row,p){
    let serverId=p.id;
    if(p.queued){
      // A lost upload response need not mean the server missed the photo.
      // Never discard its retry key until the server copy is accounted for.
      let found=false;
      await transact(store=>{
        const get=store.get(p.id);
        get.onsuccess=()=>{
          const job=get.result;
          if(!job?.blob)return;
          found=true;
          if(job.attempted===false)store.delete(job.id);
          else store.put({id:job.id,entry:job.entry,time:job.time,cancelUpload:true});
        };
      });
      if(found){await reload();void sync();return;}
      const latest=await remote.api('/sheet/entries/'+encodeURIComponent(row.id));
      await cacheEntry(latest);
      serverId=latest.photos.find(photo=>photo.captureKey===p.id)?.id;
    }
    if(serverId){
      const path='/sheet/entries/'+encodeURIComponent(row.id);
      try{await cacheEntry(await remote.api(path+'/inspector-remove-photo',{photoId:serverId}));}
      catch(e){if(e.status!==404)throw e;await cacheEntry(await remote.api(path));}
    }
    await reload();
  }
  async function receive(e){
    const input=e.currentTarget,files=[...input.files],s=session;
    input.value='';
    if(!files.length||!s)return;
    if(committing)await committing;
    if(!session||s!==session)return;
    if(files.some(file=>!file.size||file.size>maxPhotoBytes)||files.length+s.frames.filter(p=>p.draft).length>50){
      alert('单图最多 10 MB，每单最多 50 张。');return;
    }
    const frames=files.map(blob=>({id:newPhotoId(),blob,name:blob.name||'验货.jpg',source:input.id==='inspector-camera'?'camera':'album',annotations:[],draft:true}));
    if(s.replace){
      const i=s.frames.findIndex(p=>p.id===s.replace);
      if(i>=0)s.frames.splice(i,1);
      s.replace=null;
    }
    if(!s.frames.some(p=>p.draft))s.frames=[];
    s.index=s.frames.length;s.frames.push(...frames);drawEditor();
  }
  function finish(next=false){
    if(committing||!session)return committing;
    const s=session,row=s.row,frames=s.frames.filter(p=>p.draft);
    const wanted=s.changed?s.result:'';
    const entries=frames.map((p,i)=>{
      backup(p,row);
      const problemTexts=p.annotations.filter(m=>m.type==='text'&&m.syncProblem!==false).map(m=>m.text.trim());
      const annotations=p.annotations.map(({syncProblem,...mark})=>mark);
      return {id:p.id,entry:row.id,time:Date.now()+i/100,blob:p.blob,name:p.name,annotations,problemTexts,result:wanted,expectedResult:s.expected,attempted:false};
    });
    if(!entries.length&&s.changed)entries.push({id:newPhotoId(),entry:row.id,time:Date.now(),result:wanted,expectedResult:s.expected});
    // Start IndexedDB first; launch camera in the originating user gesture.
    const write=entries.length?transact(store=>entries.forEach(j=>store.put(j))):Promise.resolve();
    committing=write.then(async()=>{
      s.frames=s.frames.filter(p=>!p.draft);s.changed=false;
      releasePhotoUrls();
      if(!next)session=null;
      sheet.classList.remove('inspector-edit-sheet');closeSheet();
      await reload();void sync();
    }).catch(error=>{alert('手机保存失败，草稿仍在：'+error.message);}).finally(()=>{committing=null;});
    if(next)$('inspector-camera').click();
    return committing;
  }
  async function sync(){
    if(!db||navigator.onLine===false)return;
    if(syncing){syncRequested=true;return;}
    syncing=true;
    try{
      for(const pending of [...jobs]){
        let job;
        await transact(store=>{
          const get=store.get(pending.id);
          get.onsuccess=()=>{
            if(!get.result||get.result.conflict||get.result.error)return;
            job=get.result;
            if(job.blob&&!job.attempted)store.put({...job,attempted:true});
          };
        });
        if(!job)continue;
        try{
          const path='/sheet/entries/'+encodeURIComponent(job.entry);
          if(job.cancelUpload){
            await cacheEntry(await remote.api(path+'/inspector-remove-photo',{photoId:'inspector:'+job.id}));
            await transact(st=>st.delete(job.id));
            continue;
          }
          const data={result:job.result,expectedResult:job.expectedResult};
          let result;
          if(job.blob){
            result=await remote.api(path+'/inspector-capture',{...data,requestKey:job.id,name:job.name,content:await remote.readFile(job.blob),annotations:job.annotations,problemTexts:job.problemTexts});
          }else result=await remote.api(path+'/inspector-result',{...data,force:Boolean(job.force)});
          await cacheEntry(result);
          await transact(st=>{
            const get=st.get(job.id);
            get.onsuccess=()=>{
              if(!get.result||get.result.cancelUpload)return;
              if(result.resultConflict)st.put({id:job.id,time:job.time,entry:job.entry,result:job.result,conflict:result.resultConflict});
              else st.delete(job.id);
            };
          });
        }catch(e){
          if(!e.status||e.status>=500)break;
          if(e.status===409 && e.detail?.wantedResult){
            await transact(st=>st.put({...job,conflict:e.detail}));
          }else await transact(st=>{
            const get=st.get(job.id);
            get.onsuccess=()=>{
              if(get.result&&get.result.cancelUpload===job.cancelUpload)
                st.put({...get.result,error:e.message,closed:e.status===404 || (e.status===409 && /记录已提交审核或已完成/.test(e.message))});
            };
          });
        }
      }
    }finally{
      try{await reload();}finally{
        syncing=false;
        if(syncRequested){syncRequested=false;void sync();}
      }
    }
  }
  async function review(){
    const closed=jobs.find(j=>j.closed && j.error && !j.deferred) ||
      (!jobs.some(j=>j.conflict || (j.error && !j.closed)) &&
        jobs.filter(j=>j.closed && j.error).sort((a,b)=>(a.heldAt||0)-(b.heldAt||0))[0]);
    if(closed){
      showSheet('任务已关闭',`<p>${escapeHtml(closed.name||'验货结果')} · ${escapeHtml(closed.error)}</p><p>此项仍保存在手机。可保留，或放弃这项未同步的内容。</p>
        <div class="sheet-actions"><button data-hold>保留草稿</button><button data-retry>重新同步</button><button data-discard>放弃此项</button></div>`);
      $('sheet-content').onclick=async e=>{
        if(!e.target.matches('[data-hold],[data-retry],[data-discard]'))return;
        if(e.target.hasAttribute('data-discard')){
          if(!confirm('确认放弃这项未同步内容？此操作无法撤销。'))return;
          await transact(st=>st.delete(closed.id));
        }else if(e.target.hasAttribute('data-retry')){
          await transact(st=>st.put({...closed,error:'',closed:false,deferred:false}));
        }else{
          const nextOrder=jobs.reduce((max,job)=>Math.max(max,job.heldAt||0),0)+1;
          await transact(st=>st.put({...closed,deferred:true,heldAt:nextOrder}));
        }
        $('sheet-content').onclick=null;closeSheet();await reload();
        if(e.target.hasAttribute('data-retry'))void sync();
      };
      return;
    }
    const job=jobs.find(j=>j.conflict);
    if(job){
      const conflict=job.conflict;
      showSheet('核对验货结果',`<p>${escapeHtml(rows.find(r=>r.id===job.entry)?.po||'')} · 照片无需重传</p><div class="sheet-actions"><button data-keep>保留系统：${escapeHtml(conflict.serverResult||'未判定')}</button><button data-force>改为我的：${escapeHtml(conflict.wantedResult)}</button></div>`);
      $('sheet-content').onclick=async e=>{
        if(!e.target.matches('[data-keep],[data-force]'))return;
        await transact(st=>e.target.hasAttribute('data-keep')?st.delete(job.id):st.put({...job,conflict:null,expectedResult:conflict.serverResult,force:true}));
        $('sheet-content').onclick=null;closeSheet();await reload();void sync();
      };
    }else{
      await transact(st=>jobs.filter(j=>j.error&&!j.closed).forEach(j=>st.put({...j,error:''})));
      await reload();void sync();
    }
  }
  async function init(){
    app.classList.add('mode-inspector');
    const headline=document.createElement('div');
    headline.className='inspector-list-heading';
    headline.innerHTML='<strong>现场验货</strong><small>点任务拍照</small>';
    $('tasks').querySelector('.search-header').prepend(headline);
    $('inspector-camera').onchange=$('inspector-album').onchange=receive;
    $('inspector-camera').oncancel=()=>{if(session)session.replace=null;};
    app.addEventListener('click',e=>{
      const id=e.target.closest('[data-gallery]')?.dataset.gallery;
      if(id)start(rows.find(r=>r.id===id),true);
    });
    $('sync-summary').onclick=review;
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)void sync();});
    await reload();
  }
  return {card,status,summary,start,finish,sync,init,closeView,
    get hasDraft(){return Boolean(committing || session?.frames.some(photo=>photo.draft));},
    get mode(){
    if(sheet.classList.contains('inspector-edit-sheet'))return 'edit';
    if(sheet.classList.contains('inspector-view-sheet'))return 'view';
    return null;
  }};
})();
