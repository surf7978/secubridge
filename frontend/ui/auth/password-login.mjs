// The server alone creates accounts and validates sessions.
const auth = document.querySelector('.auth');
const notice = document.querySelector('.notice');
const messages = {
  NICKNAME_TAKEN: '중복된 닉네임입니다. 다른 닉네임을 입력해 주세요.', INVALID_DISPLAY_NAME: '닉네임은 2~10자로 입력해 주세요.',
  USERNAME_TAKEN: '중복된 아이디입니다.', INVALID_CREDENTIALS: '아이디 또는 비밀번호를 확인해 주세요.',
  RATE_LIMITED: '시도 횟수가 많습니다. 10분 후 다시 시도해 주세요.',
  INVALID_REQUEST: '아이디는 영문 소문자·숫자·밑줄 4~32자, 비밀번호는 10~256자로 입력해 주세요.',
  ACCOUNT_STORAGE_UNAVAILABLE: '계정 저장소에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.',
  PASSWORD_AUTH_NOT_CONFIGURED: '계정 서버 설정이 준비되지 않았습니다.',
  REQUEST_ORIGIN_REJECTED: '접속 주소를 확인하고 새로고침해 주세요.',
};

async function send(action, data) {
  const response = await fetch('/api/password/' + action, {
    method: 'POST', credentials: 'same-origin', cache: 'no-store',
    headers: {'Content-Type': 'application/json', 'X-SecuBridge-Request': '1'}, body: JSON.stringify(data),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(messages[result.code] || '요청을 처리하지 못했습니다. 입력 내용을 확인해 주세요.');
  return result;
}

const username = (signup) => `<label>아이디${signup ? '<div class="id-row">' : ''}<input name="username" autocomplete="username" required minlength="4" maxlength="32" pattern="[a-z0-9_]{4,32}" placeholder="${signup ? '영문 소문자·숫자·밑줄 4~32자' : '아이디를 입력하세요'}">${signup ? '<button type="button" class="check-id">중복 확인</button></div><span class="id-feedback" aria-live="polite"></span>' : ''}</label>`;
const eye = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>';
const secretField = (name, label, signup) => `<label class="secret-field">${label}<span class="secret-input"><input name="${name}" type="password" autocomplete="${signup ? 'new-password' : 'current-password'}" required ${signup && name === 'password' ? 'minlength="10"' : ''} maxlength="256" placeholder="${name === 'passwordConfirm' ? '비밀번호를 다시 입력하세요' : signup ? '10자 이상 입력해 주세요' : '비밀번호를 입력하세요'}"><button type="button" class="password-toggle" aria-label="${label} 표시" aria-pressed="false" title="${label} 표시">${eye}</button></span>${name === 'passwordConfirm' ? '<span class="password-feedback" aria-live="polite"></span>' : ''}</label>`;

function mount(signup = false) {
  notice.textContent = '';
  auth.innerHTML = `<form class="auth-form">${signup ? '<div class="signup-title">회원가입<button type="button" class="back-login">로그인으로 돌아가기</button></div>' : ''}${username(signup)}${signup ? '<label>닉네임<div class="id-row"><input name="nickname" minlength="2" maxlength="10" required placeholder="닉네임 2~10자"><button type="button" class="check-nickname">중복 확인</button></div><span class="nickname-feedback" aria-live="polite"></span></label>' : ''}${secretField('password', '비밀번호', signup)}${signup ? '<span class="password-length-feedback error" aria-live="polite"></span><p class="password-storage-note">비밀번호는 서버에서 단방향 해시로 저장됩니다.</p>' + secretField('passwordConfirm', '비밀번호 확인', true) + '<label>이메일<div class="email-row"><input name="emailLocal" required maxlength="64" placeholder="이메일 아이디" aria-label="이메일 아이디"><span>@</span><input name="emailDomain" list="email-domains" required maxlength="189" placeholder="직접 입력 또는 선택" aria-label="이메일 주소"><datalist id="email-domains"><option value="gmail.com"><option value="naver.com"><option value="daum.net"><option value="kakao.com"><option value="outlook.com"></datalist></div></label>' : '<div class="checks"><label><input name="remember" type="checkbox">아이디 저장</label><label><input name="keep" type="checkbox">로그인 유지</label></div>'}<button class="provider" type="submit">${signup ? '가입하기' : '로그인'}<span>→</span></button>${signup ? '' : '<div class="auth-links"><button type="button" class="switch-signup">회원가입</button><span>·</span><button type="button" class="recovery">아이디 / 비밀번호 찾기</button></div>'}</form>`;
  const form = auth.querySelector('form');
  const id = form.elements.username;
  if (!signup) {
    try { id.value = localStorage.getItem('sb-remembered-id') || ''; form.elements.remember.checked = !!id.value; } catch { /* Storage can be disabled. */ }
  }
  auth.querySelector('.switch-signup')?.addEventListener('click', () => { history.replaceState(null, '', '/signup'); mount(true); });
  auth.querySelector('.back-login')?.addEventListener('click', () => { history.replaceState(null, '', '/login'); mount(); });
  auth.querySelector('.recovery')?.addEventListener('click', () => { notice.textContent = '계정 복구 기능은 준비 중입니다.'; });
  auth.querySelectorAll('.password-toggle').forEach(button => button.addEventListener('click', () => {
    const input = button.previousElementSibling;
    const visible = input.type === 'password';
    input.type = visible ? 'text' : 'password';
    button.setAttribute('aria-pressed', String(visible));
    button.setAttribute('aria-label', `${input.name === 'passwordConfirm' ? '비밀번호 확인' : '비밀번호'} ${visible ? '숨기기' : '표시'}`);
    button.title = button.getAttribute('aria-label');
  }));
  auth.querySelector('.check-id')?.addEventListener('click', async (event) => {
    const feedback = auth.querySelector('.id-feedback');
    const candidate = id.value;
    if (!id.reportValidity()) return;
    const button = event.currentTarget; button.disabled = true;
    try {
      const result = await send('availability', {username: candidate});
      if (id.value !== candidate || !feedback.isConnected) return;
      feedback.className = 'id-feedback ' + (result.available ? 'success' : 'error');
      feedback.textContent = result.available ? '사용 가능한 아이디입니다.' : '중복된 아이디입니다.';
    } catch (error) { if (feedback.isConnected) { feedback.className = 'id-feedback error'; feedback.textContent = error.message; } }
    finally { button.disabled = false; }
  });
  id.addEventListener('input', () => { const feedback = auth.querySelector('.id-feedback'); if (feedback) feedback.textContent = ''; });
  if (signup) {
    const nickname = form.elements.nickname;
    const feedback = form.querySelector('.nickname-feedback');
    nickname.addEventListener('input', () => { feedback.textContent = ''; });
    form.querySelector('.check-nickname').addEventListener('click', async event => {
      if (!nickname.reportValidity()) return;
      const candidate = nickname.value, button = event.currentTarget;
      button.disabled = true;
      try {
        const result = await send('nickname-availability', {nickname:candidate});
        if (nickname.value !== candidate || !feedback.isConnected) return;
        feedback.className = 'nickname-feedback ' + (result.available ? 'success' : 'error');
        feedback.textContent = result.available ? '사용 가능한 닉네임입니다.' : messages.NICKNAME_TAKEN;
      } catch (error) { if (nickname.value === candidate) { feedback.className = 'nickname-feedback error'; feedback.textContent = error.message; } }
      finally { button.disabled = false; }
    });
    const check = () => {
      form.querySelector('.password-length-feedback').textContent = form.elements.password.value.length > 0 && form.elements.password.value.length < 10 ? '비밀번호를 10자 이상 입력해 주세요.' : '';
      const matched = form.elements.password.value === form.elements.passwordConfirm.value;
      const feedback = auth.querySelector('.password-feedback');
      form.elements.passwordConfirm.setCustomValidity(matched ? '' : '비밀번호가 일치하지 않습니다.');
      feedback.className = 'password-feedback ' + (matched ? 'success' : 'error');
      feedback.textContent = form.elements.passwordConfirm.value ? (matched ? '비밀번호가 일치합니다.' : '비밀번호가 일치하지 않습니다.') : '';
    };
    form.elements.password.addEventListener('input', check);
    form.elements.passwordConfirm.addEventListener('input', check);
  }
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const button = form.querySelector('[type=submit]');
    if (button.disabled) return;
    button.disabled = true; notice.textContent = '';
    try {
      if (signup) {
        await send('signup', {username: id.value, nickname: form.elements.nickname.value.trim(), password: form.elements.password.value,
          passwordConfirm: form.elements.passwordConfirm.value,
          email: form.elements.emailLocal.value.trim() + '@' + form.elements.emailDomain.value.trim()});
        form.reset();
        auth.innerHTML = '<section class="signup-complete" tabindex="-1"><span class="login-label">ACCOUNT CREATED</span><h2>회원가입이 완료되었습니다.</h2><p>가입한 아이디와 비밀번호로 로그인해 주세요.</p><button class="provider" type="button">로그인으로 이동<span>→</span></button></section>';
        auth.querySelector('section').focus();
        auth.querySelector('button').addEventListener('click', () => { history.replaceState(null, '', '/login'); mount(); });
      } else {
        await send('login', {username: id.value, password: form.elements.password.value, keep: form.elements.keep.checked});
        try { if (form.elements.remember.checked) localStorage.setItem('sb-remembered-id', id.value); else localStorage.removeItem('sb-remembered-id'); } catch { /* Session uses HttpOnly cookie. */ }
        form.elements.password.value = '';
        window.location.assign('/demo?theme=dark');
      }
    } catch (error) { notice.textContent = error.message || '서버 연결을 확인해 주세요.'; }
    finally { button.disabled = false; }
  });
}

