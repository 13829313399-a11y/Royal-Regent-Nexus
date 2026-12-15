(() => {
  if(!window.__QC_NEXUS?.workflow?.edit)return;

  const cache = new Map();
  const pending = new Map();
  const modes = {inspector:['验货人员','拍照、标注与判定 · 1 小时 · 最多 10 台'],clerk:['文员','填写完整验货表单 · 5 分钟 · 单次使用']};
  async function api(path, data) {
    const r=await fetch('/api/qc-mobile/pairings'+path,data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
    const body=await r.json().catch(()=>({detail:'移动验货服务暂时不可用'}));
    if (!r.ok) throw Error(body.detail || '连接失败');
    return body;
  }
  async function checkTicket(ticket,current=()=>true){
    const state=await api(`/${ticket.id}/status`);
    if(!current())return;
    return Object.assign(ticket,state,{claimCount:Math.max(ticket.claimCount,state.claimCount),revoked:ticket.revoked||state.revoked});
  }
  // Reopening the sheet while a ticket is being issued must reuse that request.
  function request(mode,action){
    if(pending.has(mode))return pending.get(mode);
    const ticket=cache.get(mode);
    const work=action==='new'||!ticket
      ? api('',{factory:window.__QC_NEXUS.factory,mode}).then(t=>cache.set(mode,t))
      : action==='status'?checkTicket(ticket):api(`/${ticket.id}/revoke`,{}).then(state=>Object.assign(ticket,state));
    const result=work.finally(()=>pending.delete(mode));
    pending.set(mode,result);
    return result;
  }
  function show() {
    const dialog=document.createElement('dialog');
    dialog.className='qc-mobile-pair';
    dialog.setAttribute('aria-labelledby','pair-title');
    dialog.innerHTML=`<header><h2 id="pair-title">移动验货</h2><button type="button" class="pair-round" data-close aria-label="关闭">×</button></header>
      <fieldset aria-label="使用角色">${Object.entries(modes).map(([key,[name]])=>`<label><input type="radio" name="mode" value="${key}" ${key==='inspector'?'checked':''}><span>${name}</span></label>`).join('')}</fieldset>
      <section class="pair-center"><div class="pair-code"><img hidden alt=""><span role="status"></span></div>
      <strong>请用手机扫码</strong><p data-hint></p></section>
      <footer><button type="button" class="pair-round" data-more aria-label="更多操作" aria-controls="pair-menu" aria-expanded="false">···</button>
      <div id="pair-menu" hidden><a data-preview target="_blank" rel="noopener">本机试用</a><button type="button" data-stop>停用此码</button></div>
      <span data-status></span><button type="button" data-new>换码</button></footer>`;
    const find=s=>dialog.querySelector(s);
    const stop=find('[data-stop]'),renew=find('[data-new]'),img=find('img'),out=find('[data-status]');
    const more=find('[data-more]'),menu=find('#pair-menu');
    function setMenu(open){
      menu.hidden=!open;more.setAttribute('aria-expanded',String(open));
    }
    let mode='inspector',busy=false,polling=null,error='';
    function render(){
      const t=cache.get(mode);
      const seconds=Math.max(0,Math.ceil((t?.expiresAt||0)-Date.now()/1000));
      const canStop=t && seconds && !t.revoked && t.claimCount<t.maxClaims && !busy;
      const active=canStop && !error;
      img.hidden=!active;
      img.alt=modes[mode][0]+'扫码入口';
      find('[data-hint]').textContent=modes[mode][1];
      const preview=find('[data-preview]');
      preview.hidden=!active;
      if(active)preview.href='/api/qc-mobile/app/'+new URL(t.url).hash;
      else preview.removeAttribute('href');
      if(active && img.getAttribute('src')!==t.qr) img.src=t.qr;
      stop.disabled=!canStop;renew.disabled=busy;
      out.textContent=active?`剩余 ${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,'0')} · ${t.claimCount} / ${t.maxClaims} 台`:'';
      const message=error || (busy?'正在核对二维码…':active?'':t?.revoked?'此码已停用':t?.claimCount>=t?.maxClaims?'接入名额已用完，请换码':'二维码已过期，请换码');
      const status=find('.pair-code [role=status]');
      if(status.textContent!==message)status.textContent=message;
      if(!canStop)setMenu(false);
      more.disabled=!canStop;
    }
    async function update(action){
      if(busy)return;
      // A role round-trip can reuse the very same ticket. Retire the old poll
      // before a foreground check so neither its link nor its error can win.
      polling=null;
      busy=true;error='';find('fieldset').disabled=true;render();
      try{
        await request(mode,action);
      }catch(e){error=e.message;}
      finally{busy=false;find('fieldset').disabled=false;render();}
    }
    more.onclick=()=>setMenu(menu.hidden);
    dialog.oncancel=e=>{
      if(!menu.hidden){e.preventDefault();setMenu(false);more.focus();}
    };
    find('[data-preview]').onclick=()=>setMenu(false);
    dialog.onchange=e=>{mode=e.target.value;void update('status');};
    renew.onclick=()=>update('new');stop.onclick=()=>update('revoke');find('[data-close]').onclick=()=>dialog.close();
    dialog.onclick=e=>{
      if(!menu.contains(e.target)&&!more.contains(e.target))setMenu(false);
      if(e.target===dialog){const r=dialog.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();}
    };
    document.body.append(dialog);dialog.showModal();
    const clock=setInterval(render,1000),poll=setInterval(()=>{if(!busy && !polling && cache.has(mode)) {
      const key=mode,t=cache.get(key),requestId=Symbol();
      const current=()=>polling===requestId&&dialog.open&&mode===key&&cache.get(key)===t&&!busy;
      polling=requestId;
      checkTicket(t,current).then(()=>{
        if(current()){error='';render();}
      }).catch(e=>{if(current()&&!t.revoked){error=e.message;render();}}).finally(()=>{if(polling===requestId)polling=null;});}},4000);
    dialog.onclose=()=>{clearInterval(clock);clearInterval(poll);dialog.remove();document.querySelector('#qc-mobile-entry')?.focus();};
    void update('status');
  }
  function mount(){
    const target=document.querySelector('#qis-record-batch');
    if(!target||document.querySelector('#qc-mobile-entry'))return;
    const b=document.createElement('button');b.type='button';b.id='qc-mobile-entry';b.setAttribute('aria-haspopup','dialog');b.textContent='移动验货';b.onclick=show;target.before(b);
  }
  new MutationObserver(mount).observe(document.querySelector('#page-records'),{childList:true,subtree:true});
  mount();setInterval(()=>window.QcInspectionSheet?.refreshRecords(),10000);
})();
