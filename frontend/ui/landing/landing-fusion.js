const notes=[{k:'01 / 문제 파악',h:'작은 기호 하나가<br>질문의 시작이 됩니다.',p:'MyBatis 매퍼의 입력 경로와 적용 환경을 확인합니다. 모르는 조건은 확인할 항목으로 남깁니다.',c:'WHERE name = ${name}',f:'진단 지적사항 → 프로젝트 환경'},{k:'02 / 수정 기록',h:'바뀐 한 줄에<br>이유를 연결합니다.',p:'값 바인딩 방식의 수정 예시와 적용 조건, 공식 자료의 판본과 항목을 함께 기록합니다.',c:'WHERE name = #{name}',f:'수정 이유 → 공식 근거 → 실제 변경'},{k:'03 / 검토 이력',h:'완료라는 말보다<br>확인 가능한 이력.',p:'재검사 대상 버전과 증빙, 검토자와 승인 대상을 구분합니다. 누락은 제출 전에 확인합니다.',c:'CODE VERSION → RETEST → REVIEW',f:'재검사 증빙 → 승인 → 제출 준비'}];document.querySelectorAll('[data-notebook]').forEach(book=>{book.querySelectorAll('[data-note]').forEach(button=>button.addEventListener('click',()=>{book.querySelectorAll('[data-note]').forEach(b=>{b.classList.remove('active');b.setAttribute('aria-selected','false')});button.classList.add('active');button.setAttribute('aria-selected','true');const d=notes[Number(button.dataset.note)];book.querySelector('.note-kicker').textContent=d.k;book.querySelector('.note-page h2').innerHTML=d.h;book.querySelector('.note-page p').textContent=d.p;book.querySelector('.note-page code').textContent=d.c;book.querySelector('.note-foot').textContent=d.f}))});document.querySelectorAll('[data-compare]').forEach(card=>{const range=card.querySelector('input');const update=()=>{const v=Number(range.value);const after=card.querySelector('.slider-side.after');after.style.clipPath=`inset(0 0 0 ${v}%)`;after.style.paddingLeft=`calc(${v}% + 16px)`;card.querySelector('.slider-line').style.left=`${v}%`;card.querySelector('output').textContent=`${v}%`};range.addEventListener('input',update);update()});
if(document.body.classList.contains('fusion-b')){
  notes[0]={k:'01 / 지적사항 확인',h:'어떤 입력이<br>어디에 닿는가.',p:'MyBatis SQL 삽입 지적사항과 프로젝트의 Java·MyBatis 버전, 입력 경로를 함께 확인합니다. 모르는 조건은 질문으로 남깁니다.',c:'WHERE name = ${name}',f:'지적사항 → 프로젝트 환경 → 추가 확인'};
  notes[1]={k:'02 / 근거 있는 수정',h:'수정안과 실제 반영을<br>구분해 기록합니다.',p:'값 바인딩 수정 예시의 적용 조건과 공식 자료의 위치를 연결합니다. 실제 반영 코드는 버전과 함께 별도로 남깁니다.',c:'WHERE name = #{name}',f:'수정 이유 → 공식 근거 → 실제 코드 버전'};
  notes[2]={k:'03 / 재검사와 승인',h:'검사한 버전과<br>승인한 버전을 맞춥니다.',p:'재검사 대상 코드의 버전·증빙과 담당자 검토 이력을 확인합니다. 변경 후에는 이전 승인을 현재 내용에 적용하지 않습니다.',c:'CODE VERSION → RETEST → APPROVAL',f:'재검사 증빙 → 담당자 승인 → 제출 준비'};
  const book=document.querySelector('[data-notebook]');
  book.querySelector('.note-kicker').textContent=notes[0].k;
  book.querySelector('.note-page h2').innerHTML=notes[0].h;
  book.querySelector('.note-page p').textContent=notes[0].p;
  book.querySelector('.note-foot').textContent=notes[0].f;
  document.querySelector('.journey-copy h2').innerHTML='지적사항에서 승인까지,<br>한 건의 기록을 따라갑니다.';
  document.querySelector('.journey-copy>p:not(.eyebrow)').textContent='프로젝트 환경을 확인하고, 근거가 연결된 수정안을 검토한 뒤, 실제 수정과 재검사 증빙을 남깁니다. 노트를 넘겨 각 단계의 기록을 확인해 보세요.';
  const compare=document.querySelector('[data-compare]');
  const detail=document.createElement('div');
  detail.className='change-explainer';
  detail.setAttribute('aria-live','polite');
  detail.innerHTML='<span>CHANGE NOTE</span><strong></strong><p></p>';
  compare.insertAdjacentElement('afterend',detail);
  const range=compare.querySelector('input');
  const explain=()=>{const v=Number(range.value);const heading=detail.querySelector('strong');const body=detail.querySelector('p');if(v<35){heading.textContent='수정 예시: #{name}으로 값 바인딩';body.textContent='수정안은 입력값을 SQL 값으로 전달하는 형태입니다. 실제 적용 가능 여부는 매퍼 설정과 사용 환경을 확인해야 합니다.'}else if(v>65){heading.textContent='지적 코드: ${name} 직접 치환';body.textContent='사용자 입력이 SQL 구문에 직접 들어갈 수 있는 위치입니다. 입력 경로와 실제 사용 방식을 먼저 확인합니다.'}else{heading.textContent='달라진 부분: ${name} → #{name}';body.textContent='문자열 직접 치환에서 값 바인딩 방식으로 바뀐 예시입니다. 수정 이유·적용 조건·재검사 대상 버전은 별도 기록으로 연결합니다.'}};
  range.addEventListener('input',explain);explain();
}
