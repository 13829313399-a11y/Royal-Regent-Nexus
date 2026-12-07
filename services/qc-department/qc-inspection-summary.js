/* Read-only archive UI. All filtering, identity, and approval are server-owned. */
(function (root) {
  'use strict';
  const base='api/inspection-summary/', labels={approved:'已审核',completed:'已完成',archived:'已归档',unverified:'历史待核实',withdrawn:'归档已撤回'};
  const state={filters:{dateBasis:'report',year:'',month:'',day:'',search:'',type:'',page:1,pageSize:30},data:null,sequence:0,busy:false};
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const display=v=>v===undefined||v===null||v===''?'—':esc(v);
  const time=v=>root.QcInspectionAudit.time(v);
  const canDelete=()=>Boolean(root.__QC_NEXUS?.workflow?.delete);
  const requestKey=()=>root.crypto?.randomUUID?.()||Array.from((root.crypto?.getRandomValues?.(new Uint8Array(16))||Array.from({length:16},()=>Math.floor(Math.random()*256))),x=>x.toString(16).padStart(2,'0')).join('');
  const dateSource=row=>({qc_manual:'QC人工填写',schedule:'计划日期补位'}[row.inspectionDateSource]||(row.inspectionDateSource===null?'日期缺失':'历史未标记'));
  let timer,activeDetail=null,activePhoto=null;
  async function api(path,body){
    const response=await root.fetch(base+path,body===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const data=await response.json().catch(()=>({}));
    if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'读取失败，请稍后重试');
    return data;
  }
  const query=()=>new URLSearchParams(Object.entries(state.filters).filter(([,v])=>v!=='')).toString();
  function shell(){
    const el=root.document.getElementById('qsum-root');if(!el||el.dataset.ready)return;
    el.dataset.ready='1';
    el.innerHTML=`
      <div class="qsum-workspace">
        <div class="qsum-toolbar">
          <div class="qsum-filter-bar">
            <div class="qsum-date-filters" role="group" aria-label="验货日期筛选">
              <select id="qsum-year" aria-label="汇总年份"></select>
              <select id="qsum-month" aria-label="汇总月份"></select>
              <select id="qsum-day" aria-label="汇总日期"></select>
            </div>
            <div class="qsum-select">
              <select id="qsum-type" aria-label="验货类型"><option value="">验货类型</option><option>客验</option><option>行验</option><option>待确认</option></select>
            </div>
            <label class="qsum-search">
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/></svg>
              <input id="qsum-search" type="search" placeholder="搜索汇总" title="客户 / 库号 / 订单 / 货号" aria-label="搜索验货汇总">
            </label>
            <button type="button" class="btn btn-secondary" id="qsum-reset">重置</button>
          </div>
          <div class="qsum-actions">
            <p id="qsum-totals" hidden>审核记录：<strong id="qsum-review-count"></strong> 条</p>
            ${canDelete()?'<button type="button" class="btn btn-secondary qsum-danger-outline" id="qsum-manage-batches">管理历史导入批次</button>':''}
            <button type="button" class="btn btn-secondary" id="qsum-import">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13 3h4l4 4v14H7v-4M7 9V3h6v5h5M3 13h11m-4-4 4 4-4 4"/></svg>历史导入
            </button>
            <button type="button" class="btn btn-secondary" id="qsum-refresh" aria-label="刷新数据" title="刷新数据">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 7v5h-5M20 12a8 8 0 1 0-2 5M20 7l-3-3"/></svg>
            </button>
          </div>
        </div>
        <p id="qsum-message" role="status" aria-live="polite"></p>
        <div class="qsum-results">
          <div class="qsum-table-wrap" role="region" aria-label="验货汇总表格" tabindex="0">
            <table class="qsum-table">
              <thead><tr><th scope="col" aria-sort="ascending">验货日期 ↑</th><th scope="col">客户</th><th scope="col">库号</th><th scope="col">货号</th><th scope="col">验货类型</th><th scope="col">验货结果</th><th scope="col">归档状态</th><th scope="col">操作</th></tr></thead>
              <tbody id="qsum-body"></tbody>
            </table>
          </div>
          <div class="qsum-footer">
            <span id="qsum-count"></span>
            <div><button type="button" class="btn btn-secondary" id="qsum-prev">上一页</button><span id="qsum-page"></span><button type="button" class="btn btn-secondary" id="qsum-next">下一页</button></div>
          </div>
        </div>
      </div>
      <input id="qsum-file" type="file" accept=".xls,.xlsx" hidden>`;
    ['year','month','day','type'].forEach(key=>root.document.getElementById('qsum-'+key).addEventListener('change',event=>{
      state.filters[key]=event.target.value;if(key==='year')state.filters.month=state.filters.day='';if(key==='month')state.filters.day='';state.filters.page=1;controls();void load();
    }));
    root.document.getElementById('qsum-search').addEventListener('input',event=>{state.filters.search=event.target.value;state.filters.page=1;updateReset();clearTimeout(timer);timer=setTimeout(load,250);});
    root.document.getElementById('qsum-reset').onclick=()=>{Object.assign(state.filters,{year:'',month:'',day:'',search:'',type:'',page:1});root.document.getElementById('qsum-search').value='';controls();void load();};
    root.document.getElementById('qsum-refresh').onclick=load;
    root.document.getElementById('qsum-prev').onclick=()=>{state.filters.page--;void load();};
    root.document.getElementById('qsum-next').onclick=()=>{state.filters.page++;void load();};
    root.document.getElementById('qsum-body').onclick=event=>{const button=event.target.closest('[data-summary-id]');if(button)void details(button.dataset.summaryId);};
    root.document.getElementById('qsum-import').onclick=()=>root.document.getElementById('qsum-file').click();
    const manageBatches=root.document.getElementById('qsum-manage-batches');
    if(manageBatches)manageBatches.onclick=()=>void openBatchManager();
    root.document.getElementById('qsum-file').onchange=event=>{const file=event.target.files[0];event.target.value='';if(file)void preview(file);};
    root.document.getElementById('qsum-import').hidden=!root.__QC_NEXUS?.summaryImportAllowed;
    controls();
  }
  function updateReset(){
    const {year,month,day,search,type}=state.filters;
    root.document.getElementById('qsum-reset').hidden=!(year||month||day||search||type);
  }
  function controls(){
    updateReset();
    const f=state.filters;
    const options=(id,values,empty,disabled=false)=>{const el=root.document.getElementById('qsum-'+id);el.innerHTML=`<option value="">${empty}</option>`+values.map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join('');el.value=f[id];el.disabled=disabled;};
    options('year',state.data?.years||[],'全部年份');
    options('month',Array.from({length:12},(_,i)=>String(i+1)),'全部月份',!f.year);
    const days=f.year&&f.month?new Date(Date.UTC(Number(f.year),Number(f.month),0)).getUTCDate():0;
    options('day',Array.from({length:days},(_,i)=>String(i+1)),'全部日期',!f.month);
    root.document.getElementById('qsum-type').value=f.type;
  }
  function message(text,error=false){const el=root.document.getElementById('qsum-message');if(el){el.textContent=text;el.classList.toggle('qsum-error',error);}}
  async function load(){
    shell();const sequence=++state.sequence;message('正在读取汇总…');
    const totals = root.document.getElementById('qsum-totals');
    const body = root.document.getElementById('qsum-body');
    const emptyMessage = '没有符合条件的记录。可调整筛选，或预览历史工作簿。';
    const previousEmpty = body.querySelector?.('qc-empty-state');
    if(previousEmpty){
      previousEmpty.parentElement.classList.remove('qc-empty-cell');
      previousEmpty.parentElement.textContent=emptyMessage;
    }
    try{
      const data=await api('records?'+query());if(sequence!==state.sequence)return;state.data=data;state.filters.page=data.page;controls();
      const scene=data.total===0&&!data.items.length&&root.QcEmptyState?.markup('summary',emptyMessage);
      body.innerHTML=data.items.length?data.items.map(row=>`<tr><td>${display(row.reportDate ?? row.inspectionDate)}</td><td title="${esc(root.QcInspectionAudit.hint(row))}">${display(row.customer)}${row.entryId?root.QcInspectionAudit.badge(row):''}</td><td>${display(row.stockNo)}</td><td>${display(row.productNo)}</td><td>${display(row.inspectionType)}</td><td><span class="qsum-result ${['PASS','FAIL','REJ'].includes(row.result)?'qsum-'+row.result.toLowerCase():''}">${display(row.result)}</span></td><td><span class="qsum-state">${labels[row.status]||display(row.status)}</span></td><td><button class="btn btn-secondary qsum-detail-link" data-summary-id="${esc(row.id)}" aria-label="查看 ${esc(row.customer)} ${esc(row.productNo)} 详情">查看详情</button></td></tr>`).join(''):'<tr><td colspan="8" class="qsum-empty'+(scene?' qc-empty-cell':'')+'">'+(scene||emptyMessage)+'</td></tr>';
      root.QcInspectionAudit.bind(root.document.getElementById('qsum-body'));
      const pages=Math.max(1,Math.ceil(data.total/data.pageSize));
      root.document.getElementById('qsum-count').textContent=`共 ${data.total} 条`;
      root.document.getElementById('qsum-page').textContent=`${data.page} / ${pages}`;
      root.document.getElementById('qsum-prev').disabled=data.page<=1;root.document.getElementById('qsum-next').disabled=data.page>=pages;
      const totalRecords = Object.values(data.counts).reduce((sum, count) => sum + count, 0);
      root.document.getElementById('qsum-review-count').textContent = totalRecords;
      totals.hidden = false;
      message(data.unknownDates ? `${data.unknownDates} 条缺少可用验货日期，选择具体年月日时不计入` : '');
    }catch(error){if(sequence===state.sequence){totals.hidden=true;message(error.message+'；点击刷新可重试。',true);root.document.getElementById('qsum-body').innerHTML='<tr><td colspan="8" class="qsum-empty">读取未完成，未显示旧筛选结果。</td></tr>';}}
  }
  function dialog(title,body){
    const trigger=root.document.activeElement,el=root.document.createElement('dialog');el.className='qwf-dialog qsum-dialog';el.setAttribute('aria-label',title);
    el.innerHTML=`<header><strong>${esc(title)}</strong><button class="btn btn-secondary" data-close aria-label="关闭">关闭</button></header><div class="qwf-dialog-body">${body}</div>`;
    root.document.body.append(el);el.querySelector('[data-close]').onclick=()=>el.close();el.addEventListener('cancel',event=>{if(state.busy)event.preventDefault();});el.addEventListener('close',()=>{el.remove();trigger?.focus();});el.showModal();return el;
  }
  function bindPhotoErrors(el){
    el.querySelectorAll('img').forEach(img=>{
      const error=img.parentElement.querySelector('[data-photo-error]');
      const show=()=>{if(error)error.hidden=false;};
      img.addEventListener('error',show);img.addEventListener('load',()=>{if(error)error.hidden=true;});
      if(img.complete&&!img.naturalWidth)show();
    });
  }
  function photoMarkup(dialog,viewport,img,saveAnnotations,guideAllowed){
    const doc=dialog.ownerDocument;
    const shapes=root.QcPhotoShapes,editable=Boolean(saveAnnotations&&shapes);
    const svg=name=>doc.createElementNS('http://www.w3.org/2000/svg',name);
    const layer=svg('svg');
    layer.classList.add('qsum-photo-annotations');
    layer.setAttribute('aria-hidden','true');
    img.after(layer);
    let photo,marks=[],mode='browse',drawing=null,ready=false,saving=false,pendingWrite=null,afterSave=null;
    const history=shapes?.history();
    const isDirty=()=>editable&&!shapes.equal(marks,photo?.annotations);
    const toolbar=doc.createElement('div');
    let undoButton,redoButton,feedback,retryButton,guide,text;
    const actor=root.__QC_NEXUS?.inspector?.id;
    if(editable){
      toolbar.className='qis-photo-markup-toolbar';
      toolbar.setAttribute('role','group');
      toolbar.setAttribute('aria-label','照片标记');
      toolbar.innerHTML=shapes.toolButtons;
      feedback=doc.createElement('div');
      feedback.className='qis-photo-markup-feedback';
      feedback.setAttribute('role','status');
      feedback.hidden=true;
      feedback.innerHTML='<span></span> <button type="button" data-mark-retry hidden>重试</button>';
      viewport.before(toolbar,feedback);
      if(guideAllowed)guide=root.QcGlassGuide?.photo(toolbar,{actor});
      dialog.addEventListener('close',()=>guide?.destroy(),{once:true});
      retryButton=feedback.querySelector('[data-mark-retry]');
      retryButton.onclick=saveMarks;
      undoButton=toolbar.querySelector('[data-mark-undo]');
      redoButton=toolbar.querySelector('[data-mark-redo]');
      text=shapes.textEditor({parent:dialog,surface:viewport,binHost:viewport,image:img,layer,
        button:toolbar.querySelector('[data-mark-text]'),mobile:false,read:()=>marks,target:()=>photo?.id,
        edit:next=>alter('edit',next),selectBrowse:()=>selectTool('browse'),redraw,message});
      function selectTool(next){
        if(afterSave)return;
        mode=next;
        if(mode!=='browse')guide?.fade();
        redraw();
      }
      for(const button of toolbar.querySelectorAll('[data-mark-tool]')){
        button.onclick=()=>selectTool(button.dataset.markTool);
      }
      undoButton.onclick=()=>alter('undo');
      redoButton.onclick=()=>alter('redo');
    }
    function message(text,retry=false){
      if(!feedback)return;
      feedback.firstElementChild.textContent=text;
      feedback.hidden=!text;
      retryButton.hidden=!retry;
    }
    async function saveMarks(){
      if(saving||!pendingWrite&&!isDirty())return;
      saving=true;
      message('');
      try{
        while(pendingWrite||isDirty()){
          // Retry an unacknowledged snapshot first: the server may have saved it before the connection failed.
          pendingWrite??={photoId:photo.id,annotationVersion:photo.annotationVersion||0,annotations:marks};
          const updated=await saveAnnotations(pendingWrite);
          Object.assign(photo,updated);
          pendingWrite=null;
        }
      }catch(error){
        const changed=error.status===409;
        message('照片标记未能自动保存。'+(error.message||'请检查连接后重试。')+
          (changed?' 请重新打开照片核对系统中的标记。':''),!changed);
      }finally{
        saving=false;
        const action=afterSave;
        afterSave=null;
        if(!pendingWrite&&!isDirty()&&!text?.composing&&action){action();return;}
        controls();
      }
    }
    function editMarks(next){
      marks=next;
      message('');
      void saveMarks();
      return true;
    }
    function alter(action,next){
      if(drawing||text?.active||afterSave)return false;
      let ok=false;
      if(action==='edit')ok=history.edit(marks,next,editMarks);
      else{ok=history[action](marks,editMarks);if(ok)text.reset();}
      redraw();
      return ok;
    }
    function controls(){
      if(!editable)return;
      toolbar.hidden=Boolean(photo?.annotationLocked);
      const interactive=ready&&!afterSave&&!photo?.annotationLocked;
      viewport.classList.toggle('is-marking',mode!=='browse'&&interactive);
      for(const button of toolbar.querySelectorAll('[data-mark-tool]')){
        button.setAttribute('aria-pressed',String(mode===button.dataset.markTool));
        button.disabled=!interactive;
      }
      text.controls(interactive,mode==='browse');
      undoButton.disabled=!interactive||!history.canUndo;
      redoButton.disabled=!interactive||!history.canRedo;
    }
    function paintMarks(){
      shapes?.paint(layer,img.naturalWidth,img.naturalHeight,drawing?[...marks,drawing.mark]:marks,text?.paint);
    }
    function redraw(){controls();paintMarks();}
    const fraction=(distance,dimension)=>Math.round(Math.max(0,Math.min(1,distance/dimension))*1e6)/1e6;
    const point=(event,bounds)=>[fraction(event.clientX-bounds.left,bounds.width),fraction(event.clientY-bounds.top,bounds.height)];
    function cancel(){
      text?.cancel();
      if(!drawing)return;
      drawing=null;paintMarks();
    }
    return {
      layer,
      get browsing(){return mode==='browse'&&!text?.active&&!text?.composing;},
      get pending(){return saving||Boolean(drawing)||text?.active||text?.composing||Boolean(pendingWrite)||isDirty();},
      get drawing(){return Boolean(drawing)||text?.active;},
      leave(action){
        if(text?.composing)return;
        if(saving){afterSave=action;cancel();controls();return;}
        if((pendingWrite||isDirty())&&!root.confirm('此照片有未同步的标记。放弃这些修改？'))return;
        cancel();action();
      },
      retry(){if(retryButton&&!retryButton.hidden)void saveMarks();},
      show(next){
        afterSave=null;
        if(photo!==next){
          photo=next;marks=photo.annotations||[];mode='browse';history?.reset(marks);text?.reset();pendingWrite=null;message('');
        }
        ready=false;layer.style.visibility='hidden';cancel();controls();
      },
      load(){
        ready=true;
        layer.setAttribute('viewBox',`0 0 ${img.naturalWidth} ${img.naturalHeight}`);
        layer.style.width=img.style.width;layer.style.height=img.style.height;
        redraw();
      },
      fail(){ready=false;layer.style.visibility='hidden';cancel();controls();},
      cancel,
      start(event){
        if(afterSave||photo?.annotationLocked)return false;
        if(text?.start(event))return true;
        if(!ready||!editable||mode==='browse'||event.target!==img||event.button!==0)return false;
        if(!drawing&&marks.length<40){
          const bounds=img.getBoundingClientRect();
          if(bounds.width>0&&bounds.height>0){
            const [x,y]=point(event,bounds);
            drawing={id:event.pointerId,bounds,mark:{type:mode,x1:x,y1:y,x2:x,y2:y}};
            viewport.setPointerCapture?.(event.pointerId);
          }
        }else if(marks.length>=40){message('每张照片最多 40 笔标记');}
        event.preventDefault();return true;
      },
      move(event){
        if(text?.update(event))return true;
        if(drawing?.id!==event.pointerId||!drawing)return false;
        const [x,y]=point(event,drawing.bounds);
        Object.assign(drawing.mark,{x2:x,y2:y});paintMarks();return true;
      },
      finish(event,commit){
        if(text?.finish(event,commit))return true;
        if(drawing?.id!==event.pointerId||!drawing)return false;
        if(commit){
          this.move(event);
          const {mark,bounds}=drawing;
          const dx=(mark.x2-mark.x1)*bounds.width,dy=(mark.y2-mark.y1)*bounds.height;
          if(mark.type==='circle'?Math.abs(dx)>=4&&Math.abs(dy)>=4:Math.hypot(dx,dy)>=4){
            if(guideAllowed)root.QcGlassGuide?.completePhoto(actor);
            drawing=null;
            alter('edit',[...marks,mark]);return true;
          }
        }
        cancel();controls();return true;
      },
    };
  }

  function photoPreview(row,photos,start,detailDialog=null,trigger=root.document.activeElement,saveAnnotations=null,refreshPhotos=null){
    const embedded=row===null;
    const overlay=embedded||!detailDialog;
    if(!photos[start]||(!embedded&&!row.entryId)||(detailDialog&&!detailDialog.isConnected))return;
    if(activePhoto?.el.isConnected){activePhoto.el.focus();return;}
    const body=detailDialog?.querySelector('.qrd-content');
    const position=body&&{top:body.scrollTop,left:body.scrollLeft};
    const el=root.document.createElement('dialog');el.className='qsum-lightbox';el.setAttribute('aria-label','验货照片预览');
    el.innerHTML='<header><strong data-photo-title></strong><button type="button" data-photo-close aria-label="关闭照片预览">关闭</button></header><div class="qsum-lightbox-tools"><button type="button" data-photo-prev aria-label="上一张照片">← 上一张</button><button type="button" data-photo-next aria-label="下一张照片">下一张 →</button><button type="button" data-photo-minus aria-label="缩小照片">−</button><output data-photo-scale aria-live="polite">100%</output><button type="button" data-photo-plus aria-label="放大照片">＋</button><button type="button" data-photo-fit>适应窗口</button><button type="button" data-photo-original>查看原图</button><span data-photo-quality role="status"></span></div><div class="qsum-lightbox-viewport" tabindex="0" aria-label="照片区域，可滚轮缩放、捏合及拖动"><div class="qsum-lightbox-canvas"><img><p data-photo-error hidden role="alert">照片加载失败，请重试。</p></div></div><footer><span data-photo-name></span><button type="button" data-photo-retry hidden>重新加载照片</button></footer>';
    if(overlay){
      el.id=embedded?'wb-photo-viewer':'qis-photo-viewer';
      el.setAttribute('aria-description','滚轮缩放，拖动照片，点击暗处或按 Esc 关闭。');
    }
    const originalDownload=root.document.createElement('a');
    originalDownload.className='btn btn-secondary';
    originalDownload.dataset.photoDownload='';
    originalDownload.textContent='下载原文件';
    originalDownload.hidden=true;
    el.querySelector('footer').append(originalDownload);
    let actions;
    if(overlay){
      actions=root.document.createElement('div');
      actions.className='qis-photo-viewer-actions';
      if(embedded)actions.append(el.querySelector('[data-photo-retry]'));
      else{
        el.querySelector('[data-photo-close]').remove();
        for(const [action,label] of [['prev','‹'],['next','›'],['original'],['download'],['retry']]){
          const control=el.querySelector('[data-photo-'+action+']');
          if(label)control.textContent=label;
          actions.append(control);
        }
        actions.querySelector('[data-photo-prev]').hidden=actions.querySelector('[data-photo-next]').hidden=photos.length===1;
      }
      el.append(actions);
    }
    const updateActions=()=>{if(actions)actions.hidden=[...actions.children].every(control=>control.hidden);};
    root.document.body.append(el);
    let variant='preview',index=start,scale=1,fit=1,x=0,y=0,width=0,height=0,loaded=false,raf=null,closed=false,nativeGesture=null,lastPointer=null;
    const viewport=el.querySelector('.qsum-lightbox-viewport'),img=el.querySelector('img'),error=el.querySelector('[data-photo-error]'),retry=el.querySelector('[data-photo-retry]');
    const markup=embedded?null:photoMarkup(el,viewport,img,saveAnnotations,row.offerGuide);
    const pointers=new Map(),requestFrame=root.requestAnimationFrame?.bind(root)||((fn)=>root.setTimeout(fn,16));
    function bounds(){
      const w=img.naturalWidth*fit*scale,h=img.naturalHeight*fit*scale;
      x=w<=width?(width-w)/2:Math.max(width-w,Math.min(0,x));
      y=h<=height?(height-h)/2:Math.max(height-h,Math.min(0,y));
    }
    function paint(){
      if(!loaded||closed)return;bounds();
      el.querySelector('[data-photo-scale]').textContent=Math.round(scale*100)+'%';
      el.querySelector('[data-photo-minus]').disabled=scale<=1;el.querySelector('[data-photo-plus]').disabled=scale>=8;
      if(raf===null)raf=requestFrame(()=>{
        raf=null;if(closed||!loaded)return;
        const transform='translate3d('+x+'px,'+y+'px,0) scale('+(fit*scale)+')';
        img.style.transform=transform;
        if(markup){markup.layer.style.transform=transform;markup.layer.style.visibility='visible';}
      });
    }
    function resize(){
      const w=viewport.clientWidth,h=viewport.clientHeight;if(!loaded||!w||!h||w===width&&h===height)return;
      const oldFit=fit,oldW=width,oldH=height;width=w;height=h;
      fit=Math.min(1,Math.max(1,width-32)/img.naturalWidth,Math.max(1,height-32)/img.naturalHeight);
      if(oldW&&oldH){x=width/2-(oldW/2-x)*fit/oldFit;y=height/2-(oldH/2-y)*fit/oldFit;}
      paint();
    }
    function reset(){endNativeGesture();scale=1;x=0;y=0;paint();}
    function qualityLabel(photo){
      if(embedded)return '工作簿照片';
      if(variant==='preview')return photo.originalAvailable?'预览图':'预览图 · 原图不可用';
      return loaded?'原始高清图':'正在加载原图…';
    }
    function show(original=false,forceReload=false){
      variant=original===true?'original-display':'preview';
      if(closed)return;
      endNativeGesture();loaded=false;pointers.clear();lastPointer=null;scale=1;width=height=0;img.style.visibility='hidden';error.hidden=retry.hidden=true;
      const p=photos[index];
      markup?.show(p);
      img.alt=p.name||'验货照片';
      const originalButton=el.querySelector('[data-photo-original]');
      originalButton.hidden=embedded;
      if(embedded){
        if(forceReload)img.removeAttribute('src');
        img.src=p.src;
      }else{
        const path='api/inspection-sheet/entries/'+encodeURIComponent(row.entryId)+'/photos/'+encodeURIComponent(p.id);
        if(forceReload)img.removeAttribute('src');
        img.src=path+(variant==='preview'?'':'?variant='+variant);
        originalDownload.hidden=!p.originalAvailable;
        originalDownload.href=path+'?variant=original';
        originalDownload.download=p.name||'验货照片';
        originalButton.hidden=overlay&&!p.originalAvailable;
        originalButton.disabled=!p.originalAvailable;originalButton.textContent=variant==='preview'?'查看原图':'返回预览图';
      }
      el.querySelector('[data-photo-quality]').textContent=qualityLabel(p);
      el.querySelector('[data-photo-title]').textContent='验货照片 '+(index+1)+' / '+photos.length;
      el.querySelector('[data-photo-name]').textContent=p.name||'验货照片';
      el.querySelector('[data-photo-prev]').disabled=index===0;el.querySelector('[data-photo-next]').disabled=index===photos.length-1;
      updateActions();
    }
    function zoom(value,px=width/2,py=height/2){
      if(!loaded)return;const next=Math.max(1,Math.min(8,value)),ratio=next/scale;
      x=px-(px-x)*ratio;y=py-(py-y)*ratio;scale=next;paint();
    }
    img.onload=()=>{if(closed)return;loaded=true;error.hidden=retry.hidden=true;updateActions();el.querySelector('[data-photo-quality]').textContent=qualityLabel(photos[index]);img.style.width=img.naturalWidth+'px';img.style.height=img.naturalHeight+'px';img.style.visibility='visible';markup?.load();resize();reset();};
    img.onerror=()=>{if(closed)return;loaded=false;markup?.fail();error.hidden=retry.hidden=false;updateActions();el.querySelector('[data-photo-quality]').textContent=variant==='preview'?'预览图加载失败':'原图加载失败';};img.draggable=false;
    viewport.addEventListener('wheel',event=>{
      if(!loaded)return;event.preventDefault();if(nativeGesture||markup?.drawing)return;const rect=viewport.getBoundingClientRect();
      const units=event.deltaMode===1?16:event.deltaMode===2?height:1;
      zoom(scale*Math.exp(Math.max(-1,Math.min(1,-event.deltaY*units*(event.ctrlKey?.01:.002)))),event.clientX-rect.left,event.clientY-rect.top);
    },{passive:false});
    const local=event=>{const rect=viewport.getBoundingClientRect();return {x:event.clientX-rect.left,y:event.clientY-rect.top};};
    const inside=point=>Number.isFinite(point.x)&&Number.isFinite(point.y)&&point.x>=0&&point.y>=0&&point.x<=width&&point.y<=height;
    // WebKit trackpads use GestureEvent, not ctrl-wheel or two touch pointers.
    // Its scale is cumulative from gesturestart; keep one fixed image anchor.
    function endNativeGesture(){
      nativeGesture=null;
      root.document.removeEventListener('gesturechange',changeNativeGesture);
      root.document.removeEventListener('gestureend',finishNativeGesture);
      root.removeEventListener('blur',endNativeGesture);
    }
    function changeNativeGesture(event){
      if(!nativeGesture||closed)return;event.preventDefault();
      if(!Number.isFinite(event.scale)||event.scale<=0)return;
      const start=nativeGesture,next=Math.max(1,Math.min(8,start.scale*event.scale/start.gestureScale)),ratio=next/start.scale;
      x=start.focus.x-(start.focus.x-start.x)*ratio;y=start.focus.y-(start.focus.y-start.y)*ratio;scale=next;paint();
    }
    function finishNativeGesture(event){if(nativeGesture)event.preventDefault();endNativeGesture();}
    viewport.addEventListener('gesturestart',event=>{
      if(!loaded||closed)return;event.preventDefault();if(nativeGesture)return;
      markup?.cancel();
      const point=local(event),focus=inside(point)?point:inside(lastPointer||{})?lastPointer:{x:width/2,y:height/2};
      pointers.clear();viewport.classList.remove('is-dragging');
      nativeGesture={scale,x,y,focus,gestureScale:Number.isFinite(event.scale)&&event.scale>0?event.scale:1};
      root.document.addEventListener('gesturechange',changeNativeGesture,{passive:false});
      root.document.addEventListener('gestureend',finishNativeGesture,{passive:false});
      root.addEventListener('blur',endNativeGesture);
    },{passive:false});
    let pressedOnBackground=false;
    viewport.addEventListener('pointerdown',event=>{
      const textTarget=event.target.closest?.('[data-mark-text-index]');
      pressedOnBackground=overlay&&event.target!==img&&!textTarget&&!pointers.size&&event.button===0;
      if(!loaded||event.button>0||nativeGesture)return;
      if(markup?.start(event)){pressedOnBackground=false;return;}
      if(pressedOnBackground)return;
      event.preventDefault();viewport.focus({preventScroll:true});pointers.set(event.pointerId,local(event));viewport.setPointerCapture?.(event.pointerId);viewport.classList.add('is-dragging');});
    viewport.addEventListener('pointermove',event=>{
      const hover=local(event);if(inside(hover))lastPointer=hover;if(nativeGesture)return;
      if(markup?.move(event))return;
      if(!pointers.has(event.pointerId))return;event.preventDefault();const before=[...pointers.values()],old=pointers.get(event.pointerId),point=local(event);pointers.set(event.pointerId,point);
      if(pointers.size===1){x+=point.x-old.x;y+=point.y-old.y;paint();return;}
      const after=[...pointers.values()],mid=points=>({x:(points[0].x+points[1].x)/2,y:(points[0].y+points[1].y)/2}),distance=points=>Math.hypot(points[0].x-points[1].x,points[0].y-points[1].y);
      const a=mid(before),b=mid(after),d=distance(before),next=Math.max(1,Math.min(8,scale*(d>0?distance(after)/d:1))),ratio=next/scale;
      x=b.x-(a.x-x)*ratio;y=b.y-(a.y-y)*ratio;scale=next;paint();
    });
    const release=event=>{if(markup?.finish(event,event.type==='pointerup'))return;pointers.delete(event.pointerId);if(!pointers.size)viewport.classList.remove('is-dragging');};
    for(const name of ['pointerup','pointercancel','lostpointercapture'])viewport.addEventListener(name,release);
    const leavePhoto=action=>markup?markup.leave(action):action();
    const closePhoto=()=>leavePhoto(()=>{el.close();cleanup();});
    function stepPhoto(change){
      const next=index+change;
      if(next<0||next>=photos.length)return;
      leavePhoto(()=>{index=next;show();});
    }
    if(photos.length>1)root.bindPhotoSwipe?.(viewport,change=>{
      const next=(index+change+photos.length)%photos.length;
      stepPhoto(next-index);
    },()=>scale===1&&(!markup||markup.browsing)&&!nativeGesture);
    if(overlay){
      el.addEventListener('click',event=>{
        if(event.target===el||(pressedOnBackground&&event.target!==img&&viewport.contains(event.target)))closePhoto();
      });
      viewport.addEventListener('keydown',event=>{
        if(['+','=','-'].includes(event.key)){
          event.preventDefault();zoom(scale+(event.key==='-'?-.25:.25));
        }
      });
    }
    el.querySelector('[data-photo-close]')?.addEventListener('click',closePhoto);
    el.addEventListener('cancel',event=>{event.preventDefault();closePhoto();});
    el.querySelector('[data-photo-prev]').onclick=()=>stepPhoto(-1);
    el.querySelector('[data-photo-next]').onclick=()=>stepPhoto(1);
    el.querySelector('[data-photo-minus]').onclick=()=>zoom(scale-.25);el.querySelector('[data-photo-plus]').onclick=()=>zoom(scale+.25);
    let retrying=false;
    async function retryPhoto(){
      if(closed||retrying)return;
      const requestedIndex=index;
      if(embedded&&typeof refreshPhotos==='function'){
        retrying=true;retry.disabled=true;
        try{await refreshPhotos(photos,requestedIndex);}
        catch{/* Keep the retry button available if refreshing the preview fails. */}
        finally{retrying=false;if(!closed)retry.disabled=false;}
        if(closed||index!==requestedIndex)return;
      }
      show(variant!=='preview',true);
      if(embedded)viewport.focus({preventScroll:true});
    }
    el.querySelector('[data-photo-fit]').onclick=reset;retry.onclick=()=>{void retryPhoto();};el.querySelector('[data-photo-original]').onclick=()=>show(variant==='preview');
    el.addEventListener('keydown',event=>{if(event.key==='ArrowRight'&&index<photos.length-1){event.preventDefault();stepPhoto(1);}else if(event.key==='ArrowLeft'&&index>0){event.preventDefault();stepPhoto(-1);}});
    const observer=root.ResizeObserver?new root.ResizeObserver(resize):null;observer?.observe(viewport);
    const retryMarks=()=>markup?.retry();
    if(saveAnnotations)root.addEventListener('online',retryMarks);
    function cleanup(){
      if(closed)return;closed=true;endNativeGesture();observer?.disconnect();pointers.clear();
      root.removeEventListener('online',retryMarks);
      if(raf!==null)(root.cancelAnimationFrame?.bind(root)||root.clearTimeout)(raf);
      img.onload=img.onerror=null;img.removeAttribute('src');
      detailDialog?.removeEventListener('close',closePhoto);el.remove();
      if(activePhoto?.el===el)activePhoto=null;
      if(trigger?.isConnected)trigger.focus({preventScroll:true});
      if(body?.isConnected){body.scrollTop=position.top;body.scrollLeft=position.left;}
    }
    el.addEventListener('close',cleanup);detailDialog?.addEventListener('close',closePhoto,{once:true});
    activePhoto={el,close:closePhoto,markup};
    el.showModal();show();
    return el;
  }
  const dossierLabels={customer_q:'客 Q',line_q:'行 Q',requested_ship_date:'客户要求交期',received_date:'来单日期',packaging:'包装方式',standard:'国家 / 客户标准',contact:'联系人',date_code:'日期码',production_no:'生产参考号',label:'产品或包装标签',customer_label:'外箱贴纸',remarks:'业务备注',note:'订单备注',product_name_zh:'中文品名',product_name_en:'英文品名',contract_no:'合同号',po_no:'客户 PO',units_per_carton:'每箱数量',carton_count:'箱数',country:'出口国原始值',id:'订单标识',reference_no:'参考号',product_no:'货号',quantity:'订单数量',shipped_quantity:'已走货数量',customer_name:'客户',customer_code:'客户编码',status:'业务订单状态',result:'验货结果',remark:'验货备注',inspectionProblem:'验货问题',improvement:'改善措施',firstResponsible:'第一责任人',secondResponsible:'第二责任人',otherRemark:'其他备注',actualDate:'实际验货日期',actualQuantity:'实际数量',reportStatus:'报告状态',contractNo:'合同号',shipDate:'走货日期'};
  const hasBusinessValue=value=>value!==null&&value!==undefined&&(typeof value!=='string'||value.trim()!=='')&&(typeof value!=='object'||Object.values(value).some(hasBusinessValue));
  const dossierValue=value=>!hasBusinessValue(value)?'<span class="qsum-dossier-empty" aria-label="空值"></span>':Array.isArray(value)?'<ul class="qsum-value-list">'+value.filter(hasBusinessValue).map(v=>'<li>'+dossierValue(v)+'</li>').join('')+'</ul>':typeof value==='object'?'<dl class="qsum-value-object">'+Object.entries(value).filter(([,v])=>hasBusinessValue(v)).map(([k,v])=>'<dt>'+esc(dossierLabels[k]||k)+'</dt><dd>'+dossierValue(v)+'</dd>').join('')+'</dl>':esc(value);
  const dossierGroup=(title,fields)=>'<section class="qsum-dossier-section"><h3>'+esc(title)+'</h3><dl class="qsum-detail">'+fields.map(([label,value])=>'<dt>'+esc(label)+'</dt><dd>'+dossierValue(value)+'</dd>').join('')+'</dl></section>';
  // Read the frozen association of this inspection, never substitute a newer order.
  function dossierBusiness(business){
    const fieldLabels={...dossierLabels,created_at:'业务创建时间',updated_at:'业务更新时间',factory_id:'所属厂区',identity_key:'来源匹配标识',revision:'业务版本',version:'资料格式版本',amount_hkd:'金额（港币）',unit_price_hkd:'单价（港币）',customer_country:'原表客户 / 国家',import_controls:'导入校验',preview_fingerprint:'导入校验标识',input_template:'原文件格式',target_template:'目标排期格式',issues:'导入提示',can_edit:'允许修订',can_skip:'允许跳过',code:'提示编码',edit_input_type:'填写格式',field:'对应字段',message:'说明',severity:'级别',skip_key:'提示标识',item_sheet_name:'产品工作表',lineage:'字段来源',mapping_rule:'对应规则',source:'来源',row_role:'原表行类型',source_kind:'资料类型',source_po_file_name:'原始合同文件',status_label:'原表状态说明'};
    const source=business.frozen;
    const stateText={disabled:'业务资料采集未启用。已保存资料仍可查看。',not_initialized:'业务资料存档尚未初始化，请完成部署准备。',pending:'业务资料正在等待首次采集。',collecting:'后台正在采集业务资料，已保存资料仍可查看。',failed:'业务资料采集失败，已保存资料仍可查看；请检查采集状态后重试。',missing:'暂无可确认的历史业务资料',ambiguous:'历史资料存在多个不同版本，暂无可确认的历史业务资料。'};
    const collection=business.collection?.status;
    const notice=collection&&collection!=='ready'?'<p class="qsum-note" role="status">'+esc(stateText[collection]||'采集状态暂不可用')+'</p>':'';
    if(!source)return detailPanelSection('业务资料', notice+'<p class="qsum-note">'+
      esc(stateText[business.status]||stateText.missing)+'</p>');
    const data=source.data||{},record=source.record||{},used=new Set(),usedRecord=new Set();
    const fields=[];
    const add=(obj,keys,seen,prefix='')=>keys.forEach(k=>{seen.add(k);fields.push([prefix+(fieldLabels[k]||k),obj[k]]);});
    add(record,['customer_name','reference_no','product_no','quantity'],usedRecord);
    add(data,['po_no','contract_no','product_name_zh','product_name_en','production_no','customer_q','line_q','requested_ship_date','received_date','packaging','units_per_carton','carton_count','country','standard','date_code','label','customer_label','remarks','note'],used);
    add(record,Object.keys(record).filter(k=>!usedRecord.has(k)),usedRecord);
    add(data,Object.keys(data).filter(k=>!used.has(k)),used,'原始字段 · ');
    // Nested extension paths remain readable without collapsed subcategories or raw JSON.
    const flat=[];
    const flatten=(label,value)=>{if(!hasBusinessValue(value))return;if(typeof value==='object')Object.entries(value).forEach(([key,v])=>flatten(label+' · '+(Array.isArray(value)?Number(key)+1:fieldLabels[key]||key),v));else flat.push([label,value]);};
    fields.forEach(([label,value])=>flatten(label,value));
    (source.sources||[]).forEach((value,i)=>flatten('导入来源 '+(i+1),value));
    const fieldsForDisplay = flat.map(([label,value]) => [label,dossierValue(value)]);
    const midpoint = Math.ceil(fieldsForDisplay.length / 2);
    const grid = detailFields(fieldsForDisplay.slice(0,midpoint), fieldsForDisplay.slice(midpoint));
    const restricted = source.restricted ? '<p class="qsum-note">部分业务资料需要业务部读取权限。</p>' : '';
    const collected = '<p class="qrd-meta">审核时关联资料 · 采集于 '+esc(time(source.capturedAt))+'（北京时间）</p>';
    return detailPanelSection('业务资料', notice + grid + collected + restricted);
  }
  const reviewActions=new Set(['submit','confirm','revoke','return-to-inspection']);
  const historyLabels={...dossierLabels,photoName:'照片名称',photoMarks:'标记笔数',measurements:'测量明细',defects:'不良明细',institution:'第三方机构',reportNo:'报告编号',reportMissingReason:'报告暂缺说明',resultExplanation:'结论说明',remark:'QC备注',reviewState:'审核状态',submittedAt:'提交时间',submittedBy:'提交人',confirmedAt:'确认时间',confirmedBy:'确认人',customerRequirements:'客户要求',analysisReason:'分析原因',inspectorId:'检验人员标识',institutionId:'机构标识',sampleQuantity:'抽查数量',inspector:'检验人员',reason:'操作原因',expectedRevision:'操作时版本',legacyCompleted:'历史完成记录',revision:'版本',updated_at:'业务更新时间',warning:'核验说明',phase:'关联阶段',eventAt:'事件时间',observationKind:'采集类型'};
  const historyStates={pending:'待审核',approved:'已审核',returned_to_inspection:'退回验货台',completed:'已完成',returned:'已退回',rejected:'未通过',task:'任务创建',approval:'审核确认',linked:'已关联',missing:'未关联',ambiguous:'关联待核实'};
  const historyName=key=>key.split('.').map(k=>historyLabels[k]||({data:'业务字段',record:'业务订单',inspectionExecution:'验货明细'}[k])||k).join(' · ');
  const historyTime=value=>value&&Number.isFinite(Date.parse(value))?time(value):'未记录';
  function historyValue(value,key,present=true){
    if(!present||value===null||value===undefined)return '<span class="qsum-history-missing">未记录</span>';
    if(value==='')return '<span class="qsum-history-missing">空</span>';
    if(typeof value==='object')return dossierValue(value);
    const field=key.split('.').at(-1);
    if(['reviewState','status','phase'].includes(field))return esc(historyStates[value]||value);
    if(['submittedAt','confirmedAt','updated_at','eventAt'].includes(field))return esc(historyTime(value));
    return esc(value);
  }
  const historyPair=value=>value&&typeof value==='object'&&(Object.hasOwn(value,'before')||Object.hasOwn(value,'after'));
  const historySide=(value,key,side)=>historyValue(value[side],key,Object.hasOwn(value,side)&&value[side+'Present']!==false);

  function historyTransition(value,key){
    if (!historyPair(value)) return value&&typeof value==='object'?'展开查看明细':historyValue(value,key);
    if (['before','after'].some(side=>value[side]&&typeof value[side]==='object')) return '展开查看明细';
    return historySide(value,key,'before')+' → '+historySide(value,key,'after');
  }

  function dossierHistory(events,{review=false,source=false}={}){
    if(!events?.length)return '<p class="qsum-note">暂无可确认的历史记录。</p>';
    const actions={save:'修改验货资料','report-supplement':'保存报告补录',submit:'提交审核',confirm:'确认审核',revoke:'反审核','return-to-inspection':'退回验货台',upload:'添加验货照片','photo-annotations':'保存照片标记','remove-photo':'移除验货照片','source-change':'采集业务资料更新','task-linked':'关联任务资料','approval-linked':'关联审核资料'};
    const ordered=[...events].sort((a,b)=>(Date.parse(b.at)||0)-(Date.parse(a.at)||0)||(Number(b.id)||0)-(Number(a.id)||0));
    const headings=review?['操作时间','审核动作','操作人','状态变化']:['修改字段 / 动作','修改前 → 修改后',source?'采集时间':'操作时间'];
    return '<div class="qsum-history '+(review?'qsum-history-review':'qsum-history-changes')+'"><div class="qsum-history-heading" aria-hidden="true">'+
      headings.map(label=>'<span>'+label+'</span>').join('')+'</div>'+ordered.map(event=>{
      const who=source?'业务原操作人未记录':typeof event.actor==='object'?(event.actor?.name||'操作人未记录'):(event.actor||'操作人未记录');
      const location=event.location||(source?'业务资料采集':'操作位置未记录');
      const action=esc(actions[event.action]||event.action||'操作类型未记录');
      const at='<time>'+esc(historyTime(event.at))+'</time>';
      const fields=Object.entries(event.changes||{});
      const primary=fields.find(([,value])=>historyPair(value))||fields[0];
      const toggle='<span class="qsum-history-toggle"><span>查看记录</span><span>收起记录</span></span>';
      const summary=review
        ?at+'<strong>'+action+'</strong><span>'+esc(who)+'</span><span class="qsum-history-state">'+historyTransition(event.changes?.reviewState,'reviewState')+toggle+'</span>'
        :'<strong>'+ (primary?esc(historyName(primary[0].replace(/^inspectionExecution\./,''))):action)+'</strong><span class="qsum-history-preview">'+
          (primary?historyTransition(primary[1],primary[0]):'展开查看详情')+'</span><span class="qsum-history-time">'+at+toggle+'</span>';
      const changes=fields.map(([key,value])=>{
        return '<div class="qsum-history-field"><strong>'+esc(historyName(key))+'</strong>'+(historyPair(value)?'<div class="qsum-history-diff"><div><span>修改前</span>'+historySide(value,key,'before')+'</div><div><span>修改后</span>'+historySide(value,key,'after')+'</div></div>':'<div class="qsum-history-value">'+historyValue(value,key)+'</div>')+'</div>';
      }).join('');
      const extra=Object.entries(event.detail||{}).filter(([,v])=>hasBusinessValue(v)).map(([k,v])=>[historyName(k),v]);
      const metadata=(review?'':'<strong>'+action+'</strong><span>'+esc(who)+'</span>')+'<span>操作位置 '+esc(location)+'</span>';
      return '<details class="qsum-history-entry"><summary>'+summary+'</summary><div class="qsum-history-content"><div class="qsum-history-meta">'+metadata+'</div>'+
        (changes||'<p class="qsum-note">此事件未记录可确认的字段差异或说明。</p>')+(extra.length?dossierGroup('来源说明',extra):'')+'</div></details>';
    }).join('')+'</div>';
  }
  function detailPanelSection(title, content) {
    return '<section class="qrd-section"><h3>'+esc(title)+'</h3>'+content+'</section>';
  }

  function historySection(title, events, options) {
    const caption = events?.length ? '<p class="qrd-meta qrd-history-meta">北京时间 · 最新记录在前</p>' : '';
    return detailPanelSection(title, caption + dossierHistory(events, options));
  }

  const reportSupplementNotice = '<p class="qsum-note" role="status">部分报告补录暂不可读取。已保存内容未修改，请稍后重新打开详情。</p>';
  const reportScopeLabel = row => [row.source, row.scope, row.current ? '' : '历史范围'].filter(Boolean).join(' · ');
  function reportSupplementValues(report) {
    if (!report?.items?.length && report?.status !== 'unavailable') return '';
    const groups = new Map();
    for (const row of report.items || []) {
      const scope = reportScopeLabel(row);
      if (!groups.has(scope)) groups.set(scope, []);
      groups.get(scope).push([row.label, row.value]);
    }
    return detailPanelSection('报告补录（本单）',
      '<p class="qrd-meta">报告中心已保存的补录，不覆盖验货审核原值。</p>' +
      (report.status === 'unavailable' ? reportSupplementNotice : '') +
      [...groups].map(([scope, fields]) => dossierGroup(scope, fields)).join(''));
  }

  function reportSupplementHistory(report) {
    if (!report?.changes?.length && report?.status !== 'unavailable') return '';
    const events = (report.changes || []).map(row => ({
      ...row, action:'report-supplement', location:reportScopeLabel(row),
      actor: row.actor?.name || (row.actor?.id ? '账号标识：' + row.actor.id : ''),
      changes:{[row.label]:{before:row.before,after:row.after}},
    }));
    return (report.status === 'unavailable' ? reportSupplementNotice : '') +
      historySection('报告补录修改记录', events);
  }

  function modificationHistory(changes, data, provenance) {
    const filters=[['all','全部'],['qc','QC验货'],['report','报告补录'],['business','业务资料']];
    const report=reportSupplementHistory(data.reportSupplements);
    return '<div class="qsum-history-filters" role="group" aria-label="修改来源">'+filters.map(([key,label])=>
      '<button type="button" class="btn btn-secondary" data-history-filter="'+key+'" aria-pressed="'+(key==='all')+'">'+label+'</button>').join('')+'</div>'+
      '<div data-history-source="qc">'+historySection('QC 修改记录',changes)+'</div>'+
      '<div data-history-source="report"'+(report?'':' data-history-empty hidden')+'>'+ (report||detailPanelSection('报告补录修改记录','<p class="qsum-note">暂无可确认的报告补录修改记录。</p>'))+'</div>'+
      '<div data-history-source="business">'+historySection('业务资料与关联变化',data.sourceEvents,{source:true})+provenance+'</div>';
  }

  function detailBadge(label, tone = '') {
    return '<span class="qrd-badge ' + tone + '">' + display(label) + '</span>';
  }

  function detailResult(row) {
    const tone = row.result === 'PASS' ? 'positive' : ['FAIL','REJ'].includes(row.result) ? 'negative' : '';
    return detailBadge(row.result, tone);
  }

  function detailReviewStatus(row) {
    const label = historyStates[row.reviewState] || labels[row.status];
    return detailBadge(label, label === labels.approved ? 'positive' : '');
  }

  function detailFieldList(fields, className = '') {
    if (!fields.length) return '';
    return '<dl class="qrd-fields ' + className + '">' + fields.map(([label,html]) =>
      '<div><dt>' + esc(label) + '</dt><dd>' + html + '</dd></div>').join('') + '</dl>';
  }

  function detailFields(left, right) {
    return '<div class="qrd-columns">' + detailFieldList(left) + detailFieldList(right) + '</div>';
  }

  function detailSection(title, left, right) {
    return detailPanelSection(title, detailFields(left, right));
  }

  function inspectionOverview(row, basic, inspection, photographs, extraSections) {
    const productFields = new Map(basic);
    const inspectionFields = new Map(inspection);
    const productLeft = ['PO#','客户','产品名称','货号'];
    const productRight = ['客PO#','合同号','数量'];
    const inspectionLeft = ['实际验货日期','最终采用日期','最终日期来源'];
    const inspectionRight = ['检验人员'];
    const noteLabels = ['验货问题','分析原因','改善措施','QC备注'];
    const present = (fields, labels) => labels.filter(label => hasBusinessValue(fields.get(label)));
    const displayFields = (fields, labels) => labels.map(label => [label,display(fields.get(label))]);

    const product = detailSection('商品基础信息', displayFields(productFields,productLeft),
      displayFields(productFields,present(productFields,productRight)));
    const checkFields = detailFields([
      ['验货结果',detailResult(row)], ['原始计划日期',display(productFields.get('原始计划日期'))],
      ...displayFields(inspectionFields,inspectionLeft),
    ], [...displayFields(inspectionFields,inspectionRight), ['审核状态',detailReviewStatus(row)]]);
    const notes = displayFields(inspectionFields,present(inspectionFields,noteLabels));
    const checks = detailPanelSection('QC验货信息', checkFields + detailFieldList(notes, 'qrd-record-notes'));
    const photos = '<section class="qrd-section" data-photo-section aria-label="验货照片">' +
      '<h3>验货照片</h3><div class="qsum-photos">' + photographs + '</div></section>';
    const shown = new Set(['验货结果','原始计划日期','审核状态',
      ...productLeft,...productRight,...inspectionLeft,...inspectionRight,...noteLabels]);
    const remaining = fields => fields.filter(([label,value]) => !shown.has(label) && hasBusinessValue(value));
    const additionalProductDetails = remaining(basic);
    const inspectionDetails = remaining(inspection);
    const extra = (additionalProductDetails.length ? dossierGroup('其他商品资料', additionalProductDetails) : '') +
      (inspectionDetails.length ? dossierGroup('其他验货资料', inspectionDetails) : '') + extraSections;
    const more = extra ? '<details class="qsum-dossier-more"><summary>更多验货资料</summary>' + extra + '</details>' : '';
    return product + checks + photos + more;
  }

  async function details(id){
    if(activeDetail?.el.isConnected){if(activeDetail.id===id){activeDetail.el.focus();return;}activeDetail.close();}
    const el=dialog('验货记录详情','<p role="status">正在读取完整资料…</p>');
    el.classList.add('qsum-record-detail');
    const body=el.querySelector('.qwf-dialog-body'),controller=new AbortController();let closed=false;
    const timeout=root.setTimeout(()=>controller.abort(),20000);
    const cleanup=()=>{if(closed)return;closed=true;controller.abort();root.clearTimeout(timeout);activePhoto?.close();el.remove();if(activeDetail?.el===el)activeDetail=null;};
    const closeDetail=()=>{el.close();cleanup();};
    activeDetail={id,el,close:closeDetail};
    el.querySelector('[data-close]').onclick=closeDetail;
    el.addEventListener('cancel',event=>{event.preventDefault();closeDetail();});
    el.addEventListener('close',cleanup);
    try{
      const response=await root.fetch('api/inspection-dossier/records/'+encodeURIComponent(id),{cache:'no-store',signal:controller.signal});
      const data=await response.json();if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'资料读取失败');
      if(closed)return;if(!data.qc)throw Error('资料格式不完整，请刷新后重试');
      const row=data.qc,e=row.inspectionExecution||{},src=row.sourceRecord||{},photos=row.photos||[];
      const basic=[['原始计划日期',row.scheduleDate?(row.scheduleDate+(row.scheduleDateTo&&row.scheduleDateTo!==row.scheduleDate?' 至 '+row.scheduleDateTo:'')):''],['客户',row.customer],['PO#',row.poNo],['出口国',row.country],['货号',row.productNo],['产品名称',row.productName],['数量',row.quantity],['装箱',row.unitsPerCarton],['箱数',row.cartonCount],['生产',row.production],['机构',row.agency],['客PO#',row.customerPo],['完成情况',row.submissionStatus==='completed'?'已完成':row.completion],['合同号',row.contractNo??src.contractNo],['客户编码',row.customerCode??src.customerCode],['走货日期',row.shipDate??src.shipDate],['原始要求走货日期',src.shipDate],['已出货数量',row.shippedQuantity??src.shippedQuantity],['来源订单状态',src.sourceStatus]];
      const inspection=[['验货结果',row.result],['状态',labels[row.status]],['实际验货日期',row.actualDate??e.actualDate],['最终采用日期',row.inspectionDate],['最终日期来源',dateSource(row)],['验货类型',row.inspectionType],['实际数量',row.actualQuantity??e.actualQuantity],['抽查数量',e.sampleQuantity],['检验人员',row.inspector??e.inspector],['第三方机构',e.institution],['报告状态',row.reportStatus],['报告编号',e.reportNo],['验货问题',row.inspectionProblem],['第一责任人',row.firstResponsible],['第二责任人',row.secondResponsible],['分析原因',e.analysisReason],['改善措施',row.improvement],['QC备注',row.remark],['其他备注',row.otherRemark],['客户要求',row.customerRequirements],['验货工厂',row.inspectionFactory]];
      const record=[['当前审核状态',row.reviewState==='approved'?'已审核':row.reviewState==='pending'?'待审核':labels[row.status]||row.status],['提交时间（北京时间）',row.submittedAt?time(row.submittedAt):''],['提交人',row.submittedBy],['确认人',row.confirmedBy],['确认时间（北京时间）',time(row.confirmedAt)],['归档时间（北京时间）',time(row.archivedAt)],['来源',row.sourceLabel],['工作表 / 行',[row.sourceSheet,row.sourceRow].filter(Boolean).join(' / ')],['记录标识',row.id]];
      const photographs=photos.map((p,i)=>'<button class="qsum-photo-thumb" data-photo="'+i+'" aria-label="放大验货照片 '+(i+1)+' '+esc(p.name)+'"><img alt="'+esc(p.name)+'" src="api/inspection-sheet/entries/'+encodeURIComponent(row.entryId)+'/photos/'+encodeURIComponent(p.id)+'" loading="lazy"><span>'+esc(p.name||'照片 '+(i+1))+'</span><span data-photo-error hidden role="status">照片加载失败，点击重试或查看</span></button>').join('')||'<p class="qsum-photo-empty">暂无照片</p>';
      const arrays=['defects','measurements'].filter(k=>e[k]?.length).map(k=>dossierGroup(k==='defects'?'不良明细':'测量明细',e[k].map((v,i)=>[String(i+1),v]))).join('');
      const provenance='<details class="qsum-dossier-more"><summary>资料来源与版本</summary>'+['frozen','task','latest'].map((key,i)=>{const value=data.business?.[key];return value?dossierGroup(['审核时关联资料','任务创建时资料','最近业务资料'][i],[['来源系统','业务部各客排期'],['采集时间',time(value.capturedAt)],['业务更新时间',time(value.sourceUpdatedAt)],['来源标识及版本',value.record],['资料校验标识',value.id]]):'';}).join('')+'</details>';
      const supplements = [['核验提示',row.verificationIssues],['责任人',row.responsible],
        ['报告暂缺说明',e.reportMissingReason],['结论说明',e.resultExplanation]].filter(([,value]) => hasBusinessValue(value));
      const extra = arrays + (supplements.length ? dossierGroup('原记录及补充资料', supplements) : '');
      const changes = (data.changes||[]).filter(event => !reviewActions.has(event.action));
      const panels = {
        qc: inspectionOverview(row,basic,inspection,photographs,extra) + reportSupplementValues(data.reportSupplements),
        business: dossierBusiness(data.business||{status:'missing'}),
        review: historySection('审核记录',data.audit,{review:true}) +
          '<details class="qsum-dossier-more"><summary>审核与归档信息</summary>'+dossierGroup('审核与归档',record)+'</details>',
        changes: modificationHistory(changes,data,provenance),
      };
      const groups=[['qc','QC验货'],['business','业务资料'],['review','审核记录'],['changes','修改记录']];
      el.classList.add('qsum-dossier');
      const identity = '<div class="qrd-identity"><strong>' +
        [row.customer, row.poNo, row.productNo].filter(hasBusinessValue).map(esc).join(' · ') +
        '</strong>' + detailResult(row) + detailReviewStatus(row) + '</div>';
      const tabs = groups.map(([key,title]) => '<button role="tab" id="qsum-tab-'+key+'" aria-controls="qsum-panel-'+key+
        '" aria-selected="'+(key==='qc')+'" tabindex="'+(key==='qc'?0:-1)+'" data-dossier-tab="'+key+'">'+title+'</button>').join('');
      const content = groups.map(([key]) => '<section class="qsum-dossier-panel" role="tabpanel" id="qsum-panel-'+key+
        '" aria-labelledby="qsum-tab-'+key+'" '+(key==='qc'?'':'hidden')+'>'+panels[key]+'</section>').join('');
      const adminZone=canDelete()
        ?(row.sourceKind==='history'
          ?'<div class="qsum-admin-zone qsum-admin-danger"><div class="qsum-admin-info"><strong>数据管理（历史工作簿导入）</strong><span>'+(row.sourceFilename?'来源文件：'+esc(row.sourceFilename):'仅删除此历史导入记录，保留后台变更留痕')+'</span></div><div class="qsum-admin-actions">'+(row.historyBatchId?'<button type="button" class="btn btn-secondary" data-rollback-same-batch>撤回同批次记录</button>':'')+'<button type="button" class="btn qsum-danger-outline" data-delete-history-record>删除这条历史汇总</button></div></div>'
          :'<div class="qsum-admin-zone qsum-admin-guard"><div class="qsum-admin-info"><strong>删除审核入账记录</strong><span>请在「审核中心 → 已审核」选择要删除的记录。删除后会同步撤出验货汇总和报表。</span></div><div class="qsum-admin-actions"><button type="button" class="btn btn-secondary" data-goto-review-approved>前往已审核 →</button></div></div>')
        :'';
      body.innerHTML='<div class="qrd-toolbar">'+identity+
        '<div class="qsum-dossier-tabs" role="tablist" aria-label="验货资料分类">'+tabs+'</div></div>'+
        '<div class="qrd-content">'+content+'</div>'+adminZone;
      const scroller = body.querySelector('.qrd-content');
      const adminFooter = body.querySelector('.qsum-admin-zone');
      const historyFilters = body.querySelectorAll('[data-history-filter]');
      const historySources = body.querySelectorAll('[data-history-source]');
      historyFilters.forEach(button=>button.onclick=()=>{
        const filter=button.dataset.historyFilter;
        historyFilters.forEach(option=>option.setAttribute('aria-pressed',String(option===button)));
        historySources.forEach(section=>{
          section.hidden=filter==='all'?section.hasAttribute('data-history-empty'):section.dataset.historySource!==filter;
        });
      });
      const select = key => {
        if(adminFooter)adminFooter.hidden=key==='review'||key==='changes';
        body.querySelectorAll('[data-dossier-tab]').forEach(button => {
          const active = button.dataset.dossierTab === key;
          button.setAttribute('aria-selected',String(active));
          button.tabIndex = active ? 0 : -1;
        });
        scroller.querySelectorAll('[role=tabpanel]').forEach(panel => {
          panel.hidden = panel.id !== 'qsum-panel-'+key;
        });
        scroller.scrollTop = 0;
      };
      body.querySelectorAll('[data-dossier-tab]').forEach(button=>{button.onclick=()=>select(button.dataset.dossierTab);button.onkeydown=event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const keys=groups.map(g=>g[0]),i=keys.indexOf(button.dataset.dossierTab),key=event.key==='Home'?keys[0]:event.key==='End'?keys.at(-1):keys[(i+(event.key==='ArrowLeft'?3:1))%4];select(key);body.querySelector('[data-dossier-tab="'+key+'"]').focus();};});
      bindPhotoErrors(el);body.querySelectorAll('[data-photo]').forEach(button=>button.onclick=()=>photoPreview(row,photos,Number(button.dataset.photo),el));
      const delHistBtn=body.querySelector('[data-delete-history-record]');
      if(delHistBtn)delHistBtn.onclick=()=>confirmDeleteHistoryRecord(row,closeDetail);
      const rollbackBtn=body.querySelector('[data-rollback-same-batch]');
      if(rollbackBtn)rollbackBtn.onclick=()=>confirmRollbackBatch({id:row.historyBatchId,filename:row.sourceFilename||'历史导入批次'},async()=>{closeDetail();await load();});
      const gotoReviewBtn=body.querySelector('[data-goto-review-approved]');
      if(gotoReviewBtn)gotoReviewBtn.onclick=()=>{closeDetail();root.showPage?.('review');void root.QcInspectionSheet?.loadReview?.('approved');};
    }catch(error){if(!closed){body.innerHTML='<p role="alert">'+esc(error.name==='AbortError'?'读取超时，请重试':error.name==='TypeError'?'资料读取失败，请检查网络后重试':error.message)+'</p><button class="btn btn-secondary" data-dossier-retry>重试</button>';body.querySelector('[data-dossier-retry]').onclick=()=>{closeDetail();void details(id);};}}
    finally{root.clearTimeout(timeout);}
  }
  function confirmDeleteHistoryRecord(row,closeParent){
    if(!canDelete()||state.busy)return;
    const el=dialog('确认删除历史汇总记录',
      `<p>即将从验货汇总移除以下历史导入记录：</p>
       <p class="qsum-note"><strong>${esc(row.customer||'未填客户')} · ${esc(row.poNo||'—')} · ${esc(row.productNo||'—')}</strong><br>验货日期：${display(row.reportDate??row.inspectionDate)} · 结果：${display(row.result)}${row.sourceFilename?' · 来源：'+esc(row.sourceFilename):''}</p>
       <p class="qsum-note">原记录快照将保留在后台审计变更表中，不会影响业务部「客排期」或审核中心已确认记录。</p>
       <label class="qsum-reason-label">删除原因（选填）<textarea data-delete-reason rows="2" maxlength="2000" placeholder="例如：重复导入 / 历史错行"></textarea></label>
       <p data-feedback role="status"></p>
       <div class="qsum-dialog-actions"><button type="button" class="btn btn-secondary" data-cancel>取消</button><button type="button" class="btn qsum-danger-solid" data-execute>确认删除</button></div>`);
    const button=el.querySelector('[data-execute]'),cancel=el.querySelector('[data-cancel]'),feedback=el.querySelector('[data-feedback]'),reasonInput=el.querySelector('[data-delete-reason]');
    cancel.onclick=()=>{if(!state.busy)el.close();};
    let req=null;
    button.onclick=async()=>{
      if(state.busy)return;state.busy=true;button.disabled=true;cancel.disabled=true;el.querySelector('[data-close]').disabled=true;if(reasonInput)reasonInput.disabled=true;
      try{
        if(!req)req={requestKey:requestKey(),reason:(reasonInput?.value||'').trim()};
        await api('records/'+encodeURIComponent(row.id)+'/delete',req);
        el.close();closeParent?.();await load();
        root.showToast?.('已删除该条历史汇总记录','success');
      }catch(error){
        feedback.textContent=error.message;feedback.classList.add('qsum-error');
        button.disabled=false;cancel.disabled=false;el.querySelector('[data-close]').disabled=false;
      }finally{state.busy=false;}
    };
  }

  function confirmRollbackBatch(batch,onDone){
    if(!canDelete()||state.busy)return;
    const countNote=typeof batch.activeCount==='number'?`（当前生效 ${batch.activeCount} 条）`:'';
    const el=dialog('确认撤回历史导入批次',
      `<p>即将撤回整个历史导入批次：<strong>${esc(batch.filename||batch.id)}</strong>${countNote}</p>
       <p class="qsum-note">该批次下的所有历史导入记录将从验货汇总中移除，原文件与变更留痕保留在后台，不影响审核中心同步的记录及业务订单。</p>
       <label class="qsum-reason-label">撤回原因（选填）<textarea data-delete-reason rows="2" maxlength="2000" placeholder="例如：导入文件版本有误 / 重复导入"></textarea></label>
       <p data-feedback role="status"></p>
       <div class="qsum-dialog-actions"><button type="button" class="btn btn-secondary" data-cancel>取消</button><button type="button" class="btn qsum-danger-solid" data-execute>确认撤回该批次</button></div>`);
    const button=el.querySelector('[data-execute]'),cancel=el.querySelector('[data-cancel]'),feedback=el.querySelector('[data-feedback]'),reasonInput=el.querySelector('[data-delete-reason]');
    cancel.onclick=()=>{if(!state.busy)el.close();};
    let req=null;
    button.onclick=async()=>{
      if(state.busy)return;state.busy=true;button.disabled=true;cancel.disabled=true;el.querySelector('[data-close]').disabled=true;if(reasonInput)reasonInput.disabled=true;
      try{
        if(!req)req={requestKey:requestKey(),reason:(reasonInput?.value||'').trim()};
        const saved=await api('history/'+encodeURIComponent(batch.id)+'/rollback',req);
        el.close();
        if(onDone)await onDone(saved);
        root.showToast?.(`已撤回历史导入批次（移除 ${saved.rolledBackCount} 条）`,'success');
      }catch(error){
        feedback.textContent=error.message;feedback.classList.add('qsum-error');
        button.disabled=false;cancel.disabled=false;el.querySelector('[data-close]').disabled=false;
      }finally{state.busy=false;}
    };
  }

  async function openBatchManager(){
    if(!canDelete())return;
    const el=dialog('管理历史导入批次','<p role="status">正在读取历史导入批次…</p>');
    const body=el.querySelector('.qwf-dialog-body');
    async function refreshList(){
      try{
        const data=await api('history/batches');
        const items=data.items||[];
        if(!items.length){
          body.innerHTML='<p class="qsum-note">当前厂区暂无已入库的历史工作簿导入批次。</p>';
          return;
        }
        body.innerHTML='<p class="qsum-note">此处仅管理通过「历史导入」入库的 Excel 批次，不影响审核中心确认的正式记录。</p><div class="qsum-table-wrap"><table class="qsum-table"><thead><tr><th>文件名</th><th>导入时间（北京时间）</th><th>总行数</th><th>当前生效</th><th>状态</th><th>操作</th></tr></thead><tbody>'+
          items.map(b=>`<tr><td>${esc(b.filename)}</td><td>${esc(time(b.committedAt||b.createdAt))}</td><td>${esc(b.totalRows)}</td><td>${esc(b.activeCount)}</td><td><span class="qsum-state">${b.status==='rolled_back'?'已撤回':'已生效'}</span></td><td>${b.status==='committed'&&b.activeCount>0?`<button type="button" class="btn qsum-danger-outline" data-batch-rollback="${esc(b.id)}">撤回该批次</button>`:'<span class="qsum-muted">—</span>'}</td></tr>`).join('')+
          '</tbody></table></div>';
        body.querySelectorAll('[data-batch-rollback]').forEach(btn=>{
          btn.onclick=()=>{
            const batch=items.find(x=>x.id===btn.dataset.batchRollback);
            if(batch)confirmRollbackBatch(batch,async()=>{await refreshList();await load();});
          };
        });
      }catch(error){
        body.innerHTML='<p role="alert" class="qsum-error">'+esc(error.message)+'</p>';
      }
    }
    await refreshList();
  }

  async function preview(file){
    if(state.busy)return;state.busy=true;message('正在只读解析历史工作簿，原文件不会被覆盖…');
    try{
      if(!/\.xlsx?$/i.test(file.name)||file.size>32*1024*1024)throw Error('请选择不超过 32 MB 的 .xls 或 .xlsx 工作簿');
      const content=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(Error('读取文件失败'));reader.readAsDataURL(file);});
      const data=await api('history/preview',{filename:file.name,mime:file.type||'',content});
      const el=dialog('历史导入预览',`<p>${esc(data.filename)}</p><p>识别 ${data.total} 条 · 可新增 ${data.new} 条 · 已有 ${data.duplicate} 条 · 跨来源冲突暂缓 ${data.conflict} 条</p><p>年份分布：${esc(Object.entries(data.years).map(([k,v])=>k+' 年 '+v+' 条').join('；'))}</p><p class="qsum-note">新增记录统一标记“历史待核实”，验货类型为“待确认”。原文件及来源坐标已保留。预览不会改变验货台或累计工作簿。</p><details><summary>识别范围与跳过的工作表</summary><ul>${data.warnings.map(w=>'<li>'+esc(w)+'</li>').join('')}</ul></details><div class="qsum-table-wrap"><table class="qsum-table"><thead><tr><th>日期</th><th>客户</th><th>货号</th><th>结果</th><th>来源</th></tr></thead><tbody>${data.samples.map(r=>`<tr><td>${display(r.inspectionDate)}</td><td>${display(r.customer)}</td><td>${display(r.productNo)}</td><td>${display(r.result)}</td><td>${esc(r.sourceSheet)} / ${r.sourceRow}</td></tr>`).join('')}</tbody></table></div><p>预览前 ${data.samples.length} 条；提交时处理全部可新增记录。</p><button class="btn btn-primary" id="qsum-confirm-import" ${data.new?'':'disabled'}>确认导入 ${data.new} 条待核实记录</button>`);
      el.querySelector('#qsum-confirm-import').onclick=async()=>{
        if(state.busy)return;state.busy=true;el.querySelector('#qsum-confirm-import').disabled=true;el.querySelector('[data-close]').disabled=true;
        try{const saved=await api('history/'+data.id+'/commit',{});el.close();await load();message(`历史导入完成：新增 ${saved.count} 条，全部为历史待核实。`);}
        catch(error){message(error.message,true);el.querySelector('#qsum-confirm-import').disabled=false;}
        finally{state.busy=false;el.querySelector('[data-close]').disabled=false;}
      };
      message('历史预览完成，请核对后确认导入。');
    }catch(error){message(error.message,true);}finally{state.busy=false;}
  }
  function openWorkbookPhotos(images,start,workbook,refreshPhotos=null){
    const photos=images.map(image=>({src:image.getAttribute('src')||image.currentSrc||image.src,name:'现场照片 · '+image.closest('td').dataset.addr}));
    photoPreview(null,photos,start,workbook,images[start].closest('button'),null,refreshPhotos);
  }
  root.QcInspectionSummary={load,openPhoto:photoPreview,openWorkbookPhotos,get busy(){return state.busy;},get unsavedPhotoMarks(){return Boolean(activePhoto?.markup?.pending);}};
})(window);
