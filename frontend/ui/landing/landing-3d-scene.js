
const ICON="/demo/assets/secubridge-logo.png";
const RM=matchMedia("(prefers-reduced-motion:reduce)").matches, TS=RM?.25:1;
const clamp=(x,a=0,b=1)=>Math.min(b,Math.max(a,x)), ss=(a,b,x)=>{x=clamp((x-a)/(b-a));return x*x*(3-2*x)};
const cv=document.getElementById("c");
const R=new THREE.WebGLRenderer({canvas:cv,antialias:true});
R.setPixelRatio(Math.min(devicePixelRatio,innerWidth<700?1.25:1.75)); R.setClearColor(0x04070d);
const scene=new THREE.Scene(), cam=new THREE.PerspectiveCamera(45,1,.1,60); cam.position.z=6;
const uCol=new THREE.Color(.18,.55,1), uM=new THREE.Vector2(0,0), U={uT:{value:0},uM:{value:uM},uCol:{value:uCol}};

/* Keep the supplied logo pixels intact. Rotation and the separate halo add depth. */
const tex=new THREE.TextureLoader().load(ICON,()=>document.documentElement.classList.add('ready'),undefined,()=>document.documentElement.classList.add('ready'));
tex.minFilter=THREE.LinearMipmapLinearFilter;tex.magFilter=THREE.LinearFilter;tex.generateMipmaps=true;
const LW=3.4, LH=LW*1024/1536, logo=new THREE.Group(); scene.add(logo);
const vs=`varying vec2 vUv;varying vec3 vW;void main(){vUv=uv;vec4 w=modelMatrix*vec4(position,1.);vW=w.xyz;gl_Position=projectionMatrix*viewMatrix*w;}`;
const fs=`uniform sampler2D uTex;uniform vec2 uM;uniform float uA;varying vec2 vUv;varying vec3 vW;
void main(){vec4 c=texture2D(uTex,vUv);float f=exp(-distance(vW.xy,uM)*distance(vW.xy,uM)*1.5);gl_FragColor=vec4(c.rgb*(1.+f*.06),c.a*uA);}`;
const logoMaterial=new THREE.ShaderMaterial({vertexShader:vs,fragmentShader:fs,transparent:true,depthWrite:false,side:THREE.DoubleSide,uniforms:{uTex:{value:tex},uA:{value:0},uM:U.uM}});
const logoMesh=new THREE.Mesh(new THREE.PlaneGeometry(LW,LH),logoMaterial);logoMesh.userData.o=1;logo.add(logoMesh);
const layers=[logoMaterial];

/* soft halo behind logo */
const hc=document.createElement("canvas"); hc.width=hc.height=128; const hg=hc.getContext("2d");
const gr=hg.createRadialGradient(64,64,0,64,64,64); gr.addColorStop(0,"rgba(255,255,255,.9)"); gr.addColorStop(.4,"rgba(255,255,255,.2)"); gr.addColorStop(1,"rgba(255,255,255,0)");
hg.fillStyle=gr; hg.fillRect(0,0,128,128);
const halo=new THREE.Sprite(new THREE.SpriteMaterial({map:new THREE.CanvasTexture(hc),color:uCol,blending:THREE.AdditiveBlending,transparent:true,depthWrite:false,opacity:0}));
halo.scale.set(7,5,1); halo.position.z=-.5; scene.add(halo);
const core=new THREE.Sprite(new THREE.SpriteMaterial({map:halo.material.map,color:0xbde9ff,blending:THREE.AdditiveBlending,transparent:true,depthWrite:false,opacity:0}));
core.position.set(0,0,.2);core.scale.set(1,1,1);scene.add(core);

