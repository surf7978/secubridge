import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { createWorkflowGateway } from '../frontend/account/server/workflow-gateway.mjs';

const secret = 'workflow-bridge-test-secret-32-bytes-long';
const origin = 'https://proj3-d-179014930688.asia-northeast3.run.app';
const site = 'https://example.test';
const path = '/api/workflow/projects';
const options = overrides => ({
  getUser: async () => ({ userId: 'verified-user' }),
  getProfile: async () => ({ userId: 'verified-user', displayName: 'test' }),
  url: origin, secret, accountSecret: 'separate-account-secret-32-bytes-long',
  fetcher: async () => Response.json([]), ...overrides,
});

test('gateway signs the verified session identity and never forwards client identity', async () => {
  let sent;
  const gateway = createWorkflowGateway(options({ fetcher: async (url, init) => {
    sent = { url: String(url), init }; return Response.json([{ id: 'example' }]);
  }}));
  const response = await gateway(new Request(site + path, { headers: { 'X-User-ID': 'spoofed' } }));
  assert.equal(response.status, 200);
  assert.equal(sent.url, origin + path);
  assert.equal(sent.init.headers['X-User-ID'], undefined);
  const token = sent.init.headers.Authorization.slice(7);
  const [head, payload, signature] = token.split('.');
  assert.equal(JSON.parse(Buffer.from(payload, 'base64url')).sub, 'verified-user');
  assert.equal(JSON.parse(Buffer.from(payload, 'base64url')).aud, 'secubridge-workflow');
  assert.equal(signature, createHmac('sha256', secret).update(head + '.' + payload).digest('base64url'));
  assert.equal(response.headers.get('cache-control'), 'private, no-store');
});

test('guest, unregistered profile and cross-origin write cannot reach backend', async () => {
  let calls = 0;
  const fetcher = async () => { calls++; return Response.json({}); };
  assert.equal((await createWorkflowGateway(options({getUser: async () => null, fetcher}))(new Request(site + path))).status, 401);
  assert.equal((await createWorkflowGateway(options({getProfile: async () => null, fetcher}))(new Request(site + path))).status, 403);
  assert.equal((await createWorkflowGateway(options({getProfile: async () => ({userId: 'other'}), fetcher}))(new Request(site + path))).status, 403);
  assert.equal((await createWorkflowGateway(options({fetcher}))(new Request(site + path, {
    method: 'POST', headers: {origin: 'https://other.test', 'content-type': 'application/json'}, body: '{}',
  }))).status, 403);
  assert.equal(calls, 0);
});

test('gateway limits routes, request sizes and secret reuse', async () => {
  let calls = 0;
  const gateway = createWorkflowGateway(options({fetcher: async () => { calls++; return Response.json({}); }}));
  assert.equal((await gateway(new Request(site + '/api/workflow/other'))).status, 404);
  assert.equal((await gateway(new Request(site + path + '?unexpected=1'))).status, 404);
  assert.equal((await gateway(new Request(site + path, {method: 'POST', headers: {
    origin: site, 'content-type': 'application/json', 'content-length': '1600001',
  }, body: '{}'}))).status, 413);
  assert.equal((await createWorkflowGateway(options({accountSecret: secret}))(new Request(site + path))).status, 503);
  assert.equal((await createWorkflowGateway(options({url: 'https://user:pass@proj3-d-179014930688.asia-northeast3.run.app'}))(new Request(site + path))).status, 503);
  assert.equal(calls, 0);
});

test('gateway forwards backend failures and safe download headers without cookies', async () => {
  const id = 'a'.repeat(32), file = 'b'.repeat(32);
  const gateway = createWorkflowGateway(options({fetcher: async () => new Response('data', {status: 200, headers: {
    'content-type': 'application/octet-stream', 'content-disposition': 'attachment; filename="safe.bin"', 'set-cookie': 'secret=x',
  }})}));
  const response = await gateway(new Request(`${site}/api/workflow/projects/${id}/artifacts/${file}`));
  assert.equal(response.status, 200);
  assert.match(response.headers.get('content-disposition'), /attachment/);
  assert.equal(response.headers.get('set-cookie'), null);
  assert.equal(await response.text(), 'data');
});
