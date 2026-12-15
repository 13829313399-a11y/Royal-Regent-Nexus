import {api} from './data.js';
import {btn,el,icon,link,url} from './ui.js';
import * as views from './views.js';
import {openArchivePhoto} from './gallery.js';

const $=id=>document.getElementById(id);
const content=$('content');
const navItems=[['overview','总览'],['suppliers','供应商档案'],['issues','异常记录']];
const titles={overview:'质量总览',suppliers:'供应商档案',supplier:'供应商详情',issues:'异常记录',
  arrival:'来料记录',issue:'验货随手记',evaluation:'评分详情',search:'搜索结果'};
let grant,mode,generation=0,expiryTimer,todayIssueBadge=null;
$('up').append(icon('back')); $('find').append(icon('search')); $('refresh').append(icon('refresh'));
$('refresh').onclick=()=>render();
$('find').onclick=openSearch;

function navigate(href) {
  if (href!==location.pathname+location.search) history.pushState(null,'',href);
  window.scrollTo(0,0);
  return render();
}
function context() {
  const params=Object.fromEntries(new URLSearchParams(location.search)), view=params.view||'overview';
  const withMonth=['overview','suppliers','supplier'].includes(view);
  const month=params.month==='all'?'':params.month||(withMonth?grant.defaultMonth:'');
  const to=(v,p={})=>url(v,{...p,ws:grant.workspace});
  return {view,params,month,to,grant,navigate,change:changes=>to(view,{...params,...changes})};
}
function scopeLabel(ctx) {
  if(!ctx) return '';
  const f=ctx.params.factory;
  const factory=f==='@unknown'?'未标厂区':f||ctx.grant.factories[0];
  const period=ctx.month?ctx.month.replace('-',' 年 ')+' 月':'全部月份';
  return `${period} · ${factory}`;
}
function renderNav(ctx) {
  const view=ctx?.view;
  const active=({supplier:'suppliers',arrival:'suppliers',evaluation:'suppliers',issue:ctx?.params.section?'suppliers':'issues'})[view]||view;
  $('navigation').replaceChildren(...navItems.map(([v,label])=>{
    const badge=v==='issues'&&todayIssueBadge>0?el('span',{class:'nav-count num'},String(todayIssueBadge)):null;
    const a=link([label,badge],ctx?ctx.to(v):url(v),'nav-item');
    if(v===active) a.setAttribute('aria-current','page');
    return a;
  }));
}
function frame(ctx) {
  const view=ctx?.view, home=view==='overview';
  const topTab=!view||['overview','suppliers','issues'].includes(view);
  document.body.dataset.view=view||'login';
  $('tools').hidden=!grant; $('up').hidden=topTab; $('logout').hidden=true;
  $('find').hidden=home||view==='search';
  $('scopeChip').hidden=!ctx;
  if(ctx) {
    $('wordmark').href=ctx.to('overview');
    $('up').href=ctx.to('overview');
    $('up').setAttribute('aria-label','返回总览');
    $('scopeChip').textContent=scopeLabel(ctx);
  }
  renderNav(ctx);
  $('environment').textContent='本厂供应商质量档案';
}
function closePhotos() {
  document.querySelectorAll('dialog[open]').forEach(d=>d.close());
}
function clearSession() {
  generation++; grant=null; todayIssueBadge=null; clearTimeout(expiryTimer); api.clear(); closePhotos(); frame(null);
  document.title='查阅登录 · 供应商质量看板';
}
function login(message) {
  clearSession(); content.setAttribute('aria-busy','false');
  content.replaceChildren(el('p',{role:'alert'}, message||'请重新登录集团系统后打开本模块。'));
}
function failure(e,retry) {
  closePhotos(); content.setAttribute('aria-busy','false');
  const title=e.status===404?'找不到可查看的记录':e.status===403?'无法查看此范围':
    e.status===0?'网络连接异常':'查询未完成';
  content.replaceChildren(el('section',{class:'notice',role:'alert'},icon('info'),el('h1',{},title),
    el('p',{},e.message),btn('重试',retry,{class:'apply'}),grant?link('返回总览',url('overview',{ws:grant.workspace}),'clear'):null));
}
function activate(g) {
  grant=g; clearTimeout(expiryTimer);
  expiryTimer=setTimeout(()=>login('会话已到期，请重新登录。'),Math.min(2147483647,Math.max(0,g.expires*1000-Date.now())));
  render();
}
function paramsFor(ctx,keys) {
  const p={};
  for (const key of keys.split(' ')) p[key]=key==='month'?ctx.month:ctx.params[key];
  return p;
}
function load(ctx) {
  const id=encodeURIComponent(ctx.params.id||''), form=encodeURIComponent(ctx.params.form||'rating');
  switch(ctx.view) {
    case 'overview': return api.get('overview',paramsFor(ctx,'month factory'));
    case 'suppliers': return api.get('suppliers',paramsFor(ctx,'month factory q sort dir page status'));
    case 'supplier': return api.get('suppliers/'+id,{...paramsFor(ctx,'month ip'),
      section:ctx.params.section||'arrivals',ap:ctx.params.ap||ctx.params.ep});
    case 'arrival': return api.get('arrivals/'+id);
    case 'issues': return api.get('issues',paramsFor(ctx,'month factory q from to page supplier'));
    case 'issue': return api.get('issues/'+id);
    case 'evaluation': return api.get(`evaluations/${id}/${form}`);
    case 'search': return api.get('search',paramsFor(ctx,'month factory q from to sp ap ep ip'));
    default: throw Object.assign(Error('页面不存在'),{status:404});
  }
}
async function render() {
  if(!grant) return;
  const seq=++generation, ctx=context();
  closePhotos(); frame(ctx); document.title=`${titles[ctx.view]||'查询'} · 供应商质量看板`;
  content.setAttribute('aria-busy','true');
  // 同页筛选保留控件和焦点，新结果返回前禁止打开旧记录。
  const results=ctx.view==='issues' && content.querySelector('.issue-results');
  if(results) results.inert=true;
  else content.replaceChildren(el('p',{class:'notice',role:'status'},'正在读取数据…'));
  try {
    if(ctx.params.ws && ctx.params.ws!==grant.workspace) throw Object.assign(Error('链接属于其他工作区。'),{status:403});
    const data=await load(ctx);
    if(seq!==generation) return;
    if(ctx.view==='overview' && typeof data.todayIssueCount==='number') { todayIssueBadge=data.todayIssueCount; renderNav(ctx); }
    else if(ctx.view==='issues' && typeof data.todayTotal==='number') { todayIssueBadge=data.todayTotal; renderNav(ctx); }
    const [label,href]=views.parentLink(ctx,data);
    $('up').href=href; $('up').setAttribute('aria-label',label); $('up').title=label;
    if(ctx.view==='issues') views.renderIssues(content,ctx,data);
    else {
      const nodes=views[ctx.view](ctx,data);
      content.replaceChildren(...nodes.flat(Infinity).filter(Boolean));
    }
    content.setAttribute('aria-busy','false');
    if(ctx.params.photo && ['arrival','issue'].includes(ctx.view)) {
      openArchivePhoto(data.record,ctx.params.photo);
      history.replaceState(null,'',ctx.change({photo:null}));
    }
  } catch(e) {
    if(seq!==generation) return;
    if(e.status===401) login(e.message); else failure(e,render);
  }
}
async function start() {
  const seq=++generation;
  try {
    mode='live'; frame(null);
    const g=await api.session();
    if(seq===generation) activate(g);
  } catch(e) {
    if(seq!==generation) return;
    if(e.status===401) login(); else failure(e,start);
  }
}
async function openSearch() {
  if(!grant) return;
  if(!$('global')) await navigate(context().to('search'));
  $('global')?.elements.q.focus();
}
document.addEventListener('click',e=>{
  if(e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey) return;
  const a=e.target.closest('a[data-route]');
  if(!a) return;
  e.preventDefault();
  if(grant) navigate(a.getAttribute('href'));
  else if(mode) login();
});
document.addEventListener('keydown',e=>{
  if(e.key==='/' && grant && !document.querySelector('dialog[open]') && !e.target.matches('input,textarea,select')) {
    e.preventDefault(); openSearch();
  }
});
window.addEventListener('popstate',render);
window.addEventListener('offline',()=>{ if(grant) { generation++; failure({status:0,message:'设备处于离线状态。'},render); } });
window.addEventListener('online',()=>{ if(grant) render(); });
window.addEventListener('pageshow',e=>{ if(e.persisted) { clearSession(); content.replaceChildren(); start(); } });
document.addEventListener('visibilitychange',()=>{
  if(document.visibilityState==='visible' && grant) render();
});
start();