/* panels: plain rectangles on a ring (placeholders for intro content) */
const panelPalette=[0x3d86ff,0x20d6ce,0xa77bfa,0xffa45d,0x75e2a0];
const PU2={uT:U.uT,uGl:{value:0},uMn:{value:new THREE.Vector2()},uMs:{value:new THREE.Vector2()},uRes:{value:new THREE.Vector2(1,1)},uAsp:{value:1}};
const pvs=`uniform vec2 uMn;uniform float uAsp,uAct;varying vec2 vUv;
void main(){vUv=uv;vec4 cp=projectionMatrix*modelViewMatrix*vec4(position,1.);vec2 nd=cp.xy/cp.w;
float dd=distance(nd*vec2(uAsp,1.),uMn*vec2(uAsp,1.));vec3 p=position+vec3(0.,0.,exp(-dd*dd*9.)*.12*(.25+uAct*.5));
gl_Position=projectionMatrix*modelViewMatrix*vec4(p,1.);}`;
const pfs=`uniform vec2 uRes,uMs;uniform vec3 uCol;uniform float uT,uAct,uA,uGl,uStyle;varying vec2 vUv;
float h(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float nz(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h(i),h(i+vec2(1.,0.)),f.x),mix(h(i+vec2(0.,1.)),h(i+vec2(1.,1.)),f.x),f.y);}
void main(){float d=distance(gl_FragCoord.xy,uMs)/uRes.y;float f=exp(-d*d*9.);vec2 q=vUv*vec2(4.4,2.6);
float n=nz(q*2.2+uT*.12+f*1.5)*.6+nz(q*5.-uT*.1)*.4;
float sweep=sin(vUv.x*19.+vUv.y*(4.+uStyle*3.)+uT*(.24+uStyle*.035));
float trace=pow(max(0.,sweep),12.)*(.02+uStyle*.008);
vec3 col=mix(vec3(.02,.05,.1),uCol*.20+vec3(.015,.025,.045),vUv.y*.72+.18)+uCol*(n*.18*(.4+uAct)+trace);
vec2 e=min(vUv,1.-vUv)*vec2(4.4,2.6);float edge=1.-smoothstep(0.,.03,min(e.x,e.y));
col+=uCol*edge*(.5+uAct*.8+f*.35)+uCol*f*(.1+n*.16);
float band=step(.55,h(vec2(floor(vUv.y*28.),floor(uT*12.))))*uGl;col.r+=band*.35;col.b+=band*.2;
gl_FragColor=vec4(col,(.55+uAct*.2+edge*.4+f*.2)*uA);}`;
const panels=[0,1,2,3,4].map(i=>{const m=new THREE.ShaderMaterial({vertexShader:pvs,fragmentShader:pfs,transparent:true,depthWrite:false,side:THREE.DoubleSide,uniforms:{...PU2,uCol:{value:new THREE.Color(panelPalette[i])},uStyle:{value:i},uAct:{value:0},uA:{value:0}}});
 const mesh=new THREE.Mesh(new THREE.PlaneGeometry(4.4,2.6,40,24),m);mesh.userData.a=Math.PI+i*Math.PI*2/5;mesh.visible=false;scene.add(mesh);return mesh;});
/* connection lines: center spokes + ring edges */
const lg=new THREE.BufferGeometry();lg.setAttribute("position",new THREE.BufferAttribute(new Float32Array(60),3));
const lines=new THREE.LineSegments(lg,new THREE.LineBasicMaterial({transparent:true,opacity:0,blending:THREE.AdditiveBlending,depthWrite:false}));lines.frustumCulled=false;scene.add(lines);

