import { test } from 'node:test';
import assert from 'node:assert/strict';
import { BASE_POINTS, createBridgeState, moveVertex, resetBridge, stepBridge, bridgeGeometry } from '../frontend/ui/dashboard/bridge-geometry.mjs';
import { mountBridge } from '../frontend/ui/dashboard/bridge-interaction.mjs';

test('dragging deforms the connected surface while all coordinates stay bounded', () => {
  for (let index=0;index<8;index++) {
    const state=createBridgeState(),before=bridgeGeometry(state.points);
    moveVertex(state,index,10000,-10000);
    for(let frame=0;frame<120;frame++)stepBridge(state);
    assert.notEqual(bridgeGeometry(state.points).edges,before.edges);
    assert.notEqual(bridgeGeometry(state.points).struts,before.struts);
    assert.ok(state.points.every(p=>p.x>=24&&p.x<=396&&p.y>=24&&p.y<=220));
    resetBridge(state);let settled=false;
    for(let frame=0;frame<120;frame++)if(!stepBridge(state)){settled=true;break;}
    assert.equal(settled,true);assert.deepEqual(state.points,BASE_POINTS);
  }
});
test('invalid coordinates are ignored and reduced motion snaps to the target', () => {
  const state=createBridgeState();moveVertex(state,0,Infinity,NaN);
  assert.deepEqual(state.targets,BASE_POINTS);
  moveVertex(state,0,80,70);stepBridge(state,true);
  assert.deepEqual(state.points,state.targets);
  const data=bridgeGeometry(state.points);
  assert.ok(Object.values(data).every(path=>!path.includes('NaN')&&!path.includes('Infinity')));
});

class Node {
  constructor(){this.attributes={};this.events={};this.classes=new Set();this.classList={add:x=>this.classes.add(x),remove:x=>this.classes.delete(x),toggle:(x,on)=>on?this.classes.add(x):this.classes.delete(x)};}
  setAttribute(key,value){this.attributes[key]=value;}
  addEventListener(type,fn){(this.events[type]??=new Set()).add(fn);}
  removeEventListener(type,fn){this.events[type]?.delete(fn);}
  emit(type,event={}){for(const fn of [...(this.events[type]??[])])fn(event);}
  focus(){}
}
function fixture({small=false,reduced=false}={}) {
  const doc=new Node();doc.hidden=false;
  const svg=new Node(),handles=Array.from({length:8},()=>new Node()),paths={};
  for(const handle of handles){handle.hit=new Node();handle.querySelector=()=>handle.hit;}
  svg.querySelectorAll=()=>handles;
  svg.querySelector=selector=>paths[selector]??=new Node();
  svg.getBoundingClientRect=()=>({width:420,height:250});
  svg.getScreenCTM=()=>({inverse:()=>({})});
  svg.createSVGPoint=()=>({x:0,y:0,matrixTransform(){return {x:this.x,y:this.y};}});
  const captures=new Set();svg.setPointerCapture=id=>captures.add(id);svg.hasPointerCapture=id=>captures.has(id);
  svg.releasePointerCapture=id=>{captures.delete(id);svg.emit('lostpointercapture',{pointerId:id});};
  const smallQuery=new Node(),reduceQuery=new Node();smallQuery.matches=small;reduceQuery.matches=reduced;
  let next=0;const frames=new Map(),observers=[];
  class Observer {constructor(fn){this.callback=fn;observers.push(this);}observe(){}disconnect(){this.disconnected=true;}}
  const win={matchMedia:q=>q.includes('600')?smallQuery:reduceQuery,
    requestAnimationFrame:fn=>{frames.set(++next,fn);return next;},cancelAnimationFrame:id=>frames.delete(id),ResizeObserver:Observer,IntersectionObserver:Observer};
  const control=mountBridge(svg,{window:win,document:doc});
  function pump(){let count=0;while(frames.size){assert.ok(++count<=121,'animation must be bounded');const [id,fn]=frames.entries().next().value;frames.delete(id);fn();}return count;}
  const pointer=(x,y,id=1)=>({clientX:x,clientY:y,pointerId:id,button:0,isPrimary:true,pointerType:'mouse',preventDefault(){}});
  const edge=()=>paths['[data-geometry="edges"]'].attributes.d;
  return {svg,doc,handles,frames,control,pump,pointer,edge,captures,smallQuery,reduceQuery,observers};
}
test('hover moves the graph and stops after settling, then restores on leave', () => {
  const f=fixture(),initial=f.edge();assert.equal(f.frames.size,0);
  f.svg.emit('pointermove',f.pointer(65,75));f.pump();assert.notEqual(f.edge(),initial);
  assert.equal(f.frames.size,0);f.svg.emit('pointerleave');f.pump();assert.equal(f.edge(),initial);
  f.control.destroy();
});
test('pointer capture keeps drag active and releasing outside restores the graph', () => {
  const f=fixture(),initial=f.edge();f.handles[0].emit('pointerdown',f.pointer(52,86));
  assert.equal(f.captures.has(1),true);
  f.svg.emit('pointermove',f.pointer(93,48));f.pump();assert.notEqual(f.edge(),initial);
  f.svg.emit('pointerleave');assert.equal(f.captures.has(1),true);
  f.svg.emit('pointerup',f.pointer(93,48));f.pump();assert.equal(f.edge(),initial);assert.equal(f.captures.size,0);
  f.control.destroy();
});
test('pointer cancellation and keyboard reset restore the baseline', () => {
  const f=fixture(),initial=f.edge();f.handles[3].emit('pointerdown',f.pointer(225,117));
  f.svg.emit('pointermove',f.pointer(250,140));f.pump();f.svg.emit('pointercancel',f.pointer(250,140));f.pump();assert.equal(f.edge(),initial);
  f.handles[0].emit('keydown',{key:'ArrowRight',preventDefault(){}});f.pump();assert.notEqual(f.edge(),initial);
  f.handles[0].emit('keydown',{key:'Escape',preventDefault(){}});f.pump();assert.equal(f.edge(),initial);
  f.control.destroy();
});
test('reduced motion updates immediately without scheduling an animation', () => {
  const f=fixture({reduced:true}),initial=f.edge();f.svg.emit('pointermove',f.pointer(65,75));
  assert.notEqual(f.edge(),initial);assert.equal(f.frames.size,0);f.svg.emit('pointerleave');assert.equal(f.edge(),initial);
  f.control.destroy();
});
test('mobile disables interaction and hidden content cancels pending frames', () => {
  const f=fixture({small:true}),initial=f.edge();assert.equal(f.svg.attributes['aria-hidden'],'true');
  assert.ok(f.handles.every(h=>h.attributes.tabindex==='-1'));
  f.svg.emit('pointermove',f.pointer(65,75));assert.equal(f.frames.size,0);
  f.smallQuery.matches=false;f.smallQuery.emit('change');
  f.svg.emit('pointermove',f.pointer(65,75));assert.equal(f.frames.size,1);
  f.doc.hidden=true;f.doc.emit('visibilitychange');assert.equal(f.frames.size,0);assert.equal(f.edge(),initial);
  f.control.destroy();assert.ok(f.observers.every(o=>o.disconnected));
});
