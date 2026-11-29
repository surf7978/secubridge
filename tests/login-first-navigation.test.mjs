import {test} from 'node:test';
import assert from 'node:assert/strict';
import { GET } from '../frontend/account/app/route.ts';
import { accountEntryState, loginEntryRedirect } from '../frontend/account/server/account-entry-state.mjs';
import { dashboardRedirect } from '../frontend/account/server/landing-entry.mjs';

test('root redirects to login instead of the dashboard', async () => {
  const result = await GET(new Request('https://example.test/'));
  assert.equal(result.status, 307);
  assert.equal(result.headers.get('location'), 'https://example.test/login');
});
test('guest cannot enter the hosted dashboard', () => {
  assert.equal(dashboardRedirect(false), '/login');
  assert.equal(loginEntryRedirect('login', accountEntryState(null, null)), null);
});
test('registered session enters dashboard directly', () => {
  assert.equal(loginEntryRedirect('login', accountEntryState({userId:'a'}, {displayName:'A'})), '/demo');
  assert.equal(dashboardRedirect(true), null);
});
test('profile registration and storage errors do not bypass entry', () => {
  assert.equal(loginEntryRedirect('login', accountEntryState({userId:'a'}, null)), null);
  assert.equal(loginEntryRedirect('login', accountEntryState({userId:'a'}, null, true)), null);
  assert.equal(loginEntryRedirect('signup', 'returning'), null);
});
