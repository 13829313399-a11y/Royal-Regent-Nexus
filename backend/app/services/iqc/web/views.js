import {api} from './data.js';
import {btn,el,icon,link,score,empty,pager,text,scopeName,formName} from './ui.js';
import {gallery,photoStrip,thumbFrame} from './gallery.js';

const field=(label,control)=>el('label',{class:'field'},el('span',{},label),control);
const more=(label,href)=>link([label,icon('right')],href,'more');
const paged=(body,page,key,ctx)=>el('div',{},body,pager(page,key,ctx));
const monthName=ctx=>ctx.month?ctx.month.replace('-',' 年 ')+' 月':'全部月份';
const pendingLabel=state=>({draft:'评分草稿',partial:'待补评',review:'标准待核'})[state]||'';

function parseNote(note) {
  const raw=(note||'').replace(/\r\n?/g,'\n').trim();
  const two=raw.match(/^\s*品名\s*\/\s*(?:货号|料号)\s*[：:]?([^\n]*)\n+\s*问题(?:描述|记录)\s*[：:]?([\s\S]*)$/);
  if(two) return {product:two[1].trim(),detail:two[2].trim()};
  const prod=raw.match(/^\s*品名\s*\/\s*(?:货号|料号)\s*[：:]([^\n]*)(?:\n([\s\S]*))?$/);
  if(prod) return {product:prod[1].trim(),detail:(prod[2]||'').trim()};
  const desc=raw.match(/^\s*问题(?:描述|记录)\s*[：:]([\s\S]*)$/);
  if(desc) return {product:'',detail:desc[1].trim()};
  return {product:'',detail:raw};
}
function copyReportText(r) {
  const lines=[r.supplier?`供应商：${r.supplier}`:'',r.date?`日期：${r.date}`:'',
    r.po?`PO：${r.po}`:'',r.orderNo?`来料单：${r.orderNo}`:''].filter(Boolean);
  const blocks=[];
  const list=(r.issues||[]).length?r.issues:(r.note?[{id:'original-note',note:r.note}]:[]);
  list.forEach((item,idx)=>{
    const p=parseNote(item.note||'');
    const prod=p.product||[item.productName,item.materialNo].filter(Boolean).join(' / ');
    const detail=p.detail||item.description||'';
    const body=[prod?`品名/料号：${prod}`:'',detail?`问题记录：${detail}`:''].filter(Boolean);
    if(body.length) blocks.push([`【问题 ${idx+1}】`,...body].join('\n'));
  });
  return [lines.join('\n'),...blocks].filter(Boolean).join('\n\n');
}
async function copyText(value,button) {
  let ok=false;
  if(navigator.clipboard?.writeText) {
    try { await navigator.clipboard.writeText(value); ok=true; } catch {}
  }
  if(!ok && button.isConnected) {
    const area=el('textarea',{class:'copy-buffer'});
    area.value=value; document.body.append(area); area.select();
    try { ok=document.execCommand('copy'); } catch {}
    area.remove();
  }
  if(ok) {
    const old=button.textContent;
    button.textContent='已复制';
    setTimeout(()=>{ button.textContent=old; },1600);
  }
}

function pageHead(title,sub,right) {
  return el('header',{class:'page-head'},
    el('div',{class:'page-head-title'},el('h1',{},title),sub?el('span',{class:'sub num'},sub):null),
    right);
}
function sectionCard(title,action,body) {
  return el('section',{class:'section-card'},
    el('header',{class:'section-head'},el('h2',{},title),action),
    body);
}
function profileContext(ctx) {
  if(ctx.view!=='supplier' && !['arrivals','issues'].includes(ctx.params.section)) return {};
  return {section:ctx.params.section||'arrivals',month:ctx.params.month||ctx.month||'all',
    ap:ctx.params.ap||ctx.params.ep,ip:ctx.params.ip};
}
function recordUrl(ctx,view,id,extra={}) {
  return ctx.to(view,{id,...profileContext(ctx),...extra});
}
const profileUrl=(ctx,id)=>ctx.to('supplier',{id,...profileContext(ctx)});
export function parentLink(ctx,d) {
  if(ctx.view==='supplier') return ['返回供应商档案',ctx.to('suppliers',{month:ctx.month||'all',factory:d.supplier.factory||'@unknown'})];
  if(ctx.view==='issue' && !ctx.params.section) return ['返回异常记录',ctx.to('issues')];
  if(d.record) return ['返回供应商档案',profileUrl(ctx,d.record.supplierId)];
  return ['返回总览',ctx.to('overview')];
}

function select(name,options,value,extra={}) {
  const control=el('select',{name,...extra},options.map(([v,label])=>el('option',{value:v},label)));
  control.value=value;
  return control;
}
function toggle(label,region,children,className) {
  const button=btn(children,()=>{
    region.hidden=!region.hidden;
    button.setAttribute('aria-expanded',String(!region.hidden));
  },{class:className,'aria-label':label,title:label,'aria-controls':region.id,'aria-expanded':'false'});
  return button;
}

function scoreMeter(value,max,{passed,passScore}) {
  const bar=el('progress',{class:`meter-progress${passed===false?' fail':passed==null?' muted':''}`,max:max||1,value:value??0,'aria-label':value==null?'暂无评分':`${value} / ${max} 分`});
  return el('div',{class:'meter',title:passScore==null?null:`合格线 ${passScore} 分`},bar,
    passScore!=null&&max?el('div',{class:'meter-mark',style:`left:${passScore/max*100}%`}):null);
}

