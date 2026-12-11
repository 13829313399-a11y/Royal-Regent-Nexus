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
      marks=p?.marks||[];history.reset(marks);bar.hidden=true;redraw();
    },
    editing(enabled){bar.hidden=!enabled||photo?.kind!=='issue';editor.reset();select('browse')},
    loaded(){ready=true;layer.setAttribute('viewBox',`0 0 ${image.naturalWidth} ${image.naturalHeight}`);redraw()}
  };
}
// Viewer opens the archive itself. Two fingers zoom about their midpoint; one drags.
function createViewer(){
  const dialog=document.createElement('dialog');dialog.id='viewer';dialog.setAttribute('aria-label','高清照片预览');
  dialog.innerHTML=`<header tabindex="-1" autofocus><h2 id="photoTitle" hidden></h2><span id="imageInfo" role="status"></span><button id="savePhoto" aria-haspopup="dialog" hidden>保存原图</button><button id="editPhoto" hidden>编辑</button><button id="closePhoto" aria-label="关闭照片">×</button></header>
    <p id="photoContext" hidden></p>
    <div id="markTools" class="photo-markup-tools" aria-label="照片标记" role="group" hidden></div>
    <div id="imageStage"><div id="photoFrame"><img id="fullImage" draggable="false" alt=""><svg id="markLayer" class="mark-layer"></svg></div></div>
    <footer id="photoTools" hidden></footer>
    <nav id="photoNav" aria-label="本组照片" hidden><button type="button">‹ 上一张</button><span role="status"></span><button type="button">下一张 ›</button></nav>`;
  document.body.append(dialog);
  const stage=dialog.querySelector('#imageStage'),image=dialog.querySelector('#fullImage'),frame=dialog.querySelector('#photoFrame');
  const info=dialog.querySelector('#imageInfo'),edit=dialog.querySelector('#editPhoto'),tools=dialog.querySelector('#photoTools');
  const save=dialog.querySelector('#savePhoto');
  // A plain image allows the OS long-press menu, outside the viewer's drawing
  // and pinch gestures. Open it only on an explicit save tap.
  const exportDialog=document.createElement('dialog');
  exportDialog.className='photo-export';exportDialog.setAttribute('aria-label','保存照片');
  exportDialog.innerHTML=`<form method="dialog"><strong tabindex="-1" autofocus>保存照片</strong><button>关闭</button></form>
    <p>长按图片，选择手机提供的存图选项；也可以下载原文件。</p>
    <img alt="待保存的照片"><button type="button" class="download-photo">下载图片文件</button>`;
  document.body.append(exportDialog);
  const exportImage=exportDialog.querySelector('img'),download=exportDialog.querySelector('.download-photo');
  let downloadName='';
  save.onclick=async()=>{
    const source=url;
    try{await Session.api('./api/report-permission')}catch(error){info.textContent=error.message;return}
    if(source!==url||!dialog.open)return;
    if(!url||!Session.requireScope())return;
    exportImage.src=url;exportDialog.showModal();
  };
  download.onclick=async()=>{
    const source=url;
    download.disabled=true;
    try{
      await Session.api('./api/report-permission');
      if(!source||source!==url||!exportDialog.open||!dialog.open)return;
      const link=document.createElement('a');
      link.href=source;link.download=downloadName;link.click();
    }catch(error){
      if(exportDialog.open)exportDialog.close();
      info.textContent=error.message;
    }finally{download.disabled=false}
  };
  exportDialog.onclose=()=>exportImage.removeAttribute('src');
  let markup=null,editing=false,backgroundTap=null;
  function setEditing(enabled){
    editing=enabled;markup?.editing(enabled);tools.hidden=!enabled||!tools.childElementCount;
    edit.textContent=enabled?'结束编辑':'编辑';
  }
  edit.onclick=()=>setEditing(!editing);
  // A tap must start and end off the photo. A pan/pinch must never dismiss it.
  const onBackground=e=>e.target===dialog||e.target===stage;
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
    const limitX=Math.max(0,(image.clientWidth*scale-stage.clientWidth)/2);
    const limitY=Math.max(0,(image.clientHeight*scale-stage.clientHeight)/2);
    x=Math.max(-limitX,Math.min(limitX,x));y=Math.max(-limitY,Math.min(limitY,y));
    frame.style.transform=`translate(${x}px,${y}px) scale(${scale})`;
  }
  function fit(){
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
  stage.onpointerdown=e=>{stage.setPointerCapture(e.pointerId);pointers.set(e.pointerId,{x:e.clientX,y:e.clientY})};
  stage.onpointermove=e=>{
    if(!pointers.has(e.pointerId))return;
    const old=geometry();pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});const cur=geometry();
    x+=cur.x-old.x;y+=cur.y-old.y;
    if(old.d&&cur.d)zoom(scale*cur.d/old.d,cur.x,cur.y);else apply();
  };
  stage.onpointerup=stage.onpointercancel=e=>pointers.delete(e.pointerId);
  stage.ondblclick=e=>zoom(scale>1?1:3,e.clientX,e.clientY);
  stage.onwheel=e=>{e.preventDefault();zoom(scale*(e.deltaY<0?1.2:.83),e.clientX,e.clientY)};
  document.getElementById('closePhoto').onclick=()=>dialog.close();
  function clearImage(){
    image.removeAttribute('src');dialog.querySelector('#markLayer').replaceChildren();
    save.hidden=true;if(exportDialog.open)exportDialog.close();
    if(url)URL.revokeObjectURL(url);url='';pointers.clear();backgroundTap=null;
  }
  dialog.onclose=()=>{if(!dialog.open){generation++;markup?.open(null,null);clearImage()}};
  const title=dialog.querySelector('#photoTitle'),context=dialog.querySelector('#photoContext'),nav=dialog.querySelector('#photoNav');
  return async function open(record,p,onEdit,startEditing=false,localFile=null,gallery=null){
    const token=++generation;scale=1;x=y=0;apply();
    clearImage();
    dialog.classList.toggle('gallery-view',!!gallery);
    title.hidden=context.hidden=nav.hidden=!gallery;
    dialog.querySelector('#closePhoto').textContent=gallery?'关闭':'×';
    if(gallery){
      const {photos}=gallery,index=photos.indexOf(p),[back,next]=nav.querySelectorAll('button');
      title.textContent=gallery.title;context.textContent=gallery.context;
      nav.querySelector('span').textContent=`${index+1} / ${photos.length}`;
      back.disabled=index===0;next.disabled=index===photos.length-1;
      back.onclick=()=>open(record,photos[index-1],null,false,localFile,gallery);
      next.onclick=()=>open(record,photos[index+1],null,false,localFile,gallery);
    }
    if(onEdit&&!markup)markup=createMarkup(dialog,stage,frame,image);
    markup?.open(p,onEdit);edit.hidden=!onEdit;setEditing(startEditing&&!!onEdit);
    image.alt=p.kind==='receipt'?'来料单原图':'现场照片原图';info.textContent='正在读取照片…';
    if(!dialog.open)dialog.showModal();
    try{
      let src=mediaURL(record.id,p.remoteId||p.id);
      if(onEdit||localFile||Session.readMedia){
        const cached=localFile?await localFile(p):onEdit?await getFile(record,p):null;
        if(token!==generation)return;
        if(!cached&&onEdit&&p.state!=='ready')throw Error('本机照片不可用');
        const blob=cached?.original||cached?.archive||((Session.readMedia||onEdit)?await readMedia(record.id,p.remoteId||p.id):null);
        if(token!==generation)return;
        if(blob){
          url=URL.createObjectURL(blob);src=url;
          if(onEdit){
            save.textContent=cached?.original?'保存原图':'保存归档图';
            const ext=blob.type.split('/')[1]?.replace('jpeg','jpg')||'jpg';
            downloadName=blob.name||`IQC-${p.id}.${ext}`;save.hidden=false;
          }
        }
      }
      image.src=src;await image.decode();
      if(token!==generation)return;
      fit();info.textContent='';
      if(markup)markup.loaded();
      else{
        const layer=dialog.querySelector('#markLayer');
        layer.setAttribute('viewBox',`0 0 ${image.naturalWidth} ${image.naturalHeight}`);
        QcPhotoShapes.paint(layer,image.naturalWidth,image.naturalHeight,p.marks||[]);
      }
    }catch{if(token===generation)info.textContent='照片未能打开，请关闭后重试。'}
  };
}
