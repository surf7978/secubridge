const form = document.getElementById('admin-form');
const active = document.getElementById('admin-active');
const message = document.getElementById('admin-message');
async function call(method, body) {
  const response = await fetch('/api/password/admin', {method, credentials: 'same-origin', cache: 'no-store',
    headers: body ? {'Content-Type': 'application/json', 'X-SecuBridge-Request': '1'} :
      (method === 'DELETE' ? {'X-SecuBridge-Request': '1'} : {}),
    body: body && JSON.stringify(body)});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw Error(data.code || '관리자 상태를 확인하지 못했습니다.');
  return data;
}
function render(admin) { form.hidden = admin; active.hidden = !admin; }
try {
  const state = await call('GET');
  render(state.admin);
  if (!state.configured) message.textContent = '관리자 코드가 서버에 아직 설정되지 않았습니다.';
} catch (error) {message.textContent = error.message;}
form.addEventListener('submit', async event => {
  event.preventDefault();
  const button = form.querySelector('button'); button.disabled = true;
  const code = form.elements.code.value;
  try { await call('POST', {code}); render(true); message.textContent = ''; }
  catch (error) {message.textContent = error.message === 'INVALID_ADMIN_CODE' ? '관리자 코드가 올바르지 않습니다.' : error.message;}
  finally {form.elements.code.value = ''; button.disabled = false;}
});
document.getElementById('revoke').addEventListener('click', async () => {
  try {await call('DELETE'); render(false); message.textContent = '관리자 권한을 해제했습니다.';}
  catch (error) {message.textContent = error.message;}
});
