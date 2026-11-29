
const cv=document.getElementById("c"),ctx=cv.getContext("2d"),hintEl=document.getElementById("hint"),loginEl=document.getElementById("login"),padEl=document.getElementById("pad");
let colorTheme="original";
const TAU=Math.PI*2,cl=(x,a=0,b=1)=>Math.max(a,Math.min(b,x)),rnd=Math.random,wrap=a=>{a=(a+Math.PI)%TAU;if(a<0)a+=TAU;return a-Math.PI},mod=(a,n)=>((a%n)+n)%n,ss=(a,b,x)=>{x=cl((x-a)/(b-a));return x*x*(3-2*x)},lcg=s=>()=>(s=(s*16807)%2147483647)/2147483647;
let W,H,T=0,done=false,scene,last=0,idx=0;const P={x:-999,y:-999,down:false},K={},pad={};
function rs(){const d=Math.min(devicePixelRatio,innerWidth<780?1.15:1.35);W=innerWidth;H=innerHeight;cv.width=W*d;cv.height=H*d;ctx.setTransform(d,0,0,d,0,0);}
addEventListener("resize",rs);rs();
const glow=(x,y,r,c,a)=>{ctx.save();ctx.globalCompositeOperation="lighter";const g=ctx.createRadialGradient(x,y,0,x,y,r);g.addColorStop(0,`rgba(${c},${a})`);g.addColorStop(1,`rgba(${c},0)`);ctx.fillStyle=g;ctx.fillRect(x-r,y-r,2*r,2*r);ctx.restore();};
const glowCache=new Map();
const glowH=(x,y,r,h,a,l=60)=>{if(a<.003||r<.5)return;h=((Math.round(h/10)*10)%360+360)%360;l=Math.round(l/5)*5;const key=h+':'+l;let sprite=glowCache.get(key);if(!sprite){sprite=document.createElement('canvas');sprite.width=sprite.height=128;const sc=sprite.getContext('2d'),g=sc.createRadialGradient(64,64,0,64,64,64);g.addColorStop(0,`hsla(${h},100%,${l}%,1)`);g.addColorStop(1,`hsla(${h},100%,${l}%,0)`);sc.fillStyle=g;sc.fillRect(0,0,128,128);if(glowCache.size>=180)glowCache.delete(glowCache.keys().next().value);glowCache.set(key,sprite);}ctx.save();ctx.globalCompositeOperation='lighter';ctx.globalAlpha=Math.min(1,a);ctx.drawImage(sprite,x-r,y-r,r*2,r*2);ctx.restore();};

const rr=(x,y,w,h,r)=>{ctx.beginPath();ctx.moveTo(x+r,y);ctx.arcTo(x+w,y,x+w,y+h,r);ctx.arcTo(x+w,y+h,x,y+h,r);ctx.arcTo(x,y+h,x,y,r);ctx.arcTo(x,y,x+w,y,r);ctx.closePath();};
const txt=(s,x,y,sz,col,al="center",wt=500)=>{ctx.font=`${wt} ${sz}px "Noto Sans KR",sans-serif`;ctx.textAlign=al;ctx.textBaseline="middle";ctx.fillStyle=col;ctx.fillText(s,x,y);};
const unlock=()=>{if(done)return;done=true;hintEl.style.opacity=0;setTimeout(()=>{document.body.classList.add("auth-phase");loginEl.classList.add("on");loginEl.setAttribute("aria-hidden","false");document.querySelector("#continue").focus();},1800);};
const stars=Array.from({length:110},()=>({x:rnd(),y:rnd(),r:rnd()*1.4+.4,p:rnd()*6}));
function bg(){const g=ctx.createLinearGradient(0,0,0,H);g.addColorStop(0,"#05080f");g.addColorStop(1,"#0b1226");ctx.fillStyle=g;ctx.fillRect(0,0,W,H);
 stars.forEach(s=>{ctx.globalAlpha=.2+.5*Math.abs(Math.sin(T*.8+s.p));ctx.fillStyle="#bcd0ff";ctx.fillRect(s.x*W,s.y*H*.85,s.r,s.r);});ctx.globalAlpha=1;}
