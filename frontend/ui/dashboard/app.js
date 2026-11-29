const $ = (selector) => document.querySelector(selector);
const icon = (name) => `<svg aria-hidden="true"><use href="#${name}"/></svg>`;
const publicPreview = document.body.dataset.publicPreview === 'true';
const workflowShowcase = document.querySelector('meta[name="secubridge-workflow-mode"]')?.content === 'showcase';
const publicExample = document.body.dataset.portfolioExample === 'true';
const findings = [
 {id:'SQL-001',title:'SQL 삽입',path:'UserRepository.java : 42',risk:'high',status:'review',symbol:'⌘',description:'사용자 입력을 SQL 문자열에 직접 연결하는 예시입니다. 입력값이 쿼리 구조에 영향을 줄 수 있어요.',before:`String sql = "SELECT * FROM users WHERE name = '" + name + "'";
statement.executeQuery(sql);`,after:'String sql = "SELECT * FROM users WHERE name = ?";\nPreparedStatement ps = connection.prepareStatement(sql);\nps.setString(1, name);\nResultSet result = ps.executeQuery();',direction:'쿼리 구조와 입력값을 분리하는 매개변수 바인딩을 적용하는 방향을 검토하세요.',check:'입력값이 SQL 구문으로 실행되지 않는지, 정상 조회와 예외 처리가 유지되는지 별도 환경에서 확인하세요.'},
 {id:'XSS-002',title:'크로스사이트 스크립트 (XSS)',path:'comment.jsp : 28',risk:'medium',status:'draft',symbol:'⌗',description:'댓글 입력을 HTML에 그대로 출력하는 예시입니다. 출력되는 문맥에 맞는 처리가 필요해요.',before:'<div class="comment">\n  <%= comment.getContent() %>\n</div>',after:'<!-- HTML 본문 문맥에 한정한 예시 -->\n<div class="comment">\n  <c:out value="${comment.content}" />\n</div>',direction:'HTML 본문에서는 출력 인코딩을 적용하세요. 속성·JavaScript·URL 문맥은 각각 별도 검토가 필요해요.',check:'태그 형태의 입력이 실행되지 않고 문자로 표시되는지, 실제 출력 위치의 문맥에 맞게 처리되는지 확인하세요.'},
 {id:'PATH-003',title:'경로 조작',path:'FileController.java : 67',risk:'high',status:'review',symbol:'↳',description:'외부 입력을 파일 경로에 바로 결합하는 예시입니다. 허용된 저장 경계를 벗어날 가능성을 검토해야 해요.',before:'Path target = Paths.get(uploadDir, fileName);\nreturn Files.readAllBytes(target);',after:'Path base = Paths.get(uploadDir).toRealPath();\nPath target = base.resolve(fileName).toRealPath();\nif (!target.startsWith(base)) {\n  throw new SecurityException("허용되지 않은 경로");\n}\n// 파일 접근 권한과 심볼릭 링크 정책은 추가 검토',direction:'정규화된 실제 경로와 허용된 기준 경로를 비교하고, 파일별 접근 권한 및 심볼릭 링크 정책을 함께 검토하세요.',check:'상위 경로·절대 경로·심볼릭 링크 접근을 제한하는지 확인하세요. 동시 파일 변경에 따른 경쟁 조건도 별도 검토 대상이에요.'}
];
let filter = 'all', currentView = 'overview', activeFinding = findings[0], detailTab = 'fix';
const selected = new Set();
const labels = {
 overview:['대시보드','프로젝트 보안 현황','흩어진 지적사항을 정리하고, 근거 있는 조치로 연결하세요.'],
 findings:['진단 지적사항','진단 지적사항','각 지적사항의 수정 방향과 조치 상태를 검토하세요.'],
 sources:['근거 라이브러리','근거 라이브러리','확실한 조치의 출발점, 신뢰할 수 있는 근거를 모으는 공간입니다.'],
 reports:['조치결과서','조치결과서','검토한 내용과 확인 상태를 프로젝트의 기록으로 남기세요.'],
 workflow:['조치 작업 공간','조치 작업 공간','지적사항의 근거, 수정 코드, 승인과 결과서를 한곳에서 관리합니다.']
};
function showView(view) {
 if(publicPreview && !workflowShowcase && view==='workflow')view='overview';
 currentView=view;
 document.body.dataset.dashboardView=view;
 document.querySelectorAll('.nav-item').forEach(el=>{const active=el.dataset.view===view;el.classList.toggle('active',active);if(active)el.setAttribute('aria-current','page');else el.removeAttribute('aria-current');});
 $('#breadcrumb-current').textContent=labels[view][0];
 $('#page-title').replaceChildren(document.createTextNode(labels[view][1]));
 const dot=document.createElement('span');dot.className='title-dot';dot.textContent='.';$('#page-title').append(dot);
 $('#page-description').textContent=labels[view][2];
 $('#overview-content').hidden=view!=='overview';$('#overview-bottom').hidden=view!=='overview';
 $('#findings-content').hidden=!['overview','findings'].includes(view);
 $('#sources-content').hidden=view!=='sources';$('#reports-content').hidden=view!=='reports';
 $('#workflow-content').hidden=view!=='workflow';$('#workflow-report-content').hidden=view!=='reports';
 document.dispatchEvent(new CustomEvent('secubridge:view-change',{detail:{view}}));
 const activity={overview:'VIEW_DASHBOARD',findings:'VIEW_FINDINGS',sources:'VIEW_EVIDENCE',reports:'VIEW_REPORTS',workflow:'VIEW_REMEDIATION'}[view];
 if(activity&&!publicPreview)fetch('/api/password/activity',{method:'POST',credentials:'same-origin',keepalive:true,headers:{'Content-Type':'application/json','X-SecuBridge-Request':'1'},body:JSON.stringify({event:activity})}).catch(()=>{});
}
function visibleFindings() {
 const query=$('#search-input').value.trim().toLowerCase(),risk=$('#risk-filter').value;
 return findings.filter(f=>(filter==='all'||f.status===filter)&&(risk==='all'||f.risk===risk)&&`${f.title} ${f.path} ${f.id}`.toLowerCase().includes(query));
}
function syncSelection() {
 const visible=visibleFindings(),visibleSelected=visible.filter(f=>selected.has(f.id)).length;
 const all=$('#select-all');all.checked=visible.length>0&&visibleSelected===visible.length;all.indeterminate=visibleSelected>0&&visibleSelected<visible.length;all.disabled=visible.length===0;
 $('#selection-count').textContent=selected.size?`${selected.size}개 선택됨`:'선택한 항목 없음';
 $('#download-selected').disabled=selected.size===0;
 document.querySelectorAll('[data-select]').forEach(input=>{input.checked=selected.has(input.dataset.select);input.closest('tr').classList.toggle('is-selected',input.checked);});
}
function renderRows() {
 const visible=visibleFindings();
 $('#finding-rows').innerHTML=visible.map(f=>`<tr><td class="checkbox-cell"><input type="checkbox" class="checkbox" data-select="${f.id}" aria-label="${f.title} 선택"></td><td><div class="finding-name"><span class="finding-symbol" aria-hidden="true">${icon('code')}</span><div><div class="finding-heading"><button class="finding-title" data-id="${f.id}">${f.title}</button><span class="finding-id">${f.id}</span></div><span class="code-path">${f.path}</span></div></div></td><td><span class="badge ${f.risk}"><i></i>${f.risk==='high'?'높음':'보통'}</span></td><td><span class="badge ${f.status}"><i></i>${f.status==='review'?'검토 중':'초안 작성'}</span></td><td><span class="unconfirmed">${icon('book')}미확인</span></td><td><span class="retest-label">미실시</span></td><td class="row-action-cell"><button class="row-arrow" data-id="${f.id}" aria-label="${f.title} 상세 열기">${icon('chevron')}</button></td></tr>`).join('');
 $('#empty-state').hidden=visible.length!==0;$('#result-count').textContent=`${visible.length}개 항목 / 전체 3건`;
 $('#finding-rows').querySelectorAll('[data-id]').forEach(el=>el.addEventListener('click',()=>openFinding(el.dataset.id)));
 $('#finding-rows').querySelectorAll('[data-select]').forEach(el=>el.addEventListener('change',()=>{if(el.checked)selected.add(el.dataset.select);else selected.delete(el.dataset.select);syncSelection();}));
 syncSelection();
}
function focusViewTitle() {
 const title = $('#page-title');
 title.tabIndex = -1;
 title.focus();
}
document.querySelectorAll('[data-view]').forEach(el=>el.addEventListener('click',()=>{
 showView(el.dataset.view);
 if (el.hasAttribute('data-focus-view')) focusViewTitle();
}));
document.querySelectorAll('[data-filter]').forEach(el=>el.addEventListener('click',()=>{filter=el.dataset.filter;document.querySelectorAll('[data-filter]').forEach(b=>{b.classList.toggle('selected',b===el);b.setAttribute('aria-pressed',String(b===el));});renderRows();}));
$('#search-input').addEventListener('input',renderRows);$('#risk-filter').addEventListener('change',renderRows);
$('#select-all').addEventListener('change',e=>{visibleFindings().forEach(f=>{if(e.target.checked)selected.add(f.id);else selected.delete(f.id);});syncSelection();});
$('#reset-filter').addEventListener('click',()=>{$('#search-input').value='';$('#risk-filter').value='all';$('[data-filter="all"]').click();$('#search-input').focus();});
document.addEventListener('keydown',e=>{if(e.key==='/'&&!e.ctrlKey&&!e.metaKey&&!dialog.open&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName)&&!document.activeElement.isContentEditable){e.preventDefault();if(!['overview','findings'].includes(currentView))showView('findings');$('#search-input').focus();}});
const dialog=$('#detail-dialog');
function openDialog(title,body,eyebrow='SECUBRIDGE / WORKSPACE') {$('#dialog-title').textContent=title;$('#dialog-body').innerHTML=body;$('#dialog-eyebrow').textContent=eyebrow;dialog.showModal();}
$('#close-dialog').addEventListener('click',()=>dialog.close());
function note(text) {return `<div class="detail-note">${icon('shield')}<span>${text}</span></div>`;}
function openFinding(id) {activeFinding=findings.find(f=>f.id===id);detailTab='fix';openDialog(activeFinding.title,'','FINDING DETAIL / '+id);renderDetail();}
function renderDetail() {
 const f=activeFinding;
 $('#dialog-body').innerHTML=`<div class="detail-meta"><span class="badge ${f.risk}"><i></i>${f.risk==='high'?'높음':'보통'}</span><span class="muted">${f.path} · 샘플 코드</span></div><div class="detail-tabs" role="tablist" aria-label="지적사항 검토"><button id="tab-fix" role="tab" data-tab="fix" aria-controls="detail-content">수정 방향</button><button id="tab-evidence" role="tab" data-tab="evidence" aria-controls="detail-content">근거 확인</button><button id="tab-retest" role="tab" data-tab="retest" aria-controls="detail-content">재검사 항목</button></div><div id="detail-content" class="detail-copy" role="tabpanel" tabindex="0" aria-labelledby="tab-${detailTab}"></div><div class="detail-actions"><button class="primary" id="detail-report">조치결과서 미리보기 ${icon('arrow')}</button></div>`;
 const content=$('#detail-content');
 if(detailTab==='fix') {
  content.innerHTML='<p id="finding-description"></p><div class="code-columns"><div class="code-card"><div class="code-header">수정 전 · 예시<span>BEFORE</span></div><pre id="code-before"></pre></div><div class="code-card after"><div class="code-header">수정 방향 · 예시<span>AFTER</span></div><pre id="code-after"></pre></div></div><h3>조치 방향</h3><p id="direction"></p>'+note('설명을 위한 예시 코드입니다. 실제 프로젝트에 적용하거나 검증된 보안 조치가 아닙니다.');
  $('#finding-description').textContent=f.description;$('#code-before').textContent=f.before;$('#code-after').textContent=f.after;$('#direction').textContent=f.direction;
 } else if(detailTab==='evidence') {
  if (publicExample && f.id === 'SQL-001') {
   content.innerHTML='<p>근거 라이브러리에서 이 예시의 AI 검토용 초안과 주장별 문서명·쪽수를 확인할 수 있습니다.</p><button type="button" class="secondary" id="detail-example-sources">AI 초안과 출처 확인 '+icon('arrow')+'</button>';
   $('#detail-example-sources').addEventListener('click',()=>{
    dialog.close();
    showView('sources');
    focusViewTitle();
   });
  } else {
   content.innerHTML='<p>이 지적사항에 적용할 공식 근거가 아직 연결되지 않았습니다. 출처와 적용 범위를 확인한 후 담당자가 검토해야 합니다.</p><div class="evidence-grid"><div>문서명<strong>미확인</strong></div><div>개정판 및 발행일<strong>미확인</strong></div><div>적용 항목<strong>미확인</strong></div><div>원문 페이지<strong>미확인</strong></div></div>';
  }
 } else {
  content.innerHTML='<div class="retest-status"><span>재검사 확인 상태</span><span class="subtle-badge">미실시 · 미확인</span></div><h3>담당자 확인 항목</h3><ul class="checklist"><li><span class="checklist-circle" aria-hidden="true"></span><span id="retest-copy"></span></li><li><span class="checklist-circle" aria-hidden="true"></span><span>정상 기능과 예외 처리가 유지되는지 확인하고, 검증 환경과 결과를 기록하세요.</span></li></ul>'+note('이 데모는 재검사를 수행하지 않습니다. 실제 환경에서 검증하기 전까지 결과는 미확인입니다.');$('#retest-copy').textContent=f.check;
 }
 document.querySelectorAll('[data-tab]').forEach(el=>{
  const active=el.dataset.tab===detailTab;el.classList.toggle('selected',active);el.setAttribute('aria-selected',String(active));el.tabIndex=active?0:-1;
  el.addEventListener('click',()=>{detailTab=el.dataset.tab;renderDetail();$(`[data-tab="${detailTab}"]`).focus();});
  el.addEventListener('keydown',e=>{const tabs=['fix','evidence','retest'],i=tabs.indexOf(detailTab);let next;if(e.key==='ArrowRight')next=tabs[(i+1)%3];if(e.key==='ArrowLeft')next=tabs[(i+2)%3];if(e.key==='Home')next=tabs[0];if(e.key==='End')next=tabs[2];if(next){e.preventDefault();detailTab=next;renderDetail();$(`[data-tab="${detailTab}"]`).focus();}});
 });
 $('#detail-report').addEventListener('click',()=>{dialog.close();showView('reports');$('#download-report').focus();});
}
$('#next-action').addEventListener('click',()=>openFinding('SQL-001'));
$('#upload-button').addEventListener('click',()=>{
 openDialog('진단 자료 추가','<p class="detail-copy">검토할 진단 보고서나 코드 파일을 선택해 보세요.</p><label class="upload-area"><span class="upload-icon">'+icon('upload')+'</span><strong>진단 보고서 또는 코드 파일</strong><small>데모에서는 파일 이름만 확인합니다.</small><span class="file-select-button">파일 찾아보기</span><input type="file" id="demo-file" aria-label="데모 파일 선택"></label><p id="selected-file" role="status"></p>'+note('파일은 전송되거나 분석되지 않습니다. 실제 업로드 기능은 연결 전이며 샘플 목록은 유지됩니다.'),'ADD MATERIAL / DEMO');
 $('#demo-file').addEventListener('change',e=>{$('#selected-file').textContent=e.target.files[0]?`선택한 파일: ${e.target.files[0].name} · 업로드하지 않음`:'';});
});
function showGuide() {
 if(document.documentElement.dataset.guidedTour==='ready'){document.dispatchEvent(new CustomEvent('secubridge:guided-tour'));return;}
 const steps=[['진단 지적사항 확인','샘플 3건의 상태와 코드 위치를 확인합니다.'],['수정 방향과 근거 검토','예시 코드를 비교하고 근거 확인 상태를 살펴봅니다.'],['재검사 항목 확인','담당자가 실제 환경에서 확인할 내용을 검토합니다.'],['조치결과서 다운로드','전체 항목 또는 선택한 항목의 샘플 초안을 내려받습니다.']];
 const guideNote = publicPreview
  ? '공개 미리보기에서는 샘플 지적사항과 결과서를 확인할 수 있습니다.'
  : '업무 화면은 샘플입니다. 공개 사이트에서 계정 가입과 인증은 실제로 처리되며, 보안 분석·승인은 연결 전입니다.';
 openDialog('시큐브릿지 시작 가이드','<ol class="guide-list">'+steps.map((s,i)=>`<li><span>0${i+1}</span><div><strong>${s[0]}</strong><small>${s[1]}</small></div></li>`).join('')+'</ol>'+note(guideNote));
}
$('#guide-button').addEventListener('click',showGuide);
$('#source-guide').addEventListener('click',()=>openDialog('근거 확인 항목','<p class="detail-copy">조치의 적용 가능성을 판단하기 위해 다음 정보를 함께 확인합니다.</p><div class="evidence-grid"><div>01 / 출처<strong>문서명 · 발행 기관</strong></div><div>02 / 시점<strong>개정판 · 발행일</strong></div><div>03 / 위치<strong>적용 항목 · 페이지</strong></div><div>04 / 연결<strong>인용문 · 프로젝트 요구사항</strong></div></div>'+note('현재 위 정보는 모두 미확인입니다. 실제 공식 근거 검토 후에 적용 가능성을 판단해야 합니다.'),'EVIDENCE / CHECKLIST'));
let toastTimer;
function downloadReport(items) {
 if(!items.length)return;
 const text='# 시큐브릿지 · 개발보안 조치결과서 (UI 데모 샘플)\n\n'+`포함 항목: ${items.length}건\n`+'담당자 검토 전. 실제 분석·수정·승인 없음.\n공식 근거: 미확인. 재검사: 미실시.\n\n'+items.map(f=>`## ${f.id} ${f.title}\n- 샘플 코드 위치: ${f.path}\n- 수정 방향(예시): ${f.direction}\n- 재검사 확인 항목: ${f.check}\n- 공식 근거: 미확인\n- 재검사 결과: 미실시 · 미확인\n`).join('\n');
 const url=URL.createObjectURL(new Blob(['\uFEFF'+text],{type:'text/markdown;charset=utf-8'})),a=document.createElement('a');
 a.href=url;a.download='시큐브릿지_조치결과서_샘플.md';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
 $('#toast').innerHTML=icon('check')+'<span></span>';$('#toast span').textContent=`${items.length}건의 샘플 초안을 다운로드했습니다.`;$('#toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>{$('#toast').hidden=true;},4000);
}
$('#download-report').addEventListener('click',()=>downloadReport(findings));
$('#download-selected').addEventListener('click',()=>downloadReport(findings.filter(f=>selected.has(f.id))));
const requestedView=new URLSearchParams(location.search).get('view');
showView(['overview','findings','sources','reports','workflow'].includes(requestedView)?requestedView:currentView);renderRows();

window.addEventListener("secubridge:account-change", () => { selected.clear(); syncSelection(); });
