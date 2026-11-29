import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createPasswordProxy} from '../frontend/account/server/password-proxy.mjs';

const site = 'https://secubridge-team-demo.govlgh777.chatgpt.site';
const backend = 'https://password-login---proj3-d-npjhzxlslq-du.a.run.app';
const cookie = '__Host-sb_session=' + 'a'.repeat(43);
const post = (path, headers = {}, body = '{}') => new Request(site + path, {
  method: 'POST', headers: {'Origin': site, 'Content-Type': 'application/json', 'X-SecuBridge-Request': '1', ...headers}, body,
});

test('proxy validates site origin, forwards only session, rewrites Origin, keeps HttpOnly cookie', async () => {
  let sent;
  const gateway = createPasswordProxy({backendOrigin: backend, siteOrigin: site, fetchImpl: async (url, init) => {
    sent = {url, ...init};
    return Response.json({authenticated: true}, {headers: {'Set-Cookie': cookie + '; Path=/; Secure; HttpOnly; SameSite=Lax'}});
  }});
  const response = await gateway.handle(post('/api/password/login', {'Cookie': 'platform_secret=private; ' + cookie, 'Authorization': 'Bearer untrusted', 'oai-authenticated-user-id': 'forged'}));
  assert.equal(sent.headers.get('cookie'), cookie);
  assert.equal(sent.headers.get('origin'), backend);
  assert.equal(sent.headers.get('authorization'), null);
  assert.equal(sent.headers.get('oai-authenticated-user-id'), null);
  assert.match(response.headers.get('set-cookie'), /HttpOnly/);
  assert.match(response.headers.get('cache-control'), /no-store/);
});

test('cross origin, unknown paths, overlarge request and upstream redirect are blocked', async () => {
  let calls = 0;
  const gateway = createPasswordProxy({backendOrigin: backend, siteOrigin: site, fetchImpl: async () => {calls++; return new Response(null, {status: 302, headers: {Location: 'https://evil.example'}});}});
  assert.equal((await gateway.handle(post('/api/password/login', {Origin: 'https://evil.example'}))).status, 403);
  assert.equal((await gateway.handle(new Request(site + '/internal'))).status, 404);
  assert.equal((await gateway.handle(post('/api/password/login', {}, 'x'.repeat(4097)))).status, 413);
  assert.equal(calls, 0);
  assert.equal((await gateway.handle(post('/api/password/login'))).status, 502);
});

test('dashboard gates on server session and preserves existing HTML', async () => {
  let authenticated = false;
  const gateway = createPasswordProxy({backendOrigin: backend, siteOrigin: site, fetchImpl: async () => Response.json({authenticated})});
  const req = new Request(site + '/demo');
  assert.equal((await gateway.dashboard(req, 'original')).headers.get('location'), '/login');
  authenticated = true;
  const response = await gateway.dashboard(req, '<h1>existing dashboard</h1><script src="/demo/assets/account.js?v=2"></script>');
  assert.match(await response.text(), /existing dashboard.*password-account.mjs/);
});

test('relative redirect stays on site and session without Domain is retained', async () => {
  const gateway = createPasswordProxy({backendOrigin: backend, siteOrigin: site, fetchImpl: async () => new Response(null, {status: 303, headers: {Location: backend + '/demo?theme=dark', 'Set-Cookie': cookie + '; Domain=example.com'}})});
  const response = await gateway.handle(new Request(site + '/login'));
  assert.equal(response.headers.get('location'), '/demo?theme=dark');
  assert.equal(response.headers.get('set-cookie'), null);
});