function vig(){const v=ctx.createRadialGradient(W/2,H/2,Math.min(W,H)*.35,W/2,H/2,Math.max(W,H)*.75);v.addColorStop(0,"rgba(0,0,0,0)");v.addColorStop(1,"rgba(2,4,10,.7)");ctx.fillStyle=v;ctx.fillRect(0,0,W,H);}



const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)').matches;
function chargeIntensity(c){const stops=[[0,0],[.1,.025],[.3,.13],[.5,.36],[.7,.65],[.9,.9],[1,1]];for(let i=1;i<stops.length;i++){if(c<=stops[i][0]){const a=stops[i-1],b=stops[i],t=ss(a[0],b[0],c);return a[1]+(b[1]-a[1])*t;}}return 1;}
function chargeStage(c){return c<.1?'OPENING THE RECORD':c<.3?'PROJECT CONTEXT':c<.5?'OFFICIAL EVIDENCE':c<.7?'CODE & REASON':c<.9?'RETEST EVIDENCE':'REVIEW HISTORY';}

// Each discharge owns its shape for its lifetime. It does not re-randomize each frame.
let discharges=[],dischargeClock=0,burstWaves=[];
function jaggedPath(ax,ay,bx,by,spread,depth=6){
 if(depth===0)return [[ax,ay],[bx,by]];
 const dx=bx-ax,dy=by-ay,len=Math.hypot(dx,dy)||1;
 const along=.42+rnd()*.16,offset=(rnd()-.5)*spread;
 const mx=ax+dx*along-dy/len*offset,my=ay+dy*along+dx/len*offset;
 const left=jaggedPath(ax,ay,mx,my,spread*.53,depth-1),right=jaggedPath(mx,my,bx,by,spread*.53,depth-1);
 return left.slice(0,-1).concat(right);
}
function strokeFilament(points,width,color,blur){ctx.beginPath();ctx.moveTo(...points[0]);for(let i=1;i<points.length-1;i++){const prev=points[i-1],cur=points[i],next=points[i+1];const inX=cur[0]+(prev[0]-cur[0])*.12,inY=cur[1]+(prev[1]-cur[1])*.12,outX=cur[0]+(next[0]-cur[0])*.12,outY=cur[1]+(next[1]-cur[1])*.12;ctx.lineTo(inX,inY);ctx.quadraticCurveTo(cur[0],cur[1],outX,outY);}ctx.lineTo(...points[points.length-1]);ctx.lineWidth=width;ctx.strokeStyle=color;ctx.shadowColor=color;ctx.shadowBlur=0;ctx.stroke();}
function drawDischarges(cx,cy,R,c,h,dt,on){
 const intensity=chargeIntensity(c),late=ss(.45,1,c),surge=ss(.88,1,c),power=.25+intensity*2.1+surge*1.45;
 dischargeClock-=dt;
 if(dischargeClock<=0){const count=1+(c>.3?1:0)+(c>.5?1:0)+(c>.7?1:0)+(c>.9?2:0);dischargeClock=(.65+rnd()*.35)/(1+intensity*5+surge*2.8);const heading=rnd()*TAU;
 for(let n=0;n<count;n++){const a=heading+(rnd()-.5)*1.1,depth=.65+rnd()*.5,len=R*(.75+rnd()*.8+c*.35)*power;const startR=R*.13;const end=[cx+Math.cos(a)*len,cy+Math.sin(a)*len*.82];const pts=jaggedPath(cx+Math.cos(a)*startR,cy+Math.sin(a)*startR,...end,len*.43,4);const branches=[];
 for(let i=0;i<3;i++){const k=4+(rnd()*9|0),p=pts[k],next=pts[Math.min(k+1,pts.length-1)],direction=Math.atan2(next[1]-p[1],next[0]-p[0]),ba=direction+(rnd()>.5?1:-1)*(.25+rnd()*.7),bl=len*(.15+rnd()*.3);const branch=jaggedPath(p[0],p[1],p[0]+Math.cos(ba)*bl,p[1]+Math.sin(ba)*bl,bl*.38,3);branches.push(branch);if(c>.5&&i===0){const bp=branch[4],ba2=ba+(rnd()-.5)*1.2;branches.push(jaggedPath(bp[0],bp[1],bp[0]+Math.cos(ba2)*bl*.55,bp[1]+Math.sin(ba2)*bl*.55,bl*.13,2));}}
 if(discharges.length>14)discharges.shift();discharges.push({pts,branches,age:0,life:.22+rnd()*.24,depth,h:h+(rnd()-.5)*60});}
 if(c>.3)burstWaves.push({age:0,angle:heading,size:.8+rnd()*.7});
 }
 ctx.save();ctx.globalCompositeOperation='lighter';ctx.lineCap='round';ctx.lineJoin='round';
 discharges=discharges.filter(b=>b.age<b.life);
 for(const b of discharges){b.age+=dt;const t=b.age/b.life;const envelope=Math.min(1,t/.045)*Math.exp(-t*3.1)*(1+.28*Math.sin(t*55))*on*(.12+intensity*1.1+surge*.35)*b.depth;
 const tint=`hsla(${b.h},80%,68%,${envelope*.2})`,mid=`hsla(${b.h},85%,80%,${envelope*.8})`,hot=`rgba(231,245,255,${Math.min(1,envelope)})`;
 strokeFilament(b.pts,(4+intensity*19+surge*10)*b.depth,tint,24);
 strokeFilament(b.pts,(.8+intensity*4+surge*1.2)*b.depth,mid,8);
 strokeFilament(b.pts,(.8+c*.45)*b.depth,hot,2);
 for(const branch of b.branches)strokeFilament(branch,(.65+c*.55)*b.depth,`hsla(${b.h+15},80%,85%,${envelope*.75})`,5);
 const end=b.pts[b.pts.length-1];glowH(end[0],end[1],15+b.depth*8,b.h,envelope*.24);
 }
 burstWaves=burstWaves.filter(w=>w.age<.8);for(const w of burstWaves){w.age+=dt;const q=w.age/.8,radius=R*(.25+q*(1.3+c))*power,alpha=Math.pow(1-q,2)*c*.2;ctx.save();ctx.translate(cx,cy);ctx.rotate(w.angle);ctx.scale(1,.35+q*.25);ctx.lineWidth=1+2*(1-q);ctx.strokeStyle=`hsla(${h+q*55},90%,80%,${alpha})`;ctx.shadowColor=`hsl(${h},90%,65%)`;ctx.shadowBlur=0;ctx.beginPath();ctx.arc(0,0,radius,0,TAU);ctx.stroke();ctx.restore();}
 ctx.restore();
}
function drawAtmosphere(cx,cy,R,c,h){
 const late=ss(.5,1,c),surge=ss(.82,1,c);
 ctx.save();ctx.globalCompositeOperation='lighter';
 for(let i=0;i<8;i++){const phase=T*(.06+i*.002)+i*2.399,rad=R*(.45+(i%5)*.22)*(1+late*.35+surge*.3),x=cx+Math.cos(phase)*rad,y=cy+Math.sin(phase)*rad*.58;
 ctx.save();ctx.translate(x,y);ctx.rotate(phase*.3);ctx.scale(1.8,.6);glowH(0,0,R*(.35+c*.3+late*.15+surge*.15),h+(i%3-1)*28,(.012+c*.022+surge*.012)*(1+(i%3)*.15),48);ctx.restore();}
 // Sparse perspective filaments orbit around the core; only small lit arcs are visible.
 for(let i=0;i<5;i++){const rotation=i*.66+.2,tilt=.2+i*.035;ctx.save();ctx.translate(cx,cy);ctx.rotate(rotation);const radius=R*(.72+i*.13);const sweep=T*(i%2?-.1:.12)+i;ctx.lineWidth=.6+i*.07;ctx.strokeStyle=`hsla(${h+i*15},75%,78%,${.055+c*.07})`;ctx.shadowColor=`hsl(${h+i*15},90%,68%)`;ctx.shadowBlur=0;ctx.beginPath();ctx.ellipse(0,0,radius,radius*tilt,0,sweep,sweep+1.45);ctx.stroke();ctx.restore();}
 ctx.restore();
}