function supplierCard(ctx,s) {
  const isFail=s.passed===false;
  const isUnrated=s.score==null;
  const badge=isFail?el('span',{class:'badge red'},'不合格')
    :s.review?el('span',{class:'badge gray'},'标准待核')
    :isUnrated?el('span',{class:'badge gray'},'待评分')
    :el('span',{class:'badge green'},'合格');
  const scoreNode=isUnrated
    ?el('div',{class:'s-score unrated'},'暂无评分')
    :el('div',{class:`s-score num${isFail?' fail':''}`},String(s.score),el('span',{class:'s-max'},`/ ${s.maximum} 分`));
  const issueNode=s.issueCount>0
    ?el('span',{class:'badge amber num'},`异常 ${s.issueCount} 笔`)
    :el('span',{class:'muted'},'无异常');
  return link([
    el('div',{class:'s-top'},el('strong',{class:'s-name'},s.name),badge),
    el('div',{},
      el('div',{class:'s-score-row'},scoreNode,isFail?el('span',{class:'s-gap num'},`差 ${s.passScore-s.score} 分`):null),
      scoreMeter(s.score,s.maximum,s)),
    el('div',{class:'s-foot'},
      el('span',{class:'s-foot-left'},
        el('span',{class:'badge factory'},scopeName(s.factory)),
        s.lastDate?el('time',{class:'num',datetime:s.lastDate},s.lastDate):el('span',{class:'muted'},`评价 ${s.evaluationCount} 次`)),
      issueNode)
  ],ctx.to('supplier',{id:s.id,month:ctx.month||'all'}),`s-card tile${isFail?' is-fail':isUnrated?' is-unrated':''}`);
}

function supplierTiles(ctx,page,cols4=false) {
  if(!page.items.length) return empty(ctx.params.q?'没有匹配的供应商':'当前范围暂无供应商');
  return el('div',{class:`supplier-grid tiles${cols4?' cols-4':''}`},page.items.map(s=>supplierCard(ctx,s)));
}

function globalSearchBox(ctx,placeholder='搜索供应商、料号、PO 或异常…') {
  const input=el('input',{type:'search',name:'q',placeholder,value:ctx.params.q||'',enterkeyhint:'search',
    maxlength:240,autocomplete:'off','aria-label':placeholder});
  const form=el('form',{id:'global',class:'search-box',role:'search'},
    el('button',{type:'submit','aria-label':'搜索',title:'搜索'},icon('search')),input);
  form.onsubmit=e=>{
    e.preventDefault();
    const q=input.value.trim();
    const range=ctx.view==='search'?{month:ctx.month,factory:ctx.params.factory,from:ctx.params.from,to:ctx.params.to}:{};
    ctx.navigate(ctx.to('search',{q,...range}));
  };
  return form;
}

function kpiCard(label,value,unit,badgeText,badgeCls,linkLabel,href,variant='') {
  return link([
    el('div',{class:'kpi-top'},el('span',{class:'kpi-label'},label),
      badgeText?el('span',{class:`badge ${badgeCls}`},badgeText):null),
    el('div',{class:'kpi-main'},
      el('div',{class:'kpi-num-wrap'},el('span',{class:'kpi-num num'},String(value)),el('span',{class:'kpi-unit'},unit)),
      el('span',{class:'kpi-link'},linkLabel))
  ],href,`kpi${variant?' '+variant:''}`);
}

function issueFeedItem(ctx,r) {
  const hasPhoto=r.previewPhotos?.length>0;
  const parsed=parseNote(r.excerpt||'');
  const noteText=parsed.detail||r.excerpt||'未填写文字，见现场照片';
  const tags=[
    ...(r.materials||[]).slice(0,2).map(m=>el('span',{class:'code-pill'},m)),
    r.po?el('span',{class:'code-pill'},r.po):null
  ].filter(Boolean);
  const thumb=hasPhoto?el('div',{class:'thumb-mini'},
    thumbFrame(r.id,r.previewPhotos[0]),
    r.previewCount>1?el('span',{class:'thumb-more num'},`${r.previewCount}张`):null):null;
  return link([
    el('div',{class:'feed-main'},
      el('div',{class:'feed-top'},
        el('span',{class:'feed-supplier'},r.supplier),
        el('span',{class:'badge factory'},scopeName(r.factory)),
        r.score!=null?scoreBadge(r):null,
        el('span',{class:'feed-date num'},text(r.date,''))),
      el('p',{class:'feed-note'},noteText),
      tags.length?el('div',{class:'feed-tags'},tags):null),
    thumb
  ],recordUrl(ctx,'issue',r.id),'feed-item');
}

function issueWideCard(ctx,r) {
  const photos=r.previewPhotos||[];
  const parsed=parseNote(r.excerpt||'');
  const noteText=parsed.detail||r.excerpt||'未填写文字，见现场照片';
  const prodLabel=parsed.product||(r.materials?.length?r.materials.join('、'):'');
  const thumbs=photos.length?el('div',{class:'issue-thumbs'},photos.slice(0,3).map((p,idx)=>
    el('div',{class:'t'},thumbFrame(r.id,p),
      idx===2&&r.previewCount>3?el('span',{class:'thumb-more num'},`+${r.previewCount-3}`):null)
  )):null;
  return link([
    el('div',{class:'issue-wide-main'},
      el('div',{class:'feed-top'},
        el('span',{class:'feed-supplier wide'},r.supplier),
        el('span',{class:'badge factory'},scopeName(r.factory)),
        r.score!=null?scoreBadge(r):null,
        el('span',{class:'feed-date num'},text(r.date,'日期未记录'))),
      el('p',{class:'issue-wide-note'},noteText),
      el('div',{class:'feed-tags'},
        prodLabel?el('span',{class:'code-pill'},`品名/料号：${prodLabel}`):null,
        r.po?el('span',{class:'code-pill'},`PO ${r.po}`):null,
        r.photoCount>0?el('span',{class:'badge gray num'},`${r.photoCount} 张照片`):null)),
    thumbs
  ],recordUrl(ctx,'issue',r.id),`issue-wide-card record-entry${photos.length?'':' no-photo'}`);
}

