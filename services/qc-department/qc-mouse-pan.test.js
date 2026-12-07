const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {JSDOM} = require('jsdom');

const script = fs.readFileSync(path.join(__dirname, 'qc-mouse-pan.js'), 'utf8');
function fixture(t, {shadow = false, long = false, animate = false} = {}) {
  const {window: w} = new JSDOM('<div id="wb-grid" style="overflow-x:auto"></div>', {runScripts: 'outside-only'});
  t.after(() => w.close());
  const el = w.document.querySelector('div');
  const content = shadow ? el.attachShadow({mode:'open'}) : el;
  content.innerHTML = '<table><thead><tr><th>货号</th></tr></thead><tbody><tr><td>QC</td></tr></tbody></table>';
  const td = content.querySelector('td'), th = content.querySelector('th');
  for (const [name, value] of Object.entries({scrollWidth:900,clientWidth:300,scrollHeight:long ? 600 : 100,clientHeight:100})) {
    Object.defineProperty(el, name, {value});
  }
  const frames = new Map();
  let serial = 0;
  w.requestAnimationFrame = fn => { frames.set(++serial, fn); return serial; };
  w.cancelAnimationFrame = id => frames.delete(id);
  w.matchMedia = () => ({matches: !animate});
  w.eval(script);
  const options = {bubbles:true, cancelable:true, composed:true};
  function wheel(node, deltaY, props) {
    return !node.dispatchEvent(new w.WheelEvent('wheel', {...options,deltaY,...props}));
  }
  function pointer(node, type, x, y, button=0, props={}) {
    const e = new w.MouseEvent(type, {...options, clientX:x, clientY:y, button,
      buttons:type === 'pointerup' ? 0 : [1,4,2][button], ...props});
    Object.assign(e, {pointerType:props.pointerType || 'mouse', pointerId:1});
    return !node.dispatchEvent(e);
  }
  function click(type, button=0) {
    return !td.dispatchEvent(new w.MouseEvent(type, {...options, detail:1, button}));
  }
  return {w, el, td, th, wheel, pointer, click, frames};
}

