const ns = 'http://www.w3.org/2000/svg';
const paths = {
  back:'m14 5-7 7 7 7', right:'m9 5 7 7-7 7',
  refresh:'M20 5v5h-5M19.5 10a8 8 0 1 0 0 5',
  search:'M16.5 10a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0 M15 15l5 5',
  calendar:'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM7 3v4m10-4v4M3 10h18',
  filter:'M3 7h9m4 0h5M3 17h3m4 0h11 M12 4v6M8 14v6',
  folder:'M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z M3 10h18',
  photo:'M3 5h18v15H3z M3 17l5-6 5 5 3-3 5 5 M16 9h1',
  info:'M12 11v6m0-10v.4 M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
};
export function icon(name) {
  const svg=document.createElementNS(ns,'svg'), path=document.createElementNS(ns,'path');
  svg.setAttribute('class','icon'); svg.setAttribute('viewBox','0 0 24 24'); svg.setAttribute('aria-hidden','true');
  path.setAttribute('d',paths[name]); svg.append(path); return svg;
}
export function el(tag, attrs = {}, ...children) {
  const n=document.createElement(tag);
  for (const [key,value] of Object.entries(attrs)) {
    if (value == null || value === false) continue;
    if (key.startsWith('on')) n.addEventListener(key.slice(2),value);
    else n.setAttribute(key,value===true?'':String(value));
  }
  n.append(...children.flat(Infinity).filter(v=>v!=null && v!==false));
  return n;
}
export const text = (value, fallback='未记录') => value == null || value==='' ? fallback : String(value);
export const scopeName = v => v || '未标厂区';
export const formName = v => ({rating:'来料评价', performance:'供方业绩（旧表）', assessment:'供方考核（旧表）'})[v] || v;
export const btn = (label,fn,attrs={}) => el('button',{type:'button',onclick:fn,...attrs},label);
export const link = (label,href,cls='') => el('a',{href,class:cls,'data-route':''},label);
export function url(view,params={}) {
  const q=new URLSearchParams({view});
  for (const [k,v] of Object.entries(params)) if(v!=null && v!=='') q.set(k,v);
  return location.pathname+'?'+q;
}
export function score(total,max) {
  return total == null ? el('span',{class:'muted'},'暂无评分') :
    el('span',{class:'score'},el('b',{},String(total)),el('small',{},`/ ${max} 分`));
}
export function empty(message) {
  return el('p',{class:'empty',role:'status'},message);
}
export function panel(title,meta,body,action) {
  return el('section',{class:'panel'},el('header',{class:'panel-head'},el('div',{},el('h2',{},title),
    meta ? el('p',{},meta) : null),action),body);
}
export function pager(page,key,ctx) {
  const pages=Math.max(1,Math.ceil(page.total/page.size));
  if(pages===1 && page.page===1) return null;
  const control=(label,n,ok)=>ok ? link(label,ctx.change({[key]:n}),'page-button') : el('span',{class:'page-button off'},label);
  return el('footer',{class:'pager'},el('span',{},`共 ${page.total} 条 · 第 ${page.page} / ${pages} 页`),
    el('div',{},control('上一页',page.page-1,page.page>1),control('下一页',page.page+1,page.page<pages)));
}