function issueWideList(ctx,page,message='当前筛选条件下暂无异常记录') {
  if(!page.items.length) return empty(message);
  return el('div',{class:'issue-wide-list entries'},page.items.map(r=>issueWideCard(ctx,r)));
}

/* ==================== 1. 质量总览 ==================== */
export function overview(ctx,d) {
  const factory=ctx.params.factory;
  const group={month:ctx.month||'all',factory};
  const lowAlert=d.lowScoreSupplierCount>0?'alert':'';
  const todayWarn=d.todayIssueCount>0?'warn':'';
  return [
    pageHead('质量总览',null,globalSearchBox(ctx)),
    el('section',{class:'kpi-grid'},
      kpiCard('异常供应商',d.lowScoreSupplierCount,'家',`近 5 笔 < ${d.riskLine}`,d.lowScoreSupplierCount>0?'red':'gray','查看 ›',
        ctx.to('suppliers',{month:'all',factory,status:'low5'}),lowAlert),
      kpiCard('今日异常',d.todayIssueCount,'笔',d.today,d.todayIssueCount>0?'amber':'gray','查看 ›',
        ctx.to('issues',{from:d.today,to:d.today,factory}),todayWarn),
      kpiCard('供应商数量',d.supplierCount,'家',`已评 ${d.evaluatedCount} 家`,'gray','全部 ›',
        ctx.to('suppliers',group))),
    el('div',{class:'overview-grid'},
      sectionCard('供应商档案',more(`全部 ${d.supplierCount} 家`,ctx.to('suppliers',group)),
        el('div',{class:'section-body'},supplierTiles(ctx,d.suppliers,false))),
      sectionCard('最近异常',more('全部异常',ctx.to('issues',{factory})),
        d.issues.items.length
          ?el('div',{class:'feed-list'},d.issues.items.map(r=>issueFeedItem(ctx,r)))
          :empty('本期暂无异常记录')))
  ];
}

/* ==================== 2. 供应商档案 ==================== */
export function suppliers(ctx,d) {
  const p=ctx.params, status=p.status||'', factory=p.factory||'';
  const input=el('input',{type:'search',name:'q',placeholder:'搜索供应商名称…',value:p.q||'',
    enterkeyhint:'search',maxlength:240,autocomplete:'off','aria-label':'搜索供应商名称'});
  const searchForm=el('form',{class:'search-box wide',role:'search'},
    el('button',{type:'submit','aria-label':'搜索'},icon('search')),input);
  searchForm.onsubmit=e=>{ e.preventDefault(); ctx.navigate(ctx.change({q:input.value.trim(),page:null})); };

  const sortValue=`${p.sort||'date'}:${p.dir||(p.sort==='name'?'asc':'desc')}`;
  const sortSelect=select('sortOrder',[
    ['date:desc','排序：最近评价日'],
    ['score:asc','排序：评分从低到高'],
    ['score:desc','排序：评分从高到低'],
    ['issues:desc','排序：异常数从多到少'],
    ['evaluations:desc','排序：评价次数'],
    ['name:asc','排序：供应商名称']
  ],sortValue,{class:'native-control','aria-label':'排序方式'});
  sortSelect.onchange=()=>{
    const [sort,dir]=sortSelect.value.split(':');
    ctx.navigate(ctx.change({sort,dir,page:null}));
  };

  const monthInput=el('input',{type:'month',name:'month',class:'native-control num',value:ctx.month,'aria-label':'按月份筛选'});
  monthInput.onchange=()=>ctx.navigate(ctx.change({month:monthInput.value||'all',page:null}));

  const statusPill=(key,label,cls='')=>{
    const active=status===key;
    return link(label,ctx.change({status:key||null,month:key==='low5'?'all':ctx.month||'all',page:null}),
      `pill${active?' '+(cls||'active'):''}`);
  };
  const factories=ctx.grant.factories||[];
  const factoryPills=factories.length>1?[
    el('span',{class:'pill-sep'}),
    link('全部厂区',ctx.change({factory:null,page:null}),`pill${!factory?' active':''}`),
    ...factories.map(f=>{
      const val=f||'@unknown';
      return link(scopeName(f),ctx.change({factory:val,page:null}),`pill${factory===val?' active':''}`);
    })
  ]:[];

  const hasFilter=status||factory||p.q;
  return [
    pageHead('供应商档案',`共 ${d.total} 家`),
    el('div',{class:'filter-bar'},
      el('div',{class:'filter-row'},searchForm,
        el('div',{class:'native-filters'},
          el('label',{class:'native-field'},el('span',{},'月份'),monthInput),
          sortSelect)),
      el('div',{class:'pills'},
        statusPill('','全部'),
        statusPill('fail','不合格','active-red'),
        statusPill('low5',`近 5 笔 <${d.riskLine}`,'active-red'),
        statusPill('issues','有异常','active-amber'),
        statusPill('pass','合格'),
        statusPill('unrated','待评分'),
        ...factoryPills,
        hasFilter?link('重置',ctx.to('suppliers',{month:ctx.month||'all'}),'btn ghost'):null)),
    paged(supplierTiles(ctx,d,true),d,'page',ctx)
  ];
}

