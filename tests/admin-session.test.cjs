const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
// The existing hosting checkout supplies TypeScript for this source-restoration check.
const ts = require(process.env.ACCOUNT_TYPESCRIPT_PATH || 'typescript');
const source = fs.readFileSync(path.join(__dirname, '../frontend/account/app/admin-auth.ts'), 'utf8')
  .replace('import { env } from "cloudflare:workers";', '');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
function load(env) {
  const exports = {};
  new Function('exports', 'env', js)(exports, env);
  return exports;
}

test('admin cookie is bound to its user, signed and expiring', async () => {
  const api = load({ ADMIN_ACCESS_CODE: 'test-only-admin-code-at-least-20' });
  const cookie = await api.createAdminCookie('owner');
  assert.match(cookie, /HttpOnly; Secure; SameSite=Lax/);
  const request = value => new Request('https://site.test', { headers: { cookie: value } });
  assert.equal(await api.hasAdminSession(request(cookie), 'owner'), true);
  assert.equal(await api.hasAdminSession(request(cookie), 'other'), false);
  assert.equal(await api.hasAdminSession(request(cookie.replace('sb_admin_session=', 'sb_admin_session=X')), 'owner'), false);
  const original = Date.now;
  try {
    Date.now = () => original() + 9 * 60 * 60 * 1000;
    assert.equal(await api.hasAdminSession(request(cookie), 'owner'), false);
  } finally { Date.now = original; }
});

test('missing configuration never grants admin access', async () => {
  const api = load({});
  assert.equal(api.adminCodeConfigured(), false);
  assert.equal(await api.verifyAdminCode('anything'), false);
  assert.equal(await api.hasAdminSession(new Request('https://site.test'), 'owner'), false);
});
