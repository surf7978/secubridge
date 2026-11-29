import { BASE_POINTS, createBridgeState, moveVertex, resetBridge, stepBridge, nearestVertex, bridgeGeometry } from './bridge-geometry.mjs?v=1';

export function mountBridge(svg, { window: win, document: doc }) {
  const state=createBridgeState(), handles=[...svg.querySelectorAll('[data-vertex]')];
  const small=win.matchMedia('(max-width: 600px)'), reduced=win.matchMedia('(prefers-reduced-motion: reduce)');
  const removers=[];let frame=0,budget=0,drag=null,visible=true,destroyed=false;
  const listen=(target,type,fn)=>{target.addEventListener(type,fn);removers.push(()=>target.removeEventListener(type,fn));};
  const enabled=()=>!destroyed&&!small.matches&&!doc.hidden&&visible;
  function paint() {
    const geometry=bridgeGeometry(state.points);
    for(const [key,path] of Object.entries(geometry)) svg.querySelector(`[data-geometry="${key}"]`).setAttribute('d',path);
    handles.forEach((handle,i)=>{
      handle.setAttribute('transform',`translate(${state.points[i].x} ${state.points[i].y})`);
      handle.classList.toggle('is-active',i===state.active);
      handle.setAttribute('aria-pressed',String(drag?.index===i));
    });
    const dx=state.points[0].x-BASE_POINTS[0].x,dy=state.points[3].y-BASE_POINTS[3].y;
    svg.querySelector('#bridge-spectrum').setAttribute('gradientTransform',`rotate(${(dx+dy)*.32} 210 125)`);
  }
  function cancel() {if(frame)win.cancelAnimationFrame(frame);frame=0;budget=0;}
  function tick() {
    frame=0;if(!enabled())return;
    const moving=stepBridge(state);paint();
    if(moving&&--budget>0)frame=win.requestAnimationFrame(tick);
    else if(moving){stepBridge(state,true);paint();}
  }
  function wake() {
    if(!enabled())return;
    if(reduced.matches){cancel();stepBridge(state,true);paint();return;}
    budget=120;if(!frame)frame=win.requestAnimationFrame(tick);
  }
  function coordinates(event) {
    const matrix=svg.getScreenCTM();if(!matrix)return null;
    const point=svg.createSVGPoint();point.x=event.clientX;point.y=event.clientY;
    return point.matrixTransform(matrix.inverse());
  }
  function release() {
    const previous=drag;drag=null;svg.classList.remove('is-dragging');
    if(previous&&svg.hasPointerCapture(previous.pointerId))svg.releasePointerCapture(previous.pointerId);
    resetBridge(state);paint();wake();
  }
  function mode() {
    cancel();if(drag)release();resetBridge(state,true);
    handles.forEach(handle=>handle.setAttribute('tabindex',small.matches?'-1':'0'));
    svg.setAttribute('aria-hidden',String(small.matches));paint();
  }
  handles.forEach((handle,index)=>{
    listen(handle,'pointerdown',event=>{
      if(!enabled()||event.button!==0||event.isPrimary===false||drag)return;
      const p=coordinates(event);if(!p)return;
      event.preventDefault();handle.focus();
      drag={index,pointerId:event.pointerId,dx:p.x-state.points[index].x,dy:p.y-state.points[index].y};
      state.active=index;svg.setPointerCapture(event.pointerId);svg.classList.add('is-dragging');paint();
    });
    listen(handle,'keydown',event=>{
      if(!enabled())return;
      if(event.key==='Escape'){event.preventDefault();release();return;}
      const direction={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
      if(!direction)return;
      event.preventDefault();const p=state.targets[index],amount=event.shiftKey?12:6;
      moveVertex(state,index,p.x+direction[0]*amount,p.y+direction[1]*amount);wake();
    });
    listen(handle,'blur',()=>{if(!drag){resetBridge(state);wake();}});
  });
  listen(svg,'pointermove',event=>{
    if(!enabled())return;const p=coordinates(event);if(!p)return;
    if(drag){if(event.pointerId===drag.pointerId)moveVertex(state,drag.index,p.x-drag.dx,p.y-drag.dy);}
    else if(event.pointerType!=='touch'){
      const index=nearestVertex(state,p.x,p.y);
      if(index>=0)moveVertex(state,index,p.x,p.y,.22);else resetBridge(state);
    }
    wake();
  });
  listen(svg,'pointerleave',()=>{if(!drag){resetBridge(state);wake();}});
  for(const type of ['pointerup','pointercancel','lostpointercapture']) listen(svg,type,event=>{if(drag?.pointerId===event.pointerId)release();});
  listen(doc,'visibilitychange',()=>{if(doc.hidden){cancel();release();resetBridge(state,true);paint();}});
  listen(small,'change',mode);listen(reduced,'change',()=>{cancel();stepBridge(state,true);paint();});
  function hitAreas() {
    const rect=svg.getBoundingClientRect(),scale=Math.max(.1,Math.min(rect.width/420,rect.height/250));
    handles.forEach(handle=>handle.querySelector('.vertex-hit').setAttribute('r',String(Math.max(17,14/scale))));
  }
  const resize=new win.ResizeObserver(hitAreas);resize.observe(svg);
  const observer=new win.IntersectionObserver(entries=>{
    visible=entries[0]?.isIntersecting??true;
    if(!visible){cancel();release();resetBridge(state,true);paint();}
  });observer.observe(svg);
  mode();hitAreas();
  return {destroy(){destroyed=true;cancel();release();resize.disconnect();observer.disconnect();removers.forEach(fn=>fn());}};
}
if(typeof document!=='undefined'){
  const svg=document.querySelector('#spectrum-bridge');
  if(svg&&!document.querySelector('script[data-spectral-sculpture]'))mountBridge(svg,{window,document});
}