const warpSeeds=Array.from({length:140},(_,i)=>({a:i*2.399,r:.3+lcg(i+87)()*.7,z:lcg(i+121)(),width:.5+lcg(i+49)()*1.2}));
function drawOverdrive(cx,cy,R,c,h,on){
 const pull=ss(.55,.92,c)*on,critical=ss(.85,1,c)*on;if(pull<.001)return;
 ctx.save();ctx.globalCompositeOperation='lighter';ctx.lineCap='round';
 // Perspective star trails accelerate into the core, rather than flashing the whole screen.
 for(let i=0;i<warpSeeds.length;i++){const p=warpSeeds[i],phase=(p.z+T*(.12+pull*.34))%1,depth=Math.pow(phase,1.8),radius=R*(.3+depth*4.7),angle=p.a+T*.025;const tail=radius+R*(.03+critical*.38)*depth;const yScale=.78;ctx.strokeStyle=`hsla(${h+(i%5)*20},90%,80%,${Math.min(.65,pull*depth*.55)})`;ctx.lineWidth=p.width*(.4+depth);ctx.beginPath();ctx.moveTo(cx+Math.cos(angle)*radius,cy+Math.sin(angle)*radius*yScale);ctx.lineTo(cx+Math.cos(angle+.004*pull)*tail,cy+Math.sin(angle+.004*pull)*tail*yScale);ctx.stroke();}
 // Broad magnetic ribbons turn around a bright equatorial plane.
 for(let i=0;i<5;i++){const angle=T*(i%2?-.07:.09)+i*.43,radius=R*(1.05+i*.16+critical*.3);ctx.save();ctx.translate(cx,cy);ctx.rotate(angle);for(const [width,alpha] of [[18,.018],[5,.07],[1.1,.2]]){ctx.lineWidth=width*(1+critical);ctx.strokeStyle=`hsla(${h+i*23},100%,76%,${alpha*pull})`;ctx.shadowColor=`hsl(${h+i*23},100%,65%)`;ctx.shadowBlur=0;ctx.beginPath();ctx.ellipse(0,0,radius,radius*(.09+i*.018),0,T*.13+i,T*.13+i+Math.PI*1.45);ctx.stroke();}ctx.restore();}
 // Anamorphic flare is a continuous expanding light, not a repeated strobe.
 if(critical>0){ctx.save();ctx.translate(cx,cy);ctx.scale(5+critical*4,.11);glowH(0,0,R*(.8+critical*.6),h+30,critical*.5,82);ctx.restore();for(const side of [-1,1]){const g=ctx.createLinearGradient(cx,cy,cx+side*W*.65,cy);g.addColorStop(0,`rgba(225,245,255,${critical*.65})`);g.addColorStop(.35,`hsla(${h+side*30},100%,75%,${critical*.25})`);g.addColorStop(1,'rgba(180,225,255,0)');ctx.fillStyle=g;ctx.fillRect(Math.min(cx,cx+side*W*.65),cy-1.5,W*.65,3);}}
 ctx.restore();
}
/* ===== 05 Core sync ===== */
const HD={name:"코어",hint:"중앙을 꾹 눌러 근거와 조치 기록을 연결하세요",
 reset(){Object.assign(this,{c:0,fin:0,o:0,on:0});this.pt=Array.from({length:90},()=>({a:rnd()*TAU,r:.5+rnd()*1.6,s:.4+rnd()*1.2,h:rnd()}));},
 tp(){const R=Math.min(W,H)*.2,a=T*1.0+Math.sin(T*.7)*1.2,r=R*(1.55+.15*Math.sin(T*1.3));return[W/2+Math.cos(a)*r*1.15,H*.5+Math.sin(a)*r*.8];},
 draw(dt){const cx=W*(W>740?.61:.5),cy=H*.5,R=Math.min(W*(W>740?.78:1),H)*.235,[tx,ty]=this.tp();
  const on=!this.fin&&((P.down&&Math.hypot(P.x-cx,P.y-cy)<R*.8)||K.Space);this.on+=((on?1:0)-this.on)*Math.min(1,dt*8);
  if(!this.fin){this.c=cl(this.c+(on?.24:-.12)*dt,0,1);if(this.c>=1){this.fin=1;unlock();}}else this.o=Math.min(1,this.o+dt*.7);
  const c=this.c,o=this.o,h=colorTheme==="aurora"?155+c*105:colorTheme==="ember"?320+c*85:205+c*155,hi=h+40;ctx.save();const focus=chargeIntensity(c),shake=reducedMotion||this.fin?0:Math.pow(focus,1.8)*13*this.on;ctx.translate(Math.sin(T*23)*shake*.6+Math.sin(T*37.1)*shake*.24,Math.sin(T*19.3+1.2)*shake*.45+Math.sin(T*31.7)*shake*.18);const zoom=1+Math.pow(focus,1.6)*.28*this.on;ctx.translate(cx,cy);ctx.scale(zoom,zoom);ctx.translate(-cx,-cy);
  glowH(cx,cy,R*(1.1+chargeIntensity(c)*2.5+ss(.85,1,c)*1.2+o*6),h,.1+chargeIntensity(c)*.45+ss(.85,1,c)*.12+o*.5);
  drawAtmosphere(cx,cy,R,c,h);
  drawOverdrive(cx,cy,R,c,h,this.on);
  if(this.on>.1&&c>.7){const surge=ss(.7,1,c);glowH(cx,cy,R*(2.3+surge*1.3),h,surge*.2*this.on);}
  this.pt.forEach(p=>{p.a+=dt*p.s*(1+c*4);const r=R*p.r*(1.85-c*.9)*(1+o*3);glowH(cx+Math.cos(p.a)*r,cy+Math.sin(p.a)*r*.8,3+p.r*2+chargeIntensity(c)*10,h+p.h*90,(.13+chargeIntensity(c)*.6)*(1-o));});
  ctx.lineCap="round";[.95,1.2,1.45].forEach((f,i)=>{const r=R*f*(1+o*2);ctx.lineWidth=3.5+c*1.2;ctx.strokeStyle=`hsla(${h+i*35},95%,60%,${.18*(1-o)})`;ctx.beginPath();ctx.arc(cx,cy,r,0,TAU);ctx.stroke();ctx.strokeStyle=`hsla(${h+i*35},95%,65%,${.95*(1-o)})`;ctx.beginPath();ctx.arc(cx,cy,r,-Math.PI/2+T*(i%2?-.4:.4),-Math.PI/2+T*(i%2?-.4:.4)+TAU*cl(c*1.2-i*.1));ctx.stroke();});
  if(false){ctx.strokeStyle=`hsla(${hi},100%,75%,${this.on})`;ctx.lineWidth=2.5;ctx.shadowColor=`hsl(${hi},100%,70%)`;ctx.shadowBlur=0;ctx.beginPath();ctx.moveTo(cx,cy);for(let k=1;k<=7;k++){const f=k/7;ctx.lineTo(cx+(tx-cx)*f+(k<7?(rnd()-.5)*30:0),cy+(ty-cy)*f+(k<7?(rnd()-.5)*30:0));}ctx.stroke();ctx.shadowBlur=0;}
  const g=ctx.createRadialGradient(cx,cy,0,cx,cy,R*(.38+c*.16+ss(.6,1,c)*.15));g.addColorStop(0,"#fff");g.addColorStop(.45,`hsl(${h},100%,70%)`);g.addColorStop(1,`hsla(${h},100%,55%,0)`);ctx.fillStyle=g;ctx.beginPath();ctx.arc(cx,cy,R*(.42+c*.16+ss(.6,1,c)*.15),0,TAU);ctx.fill();
  if(false){glowH(tx,ty,60,hi,.5+.3*Math.sin(T*8));ctx.strokeStyle=`hsla(${hi},100%,75%,.9)`;ctx.lineWidth=2;ctx.beginPath();ctx.arc(tx,ty,22+3*Math.sin(T*8),0,TAU);ctx.stroke();ctx.beginPath();ctx.arc(tx,ty,6,0,TAU);ctx.fillStyle="#fff";ctx.fill();}
  if(this.on>.05&&!this.fin){drawDischarges(cx,cy,R,c,h,dt,this.on);}
  if(!this.fin){ctx.strokeStyle=`hsla(${hi},90%,83%,${.2+this.on*.6})`;ctx.lineWidth=1.2;ctx.beginPath();ctx.arc(cx,cy,R*.78,0,TAU);ctx.stroke();txt(this.on>.2?chargeStage(c):"HOLD TO LINK RECORDS",cx,Math.min(H-140,cy+R*1.62),10,`rgba(205,225,255,${.4+this.on*.4})`);}

  if(o>0)for(let i=0;i<10;i++){ctx.strokeStyle=`hsla(${i*60},95%,65%,${(1-o)*.9})`;ctx.lineWidth=4;ctx.beginPath();ctx.arc(cx,cy,R*(.6+o*(3+i*.5)),0,TAU);ctx.stroke();}
  txt(`${Math.floor(c*100)}%`,cx,Math.min(H-110,cy+R*1.8),20,"rgba(200,215,250,.8)");ctx.restore();}};

