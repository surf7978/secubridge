import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createAccountHandlers } from '../frontend/account/server/account-handler.mjs';

function fixture() {
  let user = null, unavailable = false;
  const profiles = new Map();
  const handlers = createAccountHandlers({
    getUser: async () => user,
    getProfile: async id => { if (unavailable) throw Error('database unavailable'); return profiles.get(id) ?? null; },
    createProfile: async (id, displayName) => {
      if (unavailable) throw Error('database unavailable');
      const created = !profiles.has(id);
      if (created) profiles.set(id, { userId: id, displayName });
      return { profile: profiles.get(id), created };
    },
  });
  return { handlers, profiles,
    login: id => { user = { userId: id, email: `${id}@example.test`, fullName: null }; },
    fail: () => { unavailable = true; },
  };
}
const request = (body, headers = {}) => new Request('https://site.example/api/account', {
  method: 'POST', headers: { Origin: 'https://site.example', 'Content-Type': 'application/json', ...headers },
  body: typeof body === 'string' ? body : JSON.stringify(body),
});

test('anonymous viewing is public while profile creation requires identity', async () => {
  const f = fixture(), response = await f.handlers.GET();
  assert.deepEqual(await response.json(), { authenticated: false });
  assert.match(response.headers.get('cache-control'), /private, no-store/);
  assert.equal((await f.handlers.POST(request({ displayName: 'Guest' }))).status, 401);
  assert.equal(f.profiles.size, 0);
});
test('authenticated registration stores the stable user key and survives re-login', async () => {
  const f = fixture(); f.login('member-a');
  assert.equal((await (await f.handlers.GET()).json()).registered, false);
  const first = await f.handlers.POST(request({ displayName: '  개발자 A  ' }));
  assert.equal(first.status, 201);
  assert.equal((await first.json()).user.name, '개발자 A');
  f.login('member-a');
  const data = await (await f.handlers.GET()).json();
  assert.equal(data.user.name, '개발자 A');
  assert.equal(data.registered, true);
  assert.equal(JSON.stringify(data).includes('userId'), false);
  assert.equal(f.profiles.get('member-a').displayName, '개발자 A');
});
test('a repeated signup does not create or overwrite a second profile', async () => {
  const f = fixture(); f.login('member-a');
  await f.handlers.POST(request({ displayName: 'Original' }));
  const response = await f.handlers.POST(request({ displayName: 'Replacement' }));
  assert.equal(response.status, 200);
  assert.equal((await response.json()).user.name, 'Original');
  assert.equal(f.profiles.size, 1);
});
test('two identities only read and write their own profile', async () => {
  const f = fixture(); f.login('member-a');
  await f.handlers.POST(request({ displayName: 'Member A' }));
  f.login('member-b');
  assert.equal((await (await f.handlers.GET()).json()).registered, false);
  await f.handlers.POST(request({ displayName: 'Member B' }));
  assert.equal((await (await f.handlers.GET()).json()).user.name, 'Member B');
  f.login('member-a');
  assert.equal((await (await f.handlers.GET()).json()).user.name, 'Member A');
});
test('client-supplied ownership and email are rejected', async () => {
  const f = fixture(); f.login('member-a');
  for (const extra of [{ userId: 'member-b' }, { email: 'other@example.test' }]) {
    assert.equal((await f.handlers.POST(request({ displayName: 'Name', ...extra }))).status, 400);
  }
  assert.equal(f.profiles.size, 0);
});
test('cross-origin and non-JSON writes are rejected without database writes', async () => {
  const f = fixture(); f.login('member-a');
  assert.equal((await f.handlers.POST(request({ displayName: 'Name' }, { Origin: 'https://other.example' }))).status, 403);
  assert.equal((await f.handlers.POST(request({ displayName: 'Name' }, { Origin: '' }))).status, 403);
  assert.equal((await f.handlers.POST(request({ displayName: 'Name' }, { 'Content-Type': 'text/plain' }))).status, 400);
  assert.equal(f.profiles.size, 0);
});
test('malformed payloads, empty/long/control-character names are rejected', async () => {
  const f = fixture(); f.login('member-a');
  for (const payload of ['{', 'null', '[]', '{}', '{"displayName":3}', { displayName: '' },
    { displayName: '  ' }, { displayName: '가'.repeat(41) }, { displayName: 'A\u0000B' }]) {
    assert.equal((await f.handlers.POST(request(payload))).status, 400);
  }
  assert.equal(f.profiles.size, 0);
});
test('body reading is bounded even without a content-length header', async () => {
  const f = fixture(); f.login('member-a');
  assert.equal((await f.handlers.POST(request('x'.repeat(1025)))).status, 413);
  assert.equal((await f.handlers.POST(request('{}', { 'Content-Length': '2048' }))).status, 413);
  assert.equal(f.profiles.size, 0);
});
test('database failure returns an actionable error and never fake success', async () => {
  const f = fixture(); f.login('member-a'); f.fail();
  const get = await f.handlers.GET(), post = await f.handlers.POST(request({ displayName: 'Name' }));
  assert.equal(get.status, 503); assert.equal(post.status, 503);
  assert.equal((await post.json()).registered, undefined);
  assert.equal(f.profiles.size, 0);
});
