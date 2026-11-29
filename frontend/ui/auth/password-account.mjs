const logout = async () => {
  const response = await fetch('/api/password/logout', {method: 'POST', credentials: 'same-origin',
    headers: {'Content-Type': 'application/json', 'X-SecuBridge-Request': '1'}, body: '{}'});
  if (response.ok) location.replace('/login');
  else alert('로그아웃하지 못했습니다. 다시 시도해 주세요.');
};
async function refresh() {
  try {
    const response = await fetch('/api/password/me', {credentials: 'same-origin', cache: 'no-store'});
    if (!response.ok) throw new Error('계정 서버에 연결하지 못했습니다.');
    const data = await response.json();
    if (!data.authenticated) { location.replace('/login'); return; }
    const profile = await fetch('/api/password/profile', {credentials:'same-origin', cache:'no-store'})
      .then(response => response.ok ? response.json() : null).catch(() => null);
    const name = profile?.displayName || data.user.username;
    document.getElementById('account-guest').hidden = true;
    document.getElementById('account-menu').hidden = false;
    for (const id of ['account-display-name', 'sidebar-profile-name']) document.getElementById(id).textContent = name;
    for (const id of ['account-avatar', 'sidebar-profile-avatar']) {
      const avatar = document.getElementById(id);
      avatar.textContent = profile?.hasAvatar ? '' : name[0].toUpperCase();
      avatar.style.backgroundImage = profile?.hasAvatar ? `url('/api/password/avatar?v=${Date.now()}')` : '';
      avatar.style.backgroundSize = 'cover'; avatar.style.backgroundPosition = 'center';
    }
    document.getElementById('account-display-email').textContent = data.user.email;
    document.getElementById('sidebar-profile-role').textContent = '권한 확인 중';
    document.getElementById('account-profile-link').href = '/account';
    const adminLink = document.getElementById('account-admin-link');
    if (adminLink) {adminLink.hidden = false; adminLink.href = '/admin';}
    const admin = await fetch('/api/password/admin', {credentials: 'same-origin', cache: 'no-store'})
      .then(response => response.ok ? response.json() : {admin: false}).catch(() => ({admin: false}));
    document.getElementById('sidebar-profile-role').textContent = admin.admin ? '시큐브릿지 관리자' : '시큐브릿지 회원';
    document.querySelectorAll('.approval-link').forEach(item => item.hidden = !admin.admin);
    const activityButton = document.getElementById('member-activity-open');
    if (activityButton) activityButton.hidden = !admin.admin;
    const link = document.getElementById('account-logout');
    link.href = '#'; link.onclick = event => {event.preventDefault(); logout();};
  } catch (error) { document.getElementById('sidebar-profile-role').textContent = error.message; }
}
refresh();
window.addEventListener('pageshow', event => {if (event.persisted) refresh();});