/* particles */
const N=innerWidth<700?420:1200, pos=new Float32Array(N*3), rr=new Float32Array(N);
for(let i=0;i<N;i++){const an=Math.random()*6.283,rd=1.5+Math.random()*8.5;pos[i*3]=Math.sin(an)*rd;pos[i*3+1]=(Math.random()-.5)*10;pos[i*3+2]=Math.cos(an)*rd;rr[i]=Math.random();}
const pg=new THREE.BufferGeometry(); pg.setAttribute("position",new THREE.BufferAttribute(pos,3)); pg.setAttribute("aR",new THREE.BufferAttribute(rr,1));
const PU={uT:U.uT,uM:U.uM,uCol:U.uCol,uP:{value:0},uC:{value:0},uPR:{value:R.getPixelRatio()}};
const pm=new THREE.ShaderMaterial({uniforms:PU,transparent:true,depthWrite:false,blending:THREE.AdditiveBlending,
 vertexShader:`attribute float aR;uniform float uT,uP,uPR,uC;uniform vec2 uM;varying float vL;varying float vR;
 void main(){vec3 p=position;p.x+=sin(uT*.2+aR*30.)*.3;p.y=mod(p.y+5.+uP*3.+cos(uT*.17+aR*20.)*.3,10.)-5.;
 vec2 dv=p.xy-uM;float d=length(dv);float f=exp(-d*d*1.4);p.xy+=normalize(dv+1e-4)*f*.16;vL=f;vR=aR;
 p*=1.-uC;vec4 mv=modelViewMatrix*vec4(p,1.);gl_PointSize=min((1.+aR*2.5+f*2.)*(22./-mv.z),22.)*uPR;gl_Position=projectionMatrix*mv;}`,
 fragmentShader:`uniform vec3 uCol;uniform float uC;varying float vL;varying float vR;
 void main(){float d=length(gl_PointCoord-.5);if(d>.5)discard;float a=smoothstep(.5,0.,d);
 vec3 c=mix(uCol*(.5+vR*.6),vec3(1.),vL*.5);float survive=1.-smoothstep(.72,.98,uC);gl_FragColor=vec4(c,a*(.35+vL*.4)*survive);}`});
scene.add(new THREE.Points(pg,pm));

/* name letters */
const nameEl=document.getElementById("name"), glow=document.getElementById("glow"), cue=document.getElementById("cue");
const letters=[..."SecuBridge"].map((ch,k)=>{const o=document.createElement("span");o.className="l";o.setAttribute("aria-hidden","true");o.style.transitionDelay=k*35+"ms";
 const i=document.createElement("span");i.className="i";i.textContent=ch;o.appendChild(i);nameEl.appendChild(o);return i;});
let rects=[]; const measure=()=>{rects=letters.map(i=>{const b=i.getBoundingClientRect();return[b.left+b.width/2,b.top+b.height/2]});};

/* input */
let tgt=[0,0],cur=[0,0],logoCur=[0,0],last=0,mpx=[innerWidth/2,innerHeight/2],prevFrame=performance.now();
addEventListener("pointermove",e=>{tgt=[e.clientX/innerWidth*2-1,-(e.clientY/innerHeight*2-1)];last=performance.now();});
let sp=0,spT=0; const readScroll=()=>{spT=clamp(scrollY/Math.max(1,document.documentElement.scrollHeight-innerHeight));};
addEventListener("scroll",readScroll,{passive:true});
function resize(){const w=innerWidth,h=innerHeight;R.setSize(w,h,false);cam.aspect=w/h;cam.updateProjectionMatrix();PU2.uRes.value.set(w,h).multiplyScalar(R.getPixelRatio());PU2.uAsp.value=cam.aspect;
 const vis=2*Math.tan(THREE.MathUtils.degToRad(22.5))*6*cam.aspect; logo.userData.base=Math.min(1,vis*.8/LW)*(w<700?.78:1);setTimeout(measure,50);}
addEventListener("resize",resize); resize(); readScroll();

