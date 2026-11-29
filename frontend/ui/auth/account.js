/* The server owns identity and sessions. This file only renders account state. */
(() => {
  const hosted = Boolean(document.querySelector('meta[name="secubridge-account-api"]'));
  const base = hosted ? '' : 'https://secubridge-team-demo.govlgh777.chatgpt.site';
  const guest = document.querySelector('#account-guest');
  const menu = document.querySelector('#account-menu');
  const name = document.querySelector('#sidebar-profile-name');
  const role = document.querySelector('#sidebar-profile-role');
  const avatar = document.querySelector('#sidebar-profile-avatar');
  const approvalLink = document.querySelector('.approval-link');
  const adminLink = document.querySelector('#account-admin-link');
  document.querySelectorAll('[data-account-link]').forEach(link => {
    link.href = base + '/' + link.dataset.accountLink;
    if (!hosted) {
      link.target = '_blank'; link.rel = 'noopener noreferrer';
      link.title = '공개 계정 사이트를 새 탭으로 엽니다. 로컬 화면에는 로그인 상태가 적용되지 않습니다.';
      link.textContent = link.textContent.trim() + ' ↗';
      link.addEventListener('click', () => {
        let note = document.querySelector('#account-local-notice');
        if (!note) {
          note = document.createElement('p'); note.id = 'account-local-notice';
          note.className = 'account-local-notice'; note.setAttribute('role', 'status');
          guest.append(note);
        }
        note.textContent = '공개 계정 사이트를 새 탭으로 열었어요. 이 로컬 화면에는 로그인 상태가 적용되지 않습니다.';
      });
    }
  });
  const logout = document.querySelector('#account-logout');
  logout.href = base + '/signout-with-chatgpt?return_to=%2Fdemo';
  logout.addEventListener('click', () => window.dispatchEvent(new Event('secubridge:account-change')));
  document.addEventListener('click', event => { if (!menu.contains(event.target)) menu.open = false; });
  menu.addEventListener('keydown', event => {
    if (event.key === 'Escape') { menu.open = false; menu.querySelector('summary').focus(); }
  });
  if (!hosted) return;
  fetch('/api/account', { credentials: 'same-origin', cache: 'no-store' })
    .then(async response => { if (!response.ok) throw Error('unavailable'); return response.json(); })
    .then(data => {
      if (!data.authenticated) return;
      guest.hidden = true; menu.hidden = false;
      const label = data.user.name, initial = [...label][0] || 'U';
      document.querySelector('#account-display-name').textContent = label;
      document.querySelector('#account-display-email').textContent = data.user.email;
      document.querySelector('#account-avatar').textContent = initial;
      name.textContent = label; avatar.textContent = initial;
      role.textContent = data.registered ? '시큐브릿지 회원' : '프로필 등록 필요';
      const profileLink = document.querySelector('#account-profile-link');
      profileLink.href = data.registered ? '/account' : '/signup';
      profileLink.textContent = data.registered ? '내 계정' : '회원가입 마무리';
      if (adminLink) adminLink.hidden = false;
      fetch('/api/admin/session', { credentials: 'same-origin', cache: 'no-store' })
        .then(response => response.ok ? response.json() : { admin: false })
        .then(session => { if (approvalLink) approvalLink.hidden = !session.admin; })
        .catch(() => { if (approvalLink) approvalLink.hidden = true; });
      window.dispatchEvent(new Event('secubridge:account-change'));
    })
    .catch(() => { role.textContent = '계정 연결을 확인해 주세요'; });
})();
