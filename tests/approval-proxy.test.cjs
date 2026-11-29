const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require(process.env.ACCOUNT_TYPESCRIPT_PATH || 'typescript');
const file = path.join(__dirname, '../frontend/account/app/api/remediation/answer/route.ts');
const source = fs.readFileSync(file, 'utf8').replace(/^import .*;\r?\n/gm, '');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
function load(user, admin, fetcher) {
  const exports = {};
  new Function('exports', 'env', 'getChatGPTUser', 'hasAdminSession', 'fetch', js)(
    exports, {}, async () => user, async () => admin, fetcher);
  return exports;
}
const request = () => new Request('https://site.test/api/remediation/answer', {
  method: 'POST', headers: { Authorization: 'Bearer reviewer-token', 'Content-Type': 'application/json' },
  body: '{}',
});

test('approval proxy requires both login and administrator before upstream calls', async () => {
  const forbidden = () => assert.fail('Unauthorized request reached upstream');
  assert.equal((await load(null, false, forbidden).POST(request())).status, 401);
  assert.equal((await load({ userId: 'user' }, false, forbidden).POST(request())).status, 403);
});

test('approval proxy preserves reviewer token and refuses upstream redirects', async () => {
  const api = load({ userId: 'admin' }, true, async (url, init) => {
    assert.equal(url.pathname, '/v1/remediation/answer');
    assert.equal(init.headers.authorization, 'Bearer reviewer-token');
    assert.equal(init.redirect, 'manual');
    return new Response(null, { status: 302, headers: { Location: 'https://other.test' } });
  });
  const response = await api.POST(request());
  assert.equal(response.status, 502);
  assert.equal(response.headers.get('location'), null);
});
