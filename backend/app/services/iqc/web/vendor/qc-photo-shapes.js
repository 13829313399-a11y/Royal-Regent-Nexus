(function(root){
  'use strict';
  const coordinates=['x1','y1','x2','y2'];
  const textFields=['text','x','y','size','rotation','color','background','syncProblem'];
  // Same character set as the server's report renderer.
  const textMarkBody=/^[\n\x20-\x7e\u00c0-\u00ff\u3000\u4e00-\u9fa5\uff01-\uff5e，。！？、；：‘’“”（）【】《》〈〉—–…·±×÷°℃℉≤≥≠φΦμµØø㎜①②③ΔΩ※％￥]+$/u;
  const colors={
    white:['白色','#ffffff','#18202a'],black:['黑色','#161b1b','#ffffff'],
    red:['红色','#ff6a62','#291412'],yellow:['黄色','#ffd65d','#281f11'],
    green:['绿色','#70e796','#182a1d'],blue:['蓝色','#6ecbff','#142534'],
  };
  const SVG='http://www.w3.org/2000/svg';
  const clamp=(value,low,high)=>Math.min(high,Math.max(low,value));
  const rounded=value=>Math.round(value*1e6)/1e6;
  const toolButtons=`
    <button type="button" data-mark-tool="browse" aria-pressed="true"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 3 14 10-7 1-3 6z"/></svg>浏览</button>
    <button type="button" data-mark-tool="arrow" aria-pressed="false"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 19 19 5M10 5h9v9"/></svg>箭头</button>
    <button type="button" data-mark-tool="circle" aria-pressed="false"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7"/></svg>圆圈</button>
    <button type="button" data-mark-text><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 6h14M12 6v13"/></svg>文字</button>
    <button type="button" data-mark-undo aria-label="撤销" title="撤销"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5-5 5 5 5M4 10h10a5 5 0 0 1 0 10h-2"/></svg></button>
    <button type="button" data-mark-redo aria-label="重做" title="重做"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 5 5 5-5 5m5-5H10a5 5 0 0 0 0 10h2"/></svg></button>`;

  function equal(first=[],second=[]){
    return first.length===second.length&&first.every((mark,index)=>{
      const next=second[index];
      return mark.type===next.type&&(mark.type==='text'?textFields:coordinates).every(key=>mark[key]===next[key]);
    });
  }

  function history(){
    let past=[],future=[];
    return {
      reset(marks){past=marks.map((_,index)=>marks.slice(0,index));future=[];},
      get canUndo(){return past.length>0;},
      get canRedo(){return future.length>0;},
      edit(current,next,commit){
        if(equal(current,next))return true;
        if(!commit(next))return false;
        past.push(current);future=[];
        return true;
      },
      undo(current,commit){
        if(!past.length||!commit(past.at(-1)))return false;
        past.pop();future.push(current);
        return true;
      },
      redo(current,commit){
        if(!future.length||!commit(future.at(-1)))return false;
        future.pop();past.push(current);
        return true;
      },
    };
  }

  function node(layer,name,attributes={}){
    const result=layer.ownerDocument.createElementNS(SVG,name);
    for(const [key,value] of Object.entries(attributes))result.setAttribute(key,value);
    return result;
  }

  // Shares image-relative geometry and line breaks with qc_photo_assets.py.
  function textLayout(mark,width,height){
    const lines=mark.text.split('\n').flatMap(line=>{
      const chars=Array.from(line);
      return Array.from({length:Math.max(1,Math.ceil(chars.length/16))},(_,i)=>chars.slice(i*16,(i+1)*16).join(''));
    });
    const boxWidth=Math.max(...lines.map(line=>Array.from(line).length))+.7;
    const boxHeight=lines.length*1.24+.32;
    const radians=mark.rotation*Math.PI/180;
    const cos=Math.abs(Math.cos(radians)),sin=Math.abs(Math.sin(radians));
    const extentX=cos*boxWidth+sin*boxHeight,extentY=sin*boxWidth+cos*boxHeight;
    const size=Math.min(mark.size*Math.min(width,height),width*.96/extentX,height*.96/extentY);
    const paddingX=size*extentX/2,paddingY=size*extentY/2;
    return {lines,size,boxWidth:boxWidth*size,boxHeight:boxHeight*size,
      x:clamp(mark.x*width,paddingX,width-paddingX),y:clamp(mark.y*height,paddingY,height-paddingY)};
  }

  function positionText(group,mark,layout){
    group.setAttribute('transform','translate('+layout.x+' '+layout.y+') rotate('+mark.rotation+')');
    // The node uses em-like units. Dragging never rebuilds the glyphs or the rest of the overlay.
    group.firstElementChild.setAttribute('transform','scale('+layout.size+')');
  }

  function textNode(layer,mark,width,height,index,editing){
    const layout=textLayout(mark,width,height);
    const boxWidth=layout.boxWidth/layout.size,boxHeight=layout.boxHeight/layout.size;
    const [,color,contrast]=colors[mark.color]||colors.white;
    const group=node(layer,'g');
    const body=node(layer,'g');
    group.append(body);
    positionText(group,mark,layout);
    body.append(node(layer,'rect',{x:-boxWidth/2,y:-boxHeight/2,width:boxWidth,height:boxHeight,rx:.22,
      fill:mark.background?color:'transparent',stroke:'none','data-mark-text-box':''}));
    const text=node(layer,'text',{'text-anchor':'middle','dominant-baseline':'central',
      'font-family':'"Noto Sans CJK SC","PingFang SC","Microsoft YaHei",sans-serif','font-size':1,'font-weight':700,
      fill:mark.background?contrast:color,stroke:mark.background?'none':contrast,
      'stroke-width':.11,'paint-order':'stroke fill','xml:space':'preserve','pointer-events':'none'});
    layout.lines.forEach((line,row)=>{
      const span=node(layer,'tspan',{x:0,y:(row-(layout.lines.length-1)/2)*1.24});
      span.textContent=line;
      text.append(span);
    });
    body.append(text);
    if(editing?.enabled){
      group.setAttribute('data-mark-text-index',index);
      group.setAttribute('role','button');
      group.setAttribute('tabindex','0');
      group.setAttribute('aria-label','编辑文字标注：'+mark.text);
      group.setAttribute('aria-pressed',String(index===editing.selected));
      if(!editing.mobile)body.append(node(layer,'circle',{cx:boxWidth/2,cy:boxHeight/2,r:.27,
        fill:'#fff',stroke:'#246bd6','stroke-width':.1,'data-mark-text-handle':''}));
    }else group.setAttribute('aria-hidden','true');
    return group;
  }

  function paint(layer,width,height,marks,editing){
    if(!width||!height){layer.replaceChildren();return;}
    const stroke=Math.max(2,Math.min(width,height)*.006);
    const shapes=[],labels=[];
    marks.forEach((mark,index)=>{
      if(mark.type==='text'){labels.push(textNode(layer,mark,width,height,index,editing));return;}
      const x1=mark.x1*width,y1=mark.y1*height,x2=mark.x2*width,y2=mark.y2*height;
      const circle=mark.type==='circle';
      const shape=node(layer,circle?'ellipse':'path',{'stroke-width':stroke,'aria-hidden':'true'});
      if(circle){
        shape.setAttribute('cx',(x1+x2)/2);shape.setAttribute('cy',(y1+y2)/2);
        shape.setAttribute('rx',Math.abs(x2-x1)/2);shape.setAttribute('ry',Math.abs(y2-y1)/2);
      }else{
        const angle=Math.atan2(y2-y1,x2-x1);
        const head=Math.min(stroke*5.5,Math.hypot(x2-x1,y2-y1)*.5);
        const wing=offset=>`${x2-head*Math.cos(angle+offset)} ${y2-head*Math.sin(angle+offset)}`;
        shape.setAttribute('d',`M${x1} ${y1}L${x2} ${y2}M${wing(.65)}L${x2} ${y2}L${wing(-.65)}`);
      }
      shapes.push(shape);
    });
    layer.setAttribute('aria-hidden',String(!editing?.enabled));
    layer.replaceChildren(...shapes,...labels);
  }

  function composeText(parent,mark,save,restore,syncOption){
    const doc=parent.ownerDocument;
    const dialog=doc.createElement('dialog');
    dialog.className='qc-photo-text-dialog';
    dialog.setAttribute('aria-label',mark?'编辑文字标注':'添加文字标注');
    dialog.innerHTML='<form method="dialog"><div class="qc-photo-text-head"><button type="button" data-text-cancel>取消</button>'+
      '<strong></strong><button type="submit" data-text-done>完成</button></div>'+
      '<textarea rows="2" aria-label="标注文字" placeholder="输入标注文字" enterkeyhint="done"></textarea>'+
      '<div class="qc-photo-text-options"><button type="button" data-text-background aria-label="文字色底">T</button>'+
      '<div class="qc-photo-text-colors" role="group" aria-label="文字颜色"></div></div>'+
      '<p class="qc-photo-text-error" role="status" hidden></p></form>';
    dialog.querySelector('strong').textContent=mark?'编辑文字':'添加文字';
    if(syncOption){
      const label=doc.createElement('label');
      label.innerHTML='<input type="checkbox" data-sync> 同步写入验货问题';
      label.firstChild.checked=mark?.syncProblem!==false;
      dialog.querySelector('.qc-photo-text-options').after(label);
    }
    const input=dialog.querySelector('textarea'),done=dialog.querySelector('[data-text-done]');
    const backgroundButton=dialog.querySelector('[data-text-background]');
    const error=dialog.querySelector('[role=status]');
    const buttons=dialog.querySelector('.qc-photo-text-colors');
    let color=mark?.color||'white',background=mark?.background||false;
    input.value=mark?.text||'';
    for(const [key,[name,fill]] of Object.entries(colors)){
      const button=doc.createElement('button');
      button.type='button';button.dataset.color=key;button.title=name;button.setAttribute('aria-label',name);
      button.style.setProperty('--swatch',fill);
      button.addEventListener('click',()=>{color=key;update();});
      buttons.append(button);
    }
    dialog.querySelector('.qc-photo-text-options').addEventListener('pointerdown',event=>{
      if(event.pointerType==='touch'&&doc.activeElement===input)event.preventDefault();
    });
    function update(){
      const value=input.value.trim();
      const tooLong=Array.from(value).length>100||value.split('\n').length>6;
      const unsupported=value&&!textMarkBody.test(value);
      error.textContent=tooLong?'请输入最多 100 字、6 行的文字。':
        unsupported?'请使用常用中文、拉丁字母、数字或标点，确保报表中可显示。':'';
      error.hidden=!error.textContent;
      done.disabled=!value||tooLong||Boolean(unsupported);
      backgroundButton.setAttribute('aria-pressed',String(background));
      for(const button of buttons.children)button.setAttribute('aria-pressed',String(button.dataset.color===color));
      const [,ink,contrast]=colors[color];
      input.style.color=background?contrast:ink;
      input.style.background=background?ink:color==='black'?'#fff':'#30425a';
      input.style.setProperty('--qc-text-placeholder',background?contrast:color==='black'?'#5e6e83':'#bfcde0');
    }
    input.addEventListener('input',update);
    backgroundButton.addEventListener('click',()=>{background=!background;update();});
    dialog.querySelector('[data-text-cancel]').addEventListener('click',()=>dialog.close());
    dialog.querySelector('form').addEventListener('submit',event=>{
      event.preventDefault();
      update();
      if(done.disabled)return;
      const saved=save({text:input.value.trim(),color,background,...(syncOption?{syncProblem:dialog.querySelector('[data-sync]').checked}:{})});
      if(saved===false||typeof saved==='string'){
        error.textContent=typeof saved==='string'&&saved?saved:'照片状态已变化，未能保存，已保留输入文字，请核对后重试。';
        error.hidden=false;
        input.focus({preventScroll:true});
        return;
      }
      dialog.close();
    });
    const visual=root.visualViewport;
    function fit(){
      const top=visual?.offsetTop||0,height=visual?.height||root.innerHeight;
      dialog.style.setProperty('--qc-text-top',top+Math.max(8,(height-225)*.36)+'px');
      dialog.style.maxHeight=Math.max(120,height-(Math.max(8,(height-225)*.36)+8))+'px';
    }
    const ownerClosed=()=>dialog.close();
    parent.addEventListener('close',ownerClosed,{once:true});
    visual?.addEventListener('resize',fit);
    visual?.addEventListener('scroll',fit);
    dialog.addEventListener('close',()=>{
      parent.removeEventListener('close',ownerClosed);
      visual?.removeEventListener('resize',fit);
      visual?.removeEventListener('scroll',fit);
      dialog.remove();
      if(parent.open)restore();
    },{once:true});
    doc.body.append(dialog);
    update();fit();dialog.showModal();
    input.focus({preventScroll:true});
    input.setSelectionRange(input.value.length,input.value.length);
    return dialog;
  }

  function textEditor({parent,surface,binHost,image,layer,button,mobile,read,edit,selectBrowse,redraw,message,target,syncOption}){
    let selected=-1,gesture=null,request=0,lastTap=null,enabled=false,composer=null;
    const bin=parent.ownerDocument.createElement('div');
    bin.className='qc-photo-text-bin';bin.textContent='拖到这里删除';bin.hidden=true;
    if(mobile)binHost.append(bin);
    const find=index=>layer.querySelector('[data-mark-text-index="'+index+'"]');
    const point=event=>({x:event.clientX,y:event.clientY});
    const midpoint=(a,b)=>({x:(a.x+b.x)/2,y:(a.y+b.y)/2});
    const vector=(a,b)=>({length:Math.hypot(b.x-a.x,b.y-a.y),angle:Math.atan2(b.y-a.y,b.x-a.x)*180/Math.PI});
    const wrap=angle=>((angle+180)%360+360)%360-180;
    const select=index=>{
      find(selected)?.setAttribute('aria-pressed','false');
      selected=index;
      find(index)?.setAttribute('aria-pressed','true');
    };
    function visibleMark(mark){
      const width=image.naturalWidth,height=image.naturalHeight;
      const layout=textLayout(mark,width,height);
      return {...mark,x:rounded(layout.x/width),y:rounded(layout.y/height)};
    }
    function apply(index,mark){
      const marks=read();
      if(index<0)index=marks.length;
      const next=marks.slice();
      if(mark)next[index]=visibleMark(mark);
      else next.splice(index,1);
      if(edit(next)===false)return false;
      select(mark?index:-1);
      return true;
    }
    function open(index=-1){
      if((index<0?button.disabled:!enabled)||composer?.open)return;
      const owner=target?.();
      const mark=read()[index];
      if(!mark&&read().length>=40){message('每张照片最多 40 笔标记');return;}
      selectBrowse();
      select(index);
      composer=composeText(parent,mark,fields=>{
        if(target&&target()!==owner)return '照片已切换，未能保存，已保留输入文字。';
        if(!image.naturalWidth||!image.naturalHeight)return '照片尚未载入，已保留输入文字。';
        if(mark&&mark.text===fields.text&&mark.color===fields.color&&mark.background===fields.background&&mark.syncProblem===fields.syncProblem)return true;
        // Older labels may store a center outside the space their text actually occupied.
        const anchor=mark?visibleMark(mark):{type:'text',x:.5,y:.5,size:.065,rotation:0};
        return apply(index,{...anchor,...fields});
      },()=>(find(selected)||button).focus({preventScroll:true}),syncOption);
    }
    button.addEventListener('click',()=>open());
    function start(event){
      if(!enabled||event.button!==0)return false;
      const id=event.pointerId,at=point(event);
      if(gesture){
        if(!mobile||event.pointerType!=='touch'||gesture.points.size!==1)return true;
        gesture.points.set(id,at);
        const [first,second]=gesture.points.values();
        const mark=visibleMark(gesture.live);
        const size=textLayout(mark,image.naturalWidth,image.naturalHeight).size;
        gesture.base={mark,size,at:midpoint(first,second),vector:vector(first,second)};
        gesture.usedPinch=true;gesture.inBin=false;hideBin();
      }else{
        const target=event.target.closest?.('[data-mark-text-index]');
        if(!target){select(-1);lastTap=null;return false;}
        const index=Number(target.getAttribute('data-mark-text-index')),mark=read()[index];
        if(mark?.type!=='text')return false;
        const rect=image.getBoundingClientRect();
        if(!rect.width||!rect.height)return false;
        const visible=visibleMark(mark);
        const px=rect.left+visible.x*rect.width;
        const py=rect.top+visible.y*rect.height;
        select(index);
        gesture={index,rect,original:mark,live:visible,center:{x:px,y:py},base:{mark:visible,at},
          points:new Map([[id,at]]),resize:event.target.hasAttribute('data-mark-text-handle')};
        if(mobile)binHost.classList.add('qc-photo-text-touch');
      }
      event.preventDefault();
      surface.setPointerCapture?.(id);
      return true;
    }
    function hideBin(){bin.hidden=true;bin.classList.remove('is-target');}
    function update(event){
      if(!gesture?.points.has(event.pointerId))return false;
      const {rect,points,base,center,resize}=gesture;
      const at=point(event);
      points.set(event.pointerId,at);
      let focus=at,scale=1,rotation=0;
      if(points.size===2){
        const [first,second]=points.values(),current=vector(first,second);
        focus=midpoint(first,second);
        scale=current.length/Math.max(1,base.vector.length);
        rotation=current.angle-base.vector.angle;
      }else if(resize){
        const initial=vector(center,base.at),current=vector(center,at);
        scale=current.length/Math.max(1,initial.length);
        rotation=current.angle-initial.angle;
      }
      const dx=focus.x-base.at.x,dy=focus.y-base.at.y;
      if(!gesture.moved&&!gesture.usedPinch&&Math.hypot(dx,dy)<4)return true;
      gesture.moved=true;
      const mark=base.mark;
      gesture.live={...mark,x:rounded(clamp(mark.x+(resize?0:dx/rect.width),0,1)),
        y:rounded(clamp(mark.y+(resize?0:dy/rect.height),0,1)),
        size:rounded(clamp(mark.size*scale,.025,.14)),rotation:rounded(wrap(mark.rotation+rotation))};
      if(points.size===2){
        // Scale and rotate about the fingers, even if they grabbed one end of a label.
        const factor=textLayout(gesture.live,image.naturalWidth,image.naturalHeight).size/base.size;
        const radians=rotation*Math.PI/180,cos=Math.cos(radians),sin=Math.sin(radians);
        const fromX=rect.left+mark.x*rect.width-base.at.x;
        const fromY=rect.top+mark.y*rect.height-base.at.y;
        gesture.live.x=(focus.x-rect.left+factor*(fromX*cos-fromY*sin))/rect.width;
        gesture.live.y=(focus.y-rect.top+factor*(fromX*sin+fromY*cos))/rect.height;
      }
      if(mobile&&!gesture.usedPinch){
        bin.hidden=false;
        const bounds=gesture.binBounds??=bin.getBoundingClientRect();
        gesture.inBin=at.x>=bounds.left&&at.x<=bounds.right&&at.y>=bounds.top&&at.y<=bounds.bottom;
        bin.classList.toggle('is-target',gesture.inBin);
      }
      if(!request)request=root.requestAnimationFrame(()=>{
        request=0;
        if(!gesture)return;
        const {live,index}=gesture,group=find(index);
        if(group)positionText(group,live,textLayout(live,image.naturalWidth,image.naturalHeight));
      });
      return true;
    }
    function stop(){
      if(request){root.cancelAnimationFrame(request);request=0;}
      gesture=null;hideBin();
      if(mobile)binHost.classList.remove('qc-photo-text-touch');
    }
    function finish(event,commit){
      if(!gesture?.points.has(event.pointerId))return false;
      if(!commit){stop();redraw();return true;}
      update(event);
      const {points,index,live,moved,inBin,resize,usedPinch}=gesture;
      points.delete(event.pointerId);
      if(points.size){
        gesture.base={mark:visibleMark(live),at:points.values().next().value};
        return true;
      }
      stop();
      if(moved||usedPinch){
        lastTap=null;
        apply(index,inBin?null:live);
      }else if(!resize){
        const now=root.performance.now();
        if(mobile||lastTap?.index===index&&now-lastTap.time<480){lastTap=null;open(index);}
        else{lastTap={index,time:now};find(index)?.focus({preventScroll:true});}
      }
      return true;
    }
    layer.addEventListener('click',event=>{
      if(!enabled)return;
      const group=event.target.closest?.('[data-mark-text-index]');
      if(group&&event.detail===0)open(Number(group.getAttribute('data-mark-text-index')));
    });
    layer.addEventListener('keydown',event=>{
      if(!enabled)return;
      const group=event.target.closest?.('[data-mark-text-index]');
      if(!group||event.ctrlKey||event.metaKey||event.altKey)return;
      const index=Number(group.getAttribute('data-mark-text-index')),mark=read()[index];
      if(mark?.type!=='text')return;
      if(['Enter',' '].includes(event.key))open(index);
      else if(['Delete','Backspace'].includes(event.key)){apply(index,null);button.focus();}
      else{
        const step=event.shiftKey?.035:.012;
        const shifts={ArrowLeft:[-step,0],ArrowRight:[step,0],ArrowUp:[0,-step],ArrowDown:[0,step]};
        const shift=shifts[event.key],next=visibleMark(mark);
        if(shift){
          next.x+=shift[0];next.y+=shift[1];
        }else if(['+','=','-'].includes(event.key))next.size=rounded(clamp(mark.size+(event.key==='-'?-.008:.008),.025,.14));
        else if(['[',']'].includes(event.key))next.rotation=wrap(mark.rotation+(event.key==='['?-7.5:7.5));
        else return;
        apply(index,next);find(index)?.focus({preventScroll:true});
      }
      event.preventDefault();event.stopPropagation();
    });
    parent.addEventListener('close',stop,{once:true});
    return {
      get active(){return Boolean(gesture);},
      get composing(){return Boolean(composer?.open);},
      get paint(){return {enabled,selected,mobile};},
      update,finish,start,
      controls(ready,browsing){
        button.disabled=!ready;
        enabled=ready&&browsing;
      },
      reset(){stop();select(-1);lastTap=null;},
      cancel(){if(gesture){stop();redraw();}},
    };
  }

  function thumbnail(photo){
    const layer=document.createElementNS(SVG,'svg');
    layer.setAttribute('class','mark-layer');
    layer.setAttribute('viewBox',`0 0 ${photo.w} ${photo.h}`);
    layer.setAttribute('preserveAspectRatio','xMidYMid slice');
    paint(layer,photo.w,photo.h,photo.marks);
    return layer;
  }
  root.QcPhotoShapes={equal,paint,toolButtons,history,textEditor,thumbnail};
})(window);
