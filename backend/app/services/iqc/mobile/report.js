'use strict';
const Report=(()=>{
  const title='来料异常记录',footer='IQC 来料检验记录',width=960,margin=48,area=width-2*margin;
  const MAX_SHARE_FILES=10,MAX_SHARE_BYTES=45*1024*1024,MAX_PAGE_BODY=1520;
  function env(){
    const ua=navigator.userAgent||'';
    const inWeChat=/MicroMessenger|wxwork/i.test(ua);
    const isIOS=/iPad|iPhone|iPod/.test(ua)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1);
    const isAndroid=/Android/i.test(ua);
    return {inWeChat,isIOS,isAndroid,secure:!!window.isSecureContext};
  }
  function safeName(parts,fallback='IQC'){
    return parts.filter(Boolean).join('-').replace(/[/\\:*?"<>|\x00-\x1f]/g,'_').replace(/\s+/g,' ').trim()||fallback;
  }
  function canShareFiles(files){
    if(!files?.length||!window.isSecureContext||typeof navigator.share!=='function'||typeof navigator.canShare!=='function')return false;
    try{return navigator.canShare({files})}catch{return false}
  }
  function buildShareBatches(files){
    if(!files?.length||!window.isSecureContext||typeof navigator.share!=='function'||typeof navigator.canShare!=='function')return [];
    const batches=[];
    let current=[],bytes=0;
    for(const file of files){
      const next=[...current,file];
      const fits=next.length<=MAX_SHARE_FILES&&(bytes+file.size<=MAX_SHARE_BYTES||!current.length);
      if(fits&&canShareFiles(next)){
        current=next;bytes+=file.size;
      }else if(current.length){
        batches.push(current);
        if(!canShareFiles([file]))return [];
        current=[file];bytes=file.size;
      }else{
        if(!canShareFiles([file]))return [];
        current=[file];bytes=file.size;
      }
    }
    if(current.length)batches.push(current);
    return batches;
  }
  function metadata(r,issues){
    const product=(name,code)=>[name,code].filter(Boolean).join(' / ');
    const products=[product(r.productName,r.materialNo||r.partNo||r.itemCode),
      ...(r.items||[]).map(i=>product(i.name,i.itemCode||i.materialNo||i.partNo)),...(r.parts||[]),
      ...issues.map(issue=>issue.product)];
    return [['供应商',r.supplier],['品名/料号',[...new Set(products.filter(Boolean))].join('、')],
      ['日期',r.date],['PO',r.poNo||r.po],['来料单',r.orderNo]]
      .filter(([,value])=>value).map(([label,value])=>`${label}：${value}`);
  }
  // Pasted notes can contain an old photo list. Remove standalone image references
  // from the clipboard only; sentences such as “与图片 1 对比有色差” are business text.
  function copyDetail(detail){
    return detail.split(/\r?\n/).filter(line=>{
      const text=line.trim();
      return !/^(?:(?:现场)?照片|图片|图)\s*\d+\s*[：:]?$/.test(text)&&
        !/^现场照片[：:]\s*\d+\s*张(?:（图[^）]*）)?$/.test(text)&&
        !/^(?:data:image\/[^\s]+|blob:https?:\/\/\S+|!\[[^\]]*\]\(\S+\)|(?:https?:\/\/[^\s/]+)?\/api\/media\/\S+)$/i.test(text)&&
        !/^https?:\/\/\S+\.(?:jpe?g|png|gif|webp|heic|avif)(?:[?#]\S*)?$/i.test(text);
    }).join('\n').trim();
  }
  function describe(r){
    const issues=InspectionNotes.list(r).map(issue=>{
      const parsed=InspectionNotes.present({note:InspectionNotes.editorNote(issue)});
      return {id:issue.id,product:parsed.product||[issue.productName,issue.materialNo].filter(Boolean).join(' / '),
        detail:(parsed.description||issue.description||'').trim()};
    });
    const fields=metadata(r,issues),issueSections=[],groups=[],photoList=[];
    let photoIndex=0,hasIssueProduct=false;
    function photos(issueId,groupLabel){
      return InspectionNotes.photos(r,issueId).map(p=>{
        const entry={id:p.id,remoteId:p.remoteId||p.id,caption:p.caption||'',marks:p.marks||[],
          index:++photoIndex,groupLabel};
        photoList.push(entry);
        return entry;
      });
    }
    for(const [n,issue] of issues.entries()){
      const label=`问题 ${n+1}`,product=issue.product?`品名/料号：${issue.product}`:'';
      const productLine=fields.includes(product)?'':product;
      const note=[productLine,issue.detail].filter(Boolean).join('\n');
      const pictures=photos(issue.id,label);
      if(note||issue.product||pictures.length)groups.push({label,productLine,detail:issue.detail,note,photos:pictures});
      const detail=copyDetail(issue.detail);
      const business=[product,detail?`问题记录：${detail}`:''].filter(Boolean);
      if(business.length){
        if(product)hasIssueProduct=true;
        issueSections.push([`【${label}】`,...business].join('\n'));
      }
    }
    const headerFields=hasIssueProduct?fields.filter(line=>!line.startsWith('品名/料号：')):fields;
    const sections=[headerFields.join('\n'),...issueSections];
    const older=photos(null,'未分组');
    if(older.length)groups.push({label:'现场照片 · 未分组',productLine:'',detail:'',note:'',photos:older});
    return {fields,groups,photoList,text:sections.filter(Boolean).join('\n\n'),empty:!groups.length};
  }
  async function withImage(blob,draw){
    const url=URL.createObjectURL(blob),img=new Image();
    try{img.src=url;await img.decode();return await draw(img)}
    finally{img.removeAttribute('src');URL.revokeObjectURL(url)}
  }
  // Measure from a decodable original first. Keep only blob references between passes,
  // and composite directly onto the final bitmap without an intermediate JPEG.
  async function loadPhoto(record,p){
    const local=await getFile(record,p);
    const inspect=blob=>withImage(blob,img=>({blob,w:img.naturalWidth,h:img.naturalHeight,marks:p.marks||[]}));
    if(local?.original){
      try{return await inspect(local.original)}catch{/* An archived conversion may still be readable. */}
    }
    return inspect(local?.archive||await readMedia(record.id,p.remoteId));
  }
  async function measurePhoto(record,p){
    const photo=await loadPhoto(record,p);
    const pad=photo.marks.length?Math.ceil(Math.min(photo.w,photo.h)*.04):0;
    return {...photo,pad};
  }
  function buildMarksOverlay(w,h,marks,pixelWidth,pixelHeight,pad=0){
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    const attrs={xmlns:'http://www.w3.org/2000/svg',width:Math.max(1,Math.round(pixelWidth)),
      height:Math.max(1,Math.round(pixelHeight)),viewBox:`${-pad} ${-pad} ${w+2*pad} ${h+2*pad}`,
      preserveAspectRatio:'none',fill:'none',stroke:'#f83b38','stroke-linecap':'round','stroke-linejoin':'round'};
    for(const [key,value] of Object.entries(attrs))svg.setAttribute(key,value);
    QcPhotoShapes.paint(svg,w,h,marks);
    return new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml'});
  }
  async function drawPhoto(ctx,p,scale){
    const {w,h,pad,ratio,marks,x}=p;
    await withImage(p.blob,img=>ctx.drawImage(img,x+pad*ratio,p.y+pad*ratio,w*ratio,h*ratio));
    if(!marks.length)return;
    const overlay=buildMarksOverlay(w,h,marks,p.width*scale,p.height*scale,pad);
    await withImage(overlay,layer=>ctx.drawImage(layer,x,p.y,p.width,p.height));
  }
  // Export a single standalone HD photo with any vector/text annotations burned in.
  async function renderPhoto(record,item,baseName,current=()=>true){
    function check(){if(!current())throw new DOMException('报告已关闭','AbortError')}
    check();
    const {blob,w,h,marks}=await loadPhoto(record,item);
    check();
    const num=String(item.index||1).padStart(2,'0');
    const directExt=blob.type==='image/png'?'png':blob.type==='image/jpeg'?'jpg':'';
    if(!marks.length&&directExt){
      const file=new File([blob],`${baseName}-图${num}.${directExt}`,{type:blob.type});
      return {file,width:w,height:h,marked:false,index:item.index||1,groupLabel:item.groupLabel||'',
        caption:item.caption||'',id:item.id};
    }
    const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
    let scale=Math.min(1,16384/Math.max(w,h),Math.sqrt(16000000/(w*h)));
    try{
      for(;;){
        check();
        try{
          canvas.width=Math.max(1,Math.round(w*scale));
          canvas.height=Math.max(1,Math.round(h*scale));
          ctx.fillStyle='#ffffff';ctx.fillRect(0,0,canvas.width,canvas.height);
          ctx.imageSmoothingQuality='high';
          await withImage(blob,img=>ctx.drawImage(img,0,0,canvas.width,canvas.height));
          check();
          if(marks.length){
            const overlay=buildMarksOverlay(w,h,marks,canvas.width,canvas.height,0);
            await withImage(overlay,layer=>ctx.drawImage(layer,0,0,canvas.width,canvas.height));
            check();
          }
          const out=await imageBlob(canvas,.92);
          check();
          const suffix=marks.length?'-已标注':'';
          const file=new File([out],`${baseName}-图${num}${suffix}.jpg`,{type:'image/jpeg'});
          return {file,width:canvas.width,height:canvas.height,marked:marks.length>0,
            index:item.index||1,groupLabel:item.groupLabel||'',caption:item.caption||'',id:item.id};
        }catch(e){
          check();
          if(canvas.width<=360)throw Error('本机未能导出此照片');
          scale*=.75;
        }
      }
    }finally{canvas.width=canvas.height=1}
  }
  async function renderPhotos(record,current=()=>true,description=describe(record),onProgress=null){
    const baseName=safeName([record.supplier,record.date],'IQC');
    const list=description.photoList||[];
    const items=[];
    for(const [i,item] of list.entries()){
      if(!current())throw new DOMException('报告已关闭','AbortError');
      onProgress?.(i+1,list.length);
      try{
        items.push(await renderPhoto(record,item,baseName,current));
      }catch(e){
        if(e?.name==='AbortError')throw e;
        items.push({error:true,index:item.index||i+1,groupLabel:item.groupLabel||'',
          caption:item.caption||'',id:item.id,marked:!!item.marks?.length});
      }
    }
    return items;
  }
  // Only complete reports are eligible. Probe the actual file, not the user agent.
  async function encode(canvas,name,complete){
    const jpeg=new File([await imageBlob(canvas,.95)],`${name}.jpg`,{type:'image/jpeg'});
    if(complete&&canShareFiles([jpeg]))return {file:jpeg,shareable:true};
    if(complete&&window.isSecureContext&&typeof navigator.share==='function'&&typeof navigator.canShare==='function'){
      try{
        const png=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
        if(png?.type==='image/png'){
          const file=new File([png],`${name}.png`,{type:png.type});
          if(canShareFiles([file]))return {file,shareable:true};
        }
      }catch{/* The JPEG preview remains available if the platform declines file sharing. */}
    }
    return {file:jpeg,shareable:false};
  }
  function packSlices(slices,continuation){
    const pages=[];
    let bucket=[],bodyHeight=0;
    function flush(){
      if(!bucket.length)return;
      pages.push(bucket);bucket=[];bodyHeight=0;
    }
    for(let i=0;i<slices.length;i++){
      const s=slices[i],h=s.bottom-s.top;
      const gap=bucket.length?s.gapBefore:0;
      let needed=gap+h;
      if(s.keepWithNext&&i+1<slices.length){
        const next=slices[i+1];
        needed+=next.gapBefore+(next.bottom-next.top);
      }
      if(bucket.length&&bodyHeight+needed>MAX_PAGE_BODY)flush();
      bodyHeight+=(bucket.length?s.gapBefore:0)+h;
      bucket.push(s);
    }
    flush();
    const total=pages.length;
    const footerFont='400 28px "PingFang SC","Microsoft YaHei",sans-serif';
    const contFont='500 26px "PingFang SC","Microsoft YaHei",sans-serif';
    return pages.map((pageSlices,pageIndex)=>{
      const out=[];
      let py=margin;
      if(pageIndex>0){
        out.push({text:`${continuation}（续）`,font:contFont,color:'#48504e',x:margin,y:py});
        py+=42;
        out.push({rule:true,y:py});
        py+=20;
      }
      for(const [sliceIdx,s] of pageSlices.entries()){
        if(sliceIdx>0)py+=s.gapBefore;
        const skipRule=sliceIdx===0&&pageIndex>0&&!!s.blocks[0]?.rule;
        const dy=py-s.top-(skipRule?20:0);
        for(const b of s.blocks){
          if(b.rule&&skipRule)continue;
          out.push({...b,y:b.y+dy});
        }
        py+=(s.bottom-s.top)-(skipRule?20:0);
      }
      py+=28;
      out.push({text:`${footer} · 第 ${pageIndex+1} / ${total} 页`,font:footerFont,color:'#445b54',x:margin,y:py});
      return {blocks:out,height:py+Math.ceil(28*1.5)+margin};
    });
  }
  async function render(record,current=()=>true,description=describe(record)){
    const {fields,groups,text,empty}=description;
    if(empty)throw Error('还没有异常文字或现场照片');
    const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d'),blocks=[],slices=[],missing=[];
    let y=margin,number=0;
    function check(){if(!current())throw new DOMException('报告已关闭','AbortError')}
    function measureLines(value,x,top,maxWidth,size,bold=false,color='#202223'){
      const font=`${bold?'600':'400'} ${size}px "PingFang SC","Microsoft YaHei",sans-serif`,leading=Math.ceil(size*1.5);
      const out=[];
      ctx.font=font;
      function push(lineText){out.push({text:lineText,font,color,x,y:top,leading});top+=leading}
      for(const part of value.replace(/\r\n?/g,'\n').split('\n')){
        let row='';
        for(const char of part){
          if(row&&ctx.measureText(row+char).width>maxWidth){push(row);row=''}
          row+=char;
        }
        push(row);
      }
      return {lines:out,bottom:top};
    }
    function textBlock(target,value,x,top,maxWidth,size,bold=false,color='#202223'){
      const measured=measureLines(value,x,top,maxWidth,size,bold,color);
      for(const line of measured.lines)target.push(line);
      return measured.bottom;
    }
    function commitSlice(sliceBlocks,top,bottom,gapBefore=0,keepWithNext=false){
      for(const b of sliceBlocks)blocks.push(b);
      slices.push({top,bottom,blocks:sliceBlocks,gapBefore,keepWithNext});
    }
    async function photoRow(row,gapBefore){
      const cells=[],gap=20,available=area-(row.length-1)*gap,rowTop=y,rowBlocks=[];
      let totalWeight=0;
      for(const p of row){
        check();number++;
        let photo;
        try{photo=await measurePhoto(record,p)}catch{missing.push(number)}
        check();
        // Give a landscape and portrait pair a common height; reserve usable
        // width for the neighbour of an unusually narrow or panoramic image.
        const weight=photo?Math.min(2,Math.max(.5,(photo.w+2*photo.pad)/(photo.h+2*photo.pad))):1;
        cells.push({p,photo,number,weight});totalWeight+=weight;
      }
      let bottom=y,x=margin;
      for(const {p,photo,number,weight} of cells){
        const cellWidth=available*weight/totalWeight;
        let end=y,caption=p.caption;
        if(photo){
          const w=photo.w+2*photo.pad,h=photo.h+2*photo.pad;
          const ratio=Math.min(cellWidth/w,area*1.42/row.length/h);
          const width=w*ratio,height=h*ratio;
          rowBlocks.push({...photo,x:x+(cellWidth-width)/2,y,width,height,ratio});end+=height;
        }else{
          end=textBlock(rowBlocks,`现场照片 ${number} 缺失`,x,end,cellWidth,30,true);
          caption=[caption,...p.marks.filter(m=>m.type==='text').map(m=>m.text)].filter(Boolean).join('；');
        }
        if(caption)end=textBlock(rowBlocks,caption,x,end+6,cellWidth,28,false,'#48504e');
        bottom=Math.max(bottom,end);x+=cellWidth+gap;
      }
      commitSlice(rowBlocks,rowTop,bottom,gapBefore);
      y=bottom+gap;
    }
    async function paintBitmap(pageBlocks,pageHeight,fileName,complete){
      let scale=Math.min(3,16384/pageHeight,Math.sqrt(16000000/(width*pageHeight)));
      for(;;){
        check();
        try{
          canvas.width=Math.max(1,Math.floor(width*scale));canvas.height=Math.ceil(pageHeight*scale);
          ctx.scale(canvas.width/width,canvas.height/pageHeight);ctx.fillStyle='white';ctx.fillRect(0,0,width,pageHeight);
          ctx.textBaseline='top';ctx.imageSmoothingQuality='high';
          for(const block of pageBlocks){
            if(block.blob){
              check();await drawPhoto(ctx,block,scale);
            }else if(block.rule){
              ctx.fillStyle='#d9deda';ctx.fillRect(margin,block.y,area,1.5);
            }else{
              ctx.font=block.font;ctx.fillStyle=block.color;ctx.fillText(block.text,block.x,block.y);
            }
          }
          const result=await encode(canvas,fileName,complete);check();
          return {...result,width:canvas.width,height:canvas.height};
        }catch(e){
          check();
          if(canvas.width<=360)throw Error('本机未能生成完整报告图');
          scale*=.7;
        }
      }
    }
    try{
      const headerTop=y,headerBlocks=[];
      y=textBlock(headerBlocks,record.supplier||title,margin,y,area,52,true);
      if(record.supplier)y=textBlock(headerBlocks,title,margin,y,area,30,false,'#48504e');
      y+=16;
      for(const field of fields.filter(v=>!v.startsWith('供应商：'))){
        y=textBlock(headerBlocks,field,margin,y,area,32,false,'#414846');
      }
      commitSlice(headerBlocks,headerTop,y,0);
      for(const group of groups){
        check();
        y+=20;
        const headTop=y,headBlocks=[{rule:true,y}];
        y+=26;
        y=textBlock(headBlocks,group.label,margin,y,area,38,true);
        commitSlice(headBlocks,headTop,y,20,true);
        if(group.note){
          const measured=measureLines(group.note,margin,y,area,34,false,'#202223');
          for(const line of measured.lines){
            commitSlice([line],line.y,line.y+line.leading,0);
          }
          y=measured.bottom;
        }
        if(group.photos.length)y+=12;
        for(let i=0;i<group.photos.length;i+=2){
          await photoRow(group.photos.slice(i,i+2),i===0?12:20);
        }
      }
      y+=28;
      y=textBlock(blocks,footer,margin,y,area,28,false,'#445b54');
      const height=y+margin;
      const name=safeName([record.supplier,record.date,title],title);
      const complete=!missing.length;
      const fullScale=Math.min(3,16384/height,Math.sqrt(16000000/(width*height)));
      const full=await paintBitmap(blocks,height,name,complete);
      let pages=[full];
      // When a long report would drop below 2x (1920px wide) as a single bitmap,
      // also produce crisp 3x (2880px wide) paginated HD pages that resist compression.
      if(fullScale<2){
        const packed=packSlices(slices,record.supplier||title);
        if(packed.length>1){
          pages=[];
          for(const [idx,pageSpec] of packed.entries()){
            check();
            pages.push(await paintBitmap(pageSpec.blocks,pageSpec.height,`${name}-第${idx+1}页`,complete));
          }
        }
      }
      return {...full,pages,paginated:pages.length>1,missing,text};
    }finally{canvas.width=canvas.height=1}
  }
  return {describe,render,renderPhoto,renderPhotos,canShareFiles,buildShareBatches,env};
})();

(()=>{
  const dialog=$('reportDialog'),sheet=$('reportSheet'),content=$('reportContent');
  const info=$('reportInfo'),downloadAll=$('downloadAll'),copy=$('copyReport'),field=$('reportText');
  const pendingDownloads=new Set();
  let job=null;
  function current(j){
    if(!j||j!==job||!dialog.open||active!==j.source||page!=='memo')return false;
    try{return !!Session.requireScope()&&Session.lease===j.lease}catch{return false}
  }
  function readDataURL(file){
    return new Promise((resolve,reject)=>{
      const reader=new FileReader();
      reader.onload=()=>resolve(String(reader.result||''));
      reader.onerror=()=>reject(reader.error||Error('读取图片失败'));
      reader.readAsDataURL(file);
    });
  }
  async function previewURL(file,j){
    if(j.env.inWeChat){
      try{return await readDataURL(file)}catch{/* Fall back to an object URL if data URL encoding fails. */}
    }
    const url=URL.createObjectURL(file);
    j.urls.push(url);
    return url;
  }
  function revokeDownloads(){
    for(const entry of pendingDownloads){
      clearTimeout(entry.timer);URL.revokeObjectURL(entry.url);
    }
    pendingDownloads.clear();
  }
  function triggerDownload(file){
    const url=URL.createObjectURL(file);
    const entry={url,timer:0};
    entry.timer=setTimeout(()=>{pendingDownloads.delete(entry);URL.revokeObjectURL(url)},60000);
    pendingDownloads.add(entry);
    const link=document.createElement('a');
    link.href=url;link.download=file.name;link.style.display='none';
    document.body.append(link);link.click();link.remove();
  }
  async function downloadFiles(files,j,onProgress){
    for(const [i,file] of files.entries()){
      if(!current(j))return false;
      onProgress?.(i+1,files.length);
      triggerDownload(file);
      if(i+1<files.length)await new Promise(resolve=>setTimeout(resolve,320));
    }
    return current(j);
  }
  function batchLabel(batches,index){
    if(batches.length<=1){
      const count=batches[0]?.length||0;
      return count>1?`下载图片（${count} 张）`:'下载图片';
    }
    const start=batches.slice(0,index).reduce((sum,b)=>sum+b.length,0)+1;
    const end=start+batches[index].length-1;
    return index===0?`下载图片（第 1 批 ${start}-${end}）`:`继续下载下一批（${start}-${end}）`;
  }
  function syncButtons(j){
    if(!current(j))return;
    const count=j.allFiles.length;
    const useShare=j.env.isIOS&&!j.env.inWeChat&&j.shareBatches.length>0;
    downloadAll.disabled=j.busyAction||!j.ready||!count;
    if(!j.ready&&j.description.photoList.length){
      downloadAll.textContent='准备图片中…';
    }else if(!count){
      downloadAll.textContent='下载图片';
    }else if(useShare){
      downloadAll.textContent=batchLabel(j.shareBatches,j.batchIndex);
    }else{
      downloadAll.textContent=count>1?`下载图片（${count} 张）`:'下载图片';
    }
  }
  function buildHeader(record,fields){
    const card=document.createElement('section');card.className='report-card';
    const top=document.createElement('div');top.className='report-card-top';
    const kicker=document.createElement('span');kicker.className='report-kicker';kicker.textContent='来料异常记录';
    top.append(kicker);
    if(record.date){
      const date=document.createElement('span');date.className='report-date';date.textContent=record.date;
      top.append(date);
    }
    card.append(top);
    const heading=document.createElement('h2');heading.className='report-supplier';
    heading.textContent=record.supplier||'来料异常记录';
    card.append(heading);
    const rows=fields.filter(line=>!line.startsWith('供应商：')&&!line.startsWith('日期：'));
    if(rows.length){
      const list=document.createElement('dl');list.className='report-fields';
      for(const line of rows){
        const sep=line.indexOf('：');
        const dt=document.createElement('dt'),dd=document.createElement('dd');
        dt.textContent=sep>0?line.slice(0,sep):'信息';
        dd.textContent=sep>0?line.slice(sep+1):line;
        list.append(dt,dd);
      }
      card.append(list);
    }
    return card;
  }
  function buildPhotoSlot(item){
    const card=document.createElement('figure');card.className='report-photo-card';
    const head=document.createElement('figcaption');head.className='report-photo-head';
    const label=document.createElement('strong');label.textContent=`图 ${item.index}`;
    head.append(label);
    if(item.marks?.length){
      const badge=document.createElement('span');badge.className='report-photo-badge';badge.textContent='已标注';
      head.append(badge);
    }
    const state=document.createElement('div');state.className='report-photo-state';
    state.textContent='正在加载高清图片…';
    card.append(head,state);
    return {card,state};
  }
  function fillPhotoSlot(slot,rendered,item){
    const {card,state}=slot;
    if(rendered.error){
      card.classList.add('is-missing');
      state.textContent=`现场照片 ${item.index} 缺失`;
      const extra=[item.caption,...(item.marks||[]).filter(m=>m.type==='text').map(m=>m.text)].filter(Boolean).join('；');
      if(extra){
        const foot=document.createElement('div');foot.className='report-photo-foot';foot.textContent=extra;
        card.append(foot);
      }
      return;
    }
    const img=document.createElement('img');img.className='report-photo-img';
    img.width=rendered.width;img.height=rendered.height;
    img.alt=`现场照片 ${item.index}${rendered.marked?'（已标注）':''}`;
    img.src=rendered.url;
    state.replaceWith(img);
    if(item.caption){
      const foot=document.createElement('div');foot.className='report-photo-foot';foot.textContent=item.caption;
      card.append(foot);
    }
  }
  function buildReportDom(record,description){
    const fragment=document.createDocumentFragment();
    const slots=new Map();
    fragment.append(buildHeader(record,description.fields));
    for(const group of description.groups){
      const card=document.createElement('section');card.className='report-issue';
      const head=document.createElement('div');head.className='report-issue-head';
      const tag=document.createElement('span');tag.className='report-issue-tag';tag.textContent=group.label;
      head.append(tag);
      if(group.photos.length){
        const count=document.createElement('span');count.className='report-issue-count';
        count.textContent=`${group.photos.length} 张照片`;
        head.append(count);
      }
      card.append(head);
      if(group.productLine){
        const product=document.createElement('p');product.className='report-issue-product';
        product.textContent=group.productLine;card.append(product);
      }
      const bodyText=group.detail??group.note;
      if(bodyText){
        const body=document.createElement('p');body.className='report-issue-body';
        body.textContent=bodyText;card.append(body);
      }
      if(group.photos.length){
        const photosBox=document.createElement('div');photosBox.className='report-issue-photos';
        for(const item of group.photos){
          const slot=buildPhotoSlot(item);
          slots.set(item.index,slot);
          photosBox.append(slot.card);
        }
        card.append(photosBox);
      }
      fragment.append(card);
    }
    const signoff=document.createElement('p');signoff.className='report-signoff';
    signoff.textContent=description.photoList.length?'IQC 来料检验记录 · 长按任意图片可单张存相册':'IQC 来料检验记录';
    fragment.append(signoff);
    return {fragment,slots};
  }
  function release(){
    clearTimeout(job?.feedback);
    content.replaceChildren();
    for(const url of job?.urls||[])URL.revokeObjectURL(url);
    job=null;sheet.scrollTop=0;
    field.hidden=true;field.value='';field.classList.remove('copy-buffer');
    downloadAll.disabled=false;downloadAll.textContent='下载图片';
    copy.textContent='复制完整说明';info.textContent='';
  }
  $('openReport').onclick=async()=>{
    if(dialog.open||!active||!Session.workspace||page!=='memo')return;
    const source=active;
    try{await Session.api('./api/report-permission')}catch(error){tell(error.message);return}
    if(active!==source||page!=='memo'||dialog.open)return;
    release();
    const description=Report.describe(active);
    const j={source:active,lease:Session.lease,description:clone(description),text:description.text,
      env:Report.env(),urls:[],allFiles:[],shareBatches:[],batchIndex:0,ready:false,busyAction:false};
    job=j;
    copy.disabled=!j.text;
    downloadAll.disabled=true;
    downloadAll.textContent=description.photoList.length?'准备图片中…':'下载图片';
    $('memoMore').open=false;dialog.showModal();
    if(description.empty){info.textContent='暂无验货问题';j.ready=true;syncButtons(j);return}
    const {fragment,slots}=buildReportDom(j.source,j.description);
    content.append(fragment);
    const list=j.description.photoList||[];
    const missing=[];
    if(list.length){
      const baseName=[j.source.supplier,j.source.date].filter(Boolean).join('-').replace(/[/\\:*?"<>|\x00-\x1f]/g,'_').replace(/\s+/g,' ').trim()||'IQC';
      for(const [i,item] of list.entries()){
        if(!current(j))return;
        let rendered;
        try{
          rendered=await Report.renderPhoto(j.source,item,baseName,()=>current(j));
        }catch(e){
          if(e?.name==='AbortError')return;
          rendered={error:true,index:item.index||i+1,marked:!!item.marks?.length};
          missing.push(item.index||i+1);
        }
        if(!current(j))return;
        if(rendered.file){
          rendered.url=await previewURL(rendered.file,j);
          if(!current(j))return;
          j.allFiles.push(rendered.file);
        }
        const slot=slots.get(item.index);
        if(slot)fillPhotoSlot(slot,rendered,item);
      }
    }
    if(!current(j))return;
    j.shareBatches=!j.env.inWeChat&&j.env.isIOS?Report.buildShareBatches(j.allFiles):[];
    j.batchIndex=0;
    j.ready=true;
    info.textContent=missing.length?`第 ${missing.join('、')} 张照片缺失`:'';
    syncButtons(j);
  };
  downloadAll.onclick=async()=>{
    const j=job;
    if(!current(j)||!j.ready||j.busyAction||!j.allFiles.length)return;
    j.busyAction=true;syncButtons(j);
    try {
      if(!await authorizeExport(j))return;
      await exportBatch(j);
    } finally {if(current(j)){j.busyAction=false;syncButtons(j)}}
  };
  async function exportBatch(j){
    if(j.env.inWeChat){
      info.textContent='微信内暂不支持一键批量保存，请直接长按上方图片「保存图片」，或点右上角在浏览器打开。';
      return;
    }
    if(j.env.isIOS){
      if(!j.shareBatches.length){
        info.textContent='请直接长按上方图片选「存储到“照片”」保存（以后配好正式域名后，点这里即可一键存全部图片进相册）。';
        return;
      }
      const batch=j.shareBatches[j.batchIndex];
      info.textContent='';
      try{
        await navigator.share({files:batch});
        if(current(j)&&j.shareBatches.length>1){
          const doneBatch=j.batchIndex+1;
          j.batchIndex=(j.batchIndex+1)%j.shareBatches.length;
          info.textContent=j.batchIndex===0?'全部分批已打开保存面板':`第 ${doneBatch} / ${j.shareBatches.length} 批已完成，请再点一次继续下一批`;
        }
      }catch(e){
        if(current(j)&&e?.name!=='AbortError')info.textContent='保存未完成，也可以直接长按上方图片保存';
      }
      return;
    }
    const ok=await downloadFiles(j.allFiles,j,(done,total)=>{
      info.textContent=total>1?`正在下载图片 ${done} / ${total}…`:'正在下载图片…';
    });
    if(ok)info.textContent=j.allFiles.length>1?`已发起下载全部 ${j.allFiles.length} 张图片`:'已发起下载图片';
  }
  copy.onclick=async()=>{
    const j=job;if(!current(j)||!j.text)return;
    if(!await authorizeExport(j))return;
    const value=j.text;
    field.value=value;field.hidden=false;field.classList.add('copy-buffer');
    field.focus({preventScroll:true});field.select();field.setSelectionRange(0,value.length);
    const plain=e=>{
      if(e.clipboardData){e.clipboardData.setData('text/plain',value);e.preventDefault()}
    };
    // Safari's LAN HTTP page has no Async Clipboard API. Copy inside this click,
    // from a selectable element inside the modal (elements outside it are inert).
    document.addEventListener('copy',plain);
    let copied=false;
    try{copied=document.execCommand('copy')}catch{}
    finally{document.removeEventListener('copy',plain)}
    if(!copied&&navigator.clipboard?.writeText){
      try{await navigator.clipboard.writeText(value);copied=true}catch{}
    }
    if(!current(j))return;
    field.classList.remove('copy-buffer');field.hidden=copied;
    clearTimeout(j.feedback);
    if(copied){
      field.value='';copy.focus({preventScroll:true});copy.textContent='已复制';
      j.feedback=setTimeout(()=>{if(current(j))copy.textContent='复制完整说明'},1800);
    }else{
      field.focus();field.select();field.setSelectionRange(0,value.length);
      copy.textContent='复制完整说明';
    }
  };
  $('closeReport').onclick=()=>dialog.close();
  async function authorizeExport(j){
    try{
      await Session.api('./api/report-permission');
      return current(j);
    }catch(error){
      if(dialog.open)dialog.close();
      tell(error.message);
      return false;
    }
  }
  dialog.addEventListener('close',()=>{if(!dialog.open)release()});
  window.addEventListener('iqc-locked',()=>{revokeDownloads();if(dialog.open)dialog.close();release()});
})();