/* ==================== 3. 供应商详情 ==================== */
function scoreBadge(r) {
  return el('span',{class:`badge num ${r.review?'gray':r.passed?'green':'red'}`},r.review?'标准待核':`${r.score} 分`);
}
function arrivalCard(ctx,r) {
  const primary=r.evaluations.find(e=>e.form==='rating')||r.evaluations[0];
  const isFail=primary?.passed===false;
  const isPass=primary?.passed===true;
  const boxCls=isFail?'fail':isPass?'pass':'';
  const tagText=primary?.review?'标准待核':isFail?`不合格 · 差 ${primary.passScore-primary.total} 分`
    :isPass?(primary.total===primary.maximum?'满分':'合格')
    :primary?formName(primary.form)
    :r.pendingRating?pendingLabel(r.pendingRating):'暂无评分';

  const scoreBox=el('div',{class:`score-pill-box ${boxCls}`},
    el('div',{class:'big num'},primary?String(primary.total):'—',
      primary?el('span',{class:'sub'},` / ${primary.maximum}`):null),
    el('div',{class:'tag'},tagText));

  const extraForms=r.evaluations.filter(e=>e!==primary);
  const actions=[
    ...r.evaluations.map((e,idx)=>link(e.form==='rating'?'查看评分':formName(e.form),
      recordUrl(ctx,'evaluation',r.id,{form:e.form}),idx===0?'btn primary':'btn')),
    r.hasIssue?link('查看随手记',recordUrl(ctx,'issue',r.id),'btn'):null,
    link(['来料单',icon('right')],recordUrl(ctx,'arrival',r.id),'btn ghost')
  ];

  return el('article',{class:`arrival-card record-entry${isFail?' is-fail':''}`},
    scoreBox,
    el('div',{class:'arrival-mid'},
      el('div',{class:'arrival-date-line'},
        el('span',{class:'arrival-date num'},text(r.date,'日期未记录')),
        ...(r.materials||[]).map(m=>el('span',{class:'code-pill'},`料号 ${m}`)),
        r.po?el('span',{class:'code-pill'},`PO ${r.po}`):null,
        r.hasIssue?el('span',{class:'badge amber'},'有异常'):null,
        r.pendingRating?el('span',{class:'badge gray'},pendingLabel(r.pendingRating)):null,
        extraForms.length?el('span',{class:'badge gray'},`共 ${r.evaluations.length} 份评分`):null),
      r.previewPhotos?.length?photoStrip(r,'来料单',photo=>recordUrl(ctx,'arrival',r.id,{photo})):null),
    el('div',{class:'arrival-actions'},actions));
}

export function supplier(ctx,d) {
  const s=d.supplier, section=ctx.params.section||'arrivals', isIssues=section==='issues', page=d[section];
  const latestFail=s.passed===false;
  const avgFail=s.risk;
  const monthInput=el('input',{type:'month',name:'month',class:'native-control num',value:ctx.month,'aria-label':'统计月份'});
  monthInput.onchange=()=>ctx.navigate(ctx.change({month:monthInput.value||'all'}));

  const tabs=el('nav',{class:'seg-tabs archive-tabs','aria-label':'档案内容'},[['arrivals','来料评分'],['issues','问题记录']].map(([key,label])=>{
    const a=link(label,ctx.change({section:key}));
    if(key===section) a.setAttribute('aria-current','page');
    return a;
  }));

  const hero=el('section',{class:'profile-hero'},
    el('div',{class:'profile-title'},
      el('div',{class:'profile-name-row'},
        el('h1',{},s.name),
        avgFail?el('span',{class:'badge red'},'近 5 笔预警'):null),
      el('div',{class:'profile-meta'},
        el('span',{class:'badge factory'},scopeName(s.factory)),
        el('span',{class:'num'},`${page.total} 笔${isIssues?'异常记录':'已归档来料'}`),
        el('label',{class:'inline-month'},el('span',{},'统计月份'),monthInput))),
    el('div',{class:'profile-stats'},
      el('div',{class:`stat-box${latestFail?' fail':''}`},
        el('small',{},'最近评分'),
        s.latestId
          ?link(el('strong',{class:'num'},s.review?'待核':String(s.score),el('span',{class:'stat-sub'},` / ${s.maximum}`)),
              recordUrl(ctx,'evaluation',s.latestId,{form:'rating'}),'stat-link')
          :el('strong',{class:'num muted'},'—')),
      el('div',{class:`stat-box${avgFail?' fail':''}`},
        el('small',{},'近 5 笔均分'),
        el('strong',{class:'num'},s.recentAvg!=null?String(s.recentAvg):'—'),
        Object.entries(s.scoreGroups).filter(([key])=>key!=='default').map(([key,g])=>el('small',{},`${key}：${g.average}/${g.maximum}（${g.count} 笔）`))),
      el('div',{class:'stat-box'},
        el('small',{},'评价次数'),
        el('strong',{class:'num'},`${s.evaluationCount} 次`)),
      el('div',{class:`stat-box${s.issueCount>0?' warn':''}`},
        el('small',{},'异常记录'),
        el('strong',{class:'num'},`${s.issueCount} 笔`))));

  const body=isIssues
    ?issueWideList(ctx,page,'暂无问题记录')
    :page.items.length
      ?el('div',{class:'arrival-list entries'},page.items.map(r=>arrivalCard(ctx,r)))
      :empty('暂无已归档来料');

  return [
    link([icon('back'),'供应商档案'],ctx.to('suppliers',{month:ctx.month||'all'}),'breadcrumb'),
    hero,
    tabs,
    paged(body,page,isIssues?'ip':'ap',ctx)
  ];
}

