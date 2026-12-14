'use strict';
const Session = (() => {
  let grant, expiryTimer;
  function valid(g){return !!g && Date.now()<g.expires*1000}
  function lock(message='请重新登录集团账号。本机草稿会保留。'){
    grant=null;
    clearTimeout(expiryTimer);
    document.querySelectorAll('dialog[open]').forEach(d=>d.close());
    document.querySelector('main').hidden=true;
    let box=document.getElementById('sessionNotice');
    if(!box){
      box=document.createElement('p');box.id='sessionNotice';box.setAttribute('role','alert');
      document.body.prepend(box);
    }
    box.textContent=message+' ';
    const retry=document.createElement('button');retry.textContent='重新连接';retry.onclick=()=>location.reload();box.append(retry);
    window.dispatchEvent(new Event('iqc-locked'));
    return Error(message);
  }
  function requireScope(){
    if(!valid(grant))throw lock();
    return grant.workspace;
  }
  async function request(path,options={},timeout=20000){
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),timeout);
    try{
      const res=await fetch(path,{...options,cache:'no-store',credentials:'same-origin',redirect:'error',signal:controller.signal});
      const data=await res.json().catch(()=>null);
      if(!res.ok||data===null){
        const error=Error(data?.error||data?.detail||`服务暂不可用（${res.status}）`);
        Object.assign(error,{status:res.status,code:data?.code,photo:data?.photo});throw error;
      }
      return data;
    }finally{clearTimeout(timer)}
  }
  async function api(path,options,timeout){
    const space=requireScope();
    try{
      const result=await request(path,{...options,headers:{...options?.headers,'X-IQC-Workspace':space}},timeout);
      requireScope();return result;
    }catch(e){
      if(e.status===401||(e.status===403&&e.code!=='export_denied'))lock(e.message);
      throw e;
    }
  }
  async function start(){
    grant=await request('./api/session',{},5000);
    requireScope();
    function check(){
      if(!valid(grant)){lock();return}
      clearTimeout(expiryTimer);
      expiryTimer=setTimeout(check,Math.min(2147483647,grant.expires*1000-Date.now()));
    }
    async function revalidate(){
      if(document.hidden||!grant)return;
      try{
        const current=await request('./api/session',{},5000);
        if(current.workspace!==grant?.workspace)lock();
      }catch(error){if(error.status===401||error.status===403)lock(error.message)}
    }
    check();
    window.addEventListener('pageshow',revalidate);
    window.addEventListener('focus',revalidate);
    document.addEventListener('visibilitychange',revalidate);
    return grant;
  }
  function read(path,timeout){
    return api('./api/v2/'+path,{},timeout);
  }
  const record=id=>read('records/'+encodeURIComponent(id));
  const directory=(name='',page=1)=>read('suppliers?'+new URLSearchParams({q:name,page}),4500);
  const arrivals=(id,page=1)=>read(`suppliers/${encodeURIComponent(id)}/arrivals?page=${page}`);
  return {start,api,read,record,directory,arrivals,lock,requireScope,get lease(){return grant&&`${grant.workspace}.${grant.expires}`},
    get workspace(){return grant?.workspace},get factory(){return grant?.factory}};
})();