const stops=[new THREE.Color(.18,.55,1),new THREE.Color(.1,.9,.85),new THREE.Color(.62,.42,1),new THREE.Color(.18,.55,1),new THREE.Color(.18,.55,1)];
const introPath=new THREE.CatmullRomCurve3([new THREE.Vector3(0,0,6),new THREE.Vector3(.15,.06,6.1),new THREE.Vector3(.32,.12,5.7),new THREE.Vector3(.4,.1,5.1)]);
const camP=new THREE.Vector3(),camT=new THREE.Vector3(),VV=new THREE.Vector3(),DD=new THREE.Vector3(),stageEl=document.getElementById("stage");let flash=0,lastIdx=-1;
const lenis=!RM&&window.Lenis?new window.Lenis({duration:1.15,smoothWheel:true,touchMultiplier:1.1}):null;
const t0=performance.now(); let nameOn=false,subOn=false, endingStarted=0;
function frame(now){
 if(lenis)lenis.raf(now); const dt=clamp((now-prevFrame)/1000,0,.05);prevFrame=now;const t=(now-t0)/1000*TS; U.uT.value=t;
 sp=spT;
 /* cursor (auto-wander when idle) */
 let tx=tgt[0],ty=tgt[1];
 const pointerEase=1-Math.exp(-dt/.045),logoEase=1-Math.exp(-dt/.12);
 cur[0]+=(tx-cur[0])*pointerEase;cur[1]+=(ty-cur[1])*pointerEase;
 logoCur[0]+=(cur[0]-logoCur[0])*logoEase;logoCur[1]+=(cur[1]-logoCur[1])*logoEase;
 const k=Math.tan(THREE.MathUtils.degToRad(22.5))*cam.position.z; uM.set(cur[0]*k*cam.aspect,cur[1]*k);
 mpx=[(cur[0]+1)/2*innerWidth,(1-cur[1])/2*innerHeight]; glow.style.transform=`translate3d(${mpx[0]}px,${mpx[1]}px,0)`;
 /* color along scroll */
 const s=sp*4,a=Math.min(3,Math.floor(s)),b=a+1; uCol.copy(stops[a]).lerp(stops[b],s-a);
 document.documentElement.style.setProperty("--rgb",`${uCol.r*255|0},${uCol.g*255|0},${uCol.b*255|0}`);
 /* logo choreography */
 const t1=clamp(sp/.1), appear=ss(0,2.2,(now-t0)/1000), tEnd=ss(.955,.99,sp), kE=1-tEnd, lf=1-ss(.07,.13,sp);
 const base=logo.userData.base;
 logo.position.y=t1*2.2*kE; logo.scale.setScalar(base*(1-.4*t1*kE));
 logo.rotation.y=Math.sin(t*.45)*.22+logoCur[0]*.2+t1*Math.PI*kE;
 logo.rotation.x=-logoCur[1]*.13+Math.sin(t*.33)*.05;
 layers.forEach((m,i)=>m.uniforms.uA.value=logo.children[i].userData.o*appear*lf);

 const fE=Math.exp(-Math.pow((sp-.95)/.014,2));
 halo.material.color.copy(uCol); halo.material.opacity=(.22+.12*Math.hypot(cur[0],cur[1]))*appear*lf+fE*.58;
 const coreIn=ss(.88,.945,sp),coreOut=1-ss(.96,.99,sp);
 core.material.opacity=coreIn*coreOut*.95;
 const coreSize=.55+coreIn*.75;core.scale.set(coreSize,coreSize,1);
 /* camera: logo view -> inside the ring looking outward -> overview -> back to logo */
 const uu=clamp((sp-.43)/.088,0,4), pi=Math.min(3,Math.floor(uu)), psi=Math.PI+(pi+ss(.3,.7,uu-pi))*Math.PI*2/5;
 const pT=ss(.28,.4,sp), cT=ss(.82,.89,sp), eT=ss(.94,.985,sp);
 DD.set(Math.sin(psi),0,Math.cos(psi));
 camP.copy(introPath.getPointAt(ss(0,.4,sp))).lerp(VV.copy(DD).multiplyScalar(.4),pT).lerp(VV.set(0,4,10.5),cT).lerp(VV.set(0,0,6),eT);
 camT.set(0,0,0).lerp(VV.copy(DD).multiplyScalar(6),pT).lerp(VV.set(0,0,0),cT);
 cam.position.set(camP.x+cur[0]*.25,camP.y+cur[1]*.15,camP.z); cam.lookAt(camT);
 /* panels */
 const conv=ss(.88,.95,sp), vis=ss(.39,.42,sp)*(1-ss(.93,.95,sp)); let best=0,bi=-1;
 const panelScreen=new THREE.Vector3();
 panels.forEach((m,i)=>{const an=m.userData.a;let dd=Math.abs(psi-an)%(Math.PI*2);dd=Math.min(dd,Math.PI*2-dd);
  const act=(1-cT)*ss(1,0,dd/.9); if(act>best){best=act;bi=i;}
  const rad=(6-act*.5)*(1-conv*.96);
  m.position.set(Math.sin(an)*rad,Math.sin(t*.6+i)*.08,Math.cos(an)*rad); m.rotation.y=an+Math.PI; m.scale.setScalar(1-conv*.9);
  m.visible=vis>.01; m.material.uniforms.uAct.value=act; m.material.uniforms.uA.value=vis;
  if(m.userData.face){
   m.userData.face.material.map=m.userData.standardFace;
   m.updateMatrixWorld(true);
   m.getWorldPosition(panelScreen).project(cam);
   const centered=1-ss(.13,.53,Math.abs(panelScreen.x));
   m.userData.face.material.opacity=vis*ss(.25,.85,act)*centered;
  }
 });
 if(best>.7&&bi!==lastIdx){lastIdx=bi;flash=1;} flash*=.93; PU2.uGl.value=flash; glow.style.opacity=.8+flash*.2;
 PU2.uMn.value.set(cur[0],cur[1]); PU2.uMs.value.set(mpx[0]*R.getPixelRatio(),(innerHeight-mpx[1])*R.getPixelRatio());
 const lp=lg.attributes.position.array;
 panels.forEach((m,i)=>{const p=m.position,q=panels[(i+1)%5].position;lp.set([0,0,0,p.x,p.y,p.z,p.x,p.y,p.z,q.x,q.y,q.z],i*12);});
 lg.attributes.position.needsUpdate=true; lines.material.color.copy(uCol); lines.material.opacity=ss(.76,.86,sp)*(1-ss(.9,.94,sp))*.9;
 PU.uP.value=sp*2.5; PU.uC.value=ss(.86,.96,sp);
 /* text states */
 const wantName=sp>.08&&sp<.255;
 if(wantName!==nameOn){nameOn=wantName;nameEl.classList.toggle("on",nameOn);if(nameOn)setTimeout(measure,1200);}
 nameEl.style.opacity=1-ss(.225,.255,sp);
 cue.style.opacity=.7*(1-ss(0,.02,sp));
 if(nameOn&&rects.length){const rgb=`${uCol.r*255|0},${uCol.g*255|0},${uCol.b*255|0}`;
  letters.forEach((el,n)=>{const dx=rects[n][0]-mpx[0],dy=rects[n][1]-mpx[1],d=Math.hypot(dx,dy),f=Math.exp(-(d*d)/(2*160*160));
   el.style.transform=`translate(${dx/(d+1)*f*-10}px,${-f*14}px) skewX(${f*-8*Math.sign(dx)}deg)`;
   el.style.textShadow=`0 0 ${f*34}px rgba(${rgb},${f*.95})`;});}
 if(sp>.988){if(!endingStarted)endingStarted=now;}else endingStarted=0;
 const endingReady=endingStarted>0&&now-endingStarted>360;
 updateCopy(sp,endingReady); cv.style.opacity=1-ss(.975,.993,sp); R.render(scene,cam); requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

let dragY=null; cv.addEventListener("pointerdown",e=>{if(e.pointerType!=="mouse")return;dragY=e.clientY;cv.setPointerCapture(e.pointerId);cv.style.cursor="grabbing"});cv.addEventListener("pointermove",e=>{if(dragY===null)return;scrollBy({top:(dragY-e.clientY)*2,behavior:"instant"});dragY=e.clientY});for(const ev of ["pointerup","pointercancel"]){cv.addEventListener(ev,()=>{dragY=null;cv.style.cursor="grab"})}

const chapter=document.getElementById('chapter'), introCaption=document.getElementById('intro-caption'), label=document.getElementById('chapter-label'), title=document.getElementById('chapter-title'), desc=document.getElementById('chapter-desc'), list=document.getElementById('checks'), panelNote=document.getElementById('panel-note'), ending=document.getElementById('ending'), meter=document.getElementById('meter-fill'), face=document.getElementById('panel-face'), faceIndex=document.getElementById('face-index'), faceTitle=document.getElementById('face-title'), faceMeta=document.getElementById('face-meta');
const panelData=[
 ['기준','프로젝트 환경과 적용 기준을 먼저 확인합니다.','기술·버전·변경 제약'],
 ['분석','지적사항의 원인과 부족한 조건을 구분합니다.','확인된 사실·추가 질문'],
 ['연결','수정 주장과 공식 근거의 위치를 연결합니다.','문서명·판본·항목'],
 ['조치','수정 전후 코드와 실제 반영 버전을 기록합니다.','수정 이유·코드 해시'],
 ['결과','재검사 증빙과 승인 대상 버전을 맞춥니다.','검사 기록·담당자 승인']
];
function makePanelFace(index){
 const c=document.createElement('canvas'); c.width=1024;c.height=605;
 const g=c.getContext('2d');
 const accents=['#79aeff','#65eee3','#c4a8ff','#ffc18b','#a1f0ba'];
 g.clearRect(0,0,c.width,c.height);
 g.fillStyle='rgba(3,12,30,.28)';g.fillRect(30,30,964,545);
 g.strokeStyle=accents[index];g.lineWidth=2;
 g.beginPath();g.moveTo(80,91);g.lineTo(944,91);g.stroke();
 g.fillStyle=accents[index];g.font='600 23px Arial, sans-serif';g.fillText(`SECUBRIDGE / ${String(index+1).padStart(2,'0')} OF 05`,82,73);
 {
  const [heading,description,meta]=panelData[index];
  g.fillStyle='#fff';g.font='700 112px Arial, sans-serif';g.fillText(heading,82,245);
  g.fillStyle='#e1f0ff';g.font='36px Arial, sans-serif';
  const chunks=[];let line='';
  for(const word of description.split(' ')){const next=line?`${line} ${word}`:word;if(g.measureText(next).width>835&&line){chunks.push(line);line=word;}else line=next;}
  if(line)chunks.push(line);
  chunks.forEach((line,i)=>g.fillText(line,82,337+i*54));
  g.strokeStyle=accents[index];g.beginPath();g.moveTo(82,479);g.lineTo(942,479);g.stroke();
  g.fillStyle=accents[index];g.font='29px Arial, sans-serif';g.fillText(meta,82,529);
 }
 const texture=new THREE.CanvasTexture(c);texture.minFilter=THREE.LinearFilter;texture.anisotropy=Math.min(4,R.capabilities.getMaxAnisotropy());
 return texture;
}
panels.forEach((panel,i)=>{
 const standardFace=makePanelFace(i);
 const material=new THREE.MeshBasicMaterial({map:standardFace,transparent:true,opacity:0,depthWrite:false,depthTest:false,side:THREE.DoubleSide,toneMapped:false});
 const faceMesh=new THREE.Mesh(new THREE.PlaneGeometry(4.15,2.45),material);
 faceMesh.position.z=.035;faceMesh.renderOrder=4;panel.add(faceMesh);
 panel.userData.face=faceMesh;panel.userData.standardFace=standardFace;
});
let lastChapter=-1;
function updateCopy(p,endingReady){
 const index=p<.11?0:p<.265?1:p<.39?2:p<.83?3:p<.988?4:5;
 if(index!==lastChapter){lastChapter=index;chapter.dataset.section=String(index);}
 // Hide immediately outside the connection scene so fast scrolling cannot leave
 // the old chapter fading at its previous left-aligned position.
 chapter.hidden=true;
 introCaption.style.opacity=ss(.255,.275,p)*(1-ss(.365,.395,p));
 ending.classList.toggle('visible',endingReady);
 face.classList.remove('visible');
 meter.style.width=`${Math.round(p*100)}%`;
 if(index===3){const local=Math.min(4,Math.floor((p-.39)/.088));const d=panelData[local];label.textContent=`03 / ${String(local+1).padStart(2,'0')} OF 05`;title.textContent=d[0];desc.textContent=d[1];panelNote.textContent=d[2];faceIndex.textContent=`SECUBRIDGE / ${String(local+1).padStart(2,'0')}`;faceTitle.textContent=d[0];faceMeta.textContent=d[2];list.hidden=true;panelNote.hidden=false;}
 else if(index===4){label.textContent='04 / CONNECTION';title.innerHTML='근거에서 결과까지,<br>하나의 연결망.';desc.textContent='다섯 단계의 정보가 이어져야 검토 가능한 조치 기록이 됩니다.';list.hidden=true;panelNote.hidden=true;chapter.hidden=p>=.93;}
}