/* wiring */
const scenes=[HD],bar=document.getElementById("bar");
function pick(i){idx=i;scene=scenes[i];done=false;document.body.classList.remove("auth-phase");loginEl.classList.remove("on");loginEl.setAttribute("aria-hidden","true");document.getElementById("auth-note").hidden=true;scene.reset();discharges=[];burstWaves=[];dischargeClock=0;hintEl.textContent=scene.hint;hintEl.style.opacity=.85;padEl.style.display="none";[...bar.children].forEach((b,j)=>b.classList.toggle("on",j===i));}
scenes.forEach((s,i)=>{const b=document.createElement("button");b.textContent=`0${i+1} ${s.name}`;b.onclick=()=>pick(i);bar.appendChild(b);});
document.getElementById("relock").onclick=()=>pick(idx);
cv.addEventListener("pointerdown",e=>{P.x=e.clientX;P.y=e.clientY;P.down=true;scene.down&&scene.down();});
cv.addEventListener("pointermove",e=>{P.x=e.clientX;P.y=e.clientY;scene.move&&scene.move();});
addEventListener("pointerup",()=>{P.down=false;scene.up&&scene.up();});
addEventListener("keydown",e=>{if(e.target.tagName==="INPUT")return;K[e.code]=true;if(["Space","ArrowUp","ArrowDown","ArrowLeft","ArrowRight"].includes(e.code))e.preventDefault();scene.key&&scene.key(e.code);});
addEventListener("keyup",e=>{K[e.code]=false;});
addEventListener("wheel",e=>{scene.wheel&&scene.wheel(e.deltaY);},{passive:true});
padEl.querySelectorAll("button").forEach(b=>{const k=b.dataset.k;b.addEventListener("pointerdown",e=>{e.preventDefault();pad[k]=true;});["pointerup","pointerleave","pointercancel"].forEach(ev=>b.addEventListener(ev,()=>{pad[k]=false;}));});
let previousRecordStage=-1;const recordNodes=[...document.querySelectorAll("[data-step]")];
function loop(now){if(done&&scene.o>=1){last=now;requestAnimationFrame(loop);return;}const dt=Math.min(.05,(now-last)/1000||0);last=now;T+=dt;bg();scene.draw(dt);const stage=[.1,.3,.5,.7,.9].filter(n=>scene.c>=n).length;if(stage!==previousRecordStage){recordNodes.forEach(el=>el.classList.toggle('active',Number(el.dataset.step)<stage));previousRecordStage=stage;}vig();if(!done&&scene.on>.05){const f=chargeIntensity(scene.c)*scene.on;const focusGradient=ctx.createRadialGradient(W*(W>740?.61:.5),H*.5,Math.min(W,H)*(.34-f*.08),W*(W>740?.61:.5),H*.5,Math.max(W,H)*.7);focusGradient.addColorStop(0,'rgba(0,0,0,0)');focusGradient.addColorStop(1,`rgba(1,3,9,${f*.85})`);ctx.fillStyle=focusGradient;ctx.fillRect(0,0,W,H);}if(done){const white=ss(.08,.78,scene.o||0);ctx.fillStyle=`rgba(245,250,255,${white})`;ctx.fillRect(0,0,W,H);}requestAnimationFrame(loop);}
pick(0);requestAnimationFrame(loop);

document.getElementById('continue').onclick=()=>document.getElementById('auth-note').hidden=false;document.getElementById('skip').onclick=()=>{HD.c=1;HD.fin=1;unlock();};document.querySelectorAll('[data-color]').forEach(button=>button.onclick=()=>{colorTheme=button.dataset.color;document.querySelectorAll('[data-color]').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));});cv.addEventListener('pointerdown',e=>cv.setPointerCapture(e.pointerId));cv.addEventListener('pointercancel',()=>{P.down=false;});addEventListener('blur',()=>{P.down=false;for(const k of Object.keys(K))K[k]=false;});