/* ==================== 4. 异常记录 ==================== */
function issueToolbar(ctx) {
  const date=el('input',{id:'issueDateFilter',name:'date',type:'date','aria-label':'按日期筛选'});
  // 鼠标打开日历时保持中文标题，键盘操作时显示原生日期分段。
  date.onpointerdown=()=>date.classList.add('pointer');
  date.onkeydown=date.onblur=()=>date.classList.remove('pointer');
  return el('form',{class:'issue-toolbar',role:'search','aria-label':'异常记录筛选'},
    el('div',{class:'seg-tabs'},link('全部异常',ctx.to('issues')),link('今日异常',ctx.to('issues'))),
    link('重置',ctx.to('issues'),'btn ghost'),
    el('div',{class:'search-box'},
      el('button',{type:'submit','aria-label':'搜索'},icon('search')),
      el('input',{type:'search',name:'q',placeholder:'搜索料号、PO 或异常',
        enterkeyhint:'search',maxlength:240,autocomplete:'off','aria-label':'搜索异常记录'})),
    el('label',{class:'issue-picker issue-date',for:date.id},
      date,icon('calendar'),el('span',{class:'num','aria-hidden':true}),icon('right')),
    el('label',{class:'issue-picker issue-supplier',for:'issueSupplierFilter'},
      el('select',{id:'issueSupplierFilter',name:'supplier','aria-label':'按供应商名称筛选'}),icon('right')));
}

export function renderIssues(root,ctx,d) {
  let form=root.querySelector('.issue-toolbar');
  if(!form) {
    form=issueToolbar(ctx);
    root.replaceChildren(pageHead('异常记录',`共 ${d.total} 笔`),form,el('div',{class:'issue-results'}));
  }
  const p=ctx.params, day=p.from&&p.from===p.to?p.from:'';
  const {q,date,supplier}=form.elements;
  const options=[['','全部供应商'],...(d.suppliers||[]).map(s=>[String(s.id),s.name])];
  if(options.length!==supplier.length || options.some(([id,name],i)=>
    supplier.options[i].value!==id || supplier.options[i].textContent!==name)) {
    supplier.replaceChildren(...options.map(([value,name])=>el('option',{value},name)));
  }
  if(document.activeElement!==q) q.value=p.q||'';
  if(date.value!==day) date.value=day;
  supplier.value=p.supplier||'';
  const syncPickers=()=>{
    form.querySelector('.issue-date span').textContent=date.value||'全部日期';
    for(const input of [date,supplier]) input.parentElement.classList.toggle('selected',!!input.value);
  };
  syncPickers();
  const apply=()=>{
    syncPickers();
    const range=date.value===day?{}:{from:date.value,to:date.value,month:null};
    ctx.navigate(ctx.change({q:q.value.trim(),supplier:supplier.value,page:null,...range}));
  };
  form.onsubmit=e=>{ e.preventDefault(); apply(); };
  date.onchange=supplier.onchange=apply;
  q.oninput=e=>{ if(!e.isComposing && p.q && !q.value) apply(); };

  const [all,today]=form.querySelectorAll('.seg-tabs a');
  const period=(a,label,count,value,active)=>{
    a.textContent=typeof count==='number'?`${label} (${count})`:label;
    a.href=ctx.to('issues',{from:value,to:value,supplier:p.supplier,q:p.q});
    if(active) a.setAttribute('aria-current','true');
    else a.removeAttribute('aria-current');
  };
  period(all,'全部异常',d.allTotal,null,!p.from&&!p.to);
  period(today,'今日异常',d.todayTotal,d.today,day===d.today);
  today.hidden=!d.today;
  form.querySelector('.ghost').hidden=!(p.from||p.to||p.supplier||p.q||p.factory||ctx.month);
  root.querySelector('.page-head .sub').textContent=`共 ${d.total} 笔`;
  const results=root.querySelector('.issue-results');
  results.replaceChildren(paged(issueWideList(ctx,d),d,'page',ctx));
  results.inert=false;
}

