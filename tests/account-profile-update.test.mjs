import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createAccountHandlers } from '../frontend/account/server/account-handler.mjs';
import { createFastAPIProfileStore } from '../frontend/account/server/fastapi-profile-store.mjs';

test('PATCH uses authenticated identity and preserves the existing write guards', async () => {
  const writes = [];
  const handlers = createAccountHandlers({
    getUser: async () => ({ userId: 'owner', email: 'owner@example.test' }),
    updateProfile: async (id, name) => { writes.push([id, name]); return { displayName: name }; },
  });
  const request = (body, origin = 'https://site.test') => new Request('https://site.test/api/account', {
    method: 'PATCH', headers: { Origin: origin, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  assert.equal((await handlers.POST(request({ displayName: '  새 이름  ' }))).status, 200);
  assert.deepEqual(writes, [['owner', '새 이름']]);
  assert.equal((await handlers.POST(request({ displayName: 'B', userId: 'other' }))).status, 400);
  assert.equal((await handlers.POST(request({ displayName: 'B' }, 'https://other.test'))).status, 403);
  assert.equal(writes.length, 1);
});

test('profile adapter sends PATCH and refuses redirects', async () => {
  const config = { url: 'https://proj3-d-179014930688.asia-northeast3.run.app',
    secret: 'test-only-account-secret-at-least-32-bytes' };
  const store = createFastAPIProfileStore({ ...config, fetcher: async (_, init) => {
    assert.equal(init.method, 'PATCH');
    assert.equal(init.redirect, 'manual');
    assert.deepEqual(JSON.parse(init.body), { displayName: 'Name' });
    return Response.json({ profile: { userId: 'owner', displayName: 'Name' } });
  } });
  assert.equal((await store.updateProfile('owner', 'Name')).displayName, 'Name');
  const redirected = createFastAPIProfileStore({ ...config,
    fetcher: async () => new Response(null, { status: 302, headers: { Location: 'https://other.test' } }) });
  await assert.rejects(redirected.getProfile('owner'), /Account storage unavailable/);
});