async function mountAccount() {
  try {
    document.body.classList.add('account-page');
    document.title = '시큐브릿지 · 프로필';
    document.querySelector('.top a').textContent = 'SecuBridge / 프로필';
    document.querySelector('.top a').href = '/demo';
    document.querySelector('.login > .login-label').textContent = 'ACCOUNT SETTINGS';
    const response = await fetch('/api/password/me', {credentials: 'same-origin', cache: 'no-store'});
    if (!response.ok) throw new Error('계정 정보를 불러오지 못했습니다.');
    const result = await response.json();
    if (!result.authenticated) { location.replace('/login'); return; }
    document.querySelector('.description').textContent = '사진과 닉네임을 바꾸고 계정 정보를 관리하세요. 로그인·프로필 변경·주요 화면 이용 시각은 관리자 활동 기록에 저장됩니다.';
    const profileResponse = await fetch('/api/password/profile', {credentials:'same-origin', cache:'no-store'});
    if (!profileResponse.ok) throw new Error('프로필을 불러오지 못했습니다.');
    const profile = await profileResponse.json();
    auth.innerHTML = `<section class="account-profile"><div class="profile-head"><span class="profile-avatar" id="profile-avatar" aria-hidden="true"></span><div><span class="login-label">MY PROFILE</span><h2>프로필</h2><p>나를 나타내는 사진과 닉네임을 설정하세요.</p></div></div><div class="profile-editor"><div class="avatar-controls"><button class="profile-file" id="avatar-choose" type="button">사진 변경</button><input id="avatar-file" type="file" accept="image/png,image/jpeg" hidden aria-label="프로필 사진 파일"><button id="avatar-remove" type="button">기본 프로필</button><small>PNG·JPG, 256KB 이하</small></div><form id="display-form"><label>닉네임<input name="displayName" minlength="2" maxlength="10" required aria-describedby="nickname-hint nickname-save-feedback"></label><small id="nickname-hint">다른 회원과 구분되는 닉네임을 사용해 주세요. 2~10자</small><p id="nickname-save-feedback" role="status"></p><button type="submit">닉네임 저장</button></form><div class="profile-details"><div><small>아이디</small><strong id="account-name"></strong></div><div><small>이메일</small><strong id="account-email"></strong></div></div><details class="email-change"><summary>이메일 변경</summary><form id="email-form"><label>새 이메일<input name="email" type="email" maxlength="254" required autocomplete="email"></label><label>현재 비밀번호<input name="password" type="password" required autocomplete="current-password"></label><button type="submit">이메일 저장</button></form></details></div><div class="profile-actions"><a class="provider" href="/demo"><span class="provider-label">작업 공간으로 이동</span><span class="provider-arrow" aria-hidden="true">→</span></a><a class="provider secondary-action" href="/demo?admin=1"><span class="provider-label">관리자 권한 관리</span><span class="provider-arrow" aria-hidden="true">→</span></a><button class="profile-logout" id="logout" type="button">로그아웃</button></div></section>`;
    const avatar = document.getElementById('profile-avatar');
    function showAvatar() { avatar.textContent=''; avatar.style.backgroundImage=profile.hasAvatar ? `url('/api/password/avatar?v=${Date.now()}')` : "url('/demo/assets/secubridge-logo.png')"; avatar.style.backgroundSize=profile.hasAvatar ? 'cover' : '80%'; avatar.style.backgroundRepeat='no-repeat'; avatar.style.backgroundPosition='center'; }
    showAvatar();
    document.getElementById('account-name').textContent = profile.username;
    document.getElementById('account-email').textContent = profile.email;
    const nameForm = document.getElementById('display-form');
    document.getElementById('avatar-choose').addEventListener('click', () => document.getElementById('avatar-file').click());
    nameForm.elements.displayName.value = profile.displayName || profile.username;
    const nicknameFeedback = document.getElementById('nickname-save-feedback');
    nameForm.elements.displayName.addEventListener('input', () => { nicknameFeedback.textContent = ''; });
    nameForm.addEventListener('submit', async event => {
      event.preventDefault();
      const button = nameForm.querySelector('button'), candidate = nameForm.elements.displayName.value.trim();
      if (button.disabled) return;
      button.disabled = true;
      try {
        await updateProfile({displayName:candidate}); profile.displayName = candidate;
        if (nameForm.elements.displayName.value.trim() === candidate) {
          nicknameFeedback.className = 'success'; nicknameFeedback.textContent = '닉네임을 저장했습니다.';
        }
      } catch (error) {
        if (nameForm.elements.displayName.value.trim() === candidate) {
          nicknameFeedback.className = 'error'; nicknameFeedback.textContent = error.message;
        }
      } finally { button.disabled = false; }
    });
    document.getElementById('avatar-file').addEventListener('change', async event => { const file=event.target.files[0]; if (!file) return; if (file.size>262144 || !['image/png','image/jpeg'].includes(file.type)) { notice.textContent='PNG·JPG 사진을 256KB 이하로 선택해 주세요.'; return; } try { await avatarRequest('PUT',file); profile.hasAvatar=true; showAvatar(); notice.textContent='사진을 저장했습니다.'; } catch(error) { notice.textContent=error.message; } });
    document.getElementById('avatar-remove').addEventListener('click', async () => { try { await avatarRequest('DELETE'); profile.hasAvatar=false; showAvatar(); notice.textContent='기본 프로필로 변경했습니다.'; } catch(error) { notice.textContent=error.message; } });
    const emailForm=document.getElementById('email-form');
    emailForm.addEventListener('submit', async event => { event.preventDefault(); try { await updateProfile({email:emailForm.elements.email.value.trim(),password:emailForm.elements.password.value}); profile.email=emailForm.elements.email.value.trim(); document.getElementById('account-email').textContent=profile.email; emailForm.reset(); emailForm.closest('details').open = false; notice.textContent='이메일을 저장했습니다.'; } catch(error) { notice.textContent=error.message; } });
    document.getElementById('logout').addEventListener('click', async () => {
      try { await send('logout', {}); location.replace('/login'); } catch (error) { notice.textContent = error.message; }
    });
  } catch (error) { notice.textContent = error.message; }
}
async function updateProfile(body) {
  const response=await fetch('/api/password/profile',{method:'PUT',credentials:'same-origin',headers:{'Content-Type':'application/json','X-SecuBridge-Request':'1'},body:JSON.stringify(body)});
  if (!response.ok) { const data=await response.json(); throw new Error(({INVALID_CREDENTIALS:'현재 비밀번호가 맞지 않습니다.',INVALID_EMAIL:'이메일 형식을 확인해 주세요.',INVALID_DISPLAY_NAME:messages.INVALID_DISPLAY_NAME,NICKNAME_TAKEN:messages.NICKNAME_TAKEN})[data.code] || '저장하지 못했습니다.'); }
}
async function avatarRequest(method,body) {
  const response=await fetch('/api/password/avatar',{method,credentials:'same-origin',headers:{'X-SecuBridge-Request':'1'},body});
  if (!response.ok) throw new Error('사진을 처리하지 못했습니다. PNG·JPG, 256KB 이하인지 확인해 주세요.');
}
if (location.pathname === '/account') mountAccount(); else mount(location.pathname === '/signup');
document.querySelectorAll('[data-theme]').forEach(button => button.addEventListener('click', () => {
  const light = button.dataset.theme === 'light';
  document.body.classList.toggle('light', light);
  document.querySelector('.logo').src = '/demo/assets/secubridge-logo' + (light ? '-light' : '') + '.png';
  document.querySelectorAll('[data-theme]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
}));
const details = [['01 / EVIDENCE', '출처에서 시작하는 확인.', '어떤 기준에서 출발했는지, 근거를 따라 확인해요.'], ['02 / REMEDIATION', '변화에 이유를 더하다.', '무엇을 어떻게 수정할지, 적용 조건과 함께 살펴봐요.'], ['03 / REVIEW', '검토할 수 있는 기록으로.', '재검사와 승인에 필요한 기록을 이어서 확인해요.']];
document.querySelectorAll('[data-choice]').forEach(button => button.addEventListener('click', () => {
  const n = Number(button.dataset.choice);
  document.querySelectorAll('[data-choice]').forEach((item, i) => item.classList.toggle('active', i === n));
  document.querySelectorAll('.card').forEach((item, i) => item.classList.toggle('selected', i === n));
  ['detail-label', 'detail-title', 'detail-copy'].forEach((id, i) => document.getElementById(id).textContent = details[n][i]);
}));