test('short tables use the wheel; long tables retain body scrolling and support headers and Shift in shadow DOM', t => {
  const short = fixture(t);
  assert.equal(short.wheel(short.td, 100), true);
  assert.equal(short.el.scrollLeft, 135);
  const long = fixture(t, {long:true, shadow:true});
  assert.equal(long.wheel(long.td, 100), false);
  assert.equal(long.wheel(long.th, 100), true);
  assert.equal(long.wheel(long.td, 1, {shiftKey:true,deltaMode:1}), true);
  assert.equal(Math.round(long.el.scrollLeft), 184);
});
test('native tilt, zoom, nested text scrolling and a non-overflowing table pass through', t => {
  const {w, td, wheel, el} = fixture(t);
  for (const props of [{deltaX:110},{ctrlKey:true},{metaKey:true}]) assert.equal(wheel(td, 100, props), false);
  const text = td.appendChild(w.document.createElement('textarea'));
  Object.defineProperty(text,'scrollHeight',{value:80});
  assert.equal(wheel(text, 60), false);
  assert.equal(wheel(text, 60,{shiftKey:true}), true);
  el.style.overflowX = 'hidden';
  assert.equal(wheel(td, 10), false);
});
test('wheel motion accumulates; grabbing the native track cancels the pending animation', t => {
  const {td, el, frames, wheel, pointer} = fixture(t,{animate:true});
  wheel(td, 100); wheel(td, 100);
  while (frames.size) {
    const [id,fn] = frames.entries().next().value;
    frames.delete(id); fn();
  }
  assert.equal(el.scrollLeft,270);
  wheel(td,-100);
  pointer(el,'pointerdown',300,50);
  assert.equal(frames.size,0);
  assert.equal(el.scrollLeft,270);
});
test('right click keeps its menu; right and middle dragging pan both axes 1:1', t => {
  for (const button of [2,1]) {
    const {el,td,pointer,click,w} = fixture(t,{long:true});
    assert.equal(pointer(td,'pointerdown',180,70,button),button === 1);
    pointer(td,'pointermove',178,69,button);
    pointer(td,'pointerup',178,69,button);
    assert.equal(click('contextmenu',button),false);
    pointer(td,'pointerdown',180,70,button);
    pointer(td,'pointermove',150,55,button);
    assert.equal(w.QcMousePan.isPanning(),true);
    assert.deepEqual([el.scrollLeft,el.scrollTop],[30,15]);
    pointer(td,'pointerup',150,55,button);
    assert.equal(click(button === 2 ? 'contextmenu' : 'auxclick',button),true);
    assert.equal(w.QcMousePan.isPanning(),false);
    assert.equal(click('contextmenu',button),false);
  }
});
test('left drag cancels row/range selection only after horizontal intent; next click works', t => {
  const {td,el,pointer,click} = fixture(t);
  let canceled = 0;
  el.addEventListener('qc-pan-start', () => canceled++);
  pointer(td,'pointerdown',150,45);
  pointer(td,'pointermove',147,44);
  assert.equal(canceled,0);
  pointer(td,'pointermove',130,42);
  pointer(td,'pointerup',130,42);
  assert.deepEqual([canceled,el.scrollLeft,el.scrollTop],[1,20,0]);
  assert.equal(click('click'),true);
  pointer(td,'pointerdown',150,45);
  pointer(td,'pointerup',150,45);
  assert.equal(click('click'),false);
  pointer(td,'pointerdown',150,40);
  pointer(td,'pointermove',149,55);
  pointer(td,'pointermove',100,60);
  assert.equal(el.scrollLeft,20);
});
test('left modifiers, touch, cell editors and handles keep their own gestures', t => {
  const {w,td,el,pointer} = fixture(t);
  function drag(node, props={}) {
    pointer(node,'pointerdown',155,30,0,props);
    pointer(node,'pointermove',115,31,0,props);
    pointer(node,'pointerup',115,31,0,props);
    assert.equal(el.scrollLeft,0);
  }
  for (const props of [{pointerType:'touch'},{shiftKey:true},{ctrlKey:true},{metaKey:true}]) drag(td,props);
  for (const html of ['<input>','<textarea></textarea>','<select></select>','<button></button>','<a href="#">x</a>',
    '<i class="wb-fill-handle"></i>','<i data-fill-name="remark"></i>','<div contenteditable="true"></div>']) {
    td.innerHTML=html; drag(td.firstChild);
  }
  w.dispatchEvent(new w.Event('blur'));
});
test('Space plus left button pans vertically too; blur and an out-of-window release end the gesture', t => {
  const {w,el,td,pointer}=fixture(t,{long:true});
  td.dispatchEvent(new w.KeyboardEvent('keydown',{code:'Space',bubbles:true,cancelable:true}));
  pointer(td,'pointerdown',150,50);
  pointer(td,'pointermove',140,20);
  assert.deepEqual([el.scrollLeft,el.scrollTop],[10,30]);
  w.dispatchEvent(new w.Event('blur'));
  assert.equal(el.classList.contains('qc-pan-active'),false);
  pointer(td,'pointerdown',150,50);
  pointer(td,'pointermove',140,20);
  assert.equal(el.scrollTop,30);
  pointer(td,'pointerdown',150,50);
  pointer(td,'pointermove',105,50,0,{buttons:0});
  assert.equal(w.QcMousePan.isPanning(),false);
  assert.equal(el.scrollLeft,10);
});
test('activating a pending drag cancels intervening wheel easing; lost capture stops it', t => {
  const {el,td,pointer,wheel,frames}=fixture(t,{animate:true});
  pointer(td,'pointerdown',150,40);
  wheel(td,100);
  assert.equal(frames.size,1);
  pointer(td,'pointermove',140,40);
  assert.equal(el.scrollLeft,10);
  assert.equal(frames.size,0);
  pointer(el,'lostpointercapture',140,40);
  pointer(td,'pointermove',100,40);
  assert.equal(el.scrollLeft,10);
});
test('embedded scrollers and labels beside unrelated tables do not move the outer container', t => {
  const {el,td,w,pointer,wheel}=fixture(t);
  const photos=td.appendChild(w.document.createElement('div'));
  photos.className='qis-photos';photos.style.overflowX='auto';
  Object.defineProperty(photos,'scrollWidth',{value:220});
  assert.equal(wheel(photos,100),false);
  pointer(photos,'pointerdown',150,40,2);
  pointer(photos,'pointermove',90,40,2);
  assert.equal(el.scrollLeft,0);
  el.removeAttribute('id');
  const label=el.appendChild(w.document.createElement('label'));
  assert.equal(wheel(label,100),false);
  assert.equal(wheel(td,100),true);
});
