import {api} from './data.js';
import {btn,el,empty,icon,link} from './ui.js';

function imageFrame(rid,p,thumb) {
  const label=p.kind==='issue'?'现场照片':'来料单';
  const frame=el('div',{class:'image-frame'});
  const img=el('img',{alt:label,loading:thumb?'lazy':'eager',decoding:'async'});
  if(!thumb) frame.append(el('span',{class:'image-message',role:'status'},'正在读取原图…'));
  img.addEventListener('load',()=>{
    frame.querySelector('.image-message')?.remove();
    if (!p.marks?.length) return;
    const layer=document.createElementNS('http://www.w3.org/2000/svg','svg');
    layer.setAttribute('viewBox',`0 0 ${p.w||img.naturalWidth} ${p.h||img.naturalHeight}`);
    if(thumb) layer.setAttribute('preserveAspectRatio','xMidYMid slice');
    layer.setAttribute('class','mark-layer');
    window.QcPhotoShapes.paint(layer,p.w||img.naturalWidth,p.h||img.naturalHeight,p.marks);
    frame.append(layer);
  });
  img.addEventListener('error',()=>{
    const retry=thumb?null:btn('重新读取',()=>frame.replaceWith(imageFrame(rid,p,false)));
    frame.replaceChildren(el('span',{class:'missing-photo',role:'status'},icon('photo'),'图片未能读取',retry));
  });
  img.src=api.photo(rid,p.id,thumb);
  frame.append(img);
  return frame;
}

function preview(rid,photos,index) {
  const dialog=el('dialog',{class:'lightbox','aria-label':'高清照片预览'});
  const close=btn('关闭',()=>dialog.close(),{autofocus:true});
  const stage=el('div',{class:'image-stage',tabindex:0});
  const caption=el('p',{}), counter=el('strong',{});
  const zoom=btn('原始尺寸',()=>{
    const original=stage.classList.toggle('original');
    zoom.textContent=original?'适应窗口':'原始尺寸';
    zoom.setAttribute('aria-pressed',String(original));
  });
  const previous=btn('上一张',()=>show(index-1)),next=btn('下一张',()=>show(index+1));
  function show(i) {
    if(i<0||i>=photos.length) return;
    index=i;
    const p=photos[i];
    stage.classList.remove('original'); zoom.textContent='原始尺寸'; zoom.setAttribute('aria-pressed','false');
    stage.replaceChildren(imageFrame(rid,p,false));
    counter.textContent=`${p.kind==='issue'?'现场照片':'来料单'}  ${i+1} / ${photos.length}`;
    caption.textContent=p.caption||'未填写照片备注';
    previous.disabled=i===0; next.disabled=i===photos.length-1;
  }
  dialog.addEventListener('keydown',e=>{
    if(e.key==='ArrowLeft') show(index-1);
    if(e.key==='ArrowRight') show(index+1);
  });
  dialog.addEventListener('close',()=>dialog.remove(),{once:true});
  dialog.append(el('header',{},counter,el('div',{},zoom,close)),stage,el('footer',{},caption,el('div',{},previous,next)));
  document.body.append(dialog); show(index); dialog.showModal();
}

export function openArchivePhoto(record,id) {
  const photo=record.photos.find(p=>p.id===id);
  if(!photo) return;
  const photos=record.photos.filter(p=>p.kind===photo.kind);
  preview(record.id,photos,photos.indexOf(photo));
}

export function thumbFrame(rid,p) {
  return imageFrame(rid,p,true);
}

export function photoStrip(record,label,hrefForPhoto) {
  if(!record.previewPhotos?.length) return null;
  return el('div',{class:'photo-strip'},el('small',{},`${label} · ${record.previewCount} 张`),
    el('div',{},record.previewPhotos.map((p,i)=>{
      const a=link(imageFrame(record.id,p,true),hrefForPhoto(p.id));
      a.setAttribute('aria-label',`放大${label} ${i+1}`);
      return a;
    })));
}

export function gallery(record,kind) {
  const photos=record.photos.filter(p=>p.kind===kind);
  if(!photos.length) return empty(kind==='issue'?'此记录没有现场照片':'未附来料单照片');
  return el('div',{class:'gallery '+kind},photos.map((p,i)=>el('figure',{},
    btn(imageFrame(record.id,p,true),()=>preview(record.id,photos,i),{'aria-label':`放大${kind==='issue'?'现场照片':'来料单'} ${i+1}`}),
    p.caption?el('figcaption',{},p.caption):null)));
}
