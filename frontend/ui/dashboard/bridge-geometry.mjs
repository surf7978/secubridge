export const BASE_POINTS = Object.freeze([
  [52, 86], [197, 49], [370, 80], [225, 117],
  [52, 172], [197, 135], [370, 152], [225, 207],
].map(([x, y]) => Object.freeze({ x, y })));
const EDGES = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const mix = (a, b, t) => ({ x: a.x+(b.x-a.x)*t, y: a.y+(b.y-a.y)*t });
const xy = p => `${p.x.toFixed(2)} ${p.y.toFixed(2)}`;

export function createBridgeState() {
  return { points: BASE_POINTS.map(p=>({...p})), targets: BASE_POINTS.map(p=>({...p})),
    velocity: BASE_POINTS.map(()=>({x:0,y:0})), active:-1 };
}
export function resetBridge(state, instant = false) {
  state.active=-1;
  state.targets=BASE_POINTS.map(p=>({...p}));
  if (instant) { state.points=BASE_POINTS.map(p=>({...p})); state.velocity=BASE_POINTS.map(()=>({x:0,y:0})); }
}
export function moveVertex(state, index, x, y, strength = 1) {
  if (!BASE_POINTS[index] || !Number.isFinite(x) || !Number.isFinite(y)) return;
  const anchor=BASE_POINTS[index];
  const dx=clamp(x-anchor.x,-50,50)*clamp(strength,0,1), dy=clamp(y-anchor.y,-38,38)*clamp(strength,0,1);
  state.active=index;
  state.targets=BASE_POINTS.map((p,i)=>{
    const adjacent=EDGES.some(([a,b])=>(a===i&&b===index)||(b===i&&a===index));
    const influence=i===index ? 1 : adjacent ? .19 : .065;
    return {x:clamp(p.x+dx*influence,24,396),y:clamp(p.y+dy*influence,24,220)};
  });
}
export function stepBridge(state, instant = false) {
  let energy=0;
  state.points.forEach((p,i)=>{
    const t=state.targets[i],v=state.velocity[i];
    if(instant){p.x=t.x;p.y=t.y;v.x=v.y=0;return;}
    v.x=(v.x+(t.x-p.x)*.13)*.72;v.y=(v.y+(t.y-p.y)*.13)*.72;
    p.x=clamp(p.x+v.x,24,396);p.y=clamp(p.y+v.y,24,220);
    energy=Math.max(energy,Math.abs(t.x-p.x),Math.abs(t.y-p.y),Math.abs(v.x),Math.abs(v.y));
  });
  if(energy<.035){state.points=state.targets.map(p=>({...p}));state.velocity.forEach(v=>{v.x=v.y=0;});return false;}
  return true;
}
export function nearestVertex(state, x, y, radius=65) {
  let nearest=-1,distance=radius;
  state.points.forEach((p,i)=>{const d=Math.hypot(p.x-x,p.y-y);if(d<distance){distance=d;nearest=i;}});
  return nearest;
}
export function bridgeGeometry(points) {
  const [a,b,c,d,e,f,g,h]=points;
  const bend=clamp((a.y-BASE_POINTS[0].y)-(d.y-BASE_POINTS[3].y),-45,45)*.32;
  const front=mix(a,d,.5),rear=mix(b,c,.5);front.y+=84+bend;rear.y+=77-bend*.5;
  const curve=(p,q,r,t)=>({x:(1-t)**2*p.x+2*(1-t)*t*q.x+t*t*r.x,y:(1-t)**2*p.y+2*(1-t)*t*q.y+t*t*r.y});
  const struts=[],ribbons=[];
  for(let i=1;i<12;i++){
    const t=i/12;
    struts.push(`M${xy(curve(a,front,d,t))}L${xy(mix(e,h,t))} M${xy(curve(b,rear,c,t))}L${xy(mix(f,g,t))}`);
  }
  for(let i=1;i<5;i++){
    const t=i/5;ribbons.push(`M${xy(mix(a,b,t))}Q${xy(mix(front,rear,t))} ${xy(mix(d,c,t))}`);
  }
  return {
    edges:EDGES.map(([i,j])=>`M${xy(points[i])}L${xy(points[j])}`).join(' '),
    front:`M${xy(a)}Q${xy(front)} ${xy(d)}`,rear:`M${xy(b)}Q${xy(rear)} ${xy(c)}`,
    struts:struts.join(' '),ribbons:ribbons.join(' '),
    frontFill:`M${xy(a)}Q${xy(front)} ${xy(d)}L${xy(h)}L${xy(e)}Z`,
    rearFill:`M${xy(b)}Q${xy(rear)} ${xy(c)}L${xy(g)}L${xy(f)}Z`,
  };
}
