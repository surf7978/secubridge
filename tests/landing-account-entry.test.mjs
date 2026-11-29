import { test } from 'node:test';
import assert from 'node:assert/strict';
import { landingForAccount, dashboardRedirect } from '../frontend/account/server/landing-entry.mjs';
const html='<head></head><a href="/demo?theme=dark">대시보드 ↗</a><div id="ending"><a href="/demo?theme=dark">대시보드로 이동 ↗</a></div>';
test('guest gets login and signup, without dashboard entry',()=>{
 const out=landingForAccount(html,false);assert.match(out,/href="\/login"/);assert.match(out,/href="\/signup"/);assert.doesNotMatch(out,/href="\/demo/);assert.equal(dashboardRedirect(false),'/login');
});
test('authenticated visitor keeps dashboard entry',()=>{
 assert.equal(landingForAccount(html,true),html);assert.equal(dashboardRedirect(true),null);
});