/* ==================== 5. 验货随手记详情 ==================== */
function archiveFacts(ctx,r) {
  const entries=[
    ['供应商',link(r.supplier,profileUrl(ctx,r.supplierId),'under')],
    ['厂区',scopeName(r.factory)],
    ['来料日期',text(r.date)],
    ['料号',text(r.materials.join('、'))],
    ['PO 号码',text(r.po)]
  ];
  if(r.originalSupplier && r.originalSupplier!==r.supplier) entries.push(['原写名称',r.originalSupplier]);
  if(r.orderNo) entries.push(['旧订单号',r.orderNo]);
  for(const item of r.items||[]) {
    const parts=[item.name,item.itemCode||item.partNo,item.qty==null?null:`数量 ${item.qty}`].filter(Boolean);
    if(parts.length) entries.push(['来料明细',parts.join(' · ')]);
  }
  if(r.parts?.length) entries.push(['旧明细',r.parts.join('、')]);
  return el('dl',{class:'kv-list facts'},entries.map(([key,value])=>[el('dt',{},key),el('dd',{},value)]));
}
function archiveFooter(r) {
  const versions=r.revisions||[];
  return [el('details',{class:'section-card'},
    el('summary',{class:'section-head'},`更正记录（${versions.length} 版）`),
    versions.slice().reverse().map(v=>el('div',{class:'section-body'},
      el('strong',{},`第 ${v.rev} 版 · ${v.action} · ${v.previousRev?`${v.previousScore??'未评'} → `:''}${v.score==null?'未评':v.score+' 分'}`),
      el('p',{},`${v.occurred?new Date(v.occurred).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}):'时间未知'} · 操作人：${v.actor||'未知'}`),
      v.previousRev?el('p',{},`变化：${v.fields.join('、')||'记录内容'} · 原因：${v.reason||'未填写'}`):null,
      v.evidence.map(i=>el('p',{},`${i.label} · 关联问题 ${i.issues.join('、')}`)),
      el('small',{class:'muted'},v.attachments.map((p,i)=>`${i+1}. ${p.kind==='receipt'?'来料单':'问题照片'} ${p.issue||''}${p.marked?'（已标注）':''}`).join(' · ')||'无附件')))),
    el('p',{class:'archive-info'},`记录 ${r.id} · 版本 ${r.rev}`)];
}
function receipts(r) {
  const count=r.photos.filter(p=>p.kind==='receipt').length;
  return count?el('details',{class:'disclosure'},el('summary',{},`来料单原件（${count} 张）`),gallery(r,'receipt')):null;
}

export function issue(ctx,d) {
  const r=d.record, report=api.report(d.reportPath);
  const grouped=(r.issues||[]).some(i=>i.id!=='original-note')||r.photos.some(p=>p.issueId);
  const loose=r.photos.filter(p=>p.kind==='issue'&&!p.issueId);
  const primaryEval=d.evaluations.find(e=>e.form==='rating')||d.evaluations[0];
  const isFail=primaryEval?.passed===false;

  const copyBtn=btn('复制完整说明',async e=>{
    const button=e.currentTarget;
    try {
      await api.get('report-permission');
      if(button.isConnected)await copyText(copyReportText(r),button);
    } catch(error) { button.textContent=error.message; }
  },{class:'btn'});
  const topActions=el('div',{class:'head-actions'},
    copyBtn,
    primaryEval?link(`查看评分（${primaryEval.total} 分）`,recordUrl(ctx,'evaluation',r.id,{form:primaryEval.form}),'btn primary'):null,
    report?el('a',{href:report,class:'btn'},'查看报告'):null);

  const issueCards=[];
  if(grouped) {
    (r.issues||[]).forEach((i,n)=>{
      const photos=r.photos.filter(p=>p.kind==='issue'&&p.issueId===i.id);
      const parsed=parseNote(i.note||'');
      const prod=parsed.product||[i.productName,i.materialNo].filter(Boolean).join(' / ');
      const bodyText=parsed.detail||i.description||'现场照片记录';
      issueCards.push(el('section',{class:'section-card'},
        el('header',{class:'section-head'},
          el('div',{class:'issue-card-title'},
            el('span',{class:'badge amber'},`问题 ${n+1}`),
            prod?el('h2',{},prod):null),
          photos.length?el('span',{class:'muted num'},`${photos.length} 张照片`):null),
        el('div',{class:'section-body'},
          el('p',{class:'issue-detail-text original-note'},bodyText),
          photos.length?gallery({...r,photos},'issue'):null)));
    });
    if(loose.length) {
      issueCards.push(sectionCard(`现场照片（${loose.length} 张）`,null,
        el('div',{class:'section-body'},gallery({...r,photos:loose},'issue'))));
    }
  } else {
    const parsed=parseNote(r.note||'');
    const issuePhotos=r.photos.filter(p=>p.kind==='issue');
    issueCards.push(el('section',{class:'section-card'},
      el('header',{class:'section-head'},
        el('div',{class:'issue-card-title'},
          el('span',{class:'badge amber'},'问题 1'),
          parsed.product?el('h2',{},parsed.product):null),
        issuePhotos.length?el('span',{class:'muted num'},`${issuePhotos.length} 张照片`):null),
      el('div',{class:'section-body'},
        el('p',{class:'issue-detail-text original-note'},parsed.detail||r.note||'未填写文字，见现场照片'),
        issuePhotos.length?gallery(r,'issue'):null)));
  }

  const evalCard=primaryEval
    ?el('section',{class:`section-card side-eval${isFail?' is-fail':''}`},
      el('div',{class:'section-body'},
        el('div',{class:'side-eval-top'},
          el('span',{class:'side-eval-label'},'关联评分'),
          primaryEval.review?el('span',{class:'badge gray'},'标准待核'):primaryEval.form==='rating'
            ?el('span',{class:`badge ${isFail?'red':'green'}`},isFail?'不合格':'合格')
            :el('span',{class:'badge gray'},formName(primaryEval.form))),
        el('div',{class:'side-eval-row'},
          el('div',{class:`side-eval-score num${isFail?' fail':''}`},
            String(primaryEval.total),el('span',{class:'s-max'},`/ ${primaryEval.maximum} 分`)),
          link(['扣分明细',icon('right')],recordUrl(ctx,'evaluation',r.id,{form:primaryEval.form}),`btn ghost${isFail?' fail-link':''}`))))
    :el('section',{class:'section-card'},
      el('div',{class:'section-body'},
        el('div',{class:'side-eval-top'},el('span',{class:'side-eval-label'},'关联评分'),el('span',{class:'badge gray'},'暂无评分'))));

  const infoCard=sectionCard('来料信息',link(['来料单',icon('right')],recordUrl(ctx,'arrival',r.id),'btn ghost'),
    el('div',{class:'section-body'},archiveFacts(ctx,r),receipts(r)));

  const [backLabel,backHref]=parentLink(ctx,d);
  return [
    link([icon('back'),backLabel.replace(/^返回/,'')],backHref,'breadcrumb'),
    pageHead('验货随手记',`${r.supplier} · ${scopeName(r.factory)} · ${text(r.date)}`,topActions),
    el('div',{class:'detail-grid'},
      el('div',{class:'detail-main'},issueCards),
      el('aside',{class:'side-stack'},evalCard,infoCard)),
    archiveFooter(r)
  ];
}

