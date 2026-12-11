'use strict';
const $=id=>document.getElementById(id);
let active=null;
let scoreIndex=0, reviewing=false, submitting=false;
let correction=null;

// Old score positions keep their original labels; never feed them into the new standard.
const legacyLabels={
  performance:['供方业绩评分','交货期','交货质量','包装方法','供方态度','送货单填写','送货时间','内部运作','交货数量','采购员评估','最高领导人评估'],
  assessment:['供方评估考核','交货期','交货质量','包装方法','供方态度','送货单填写','送货时间','内部运作','交货数量','联络人员评估']
};
function showLegacy(sessions){
  const list=$('legacyValues');list.replaceChildren();
  for(const [key,s] of Object.entries(sessions||{})){
    if(!s.scores.some(n=>n!==null))continue;
    const [title,...labels]=legacyLabels[key];
    const heading=document.createElement('strong'),p=document.createElement('p');
    heading.textContent=`${title} · ${s.finished?s.scores.reduce((a,b)=>a+b,0)+' 分':'未完成'}`;
    p.textContent=labels.map((name,i)=>`${name}：${s.scores[i]??'未评'}`).join('；');
    list.append(heading,p);
  }
  $('legacyScores').hidden=!list.childElementCount;
}
let standardPromise;
function warmStandard(){
  if(!standardPromise)standardPromise=(async()=>{
    try{
      const res=await fetch('./score-standard.json',{cache:'no-store'});
      if(!res.ok)throw Error();
      const standard=await res.json();await DraftStore.set(deviceSpace,'standard',standard);
      return standard;
    }catch{
      const cached=await DraftStore.setting(deviceSpace,'standard');
      if(cached)return cached;
      throw Error('评分标准尚未缓存，请联网打开一次');
    }
  })().catch(e=>{standardPromise=null;throw e});
  return standardPromise;
}
async function startRating(){
  if(!active.rating){
    const standard=await warmStandard();
    const items=Object.fromEntries(standard.items.map(f=>[f.key,{score:f.max,status:'draft'}]));
    const max=standard.items.reduce((sum,f)=>sum+f.max,0);
    const factory=Session.factory;
    // Cancel should restore an unrated arrival, including after a reload.
    active._rateBase=null;
    delete active._index;delete active._review;
    active.rating={standard,items,factory,scorer:null,date:today(),state:'draft',total:max,subtotal:max,passed:null};
    cache(active);
  }
}
function enterRating(){
  const r=active.rating;
  $('ratingRows').replaceChildren();
  correction=active._correction?{rating:clone(active._correction)}:null;
  const last=r.standard.items.length-1;
  scoreIndex=Math.min(last,Math.max(0,active._index??0));
  // Older drafts could open review directly from any field.
  reviewing=(r.state==='submitted'&&!correction)||!!(active._review&&(scoreIndex===last||active._rateBase?.state==='partial'));
  $('basis').hidden=true;$('criterion').setAttribute('aria-expanded','false');
  evidenceItems.delete($('scoreEvidence'));
  drawRating();
}
async function ratingThumbnail(img,record,source,p){
  try{
    const local=record.photos.find(file=>file.id===p.id||file.remoteId===p.id)||p;
    const data=await getFile(record,local);
    if(!img.isConnected||active!==record||!Session.workspace)return;
    const blob=data?.thumb||data?.archive||data?.original;
    if(!blob){showThumbnail(img,source.id,p.remoteId||p.id);return}
    const url=URL.createObjectURL(blob);img.onload=img.onerror=()=>URL.revokeObjectURL(url);img.loading='eager';img.src=url;
  }catch{img.alt+=' · 暂不可读'}
}
function clearEvidence(item){
  delete item.issueIds;delete item.reason;
}
function updateEvidenceUsage(host,rating,currentKey){
  for(const hint of host.querySelectorAll('.evidence-usage')){
    const usedBy=rating.standard.items.filter(f=>{
      const other=rating.items[f.key];
      return f.key!==currentKey&&other.score!==null&&other.score<f.max&&other.issueIds?.includes(hint.dataset.issueId);
    }).map(f=>f.label);
    const text=usedBy.length?`已用于：${usedBy.join('、')}`:'';
    if(hint.textContent!==text)hint.textContent=text;
  }
}
// A draft save redraws the score. Keep the live field (caret, IME and choice page) for the same item.
const evidenceItems=new WeakMap();
function drawEvidence(host,f,rating,source){
  const item=rating.items[f.key];
  const wasInert=host.inert,sameItem=evidenceItems.get(host)===item;
  host.inert=item.score===null||item.score>=f.max;
  if(host.inert){
    // Keep this item's last frame for the exit transition, never another item's evidence.
    if(!sameItem){host.replaceChildren();evidenceItems.delete(host)}
    return;
  }
  if(sameItem&&!wasInert)return;
  evidenceItems.set(host,item);
  const {element}=SupplierDetail,issues=InspectionNotes.list(source);
  const editor=element('div','','inline-evidence');
  const field=element('label','','evidence-field'),reason=element('textarea');
  reason.rows=1;reason.setAttribute('aria-label',`${f.label}扣分依据（选填）`);
  reason.value=item.reason||'';
  function updateHint(){
    const count=item.issueIds?.length;
    reason.placeholder=count?`已选 ${count} 个问题，可补充原因`:'填写扣分依据（选填）';
  }
  updateHint();
  reason.oninput=()=>{
    if(reason.value.trim())item.reason=reason.value;else delete item.reason;
    saveDraft();
  };
  field.append(reason);editor.append(field);host.replaceChildren(editor);
  if(!issues.length)return;
  const list=element('div','','evidence-list'),pair=element('div','','evidence-pair');
  list.setAttribute('role','group');list.setAttribute('aria-label','随手记问题，可多选');
  let start=0;
  function drawPair(){
    pair.replaceChildren();
    for(const issue of issues.slice(start,start+2)){
      const label=element('label'),check=element('input');check.type='checkbox';check.value=issue.id;
      check.checked=!!item.issueIds?.includes(issue.id);
      check.onchange=()=>{
        const ids=new Set(item.issueIds||[]);
        if(check.checked)ids.add(issue.id);else ids.delete(issue.id);
        item.issueIds=[...ids];updateHint();saveDraft();
      };
      const {product,description}=InspectionNotes.present(issue);
      const content=element('span','','evidence-choice'),summary=element('span','','evidence-summary');
      if(product)summary.append(element('span',product,'evidence-product'));
      if(description||!product){
        const problem=description||`问题 ${issues.indexOf(issue)+1} · 现场照片`;
        summary.append(element('span',problem,'evidence-problem'));
      }
      const usage=element('small','','evidence-usage');usage.dataset.issueId=issue.id;
      label.title=[product,description].filter(Boolean).join(' · ')||summary.textContent;
      content.append(summary,usage);label.append(check,content);
      pair.append(label);
    }
    updateEvidenceUsage(pair,rating,f.key);
  }
  drawPair();list.append(pair);
  if(issues.length>2)list.append(button('换一组',e=>{
    if(pair.contains(document.activeElement))e.currentTarget.focus({preventScroll:true});
    start=start+2>=issues.length?0:start+2;drawPair();
  }));
  // A tap on label text must reach the checkbox before focus leaves the editor.
  list.onmousedown=e=>e.preventDefault();
  editor.append(list);
}
function updateRateButton(){
  const stats=scoreStats(active.rating),base=active._rateBase;
  const untouched=base?.state==='partial'&&stats.missing===scoreStats(base).missing;
  $('finishScore').textContent='下一步：核对提交';
  $('finishScore').disabled=submitting||untouched||!!active._blocked||!!active._branch;
  $('cancelRate').disabled=submitting;
  for(const field of $('rateFields').children){
    field.disabled=submitting;
    updateEvidenceUsage(field,active.rating,field.dataset.key);
  }
}
function showRateArchive(record){
  const key=supplierKey(record.supplier),scope=supplierScope(record);
  const supplier=suppliers.find(s=>s.scope===scope&&supplierKey(s.name)===key);
  const sid=record._supplierId||supplier?.id,root=$('scoreArchiveBody');
  $('scoreArchive').hidden=false;
  if(!archivedArrivals){
    const {element}=SupplierDetail,header=element('header');
    header.append(element('h1',record.supplier),element('p',serviceOffline?'联网后显示供应商档案':'正在读取供应商档案…','sub'));
    root.replaceChildren(header);return;
  }
  const list=[{...record,rating:record._rateBase}];
  for(const {record:saved,supplierId} of archivedArrivals.values()){
    const matches=sid!=null&&supplierId!=null?String(sid)===String(supplierId):
      supplierKey(saved.supplier)===key&&supplierScope(saved)===scope;
    if(saved.id!==record.id&&matches)list.push(saved);
  }
  SupplierDetail.render(root,{id:sid,name:record.supplier,scope,records:list},record.id,viewPhoto,(img,r,p)=>{
    if(r.id===record.id)ratingThumbnail(img,record,r,p);else showThumbnail(img,r.id,p.remoteId||p.id);
  });
}
function scoreStep(label,delta,action){
  const step=button('',action);
  step.className='row-step';
  step.classList.toggle('row-step-plus',delta>0);
  step.setAttribute('aria-label',label+(delta<0?'扣一分':'加一分'));
  return step;
}
function openSupplementDialog(){
  const record=active,r=record.rating,fields=r.standard.items;
  const {element}=SupplierDetail;
  correction=null;reviewing=false;
  $('stepTitle').textContent=$('rateTitle').textContent='3 / 4　快速评分 · 补评';
  $('rateContext').textContent=`${SupplierDetail.recordName(record)} · ${SupplierDetail.reference(record)}`;
  $('rateError').hidden=true;
  showRateArchive(record);
  const out=$('rateFields');out.replaceChildren();
  for(const f of fields){
    if(record._rateBase.items[f.key].score!==null)continue;
    const item=r.items[f.key],field=element('fieldset','','score-field'),row=element('div','','rate-row');
    field.dataset.key=f.key;field.setAttribute('aria-label',f.label);
    const name=element('label',f.label),select=element('select');
    name.append(element('small',`满分 ${f.max} 分`));
    select.id=`rate-score-${f.key}`;name.htmlFor=select.id;select.setAttribute('aria-label',`${f.label}得分`);
    select.add(new Option('未评',''));
    for(let n=f.max;n>=0;n--)select.add(new Option(`${n} 分`,String(n)));
    const minus=scoreStep(f.label,-1,()=>setScore(item.score-1));
    const plus=scoreStep(f.label,1,()=>setScore(item.score+1));
    const evidence=element('div','','evidence-slot');
    function updateField(){
      select.value=item.score===null?'':String(item.score);
      minus.disabled=item.score===null||item.score===0;
      plus.disabled=item.score===null||item.score===f.max;
      drawEvidence(evidence,f,r,record);
    }
    function setScore(value){
      item.score=value;item.status=value===null?'unrated':'rated';
      if(value===null||value===f.max)clearEvidence(item);
      $('rateError').hidden=true;updateField();saveDraft();
    }
    select.onchange=()=>setScore(select.value===''?null:Number(select.value));
    row.append(name,minus,select,plus);field.append(row,evidence);out.append(field);updateField();
  }
  if(!$('rateDialog').open)$('rateDialog').showModal();
  out.scrollTop=0;
  updateRateButton();
}
function cancelRate(){
  if(submitting)return;
  const record=active,direct=archiveOrigin?.id===record.id&&archiveOrigin.direct;
  if(record.rating.state!=='submitted'){
    if(record._rateBase===null)delete record.rating;
    else if(record._rateBase)record.rating=record._rateBase;
  }
  delete record._rateBase;delete record._review;delete record._index;
  show('memo');cache(record);
  if(direct&&!serviceOffline&&navigator.onLine&&!record._branch&&!record._blocked){
    persist(record).then(()=>{
      if(active===record&&page==='memo'&&!record._branch&&Session.workspace)
        location.replace(`./records.html#${encodeURIComponent(record._supplierId||archiveOrigin.supplier)}/${encodeURIComponent(record.id)}`);
    }).catch(()=>tell('本机草稿还没有保存，请重试。'));
  }
}
$('cancelRate').onclick=cancelRate;
$('discardScore').onclick=()=>{
  if(!confirm('放弃本轮评分修改？验货记录会保留。'))return;
  delete active._correction;correction=null;cancelRate();
};
$('rateDialog').oncancel=e=>{e.preventDefault();cancelRate()};
$('finishScore').onclick=()=>{
  $('rateDialog').close();$('scoreArchive').hidden=true;openRatingReview();
};
function scoreStats(r){
  const values=Object.values(r.items),missing=values.filter(i=>i.score===null).length;
  const subtotal=values.reduce((n,i)=>i.score===null?n:n+i.score,0);
  return {missing,subtotal,total:missing?null:subtotal};
}
function sameSubmittedRating(official,rating){
  return rating?.state==='submitted'&&official?.state==='submitted'&&
    official.total===rating.total&&official.passed===rating.passed&&official.date===rating.date&&
    official.standard.version===rating.standard.version&&rating.standard.items.every(f=>
      official.items[f.key]?.score===rating.items[f.key].score&&official.items[f.key]?.status===rating.items[f.key].status&&
       (official.items[f.key].reason||'')===(rating.items[f.key].reason||'')&&
       JSON.stringify(official.items[f.key].issueIds||[])===JSON.stringify(rating.items[f.key].issueIds||[]));
}
function confirmedRating(record,rating){
  return !record._jobs?.length&&sameSubmittedRating(record._officialRating,rating);
}
function queuedRating(record){
  return sameSubmittedRating(record._jobs?.at(-1)?.record.rating,record.rating);
}
function submissionMessage(record){
  if(record._blocked?.code==='supplier_confirmation_required')return '请确认供应商全称后提交。';
  if(record._blocked||record._branch||localState(record).error)return '提交未完成，请核对后重试。';
  if(confirmedRating(record,record.rating))return '评分已提交，可登记下一批。';
  if(record._jobs?.length)return serviceOffline?'评分已存本机，联网后自动提交。':'正在提交评分…';
  if(record.rating.state==='partial')return '已保存已评项，可稍后补评。';
  return '评分未提交，请重试。';
}
let homeReceipt=null;
function updateHomeReceipt(record){
  if(homeReceipt?.record!==record)return;
  if(!homeReceipt.text.isConnected||page!=='home'){homeReceipt=null;return}
  homeReceipt.text.textContent=homeReceipt.message(record);
}
function createReviewRow(f){
  const {element}=SupplierDetail,row=element('li'),details=element('div','','review-evidence');
  row.dataset.key=f.key;details.id=`review-evidence-${f.key}`;details.hidden=true;
  const toggle=button(f.label,()=>{
    details.hidden=!details.hidden;
    toggle.setAttribute('aria-expanded',String(!details.hidden));
  });
  toggle.className='field-name';toggle.setAttribute('aria-controls',details.id);
  const minus=scoreStep(f.label,-1,()=>adjustScore(-1,f)),plus=scoreStep(f.label,1,()=>adjustScore(1,f));
  row.append(element('strong',f.label),toggle,minus,element('output'),plus,details);
  return row;
}
function drawReviewRows(r,source){
  const list=$('ratingRows'),issues=InspectionNotes.list(source);
  const locked=submitting||active._blocked||active._branch||(r.state==='submitted'&&!correction);
  const base=active._rateBase;
  r.standard.items.forEach((f,index)=>{
    const item=r.items[f.key],value=item.score,deducted=value!==null&&value<f.max;
    // Keep the active button and any open disclosures in place during draft sync.
    const row=list.children[index]||list.appendChild(createReviewRow(f));
    const [name,toggle,minus,score,plus,details]=row.children;
    name.hidden=deducted;toggle.hidden=!deducted;
    const fixed=locked||value===null||(base?.state==='partial'&&base.items[f.key].score!==null);
    minus.disabled=fixed||value===0;plus.disabled=fixed||value===f.max;
    const points=value===null?'未评':`${value} / ${f.max}`;
    if(score.textContent!==points)score.textContent=points;
    if(!deducted)details.hidden=true;
    toggle.setAttribute('aria-expanded',String(!details.hidden));
    if(!deducted){details.replaceChildren();return}
    const lines=[`扣 ${f.max-value} 分`];
    for(const [n,issue] of issues.entries())if(item.issueIds?.includes(issue.id))
      lines.push(`问题 ${n+1} · ${issue.note||'现场照片记录'}`);
    if(item.reason)lines.push(`其他原因：${item.reason}`);
    if(lines.length===1)lines.push('未填写扣分依据');
    const text=lines.join('\n');
    if(details.textContent!==text)details.textContent=text;
  });
}
function drawRating(){
  if($('rateDialog').open){updateRateButton();return}
  const r=correction?.rating||active.rating,fields=r.standard.items,f=fields[scoreIndex],i=r.items[f.key],stats=scoreStats(r);
  const final=r.state==='submitted',partial=r.state==='partial';
  const source=active.rating.state==='submitted'?(active._jobs?.at(-1)?.record||active._archiveBody||active):active;
  $('stepTitle').textContent=reviewing?'4 / 4　核对提交':'3 / 4　快速评分';
  $('scorePaging').hidden=$('question').hidden=reviewing;$('results').hidden=!reviewing;
  $('top').hidden=reviewing;
  $('counter').textContent=reviewing?'汇总':`${scoreIndex+1} / ${fields.length}`;
  $('runningTotal').textContent=stats.missing===fields.length?'全部未评':stats.missing?`小计 ${stats.subtotal} · ${stats.missing} 项未评`:
    `${final?'总分':'草稿总分'} ${final?r.total:stats.total} / ${fields.reduce((n,f)=>n+f.max,0)}`;
  $('context').textContent=[r.factory||Session.factory,active.supplier,r.scorer].filter(Boolean).join(' · ');
  $('back').disabled=submitting;
  $('back').textContent='‹';
  $('back').setAttribute('aria-label',scoreIndex?'上一项':'返回验货记录');
  $('chooseArrival').disabled=submitting;
  $('track').replaceChildren(...fields.map((f,n)=>{
    const t=document.createElement('i');t.classList.toggle('done',r.items[f.key].status==='rated');
    t.classList.toggle('active',!reviewing&&scoreIndex===n);return t;
  }));
  if(!reviewing){
    drawEvidence($('scoreEvidence'),f,r,source);
    const last=scoreIndex===fields.length-1;
    $('advance').setAttribute('aria-label',last?'进入核对':'下一项');
    $('previousBlank').disabled=scoreIndex===0;
    $('nextField').setAttribute('aria-label',`第 ${scoreIndex+1} 项，共 ${fields.length} 项，${last?'核对提交':'下一项'}`);
    $('pagingHint').textContent=`${scoreIndex?'点左侧空白回上一项 · ':''}点右侧空白${last?'进入核对':'到下一项'}`;
    $('criterion').textContent=f.label;$('basis').textContent=f.basis;
    $('score').textContent=i.score??'—';$('score').setAttribute('aria-label',i.score===null?'未评':`${i.score} 分`);
    $('scoreMax').textContent=`满分 ${f.max} 分`;
    $('minus').disabled=i.score===null||i.score===0;$('plus').disabled=i.score===null||i.score===f.max;
    $('unrated').textContent=i.score===null?`未评 · 按 ${f.max} 分恢复评分`:'标为未评';
    return;
  }
  $('version').textContent=`${r.standard.version} · 测试合格线 ${r.standard.passScore} 分`;
  const pending=!!active._jobs?.length;
  const confirmed=!correction&&confirmedRating(active,r);
  $('resultSupplier').textContent=`${active.supplier} · ${active.date||'日期未记录'}`;
  $('summaryLabel').textContent=stats.missing?'已评小计':'本次总分';
  $('summaryPoints').textContent=stats.missing===fields.length?'—':stats.subtotal;
  $('summaryMax').textContent=`/ ${fields.reduce((sum,f)=>sum+f.max,0)}`;
  $('resultTitle').textContent=confirmed?(r.passed?'合格':'不合格'):correction?'修改待保存':stats.missing?`${stats.missing} 项待补评`:final?'待提交':'待确认';
  $('resultTitle').className=confirmed?(r.passed?'pass':'fail'):'';
  $('resultBack').disabled=submitting||(final&&pending);
  $('resultMeta').textContent=[r.factory||Session.factory,r.scorer,r.date].filter(Boolean).join(' · ');
  const deducted=fields.filter(f=>r.items[f.key].score!==null&&r.items[f.key].score<f.max);
  const loss=deducted.reduce((sum,f)=>sum+f.max-r.items[f.key].score,0);
  $('totalLoss').textContent=`${stats.missing?'已评项扣分':'总扣分'} ${loss} 分`;
  drawReviewRows(r,source);
  $('resultHint').textContent=correction?(stats.missing?'保留版本含未评项，补齐后可保存修改。':'点「保存修改」才更新正式分数。'):final?(confirmed?'已提交':submissionMessage(active)):stats.missing?'未评项不计分，补齐前不判定合格状态。':'确认全部草稿分数后提交。';
  const canReturn=!correction&&(confirmed||queuedRating(active));
  $('submitRating').hidden=false;
  $('submitRating').disabled=submitting||!!active._blocked||!!active._branch||!!(correction&&stats.missing);
  $('submitRating').textContent=submitting?'保存中…':canReturn?'返回首页':correction?'保存修改':final?'重试提交':stats.missing?(partial?'保存并返回首页':'确认已评项，稍后补评'):'确认并提交';
}
$('resultBack').onclick=()=>{
  if(active._rateBase?.state==='partial'){
    active._review=false;cache(active);openSupplementDialog();drawSaveState();return;
  }
  if(active.rating.state==='submitted'&&!correction){
    correction={rating:clone(active.rating)};active._correction=correction.rating;
  }
  go(scoreIndex);
};
function go(n){
  scoreIndex=n;reviewing=false;$('basis').hidden=true;$('criterion').setAttribute('aria-expanded','false');drawRating();
  active._index=n;active._review=false;cache(active);drawSaveState();
}
function saveDraft(){
  const r=correction?.rating||active.rating,stats=scoreStats(r);
  r.total=stats.total;r.subtotal=stats.subtotal;r.passed=null;r.state='draft';
  if(correction)active._correction=r;else r.date=today();
  cache(active);drawRating();
}
function adjustScore(delta,field){
  const r=correction?.rating||active.rating,f=field||r.standard.items[scoreIndex],i=r.items[f.key];
  if(i.score===null||submitting||(r.state==='submitted'&&!correction))return;
  i.score=Math.min(f.max,Math.max(0,i.score+delta));i.status='rated';
  if(i.score===f.max)clearEvidence(i);
  saveDraft();
}
$('minus').onclick=()=>adjustScore(-1);$('plus').onclick=()=>adjustScore(1);
$('unrated').onclick=()=>{
  const r=correction?.rating||active.rating,f=r.standard.items[scoreIndex],i=r.items[f.key];
  const restore=i.score===null;
  i.score=restore?f.max:null;i.status=restore?'rated':'unrated';clearEvidence(i);saveDraft();
};
$('criterion').onclick=()=>{$('basis').hidden=!$('basis').hidden;$('criterion').setAttribute('aria-expanded',String(!$('basis').hidden))};
function openRatingReview(){
  $('ratingRows').replaceChildren();evidenceItems.delete($('scoreEvidence'));
  reviewing=true;active._review=true;cache(active);drawRating();drawSaveState();window.scrollTo(0,0);
}
function nextScoreField(){
  const r=correction?.rating||active.rating,fields=r.standard.items,item=r.items[fields[scoreIndex].key];
  if(item.status==='draft')item.status='rated';
  if(scoreIndex+1<fields.length)go(scoreIndex+1);else openRatingReview();
}
$('scorePaging').onpointerdown=e=>{if(document.activeElement.closest('.inline-evidence'))e.preventDefault()};
$('scorePaging').onclick=e=>{
  if(document.activeElement.closest('.inline-evidence'))document.activeElement.blur();
  if(e.target===$('advance'))nextScoreField();
  else if(e.target===$('previousBlank')&&scoreIndex)go(scoreIndex-1);
};
$('nextField').onclick=nextScoreField;
$('back').onclick=()=>{if(scoreIndex)go(scoreIndex-1);else show('memo')};
async function submitRating(){
  if(!reviewing||submitting)return;
  const record=active,r=record.rating;submitting=true;drawRating();
  try{
    if(record._blocked||record._branch)throw Error('本笔记录需核对，请先点重试。');
    let intent='submit';
    const alreadySaved=!correction&&(confirmedRating(record,r)||queuedRating(record));
    if(correction){
      const revised=correction.rating,stats=scoreStats(revised);
      if(stats.missing)throw Error('请先补齐未评项再保存修改');
      for(const i of Object.values(revised.items))i.status='rated';
      Object.assign(revised,{state:'submitted',total:stats.total,subtotal:stats.subtotal,passed:stats.total>=revised.standard.passScore});
      record.rating=revised;correction=null;delete record._correction;
      intent='correction';
    }else if(r.state!=='submitted'){
      for(const i of Object.values(r.items))if(i.status==='draft')i.status='rated';
      r.state=r.total===null?'partial':'submitted';r.date=today();
      r.passed=r.state==='submitted'?r.total>=r.standard.passScore:null;
    }
    if(alreadySaved)await persist(record);
    else await queueArchive(record,intent);
    if(record._branch||record._blocked)throw Error('本笔记录需核对，请先点重试。');
    if(active!==record||page!=='score'||!Session.workspace)return;
    const destination=archiveOrigin?.id===record.id&&archiveOrigin.direct?archiveOrigin:null;
    if(record._rateBase!==undefined){
      delete record._rateBase;delete record._review;record._page='memo';cache(record);await persist(record);
    }
    if(!serviceOffline&&navigator.onLine){
      try{await sync(record)}catch(error){if(record._blocked||record._branch)throw error}
      if(active!==record||page!=='score'||!Session.workspace)return;
      if(destination&&!record._jobs?.length&&!record._blocked&&!record._branch){
        const sid=record._supplierId||destination.supplier;
        location.replace(`./records.html${alreadySaved?'':'?scored=1'}#${encodeURIComponent(sid)}/${encodeURIComponent(record.id)}`);
        return;
      }
    }
    returnToIntake(record,'score',submissionMessage(record));
    homeReceipt={record,text:$('feedback').firstChild,message:submissionMessage};
    sync(record).catch(()=>{});
  }catch(e){
    const message=e.message||'本机保存失败，请重试。';
    if($('rateDialog').open){$('rateError').textContent=message;$('rateError').hidden=false}
    else tell(message);
  }
  finally{submitting=false;if(page==='score')drawRating()}
}
$('submitRating').onclick=submitRating;
