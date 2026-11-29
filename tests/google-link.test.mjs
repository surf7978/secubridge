import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createGoogleLinkHandlers } from '../frontend/account/server/google-link.mjs';
import { createGoogleLinkBackend } from '../frontend/account/server/google-link-backend.mjs';
import { createHmac } from 'node:crypto';

const site = 'https://secubridge-team-demo.govlgh777.chatgpt.site';
const opts = extra => ({ getUser: async () => ({userId:'site-user'}),
  clientId:'example.apps.googleusercontent.com', clientSecret:'test-google-secret',
  stateSecret:'test-google-state-secret-is-at-least-32-bytes', accountSecret:'different-account-secret',
  workflowSecret:'different-workflow-secret', linkIdentity: async () => {},
  fetcher: async () => Response.json({id_token:'signed-google-token'}), ...extra });

test('OAuth start binds a random state and PKCE challenge in a protected cookie', async () => {
  const h = createGoogleLinkHandlers(opts());
  const res = await h.start(new Request(site + '/api/google-link/start'));
  assert.equal(res.status, 302);
  const target = new URL(res.headers.get('location'));
  assert.equal(target.origin, 'https://accounts.google.com');
  assert.equal(target.searchParams.get('redirect_uri'), site + '/api/google-link/callback');
  assert.equal(target.searchParams.get('code_challenge_method'), 'S256');
  assert.match(target.searchParams.get('nonce'), /^[A-Za-z0-9_-]{43}$/);
  assert.match(res.headers.get('set-cookie'), /Secure; HttpOnly; SameSite=Lax/);
  assert(!res.headers.get('set-cookie').includes('site-user'));
});

test('callback checks the original session and forwards identity only on a valid exchange', async () => {
  let linked, exchange;
  const h = createGoogleLinkHandlers(opts({linkIdentity: async x => { linked=x; },
    fetcher: async (url, init) => { exchange={url,init}; return Response.json({id_token:'signed-google-token'}); }}));
  const start = await h.start(new Request(site + '/api/google-link/start'));
  const state = new URL(start.headers.get('location')).searchParams.get('state');
  const cookie = start.headers.get('set-cookie').split(';')[0];
  const res = await h.callback(new Request(site + '/api/google-link/callback?state=' + state + '&code=one-time-code', {headers:{cookie}}));
  assert.equal(res.status, 303);
  assert.equal(exchange.url, 'https://oauth2.googleapis.com/token');
  assert.match(exchange.init.body.get('code_verifier'), /^[A-Za-z0-9_-]{43}$/);
  assert.deepEqual(linked.userId, 'site-user');
  assert.equal(linked.idToken, 'signed-google-token');
  assert.match(linked.nonce, /^[A-Za-z0-9_-]{43}$/);
  assert.match(res.headers.get('set-cookie'), /Max-Age=0/);
});

test('wrong state, another session, invalid cookie and missing identity fail before exchange', async () => {
  let calls=0;
  const h = createGoogleLinkHandlers(opts({fetcher: async () => { calls++; return Response.json({}); }}));
  const start = await h.start(new Request(site + '/api/google-link/start'));
  const cookie = start.headers.get('set-cookie').split(';')[0];
  const state = new URL(start.headers.get('location')).searchParams.get('state');
  assert.equal((await h.callback(new Request(site + '/api/google-link/callback?state=wrong&code=x',{headers:{cookie}}))).status,400);
  const other = createGoogleLinkHandlers(opts({getUser: async () => ({userId:'other'}),fetcher: async () => { calls++; }}));
  assert.equal((await other.callback(new Request(site + '/api/google-link/callback?state='+state+'&code=x',{headers:{cookie}}))).status,400);
  assert.equal((await h.callback(new Request(site + '/api/google-link/callback?state='+state+'&code=x',{headers:{cookie:cookie+'tampered'}}))).status,503);
  assert.equal((await createGoogleLinkHandlers(opts({getUser:async()=>null})).start(new Request(site + '/api/google-link/start'))).status,401);
  assert.equal(calls,0);
});

test('expired state and reused secrets are rejected', async () => {
  let time=100000;
  const h=createGoogleLinkHandlers(opts({clock:()=>time}));
  const start=await h.start(new Request(site+'/api/google-link/start'));
  const state=new URL(start.headers.get('location')).searchParams.get('state');
  const cookie=start.headers.get('set-cookie').split(';')[0];
  time+=600001;
  assert.equal((await h.callback(new Request(site+'/api/google-link/callback?state='+state+'&code=x',{headers:{cookie}}))).status,400);
  const bad=createGoogleLinkHandlers(opts({workflowSecret:'test-google-state-secret-is-at-least-32-bytes'}));
  assert.equal((await bad.start(new Request(site+'/api/google-link/start'))).status,503);
});

test('backend request signs the site subject and OAuth nonce without exposing them to the browser', async () => {
  const secret='workflow-secret-for-tests-32-bytes-long'; let sent;
  const link=createGoogleLinkBackend({url:'https://proj3-d-179014930688.asia-northeast3.run.app', secret,
    accountSecret:'different-account-secret-32-bytes-long', fetcher:async (url,init)=>{ sent={url:String(url),init}; return Response.json({linked:true}); }});
  await link({userId:'site-user',nonce:'x'.repeat(43),idToken:'opaque-google-token'});
  assert.equal(sent.url,'https://proj3-d-179014930688.asia-northeast3.run.app/api/workflow/google-link');
  const [head,payload,sig]=sent.init.headers.Authorization.slice(7).split('.');
  assert.equal(JSON.parse(Buffer.from(payload,'base64url')).aud,'secubridge-google-link');
  assert.equal(JSON.parse(Buffer.from(payload,'base64url')).nonce,'x'.repeat(43));
  assert.equal(sig,createHmac('sha256',secret).update(head+'.'+payload).digest('base64url'));
  assert.deepEqual(JSON.parse(sent.init.body),{id_token:'opaque-google-token'});
  assert.equal(sent.init.redirect,'error');
});