/* ==================== 6. 评分详情 ==================== */
function deductionRows(items,record,ctx) {
  return el('div',{class:'deduction-list'},items.map(f=>{
    const diff=f.max-f.score;
    const linked=(record.issues||[]).filter(i=>f.issueIds?.includes(i.id));
    const hasEvidence=f.reason||linked.length;
    return el('div',{class:'deduction-item'},
      el('div',{class:'deduction-top'},
        el('div',{},
          el('div',{class:'deduction-title'},f.label),
          f.basis?el('div',{class:'deduction-basis'},f.basis):null),
        el('div',{class:'deduction-right'},
          el('span',{class:'minus-pill num'},`−${diff} 分`),
          el('strong',{class:'num deduction-frac'},String(f.score),el('span',{class:'s-max'},`/ ${f.max}`)))),
      hasEvidence?el('div',{class:'evidence-box'},
        f.reason?el('p',{class:'evidence-reason'},`原因：${f.reason}`):null,
        ...linked.map((iss,idx)=>{
          const photos=record.photos.filter(p=>p.kind==='issue'&&p.issueId===iss.id);
          const parsed=parseNote(iss.note||'');
          return el('div',{class:'evidence-issue'},
            el('div',{class:'evidence-issue-head'},
              el('span',{class:'badge amber'},parsed.product||`关联随手记 ${idx+1}`),
              link(['查看完整随手记',icon('right')],recordUrl(ctx,'issue',record.id),'btn ghost')),
            el('p',{class:'evidence-text original-note'},parsed.detail||iss.note||'现场照片记录'),
            photos.length?gallery({...record,photos},'issue'):null);
        })):null);
  }));
}

export function evaluation(ctx,d) {
  const r=d.record, e=d.evaluation;
  const loss=d.items.filter(f=>f.score<f.max), normal=d.items.filter(f=>f.score===f.max);
  const totalLoss=loss.reduce((sum,f)=>sum+(f.max-f.score),0);
  const isFail=d.passed===false, isPass=d.passed===true;
  const verdictCls=isFail?'fail':isPass?'pass':'neutral';
  const verdictBadge=isFail
    ?el('span',{class:'badge red'},`不合格${d.passScore!=null?` · 差 ${d.passScore-e.total} 分`:''}`)
    :isPass?el('span',{class:'badge green'},'合格')
    :el('span',{class:'badge gray'},e.review?'标准待核':formName(e.form));

  const linkedIds=new Set(loss.flatMap(f=>f.issueIds||[]));
  const showGeneralEvidence=d.hasIssue&&(!linkedIds.size||r.photos.some(p=>p.kind==='issue'&&!linkedIds.has(p.issueId)));

  return [
    link([icon('back'),r.supplier],profileUrl(ctx,r.supplierId),'breadcrumb'),
    el('section',{class:`verdict-card ${verdictCls}`},
      el('div',{},
        el('div',{class:'verdict-badges'},verdictBadge,el('span',{class:'badge factory'},scopeName(r.factory)),
          el('span',{class:'muted num'},text(e.date))),
        el('h1',{class:'verdict-title'},r.supplier),
        el('p',{class:'verdict-meta'},[d.version||formName(e.form),d.passScore==null?null:`合格线 ${d.passScore} 分`,
          r.po?`PO ${r.po}`:null].filter(Boolean).join(' · '))),
      el('div',{class:'verdict-right'},
        el('div',{class:`verdict-score ${verdictCls}`},
          el('strong',{class:'num'},String(e.total)),
          el('span',{class:'num'},`/ ${e.maximum} 分`)),
        scoreMeter(e.total,e.maximum,d))),
    sectionCard(`扣分项目（${loss.length}）`,
      totalLoss?el('span',{class:'minus-pill num'},`−${totalLoss} 分`):el('span',{class:'badge green'},'无扣分'),
      loss.length?deductionRows(loss,r,ctx):empty('本次没有扣分项目')),
    normal.length?el('section',{class:'section-card'},
      el('header',{class:'section-head'},el('h2',{},`满分项目（${normal.length}）`),el('span',{class:'badge green'},'全部满分')),
      el('div',{class:'full-marks-list'},normal.map(f=>
        el('div',{class:'full-mark-row'},el('span',{},f.label),el('span',{class:'full-mark-val num'},`${f.score} / ${f.max}`))))):null,
    showGeneralEvidence?sectionCard('现场依据',link(['查看随手记',icon('right')],recordUrl(ctx,'issue',r.id),'btn ghost'),
      el('div',{class:'section-body'},
        r.note?el('p',{class:'original-note'},r.note):null,
        gallery(r,'issue'),receipts(r))):null,
    sectionCard('来料信息',link(['来料单',icon('right')],recordUrl(ctx,'arrival',r.id),'btn ghost'),
      el('div',{class:'section-body'},archiveFacts(ctx,r))),
    archiveFooter(r)
  ];
}

