import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {JSDOM} from 'jsdom';

function fixture(t){
  const dom=new JSDOM('<dialog id="sheet"><div></div></dialog>',{runScripts:'outside-only'});
  const w=dom.window;
  t.after(()=>w.close());
  w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};
  w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'));};
  for(const file of ['qc-photo-shapes.js','qc-photo-annotation.js']){
    w.eval(readFileSync(new URL(file,import.meta.url),'utf8'));
  }
  function load(dialog){
    const img=dialog.querySelector('img');
    Object.defineProperties(img,{naturalWidth:{value:800},naturalHeight:{value:600}});
    img.onload();
    return img;
  }
  return {w,viewer:w.QcPhotoAnnotation,load};
}

const mark={type:'circle',x1:.1,y1:.1,x2:.5,y2:.5};

test('read-only defaults, embedded snapshots and locked neighbours never send edits',t=>{
  const {viewer,load}=fixture(t);
  const photos=[{id:'a',annotations:[mark]},{id:'b',annotations:[mark],annotationLocked:true}];
  let writes=0;
  const onSave=()=>{writes++;};
  for(const config of [{onSave},{mode:'edit'},{mode:'edit',onSave,embedded:true,photos:[{src:'snapshot.png'}]}]){
    const dialog=viewer.open({entryId:'example',photos,...config});
    load(dialog);
    assert.equal(dialog.querySelector('[data-mark-undo]'),null);
    viewer.close();
  }
  const dialog=viewer.open({entryId:'example',photos,mode:'edit',onSave});
  const undo=dialog.querySelector('[data-mark-undo]');
  load(dialog);
  assert.equal(undo.disabled,false);
  dialog.querySelector('[data-photo-next]').click();
  dialog.querySelector('img').onload();
  assert.ok(dialog.querySelector('.qsum-photo-annotations ellipse'));
  assert.equal(undo.disabled,true);
  undo.click();
  assert.equal(writes,0);
  assert.equal(viewer.pending,false);
  dialog.querySelector('[data-photo-prev]').click();
  dialog.querySelector('img').onload();
  assert.equal(undo.disabled,false);
});

test('only the first editable photo offers the guide and a locked neighbour removes it immediately',t=>{
  const {w,viewer,load}=fixture(t);
  w.eval(readFileSync(new URL('qc-glass-guide.js',import.meta.url),'utf8'));
  const photos=[{id:'a',annotationLocked:true},{id:'b'},{id:'c',annotationLocked:true}];
  const dialog=viewer.open({entryId:'entry',photos,mode:'edit',actor:'qc',offerGuide:true,onSave:assert.fail});
  load(dialog);
  const guide=()=>dialog.querySelector('.qc-guide-photo');
  assert.equal(guide(),null);
  dialog.querySelector('[data-photo-next]').click();
  dialog.querySelector('img').onload();
  assert.ok(guide());
  dialog.querySelector('[data-photo-next]').click();
  assert.equal(guide(),null);
  assert.equal(dialog.querySelector('.qc-guide-origin-pulse'),null);
  dialog.querySelector('[data-photo-prev]').click();
  assert.equal(guide(),null);
  assert.equal(dialog.querySelector('.qis-photo-markup-toolbar').hidden,false);
});

test('retaking on the same sheet releases the previous editor and isolates late events',t=>{
  const {w,viewer,load}=fixture(t);
  const sheet=w.document.querySelector('#sheet'),content=sheet.firstElementChild;
  const mobile={sheet,content,src:'sample.png',updateViewport(){},
    showSheet(name,html){content.innerHTML=html;if(!sheet.open)sheet.showModal();}};
  const closed=[],writes=[];
  function open(id,annotationLocked=false){
    viewer.open({mobile,photos:[{id,annotationLocked,annotations:[mark]}],mode:'edit',
      onClose:()=>closed.push(id),onSave(next){writes.push([id,next.length]);return true;}});
    return load(sheet);
  }
  const first=open('first');
  const oldUndo=content.querySelector('[data-mark-undo]');
  content.querySelector('[data-mark-text]').click();
  assert.ok(w.document.querySelector('.qc-photo-text-dialog[open]'));
  open('second');
  assert.equal(first.onload,null);
  assert.equal(w.document.querySelector('.qc-photo-text-dialog'),null);
  oldUndo.click();
  content.querySelector('[data-mark-undo]').click();
  assert.deepEqual(writes,[['second',0]]);
  open('locked',true);
  assert.equal(content.querySelector('[data-mark-undo]'),null);
  assert.ok(content.querySelector('svg ellipse'));
  sheet.close();
  assert.deepEqual(closed,['first','second','locked']);
});
