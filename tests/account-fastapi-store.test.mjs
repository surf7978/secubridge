import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createFastAPIProfileStore } from '../frontend/account/server/fastapi-profile-store.mjs';
const url = 'https://proj3-d-179014930688.asia-northeast3.run.app';
const secret = 'test-only-account-secret-at-least-32-bytes';
test('bridge scopes identity and sends only display name', async () => {
  const store = createFastAPIProfileStore({ url, secret, fetcher: async (target, init) => {
    assert.equal(target.pathname, '/v1/account/profile');
    const claims = JSON.parse(Buffer.from(init.headers.Authorization.split('.')[1], 'base64url'));
    assert.equal(claims.sub, 'a');
    assert.equal(claims.aud, 'secubridge-account');
    assert.equal(claims.exp - claims.iat, 30);
    assert.deepEqual(JSON.parse(init.body), { displayName: 'A' });
    return Response.json({ profile: { userId: 'a', displayName: 'A' }, created: true });
  }});
  assert.equal((await store.createProfile('a', 'A')).created, true);
});
test('foreign identity and upstream failure fail closed', async () => {
  const store = createFastAPIProfileStore({ url, secret,
    fetcher: async () => Response.json({ profile: { userId: 'b' } }) });
  await assert.rejects(store.getProfile('a'), /Invalid account response/);
  const failed = createFastAPIProfileStore({ url, secret,
    fetcher: async () => new Response('private error', { status: 503 }) });
  await assert.rejects(failed.getProfile('a'), /Account storage unavailable/);
});
