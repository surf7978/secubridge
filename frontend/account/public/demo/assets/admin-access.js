(() => {
  const form = document.querySelector('#admin-code-form');
  const code = document.querySelector('#admin-code');
  const entry = document.querySelector('#admin-entry');
  const active = document.querySelector('#admin-active');
  const message = document.querySelector('#admin-message');
  const submit = form.querySelector('button[type="submit"]');

  function say(text, kind = '') {
    message.textContent = text;
    message.dataset.kind = kind;
  }
  function render(isAdmin) {
    entry.hidden = isAdmin;
    active.hidden = !isAdmin;
    document.querySelectorAll('.approval-link').forEach(link => { link.hidden = !isAdmin; });
  }
  async function refresh() {
    try {
      const response = await fetch('/api/admin/session', { credentials: 'same-origin', cache: 'no-store' });
      const result = response.ok ? await response.json() : { admin: false };
      render(Boolean(result.admin));
    } catch {
      render(false);
      say('관리자 인증 상태를 확인하지 못했습니다. 다시 불러와 주세요.', 'error');
    }
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!code.value || submit.disabled) return;
    submit.disabled = true;
    say('관리자 코드를 확인하고 있습니다.');
    try {
      const response = await fetch('/api/admin/session', {
        method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: code.value }),
      });
      const result = await response.json().catch(() => ({}));
      code.value = '';
      if (!response.ok) throw Error(result.error || '관리자 인증을 완료하지 못했습니다.');
      render(true);
      say('관리자 인증이 완료됐습니다.', 'success');
    } catch (error) {
      code.value = '';
      say(error.message || '관리자 인증을 완료하지 못했습니다.', 'error');
      code.focus();
    } finally { submit.disabled = false; }
  });

  document.querySelector('#admin-revoke').addEventListener('click', async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const response = await fetch('/api/admin/session', { method: 'DELETE', credentials: 'same-origin', cache: 'no-store' });
      if (!response.ok) throw Error('관리자 권한을 해제하지 못했습니다.');
      render(false);
      say('이 브라우저의 관리자 권한을 해제했습니다.', 'success');
    } catch (error) { say(error.message || '관리자 권한을 해제하지 못했습니다.', 'error'); }
    finally { button.disabled = false; }
  });

  refresh();
})();
