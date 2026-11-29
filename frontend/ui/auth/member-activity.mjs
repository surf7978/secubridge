const openButton = document.getElementById('member-activity-open');
if (openButton) {
  fetch('/api/password/admin', {credentials:'same-origin',cache:'no-store'}).then(r => r.ok ? r.json() : {admin:false}).then(state => { openButton.hidden = !state.admin; }).catch(() => { openButton.hidden = true; });
  const dialog = document.createElement('dialog');
  dialog.className = 'member-dialog';
  dialog.setAttribute('aria-labelledby', 'member-dialog-title');
  dialog.innerHTML = `<div class="member-dialog-head"><div><small>ADMIN WORKSPACE</small><h2 id="member-dialog-title">회원 활동 기록</h2></div><button type="button" class="member-close" aria-label="닫기">×</button></div><div class="member-dialog-body"><p>최근 180일의 활동을 회원별로 모아 표시합니다.</p><div class="member-table-wrap"><table><thead><tr><th>회원</th><th>건수</th><th>상세정보</th></tr></thead><tbody></tbody></table></div><p class="member-message" role="status"></p><div class="member-pager"><button type="button" data-page="prev" disabled>이전</button><span>최근 기록</span><button type="button" data-page="next" disabled>다음</button></div></div>`;
  document.body.append(dialog);
  const labels = {ACCOUNT_REGISTERED:'회원가입',LOGIN_SUCCEEDED:'로그인',LOGOUT_SUCCEEDED:'로그아웃',PROFILE_UPDATED:'프로필 변경',AVATAR_UPDATED:'사진 변경',VIEW_DASHBOARD:'대시보드',VIEW_FINDINGS:'지적사항',VIEW_EVIDENCE:'근거 라이브러리',VIEW_REPORTS:'조치결과서',VIEW_REMEDIATION:'조치 작업 공간',VIEW_APPROVAL:'담당자 승인'};
  const tbody = dialog.querySelector('tbody'), message = dialog.querySelector('.member-message');
  const prevButton = dialog.querySelector('[data-page=prev]'), nextButton = dialog.querySelector('[data-page=next]');
  const dateLabel = value => new Date(value).toLocaleDateString('ko-KR', {timeZone:'Asia/Seoul',year:'numeric',month:'long',day:'numeric'});
  const timeLabel = value => new Date(value).toLocaleTimeString('ko-KR', {timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit'});
  let before = null, next = null, history = [], loadId = 0, activeButton;
  async function get(path) {
    const response = await fetch('/api/password/admin/' + path, {credentials:'same-origin',cache:'no-store'});
    if (!response.ok) throw Error();
    return response.json();
  }
  async function load() {
    const requestId = ++loadId;
    tbody.replaceChildren(); activeButton = null;
    prevButton.disabled = nextButton.disabled = true;
    message.textContent = '불러오는 중입니다.';
    try {
      const query = new URLSearchParams({limit:'20'});
      if (before) query.set('before', before);
      const data = await get(`activity/members?${query}`);
      if (requestId !== loadId) return;
      next = data.nextBefore;
      data.items.forEach(appendMember);
      message.textContent = data.items.length ? '' : '표시할 활동이 없습니다.';
    } catch {
      if (requestId !== loadId) return;
      message.textContent = '활동 기록을 불러오지 못했습니다. 관리자 권한과 저장소 연결을 확인해 주세요.';
      next = null;
    }
    prevButton.disabled = !history.length; nextButton.disabled = !next;
  }
  function appendMember(member) {
    const row = tbody.insertRow();
    row.insertCell().textContent = member.displayName || member.username;
    row.insertCell().textContent = `${member.count}건`;
    const button = document.createElement('button');
    button.type = 'button'; button.textContent = '상세정보'; button.setAttribute('aria-expanded','false');
    row.insertCell().append(button);
    const expandedRow = tbody.insertRow(); expandedRow.hidden = true;
    expandedRow.id = `member-activity-detail-${expandedRow.rowIndex}`;
    button.setAttribute('aria-controls',expandedRow.id);
    const cell = expandedRow.insertCell(); cell.colSpan = 3;
    const detail = document.createElement('section'); detail.className = 'member-detail';
    detail.innerHTML = '<h3>회원 정보</h3><p class="member-info-status" role="status"></p><dl></dl><div class="member-events-head"><h4>활동 내역</h4><span>최근 180일 · 한국 시간</span></div><div class="member-filters" role="group" aria-label="활동 종류"></div><p class="event-status" role="status"></p><div class="member-events"></div><button class="member-more" type="button" hidden>더 보기</button>';
    cell.append(detail);
    let events = [], cursor = null, visible = 6, kind = 'all', eventRequest = 0, infoRequest = 0;
    const more = detail.querySelector('.member-more'), eventStatus = detail.querySelector('.event-status');
    const current = () => expandedRow.isConnected && !expandedRow.hidden && dialog.open;
    function renderEvents() {
      const list = detail.querySelector('.member-events'); list.replaceChildren();
      let day;
      for (const event of events.slice(0, visible)) {
        const date = dateLabel(event.occurredAt);
        if (date !== day) { const heading = document.createElement('h5'); heading.textContent = date; list.append(heading); day = date; }
        const entry = document.createElement('div'); entry.className = 'member-event';
        const time = document.createElement('time'); time.dateTime = event.occurredAt; time.textContent = timeLabel(event.occurredAt);
        const label = document.createElement('span'); label.textContent = labels[event.event] || '기타 활동';
        entry.append(time,label); list.append(entry);
      }
      more.hidden = visible >= events.length && !cursor;
      more.textContent = '활동 더 보기';
    }
    async function loadEvents(append = false) {
      const requestId = ++eventRequest;
      more.disabled = true; eventStatus.textContent = '활동을 불러오는 중입니다.';
      try {
        const query = new URLSearchParams({limit:'50',kind});
        if (append && cursor) query.set('before',cursor);
        const data = await get(`members/${encodeURIComponent(member.username)}/activity?${query}`);
        if (!current() || requestId !== eventRequest) return;
        events = append ? events.concat(data.items) : data.items; cursor = data.nextBefore;
        visible = append ? visible + 6 : 6;
        renderEvents(); eventStatus.textContent = events.length ? '' : '표시할 활동이 없습니다.';
      } catch { if (current() && requestId === eventRequest) eventStatus.textContent = '활동 내역을 불러오지 못했습니다. 상세정보를 다시 열어 주세요.'; }
      finally { if (requestId === eventRequest) more.disabled = false; }
    }
    for (const [value,label] of [['all','전체'],['view','화면 이동'],['account','계정 활동']]) {
      const filter = document.createElement('button'); filter.type = 'button'; filter.textContent = label;
      filter.setAttribute('aria-pressed',String(value === kind));
      filter.addEventListener('click', () => {
        kind = value; events = []; cursor = null; visible = 6; renderEvents();
        detail.querySelectorAll('.member-filters button').forEach(item => item.setAttribute('aria-pressed',String(item === filter)));
        loadEvents();
      });
      detail.querySelector('.member-filters').append(filter);
    }
    more.addEventListener('click', () => {
      if (visible < events.length) { visible += 6; renderEvents(); }
      else if (cursor) loadEvents(true);
    });
    button.addEventListener('click', async () => {
      if (activeButton && activeButton !== button) activeButton.click();
      expandedRow.hidden = !expandedRow.hidden;
      button.setAttribute('aria-expanded',String(!expandedRow.hidden)); button.textContent = expandedRow.hidden ? '상세정보' : '접기';
      activeButton = expandedRow.hidden ? null : button;
      const requestId = ++infoRequest; ++eventRequest;
      if (expandedRow.hidden) return;
      const status = detail.querySelector('.member-info-status'), list = detail.querySelector('dl'); list.replaceChildren();
      status.textContent = '회원 정보를 불러오는 중입니다.'; loadEvents();
      try {
        const info = await get(`members/${encodeURIComponent(member.username)}`);
        if (!current() || requestId !== infoRequest) return;
        for (const [key,value] of [['아이디',info.username],['닉네임',info.displayName],['이메일',info.email]]) {
          const dt = document.createElement('dt'), dd = document.createElement('dd'); dt.textContent = key; dd.textContent = value; list.append(dt,dd);
        }
        status.textContent = '';
      } catch { if (current() && requestId === infoRequest) status.textContent = '회원 정보를 불러오지 못했습니다.'; }
    });
  }
  openButton.addEventListener('click', () => { document.getElementById('account-menu').open = false; history = []; before = null; dialog.showModal(); load(); });
  dialog.querySelector('.member-close').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => { ++loadId; tbody.replaceChildren(); });
  nextButton.addEventListener('click', () => { if (next) { history.push(before); before = next; load(); } });
  prevButton.addEventListener('click', () => { if (history.length) { before = history.pop(); load(); } });
}

const adminTrigger = document.getElementById('account-admin-link');
if (adminTrigger && openButton) adminTrigger.after(openButton);
if (adminTrigger) {
  const adminDialog = document.createElement('dialog');
  adminDialog.className = 'member-dialog admin-access-dialog';
  adminDialog.setAttribute('aria-labelledby','admin-dialog-title');
  adminDialog.innerHTML = `<div class="member-dialog-head"><div><small>ADMIN ACCESS</small><h2 id="admin-dialog-title">관리자 권한 관리</h2></div><button type="button" class="admin-close" aria-label="닫기">×</button></div><p>관리자 코드를 입력해 권한을 확인하세요.</p><form class="admin-code-form"><label>관리자 코드<input name="code" type="password" maxlength="256" autocomplete="off" required></label><button type="submit">관리자 인증</button></form><div class="admin-authorized" hidden><p>관리자 인증이 완료되었습니다. 이 계정에서 8시간 동안 사용할 수 있습니다.</p><div class="admin-dialog-actions"><a href="/approval">담당자 승인 열기 ↗</a><button type="button" class="admin-revoke">관리자 권한 해제</button></div></div><p class="admin-dialog-message" role="status" aria-live="polite"></p>`;
  document.body.append(adminDialog);
  const form = adminDialog.querySelector('form'), authorized = adminDialog.querySelector('.admin-authorized'), message = adminDialog.querySelector('.admin-dialog-message');
  function applyState(admin) { form.hidden = admin; authorized.hidden = !admin; const activity = document.getElementById('member-activity-open'); if (activity) activity.hidden = !admin; document.querySelectorAll('.approval-link').forEach(link => link.hidden = !admin); const role = document.getElementById('sidebar-profile-role'); if (role) role.textContent = admin ? '시큐브릿지 관리자' : '시큐브릿지 회원'; }
  async function request(method, body) { const options = {method,credentials:'same-origin',cache:'no-store',headers:{'X-SecuBridge-Request':'1'}}; if (body) { options.headers['Content-Type']='application/json'; options.body=JSON.stringify(body); } const response=await fetch('/api/password/admin',options); const result=await response.json().catch(()=>({})); if (!response.ok) throw Error(result.code || 'ERROR'); return result; }
  async function showAdmin() { document.getElementById('account-menu').open=false; message.textContent=''; adminDialog.showModal(); try { const state=await request('GET'); applyState(state.admin); if (!state.configured) message.textContent='관리자 코드가 서버에 설정되지 않았습니다.'; } catch { message.textContent='관리자 상태를 확인하지 못했습니다.'; } }
  adminTrigger.addEventListener('click', event => { event.preventDefault(); showAdmin(); });
  adminDialog.querySelector('.admin-close').addEventListener('click',()=>adminDialog.close());
  form.addEventListener('submit',async event=>{ event.preventDefault(); const button=form.querySelector('button'); button.disabled=true; try { await request('POST',{code:form.elements.code.value}); applyState(true); message.textContent='관리자 인증이 완료되었습니다.'; } catch(error) { message.textContent=error.message==='INVALID_ADMIN_CODE'?'관리자 코드가 올바르지 않습니다.':'인증하지 못했습니다. 다시 시도해 주세요.'; } finally { form.reset(); button.disabled=false; } });
  adminDialog.querySelector('.admin-revoke').addEventListener('click',async()=>{ try { await request('DELETE'); applyState(false); message.textContent='관리자 권한을 해제했습니다.'; } catch { message.textContent='권한을 해제하지 못했습니다.'; } });
  if (new URLSearchParams(location.search).get('admin') === '1') { history.replaceState(null,'',location.pathname); showAdmin(); }
}
