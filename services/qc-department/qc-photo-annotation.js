(function(root){
  'use strict';
  let activePhoto=null;
  const sheetEditors=new WeakMap();

  // One entry point. A desktop save returns the acknowledged photo; the phone
  // accepts a draft synchronously and owns its independent offline outbox.
  // Missing callbacks, embedded report images and locked photos are read-only.
  function open(options){
    const {photos,currentIndex=0,mode='readonly',mobile,embedded,onSave}=options;
    const photo=photos?.[currentIndex];
    if(!photo)return;
    const save=mode==='edit'&&!embedded&&typeof onSave==='function'?onSave:null;
    if(mobile)return openSheet(options,photo,photo.annotationLocked?null:save);
    return openLightbox(options,currentIndex,save);
  }

  function openSheet({mobile,actor,offerGuide,onClose},photo,commit){
    const {sheet,content,showSheet,src,updateViewport,onStep,syncOption}=mobile;
    // Swiping or retaking a photo replaces the contents without closing the sheet.
    sheetEditors.get(sheet)?.();
    showSheet(photo.name,'<p class="photo-markup-status" role="status" hidden></p><div class="photo-markup-stage"><div class="photo-markup-image"><img class="photo-preview" alt="验货照片"></div></div>');
    sheet.classList.add('photo-markup-sheet');
    updateViewport();
    const stage=content.querySelector('.photo-markup-stage');
    const frame=stage.firstElementChild,image=frame.querySelector('img');
    const editor=photoMarkup({
      dialog:sheet,viewport:frame,img:image,actor,guideAllowed:offerGuide,
      mobile:{stage,feedback:content.querySelector('[role=status]'),commit,syncOption},
    });
    let loaded=false,closed=false;
    function fitPhoto(){
      if(!loaded||!stage.clientWidth||!stage.clientHeight)return;
      const scale=Math.min(1,Math.max(1,stage.clientWidth-32)/image.naturalWidth,Math.max(1,stage.clientHeight-32)/image.naturalHeight);
      frame.style.width=image.naturalWidth*scale+'px';
      frame.style.height=image.naturalHeight*scale+'px';
    }
    const observer=root.ResizeObserver?new root.ResizeObserver(fitPhoto):null;
    observer?.observe(stage);
    editor.show(photo);
    image.onload=()=>{loaded=true;fitPhoto();editor.load();};
    image.onerror=()=>{
      loaded=false;frame.hidden=true;editor.fail();
      editor.message('无法加载照片，请联网后重试。');
    };
    image.draggable=false;
    image.src=src;
    if(onStep)root.bindPhotoSwipe(stage,onStep,()=>!closed&&editor.browsing&&!editor.drawing);
    if(commit){
      frame.addEventListener('pointerdown',event=>editor.start(event));
      // A second finger can land beyond the image during a text pinch.
      stage.addEventListener('pointerdown',event=>{
        if(!frame.contains(event.target))editor.extendGesture(event);
      });
      frame.addEventListener('pointermove',event=>editor.move(event));
      for(const name of ['pointerup','pointercancel','lostpointercapture']){
        frame.addEventListener(name,event=>editor.finish(event,name==='pointerup'));
      }
    }
    function onSheetClose(){if(!sheet.open)release();}
    function release(){
      if(closed)return;
      closed=true;
      sheetEditors.delete(sheet);
      sheet.removeEventListener('close',onSheetClose);
      observer?.disconnect();
      image.onload=image.onerror=null;
      editor.destroy();
      onClose?.();
    }
    sheetEditors.set(sheet,release);
    sheet.addEventListener('close',onSheetClose);
    return sheet;
  }

  // Shared interaction state for both hosts. The viewport owns pan/zoom;
  // annotations always use normalized coordinates of the displayed image.
  function photoMarkup({dialog,viewport,img,saveAnnotations,guideAllowed,actor,mobile}){
    const doc=dialog.ownerDocument;
    const shapes=root.QcPhotoShapes,editable=Boolean((mobile?mobile.commit:saveAnnotations)&&shapes);
    const layer=doc.createElementNS('http://www.w3.org/2000/svg','svg');
    if(!mobile)layer.classList.add('qsum-photo-annotations');
    layer.setAttribute('aria-hidden','true');
    img.after(layer);
    let photo,marks=[],mode='browse',drawing=null,ready=false,saving=false,pendingWrite=null,afterSave=null;
    const history=shapes?.history();
    const isDirty=()=>editable&&!shapes.equal(marks,photo?.annotations);
    const toolbar=doc.createElement('div');
    let undoButton,redoButton,feedback=mobile?.feedback,retryButton,guide,text,destroyed=false;
    if(editable){
      toolbar.className=mobile?'photo-markup-tools':'qis-photo-markup-toolbar';
      toolbar.setAttribute('role','group');
      toolbar.setAttribute('aria-label','照片标记');
      toolbar.innerHTML=shapes.toolButtons;
      if(mobile)feedback.before(toolbar);
      else{
        feedback=doc.createElement('div');
        feedback.className='qis-photo-markup-feedback';
        feedback.setAttribute('role','status');
        feedback.hidden=true;
        feedback.innerHTML='<span></span> <button type="button" data-mark-retry hidden>重试</button>';
        viewport.before(toolbar,feedback);
        retryButton=feedback.querySelector('[data-mark-retry]');
        retryButton.onclick=saveMarks;
      }
      undoButton=toolbar.querySelector('[data-mark-undo]');
      redoButton=toolbar.querySelector('[data-mark-redo]');
      text=shapes.textEditor({parent:dialog,surface:viewport,binHost:mobile?.stage||viewport,image:img,layer,
        button:toolbar.querySelector('[data-mark-text]'),mobile:Boolean(mobile),syncOption:mobile?.syncOption,
        read:()=>marks,target:()=>photo?.id,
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
    function message(value,retry=false){
      if(!feedback||destroyed)return;
      const label=mobile?feedback:feedback.firstElementChild;
      label.textContent=value;
      feedback.hidden=!value;
      if(retryButton)retryButton.hidden=!retry;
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
      if(mobile){
        if(!mobile.commit(next,marks,message))return false;
        marks=next;
        return true;
      }
      marks=next;
      message('');
      void saveMarks();
      return true;
    }
    function alter(action,next){
      if(!editable||!ready||destroyed||photo?.annotationLocked||drawing||text?.active||afterSave)return false;
      let ok=false;
      if(action==='edit')ok=history.edit(marks,next,editMarks);
      else{ok=history[action](marks,editMarks);if(ok)text.reset();}
      redraw();
      return ok;
    }
    function controls(){
      if(!editable)return;
      toolbar.hidden=Boolean(photo?.annotationLocked);
      const interactive=ready&&!destroyed&&!afterSave&&!photo?.annotationLocked;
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
      layer,message,
      destroy(){
        destroyed=true;
        drawing=null;
        guide?.destroy();
        text?.destroy();
      },
      extendGesture(event){if(text?.active)text.start(event);},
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
        if(toolbar.hidden&&guide){
          guide.destroy();
          guide=null;
        }else if(editable&&guideAllowed&&!toolbar.hidden&&guide===undefined){
          // Offer once per viewer, even when the first photo is locked.
          guide=root.QcGlassGuide?.photo(toolbar,{actor,mobile:Boolean(mobile)})??null;
        }
      },
      load(){
        ready=true;
        layer.setAttribute('viewBox',`0 0 ${img.naturalWidth} ${img.naturalHeight}`);
        if(mobile)layer.style.visibility='visible';
        else{layer.style.width=img.style.width;layer.style.height=img.style.height;}
        redraw();
      },
      fail(){ready=false;layer.style.visibility='hidden';cancel();controls();},
      cancel,
      start(event){
        if(destroyed||afterSave||photo?.annotationLocked)return false;
        if(text?.start(event))return true;
        if(!ready||!editable||mode==='browse'||(!mobile&&event.target!==img)||event.button!==0)return false;
        if(mobile&&drawing)return false;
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
            drawing=null;
            if(alter('edit',[...marks,mark])&&(guideAllowed||mobile))root.QcGlassGuide?.completePhoto(actor);
            return true;
          }
        }
        cancel();controls();return true;
      },
    };
  }

  function openLightbox({entryId,photos,embedded,detailDialog,trigger=root.document.activeElement,
    refreshPhotos,offerGuide,actor,onClose},start,saveAnnotations){
    const overlay=embedded||!detailDialog;
    if((!embedded&&!entryId)||(detailDialog&&!detailDialog.isConnected))return;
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
    const markup=embedded?null:photoMarkup({dialog:el,viewport,img,saveAnnotations,guideAllowed:offerGuide,actor});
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
        const path='api/inspection-sheet/entries/'+encodeURIComponent(entryId)+'/photos/'+encodeURIComponent(p.id);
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
      markup?.destroy();
      root.removeEventListener('online',retryMarks);
      if(raf!==null)(root.cancelAnimationFrame?.bind(root)||root.clearTimeout)(raf);
      img.onload=img.onerror=null;img.removeAttribute('src');
      detailDialog?.removeEventListener('close',closePhoto);el.remove();
      if(activePhoto?.el===el)activePhoto=null;
      if(trigger?.isConnected)trigger.focus({preventScroll:true});
      if(body?.isConnected){body.scrollTop=position.top;body.scrollLeft=position.left;}
      onClose?.();
    }
    el.addEventListener('close',cleanup);detailDialog?.addEventListener('close',closePhoto,{once:true});
    activePhoto={el,close:closePhoto,markup};
    el.showModal();show();
    return el;
  }
  root.QcPhotoAnnotation={
    open,
    close(){activePhoto?.close();},
    get pending(){return Boolean(activePhoto?.markup?.pending);},
  };
})(window);
