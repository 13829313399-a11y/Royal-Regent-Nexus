'use strict';
// The archive and the scoring dialog use the same supplier view and rating snapshots.
const SupplierDetail=(()=>{
  function element(tag,text='',style=''){
    const el=document.createElement(tag);el.textContent=text;if(style)el.className=style;return el;
  }
  function recent(list){
    const scored=list.filter(r=>r.rating?.state==='submitted'&&Number.isInteger(r.rating.total)).sort(byDate).slice(0,5);
    const sum=scored.reduce((n,r)=>n+r.rating.total,0);
    return {score:scored.length?Number((sum/scored.length).toFixed(1)):'—',count:scored.length};
  }
  function byDate(a,b){
    // Match the archive's SQLite ordering even when several arrivals share a timestamp.
    for(const key of ['date','createdAt','id']){
      const left=a[key]||'',right=b[key]||'';
      if(left!==right)return left<right?1:-1;
    }
    return 0;
  }
  function points(value,unit){
    const box=element('div','','score');box.append(element('b',value),' ',element('small',unit));return box;
  }
  function recordName(r){
    return r.items?.map(i=>i.name).filter(Boolean).join('、')||r.parts?.join('、')||
      InspectionNotes.list(r).map(i=>InspectionNotes.present(i).product).find(Boolean)||'来料验货';
  }
  const reference=r=>r.orderNo?`来料单 ${r.orderNo}`:`记录 #${r.id.slice(-8)}`;
  function body(r,supplierId,viewer,loadThumb){
    const card=element('div','','body'),rating=r.rating,issues=InspectionNotes.list(r);
    const final=rating?.state==='submitted',deductions=(rating?.standard.items||[]).filter(f=>{
      const value=rating.items[f.key].score;return Number.isInteger(value)&&value<f.max;
    });
    function link(label,view){
      const a=element('a',label);
      const params=new URLSearchParams({record:r.id,space:Session.requireScope(),view});
      if(supplierId!=null)params.set('fromSupplier',supplierId);
      a.href='./?'+params;return a;
    }
    function thumbnail(parent,photos,label){
      if(!photos.length)return;
      const first=photos[0],btn=element('button','','thumb'),img=document.createElement('img');
      btn.type='button';img.alt='';img.loading='lazy';btn.setAttribute('aria-label',`查看${label}，共 ${photos.length} 张`);
      btn.append(img);if(first.marks?.length)btn.append(QcPhotoShapes.thumbnail(first));
      btn.append(element('span',`${photos.length} 张`));parent.append(btn);loadThumb(img,r,first);
      btn.onclick=()=>viewer(r,first,null,false,null,{photos,title:label,context:reference(r)});
    }
    function fact(text,photos,label,fields,fallback){
      const box=element('section','','fact'),heading=element('h3',fields.length?'':fallback);
      for(const [i,f] of fields.entries()){
        const item=rating.items[f.key],shared=item.issueIds?.length>1,loss=f.max-item.score;
        if(i)heading.append('；');
        heading.append(f.label+' ',element('span',shared?`${item.issueIds.length} 条共扣 ${loss} 分`:`−${loss} 分`,'loss'));
      }
      if(fields.length&&rating.state==='draft')heading.append(' · 草稿');
      const row=element('div','','observation');row.append(element('p',text));
      thumbnail(row,photos,label);box.append(heading,row);card.append(box);
    }
    // Preserve notebook order even when one observation supports several deductions.
    for(const [n,issue] of issues.entries()){
      const fields=deductions.filter(f=>rating.items[f.key].issueIds?.includes(issue.id));
      const fallback=!final?'本次现场记录':deductions.length?'现场记录 · 未关联扣分':'现场记录 · 未扣分';
      fact(issue.note||'现场照片记录',InspectionNotes.photos(r,issue.id),`问题 ${n+1} 的现场照片`,fields,fallback);
    }
    const ungrouped=InspectionNotes.photos(r,null);
    if(ungrouped.length)fact('旧照片未关联具体问题',ungrouped,'本单现场照片',[],'本单现场照片');
    for(const f of deductions){
      const item=rating.items[f.key];
      const linked=issues.some(i=>item.issueIds?.includes(i.id));
      if(!linked)fact(item.reason?'其他原因：'+item.reason:'未填写扣分依据',[],'',[f]);
      else if(item.reason)card.append(element('p',`${f.label} · 其他原因：${item.reason}`,'observation-result'));
    }
    if(!card.childElementCount)card.append(element('p',final?'本次未扣分，无现场问题记录。':'还没有现场问题记录。','empty'));
    if(!final&&!r._readOnly){
      const actions=element('div','','batch-actions'),rate=link(rating?.state==='partial'?'补评':'评分','rate');
      rate.className='rate';actions.append(link('验货随手记','memo'),rate);card.append(actions);
    }
    const details=element('details','','all');
    if(rating){
      for(const f of rating.standard.items){
        const value=rating.items[f.key].score,row=element('div','','field'),pair=element('div','','pair');
        pair.append(element('b',f.label),element('span',Number.isInteger(value)?`${value} / ${f.max}`:'未评'));
        row.append(pair,element('small',f.basis));details.append(row);
      }
      details.append(element('small',`${rating.standard.version} · ${rating.standard.passScore} 分合格`));
    }
    for(const [key,label] of Object.entries({performance:'供方业绩',assessment:'供方考核'})){
      const s=r.sessions?.[key];if(!s)continue;
      const status=s.finished?s.scores.reduce((a,b)=>a+b,0)+' 分':s.scores.some(n=>n!==null)?'评分中':'待评分';
      details.append(element('small',`${label}（旧表）：${status}　`));
    }
    const receipts=(r.photos||[]).filter(p=>p.kind==='receipt');
    if(receipts.length){
      const row=element('div','','field pair');row.append(element('b','来料单'));thumbnail(row,receipts,'来料单');details.append(row);
    }
    if(final&&!r._readOnly)details.append(link('查看或修正评分 ›','score'),link('验货随手记','memo'));
    if(details.childElementCount){
      details.prepend(element('summary',rating?'完整评分明细':r.sessions?'历史评分明细':'来料单'));card.append(details);
    }
    return card;
  }
  function batch(r,group,viewer,loadThumb){
    const card=element('details','','batch'),head=element('summary'),rating=r.rating;
    card.name='inspection';card.dataset.record=r.id;
    const final=rating?.state==='submitted',max=rating?.standard.items.reduce((n,f)=>n+f.max,0);
    const score=final?`${rating.total} / ${max}`:({partial:'待补评',draft:'评分草稿'}[rating?.state]||(r.sessions?'历史评分':'待评分'));
    const arrow=element('span','','chev');arrow.setAttribute('aria-hidden','true');
    const date=r.date?.startsWith(new Date().getFullYear()+'-')?r.date.slice(5):r.date;
    const meta=element('span',[date,reference(r)].filter(Boolean).join(' · '),'meta');meta.title=r.date||'';
    head.append(element('strong',recordName(r)),element('b',score),arrow,
      meta,
      element('span',final?(rating.passed?'合格':'不合格'):'不计入均分',final?'grade':'grade wait'));
    card.append(head);
    card.ontoggle=()=>{
      if(card.open&&card.childElementCount===1){
        card.append(body(r,group.id,viewer,loadThumb));
      }else{
        // Reset cached panels on reopening, too: rapid switches can coalesce toggle events.
        for(const detail of card.querySelectorAll('details[open]'))detail.open=false;
      }
    };
    return card;
  }
  function render(root,group,selectedId,viewer,loadThumb=(img,r,p)=>showThumbnail(img,r.id,p.remoteId||p.id)){
    const list=[...group.records].sort(byDate),avg=recent(list);
    const header=element('header'),overview=element('div','','summary'),block=element('div');
    const factory=list.some(r=>r.rating?.standard.factories?.includes(group.scope))?group.scope+'分厂':group.scope;
    header.append(element('h1',group.name),element('p',factory||'供应商档案','sub'));
    block.append(element('b','近期均分'),points(avg.score,'/ 60 分'));
    overview.append(block,element('span',avg.count?`按 ${avg.count} 笔已评分验货计算`:'暂无已评分验货','muted'));
    const section=element('div','','section'),heading=element('h2','验货记录'),add=element('a','登记一单 ›','help');
    heading.append(' ',element('span',`${list.length} 笔`,'muted'));
    section.append(heading);
    if(group.id!=null){add.href='./?'+new URLSearchParams({newArrival:group.id,space:Session.requireScope()});section.append(add)}
    root.replaceChildren(header,overview,section);
    for(const r of list){
      const row=batch(r,group,viewer,loadThumb);root.append(row);
      if(r.id===selectedId){row.append(body(r,group.id,viewer,loadThumb));row.open=true}
    }
    if(!list.length)root.append(element('p','暂无来料记录','empty'));
  }
  return {element,recent,points,recordName,reference,render};
})();
