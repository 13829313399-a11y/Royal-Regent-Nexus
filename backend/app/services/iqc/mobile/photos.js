const mediaURL=(rid,id,thumb=false)=>`./api/media/${encodeURIComponent(rid)}/${encodeURIComponent(id)}${thumb?'/thumb':''}?space=${encodeURIComponent(Session.requireScope())}`;
const PHOTO_BYTE_LIMIT=1_000_000; // Exclusive, in decimal bytes.
async function readMedia(rid,id,thumb=false){
  if(Session.readMedia)return Session.readMedia(rid,id,thumb);
  const lease=Session.lease,controller=new AbortController(),timer=setTimeout(()=>controller.abort(),20000);
  try{
    const res=await fetch(mediaURL(rid,id,thumb),{cache:'no-store',redirect:'error',signal:controller.signal});
    if(res.status===401||res.status===403)throw Session.lock(undefined,lease);
    if(!res.ok||!res.headers.get('Content-Type')?.startsWith('image/'))throw Error('无法读取记录照片');
    const blob=await res.blob();
    if(!blob.size||Number(res.headers.get('Content-Length'))!==blob.size)throw Error('照片传输不完整');
    Session.requireScope();return blob;
  }finally{clearTimeout(timer)}
}
function showThumbnail(image,rid,id){
  if(!Session.readMedia){image.src=mediaURL(rid,id,true);return}
  readMedia(rid,id,true).then(blob=>{
    if(!image.isConnected)return;
    const url=URL.createObjectURL(blob);
    image.onload=image.onerror=()=>URL.revokeObjectURL(url);
    image.loading='eager';image.src=url;
  }).catch(()=>{image.alt+=' · 暂不可读'});
}
function appendEvidencePhotos(parent,photos,label,load,open){
  if(!photos.length)return;
  const strip=document.createElement('div');strip.className='evidence-strip';
  for(const [n,p] of photos.entries()){
    const btn=document.createElement('button'),img=document.createElement('img');
    btn.type='button';btn.onclick=()=>open(p);img.alt=`${label} ${n+1}`;img.loading='lazy';
    btn.append(img);if(p.marks?.length)btn.append(QcPhotoShapes.thumbnail(p));
    strip.append(btn);load(img,p);
  }
  parent.append(strip);
}
const imageBlob=(canvas,quality)=>new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(new Error('图片转换失败')),'image/jpeg',quality));
async function compressPhoto(canvas,paint){
  let scale=1;
  for(;;){
    let high;
    try{
      paint(scale);
      high=await imageBlob(canvas,.95);
    }catch(error){
      // Some phones can decode a camera photo larger than their canvas limit.
      if(canvas.width===1&&canvas.height===1)throw error;
      canvas.width=canvas.height=1;scale*=.75;continue;
    }
    if(high.size<PHOTO_BYTE_LIMIT)return high;
    let best=await imageBlob(canvas,.74);
    if(best.size<PHOTO_BYTE_LIMIT){
      let low=74,upper=95;
      while(upper-low>1){
        const quality=Math.floor((low+upper)/2);
        const candidate=await imageBlob(canvas,quality/100);
        if(candidate.size<PHOTO_BYTE_LIMIT){best=candidate;low=quality}
        else upper=quality;
      }
      return best;
    }
    if(canvas.width===1&&canvas.height===1)throw Error('照片无法压缩到 1 MB 以下');
    // Redraw from the decoded original each time, never from a compressed pass.
    scale*=Math.min(.9,Math.sqrt(PHOTO_BYTE_LIMIT/best.size)*.96);
  }
}
let photoPreparation=Promise.resolve();
function preparePhoto(file){
  const task=photoPreparation.then(()=>decodePhoto(file));
  photoPreparation=task.catch(()=>{});return task;
}
async function decodePhoto(file) {
  if(file.size>40*1024*1024)throw Error('单张照片超过 40 MB，请选择相机的常规分辨率');
  const url=URL.createObjectURL(file),img=new Image(),canvas=document.createElement('canvas');
  try{
    img.src=url;await img.decode();
    const w=img.naturalWidth,h=img.naturalHeight;
    if(w*h>52000000)throw Error('照片超过 5200 万像素，请使用常规分辨率');
    function paint(scale){
      canvas.width=Math.max(1,Math.round(w*scale));canvas.height=Math.max(1,Math.round(h*scale));
      const ctx=canvas.getContext('2d');ctx.imageSmoothingQuality='high';
      ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);
      ctx.drawImage(img,0,0,canvas.width,canvas.height);
    }
    paint(Math.min(1,520/Math.max(w,h)));
    const thumb=await imageBlob(canvas,.82);
    if(file.size<PHOTO_BYTE_LIMIT)return {archive:file,thumb,w,h};
    const archive=await compressPhoto(canvas,paint);
    return {archive,thumb,w:canvas.width,h:canvas.height};
  }finally{URL.revokeObjectURL(url);canvas.width=canvas.height=1}
}
function uploadBinary(path,blob,progress) {
  if(!blob.size||blob.size>=PHOTO_BYTE_LIMIT)return Promise.reject(Error('上传照片必须小于 1,000,000 字节'));
  if(Session.upload)return Session.upload(path,blob,progress);
  return new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest(),lease=Session.lease;
    xhr.open('PUT',path);xhr.timeout=45000;
    xhr.setRequestHeader('X-IQC-Workspace',Session.requireScope());
    xhr.upload.onprogress=e=>{if(e.lengthComputable)progress(Math.round(100*e.loaded/e.total))};
    xhr.onload=()=>{
      let reply;try{reply=JSON.parse(xhr.responseText)}catch{}
      if(xhr.status===401||xhr.status===403)Session.lock(undefined,lease);
      if(xhr.status===200&&reply?.id===new URL(path,location.href).pathname.split('/').pop()&&reply.bytes===blob.size){
        resolve();return;
      }
      const error=Error(reply?.error||'服务未确认完整照片');error.status=xhr.status;reject(error);
    };
    xhr.onerror=xhr.ontimeout=()=>reject(Error('网络中断或超时，请重试'));
    xhr.send(blob);
  });
}
// QC_test stores geometry in image coordinates, so zooming or rotating the phone doesn't move a mark.
function createMarkup(dialog,stage,frame,image){
  const shapes=QcPhotoShapes,bar=document.getElementById('markTools'),layer=document.getElementById('markLayer');
  bar.innerHTML=shapes.toolButtons;
  const undo=bar.querySelector('[data-mark-undo]'),redo=bar.querySelector('[data-mark-redo]');
  const tools=bar.querySelectorAll('[data-mark-tool]'),history=shapes.history();
  let marks=[],tool='browse',ready=false,drawing=null,save=null,photo=null;
  const editor=shapes.textEditor({
    parent:dialog,surface:frame,binHost:stage,image,layer,mobile:true,button:bar.querySelector('[data-mark-text]'),
    read:()=>marks,target:()=>photo,edit:next=>change('edit',next),selectBrowse:()=>select('browse'),redraw,
    message:text=>{document.getElementById('imageInfo').textContent=text}
  });
  function redraw(){
    const enabled=ready&&!bar.hidden;
    for(const b of tools){b.disabled=!enabled;b.setAttribute('aria-pressed',String(b.dataset.markTool===tool))}
    editor.controls(enabled,tool==='browse');
    undo.disabled=!enabled||!history.canUndo;redo.disabled=!enabled||!history.canRedo;
    shapes.paint(layer,image.naturalWidth,image.naturalHeight,drawing?[...marks,drawing.mark]:marks,editor.paint);
  }
  function select(value){tool=value;redraw()}
  function change(action,next){
    if(!save||drawing)return false;
    const commit=value=>{marks=value;save(value);return true};
    const ok=action==='edit'?history.edit(marks,next,commit):history[action](marks,commit);
    if(action!=='edit')editor.reset();
    redraw();return ok;
  }
  undo.onclick=()=>change('undo');redo.onclick=()=>change('redo');
  for(const b of tools)b.onclick=()=>select(b.dataset.markTool);
  function point(e){
    const rect=frame.getBoundingClientRect(),fraction=n=>Math.min(1,Math.max(0,n));
    return [fraction((e.clientX-rect.left)/rect.width),fraction((e.clientY-rect.top)/rect.height)];
  }
  frame.onpointerdown=e=>{
    if(!ready||bar.hidden)return;
    if(editor.start(e)){e.stopPropagation();return}
    if(tool==='browse')return;
    e.stopPropagation();if(drawing||e.button!==0)return;
    const [x,y]=point(e);drawing={id:e.pointerId,mark:{type:tool,x1:x,y1:y,x2:x,y2:y}};
    try{frame.setPointerCapture(e.pointerId)}catch{/* Pointer may already be released. */}
  };
  frame.onpointermove=e=>{
    if(editor.update(e)){e.stopPropagation();return}
    if(drawing?.id!==e.pointerId)return;
    e.stopPropagation();[drawing.mark.x2,drawing.mark.y2]=point(e);redraw();
  };
  function finish(e){
    const commit=e.type==='pointerup';
    if(editor.finish(e,commit)){e.stopPropagation();return}
    if(drawing?.id!==e.pointerId)return;
    e.stopPropagation();const {mark}=drawing;drawing=null;
    if(commit){
      [mark.x2,mark.y2]=point(e);
      const b=frame.getBoundingClientRect();
      if(Math.hypot((mark.x1-mark.x2)*b.width,(mark.y1-mark.y2)*b.height)>=5){change('edit',[...marks,mark]);return}
    }
    redraw();
  }
  frame.onpointerup=frame.onpointercancel=frame.onlostpointercapture=finish;
  return {
    open(p,onEdit){
      editor.reset();drawing=null;photo=p;save=onEdit;tool='browse';ready=false;
      marks=p?.marks||[];history.reset(marks);bar.hidden=!onEdit||p.kind!=='issue';redraw();
    },
    loaded(){ready=true;layer.setAttribute('viewBox',`0 0 ${image.naturalWidth} ${image.naturalHeight}`);redraw()}
  };
}
// Like QC's photo gallery, scroll a photo and its marks as a single slide.
// The two end caps let a swipe cross the seam without pulling the page sideways.
function mountPhotoGallery(track,photos,first,source,onSelect){
  const loop=photos.length>1,sequence=loop?[photos.at(-1),...photos,photos[0]]:photos;
  const slides=sequence.map(()=>{
    const slide=document.createElement('div');
    slide.className='gallery-slide';track.append(slide);return slide;
  });
  const loaded=new Map();
  let slot=photos.indexOf(first)+Number(loop),settle;
  function release(i){
    const frame=loaded.get(i);
    if(!frame)return;
    loaded.delete(i);
    const img=frame.firstChild;
    if(img.src.startsWith('blob:'))URL.revokeObjectURL(img.src);
    img.removeAttribute('src');slides[i].replaceChildren();
  }
  async function load(i){
    if(!slides[i]||loaded.has(i))return;
    const slide=slides[i],photo=sequence[i],frame=document.createElement('div');
    // Move the decoded end cap into its matching slot instead of flashing a reload.
    for(const [j,old] of loaded){
      if(sequence[j]===photo&&old.isConnected&&Math.abs(j-slot)>1){
        loaded.delete(j);loaded.set(i,old);slide.replaceChildren(old);return;
      }
    }
    loaded.set(i,frame);frame.className='gallery-image';
    frame.innerHTML='<img draggable="false"><svg class="mark-layer" aria-hidden="true"></svg>';
    const image=frame.firstChild,layer=frame.lastChild;
    image.alt=photo.kind==='receipt'?'来料单原图':'现场照片原图';
    slide.textContent='正在读取照片…';
    try{
      const src=await source(photo);
      if(loaded.get(i)!==frame)return;
      image.src=typeof src==='string'?src:URL.createObjectURL(src);
      await image.decode();
      if(loaded.get(i)!==frame)return;
      const w=image.naturalWidth,h=image.naturalHeight;
      frame.style.setProperty('--ratio',w/h);
      layer.setAttribute('viewBox',`0 0 ${w} ${h}`);
      QcPhotoShapes.paint(layer,w,h,photo.marks||[]);
      slide.replaceChildren(frame);
      if(slot===i)onSelect(frame,index());
    }catch{
      if(loaded.get(i)!==frame)return;
      const retry=document.createElement('button');
      retry.type='button';retry.textContent='照片未加载，点此重试';
      retry.onclick=()=>{release(i);load(i)};
      slide.replaceChildren(retry);
    }
  }
  const index=()=>(slot-Number(loop)+photos.length)%photos.length;
  function select(i){
    slot=i;
    for(const [j,slide] of slides.entries()){
      slide.inert=j!==slot;slide.setAttribute('aria-hidden',String(slide.inert));
    }
    load(slot);load(slot-1);load(slot+1);
    for(const j of loaded.keys())if(Math.abs(j-slot)>1)release(j);
    onSelect(loaded.get(slot),index());
  }
  function resize(){track.scrollLeft=slot*track.clientWidth}
  function wrap(){
    if(!loop||Math.abs(track.scrollLeft-slot*track.clientWidth)>1)return;
    if(slot===0||slot===slides.length-1){select(index()+1);resize()}
  }
  select(slot);resize();
  track.onscroll=()=>{
    if(!track.clientWidth)return;
    const i=Math.max(0,Math.min(slides.length-1,Math.round(track.scrollLeft/track.clientWidth)));
    if(i!==slot)select(i);
    clearTimeout(settle);settle=setTimeout(wrap,150);
  };
  track.onscrollend=wrap;
  return {
    resize,
    turn(step){
      wrap();
      track.scrollTo({left:(slot+step)*track.clientWidth,
        behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
    },
    destroy(){
      clearTimeout(settle);track.onscroll=track.onscrollend=null;
      for(const i of loaded.keys())release(i);
      track.replaceChildren();
    }
  };
}
// Both modes zoom about the fingers' midpoint; only the editor captures a stationary press.
function createViewer(localFile){
  const dialog=document.createElement('dialog');dialog.id='viewer';dialog.setAttribute('aria-label','高清照片预览');
  dialog.innerHTML=`<header tabindex="-1" autofocus><div id="photoCaption" hidden><h2 id="photoTitle"></h2><p id="photoContext"></p></div>
    <button type="button" id="closePhoto" aria-label="关闭照片"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="m6 6 12 12M18 6 6 18"/></svg></button></header>
    <span id="imageInfo" role="status"></span>
    <div id="markTools" class="photo-markup-tools" aria-label="照片标记" role="group" hidden></div>
    <div id="imageStage">
      <div id="photoFrame"><img id="fullImage" draggable="false" alt=""><svg id="markLayer" class="mark-layer"></svg></div>
      <div id="photoTrack" hidden></div>
    </div>
    <footer id="photoTools" hidden></footer>
    <nav id="photoNav" aria-label="本组照片" hidden>
      <button type="button" aria-label="上一张"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="m15 5-7 7 7 7"/></svg></button>
      <div><span role="status"></span><small hidden>长按图片保存到手机</small></div>
      <button type="button" aria-label="下一张"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="m9 5 7 7-7 7"/></svg></button>
    </nav>`;
  document.body.append(dialog);
  const stage=dialog.querySelector('#imageStage'),image=dialog.querySelector('#fullImage'),frame=dialog.querySelector('#photoFrame');
  const info=dialog.querySelector('#imageInfo'),tools=dialog.querySelector('#photoTools');
  const nav=dialog.querySelector('#photoNav'),hint=nav.querySelector('small'),[back,next]=nav.querySelectorAll('button');
  const track=dialog.querySelector('#photoTrack');
  let markup=null,backgroundTap=null,gallery=null,zoomFrame=frame;
  // A tap must start and end off the photo. A pan/pinch must never dismiss it.
  const onBackground=e=>e.target===dialog||e.target===stage||e.target.classList.contains('gallery-slide');
  dialog.addEventListener('pointerdown',e=>{
    backgroundTap=e.isPrimary&&onBackground(e)?{id:e.pointerId,x:e.clientX,y:e.clientY}:null;
  },true);
  dialog.addEventListener('pointermove',e=>{
    if(backgroundTap&&Math.hypot(e.clientX-backgroundTap.x,e.clientY-backgroundTap.y)>8)backgroundTap=null;
  },true);
  dialog.addEventListener('pointerup',e=>{
    if(backgroundTap?.id===e.pointerId&&onBackground(e))dialog.close();
    backgroundTap=null;
  });
  dialog.addEventListener('pointercancel',()=>{backgroundTap=null});
  const pointers=new Map();
  let scale=1,x=0,y=0,url='',generation=0;
  function apply(){
    const limitX=Math.max(0,(zoomFrame.clientWidth*scale-stage.clientWidth)/2);
    const limitY=Math.max(0,(zoomFrame.clientHeight*scale-stage.clientHeight)/2);
    x=Math.max(-limitX,Math.min(limitX,x));y=Math.max(-limitY,Math.min(limitY,y));
    zoomFrame.style.transform=`translate(${x}px,${y}px) scale(${scale})`;
    track.classList.toggle('zoomed',scale>1);
  }
  function resetZoom(target){
    zoomFrame.style.transform='';zoomFrame=target;
    scale=1;x=y=0;track.classList.remove('zoomed');
    pointers.clear();backgroundTap=null;
  }
  function fit(){
    if(gallery){gallery.resize();apply();return}
    if(!image.naturalWidth||!stage.clientWidth)return;
    const ratio=Math.min(1,stage.clientWidth/image.naturalWidth,stage.clientHeight/image.naturalHeight);
    frame.style.width=image.naturalWidth*ratio+'px';frame.style.height=image.naturalHeight*ratio+'px';apply();
  }
  new ResizeObserver(fit).observe(stage);
  function zoom(to,cx,cy){
    const rect=stage.getBoundingClientRect(),mx=cx-rect.left-rect.width/2,my=cy-rect.top-rect.height/2;
    const next=Math.max(1,Math.min(8,to));
    x=mx-(mx-x)*next/scale;y=my-(my-y)*next/scale;scale=next;apply();
  }
  function geometry(){
    const [a,b]=pointers.values();
    return b?{x:(a.x+b.x)/2,y:(a.y+b.y)/2,d:Math.hypot(a.x-b.x,a.y-b.y)}:{...a,d:0};
  }
  stage.onpointerdown=e=>{
    if(e.button!==0)return;
    // Keep a stationary touch on the actual image for the phone's native save menu.
    if(!gallery||(scale>1&&e.pointerType==='mouse'))stage.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
  };
  stage.onpointermove=e=>{
    if(!pointers.has(e.pointerId)||(gallery&&pointers.size===1&&scale===1))return;
    const old=geometry();pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});const cur=geometry();
    x+=cur.x-old.x;y+=cur.y-old.y;
    if(old.d&&cur.d)zoom(scale*cur.d/old.d,cur.x,cur.y);else apply();
  };
  stage.onpointerup=stage.onpointercancel=stage.onlostpointercapture=e=>pointers.delete(e.pointerId);
  stage.oncontextmenu=()=>{backgroundTap=null};
  dialog.onkeydown=e=>{
    if(!gallery||!['ArrowLeft','ArrowRight'].includes(e.key))return;
    e.preventDefault();gallery.turn(e.key==='ArrowLeft'?-1:1);
  };
  back.onclick=()=>gallery.turn(-1);next.onclick=()=>gallery.turn(1);
  stage.ondblclick=e=>zoom(scale>1?1:3,e.clientX,e.clientY);
  stage.onwheel=e=>{
    if(gallery&&Math.abs(e.deltaX)>Math.abs(e.deltaY))return;
    e.preventDefault();zoom(scale*(e.deltaY<0?1.2:.83),e.clientX,e.clientY);
  };
  document.getElementById('closePhoto').onclick=()=>dialog.close();
  function clearImage(){
    image.removeAttribute('src');dialog.querySelector('#markLayer').replaceChildren();
    gallery?.destroy();gallery=null;resetZoom(frame);
    track.classList.remove('can-save');hint.hidden=true;info.textContent='';
    if(url)URL.revokeObjectURL(url);url='';
  }
  dialog.onclose=()=>{if(!dialog.open){generation++;markup?.open(null,null);clearImage()}};
  return async function open(record,p,{onEdit,photos,title,context}){
    const token=++generation;
    clearImage();
    dialog.classList.toggle('gallery-view',!!photos);
    dialog.querySelector('#photoCaption').hidden=nav.hidden=track.hidden=!photos;
    frame.hidden=!!photos;
    if(onEdit&&!markup)markup=createMarkup(dialog,stage,frame,image);
    markup?.open(p,onEdit);tools.hidden=!onEdit||!tools.childElementCount;
    if(!dialog.open)dialog.showModal();
    if(photos){
      dialog.querySelector('#photoTitle').textContent=title;
      dialog.querySelector('#photoContext').textContent=context;
      back.hidden=next.hidden=photos.length===1;
      const source=async photo=>{
        const cached=await localFile?.(record,photo);
        if(cached?.archive||cached?.original)return cached.archive||cached.original;
        const id=photo.remoteId||photo.id;
        return Session.readMedia?readMedia(record.id,id):mediaURL(record.id,id);
      };
      gallery=mountPhotoGallery(track,photos,p,source,(target,index)=>{
        resetZoom(target);
        nav.querySelector('span').textContent=`${index+1} / ${photos.length}`;
        hint.hidden=!target.isConnected||!track.classList.contains('can-save');
      });
      const permission=await Session.api('./api/report-permission').catch(()=>null);
      if(token!==generation||!dialog.open||!permission?.allowed)return;
      track.classList.add('can-save');hint.hidden=!zoomFrame.isConnected;
      return;
    }
    image.alt=p.kind==='receipt'?'来料单原图':'现场照片原图';info.textContent='正在读取照片…';
    try{
      const cached=await localFile(record,p);
      if(token!==generation)return;
      if(!cached&&p.state!=='ready')throw Error('本机照片不可用');
      const blob=cached?.original||cached?.archive||await readMedia(record.id,p.remoteId||p.id);
      if(token!==generation)return;
      url=URL.createObjectURL(blob);image.src=url;await image.decode();
      if(token!==generation)return;
      fit();info.textContent='';markup.loaded();
    }catch{if(token===generation)info.textContent='照片未能打开，请关闭后重试。'}
  };
}