/* ==================== 来料单详情 & 全局搜索 ==================== */
function evaluationEntries(ctx,items) {
  if(!items.length) return empty('暂无正式评分');
  return el('div',{class:'arrival-list'},items.map(e=>{
    const isFail=e.passed===false;
    const isPass=e.passed===true;
    return el('article',{class:`arrival-card compact${isFail?' is-fail':''}`},
      el('div',{class:`score-pill-box ${isFail?'fail':isPass?'pass':''}`},
        el('div',{class:'big num'},String(e.total),el('span',{class:'sub'},` / ${e.maximum}`)),
        el('div',{class:'tag'},isFail?'不合格':isPass?'合格':e.review?'标准待核':formName(e.form))),
      el('div',{class:'arrival-mid'},
        el('div',{class:'arrival-date-line'},el('strong',{},e.supplier),el('span',{class:'badge factory'},scopeName(e.factory)),
          el('span',{class:'muted num'},text(e.date))),
        el('span',{class:'muted'},formName(e.form))),
      el('div',{class:'arrival-actions'},link('查看评分',recordUrl(ctx,'evaluation',e.id,{form:e.form}),'btn primary')));
  }));
}

export function arrival(ctx,d) {
  const r=d.record;
  return [
    link([icon('back'),r.supplier],profileUrl(ctx,r.supplierId),'breadcrumb'),
    pageHead('来料记录',`${r.supplier} · ${text(r.date)}`,
      el('div',{class:'head-actions'},
        d.hasIssue?link('查看随手记',recordUrl(ctx,'issue',r.id),'btn primary'):null,
        link('供应商档案',profileUrl(ctx,r.supplierId),'btn'))),
    el('div',{class:'detail-grid'},
      el('div',{class:'detail-main'},
        sectionCard('来料单原件',null,el('div',{class:'section-body'},gallery(r,'receipt'))),
        sectionCard('正式评分',d.pendingRating?el('span',{class:'badge amber'},pendingLabel(d.pendingRating)):null,
          el('div',{class:'section-body'},evaluationEntries(ctx,d.evaluations)))),
      el('aside',{class:'side-stack'},
        sectionCard('来料信息',null,el('div',{class:'section-body'},archiveFacts(ctx,r))))),
    archiveFooter(r)
  ];
}

export function search(ctx,d) {
  const p=ctx.params;
  const counts=[`${d.suppliers.total} 家供应商`,`${d.arrivals.total} 笔来料`,`${d.evaluations.total} 条评分`,`${d.issues.total} 笔异常`];
  const fromInput=el('input',{type:'date',name:'from',class:'native-control num',value:p.from||'','aria-label':'开始日期'});
  const toInput=el('input',{type:'date',name:'to',class:'native-control num',value:p.to||'','aria-label':'结束日期'});
  const factoryOptions=[['','全部厂区'],...ctx.grant.factories.map(v=>[v||'@unknown',scopeName(v)])];
  const factorySel=select('factory',factoryOptions,p.factory||'',{class:'native-control','aria-label':'厂区'});
  const apply=()=>ctx.navigate(ctx.change({from:fromInput.value||null,to:toInput.value||null,factory:factorySel.value||null,sp:null,ap:null,ep:null,ip:null}));
  fromInput.onchange=toInput.onchange=factorySel.onchange=apply;

  const hasAny=Object.values(d).some(page=>page.total>0);
  return [
    pageHead('搜索结果',counts.join(' · '),globalSearchBox(ctx)),
    el('div',{class:'filter-bar'},
      el('div',{class:'filter-row'},
        el('div',{class:'native-filters'},
          el('label',{class:'native-field'},el('span',{},'开始日期'),fromInput),
          el('label',{class:'native-field'},el('span',{},'结束日期'),toInput),
          el('label',{class:'native-field'},el('span',{},'厂区'),factorySel)),
        link('清除筛选',ctx.to('search',{month:'all'}),'btn ghost'))),
    d.suppliers.total?sectionCard(`供应商（${d.suppliers.total}）`,null,
      el('div',{class:'section-body'},paged(supplierTiles(ctx,d.suppliers,true),d.suppliers,'sp',ctx))):null,
    d.issues.total?sectionCard(`异常记录（${d.issues.total}）`,null,
      el('div',{class:'section-body'},paged(issueWideList(ctx,d.issues),d.issues,'ip',ctx))):null,
    d.arrivals.total?sectionCard(`来料记录（${d.arrivals.total}）`,null,
      el('div',{class:'section-body'},paged(el('div',{class:'arrival-list'},d.arrivals.items.map(r=>arrivalCard(ctx,r))),d.arrivals,'ap',ctx))):null,
    d.evaluations.total?sectionCard(`评分记录（${d.evaluations.total}）`,null,
      el('div',{class:'section-body'},paged(evaluationEntries(ctx,d.evaluations.items),d.evaluations,'ep',ctx))):null,
    !hasAny?el('div',{class:'section-card'},empty('未找到匹配结果')):null
  ];
}
