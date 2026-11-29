const { test } = require('node:test');
const assert = require('node:assert/strict');
const { Readable, Writable } = require('node:stream');
const handler = require('../frontend/vercel-project/api/proxy.js');

const origin = 'https://example.run.app';
const session = '__Host-sb_session=' + 'a'.repeat(43);
const admin = '__Host-sb_admin=' + 'cGF5bG9hZA.' + 'b'.repeat(64);

async function request(cookie, upstream, options = {}) {
  const previousOrigin = process.env.GCP_API_ORIGIN;
  const previousFetch = global.fetch;
  process.env.GCP_API_ORIGIN = origin;
  let forwarded, forwardedOrigin;
  global.fetch = async (_url, init) => { forwarded = init.headers.get('Cookie'); forwardedOrigin = init.headers.get('Origin'); return upstream; };
  const req = Readable.from(options.body ? [Buffer.from(options.body)] : []);
  req.method = options.method || 'GET'; req.url = '/api/proxy?__sb_path=password/admin';
  req.headers = { host: 'secubridge-frontend.vercel.app', cookie, ...options.headers };
  const chunks = [];
  const res = new Writable({ write(chunk, _encoding, done) { chunks.push(chunk); done(); } });
  res.headers = {};
  res.setHeader = (name, value) => { res.headers[name.toLowerCase()] = value; };
  try { await handler(req, res); return { status: res.statusCode, headers: res.headers, forwarded, forwardedOrigin, body: Buffer.concat(chunks).toString() }; }
  finally {
    global.fetch = previousFetch;
    if (previousOrigin === undefined) delete process.env.GCP_API_ORIGIN;
    else process.env.GCP_API_ORIGIN = previousOrigin;
  }
}

test('Vercel proxy forwards the session-bound admin cookie and its response', async () => {
  const response = await request(`${session}; ${admin}; ignored=private`, new Response('{}', {
    headers: { 'Set-Cookie': `${admin}; Path=/; Secure; HttpOnly; SameSite=Lax` },
  }));
  assert.equal(response.status, 200);
  assert.equal(response.forwarded, `${session}; ${admin}`);
  assert.match(response.headers['set-cookie'][0], /__Host-sb_admin=/);
});

test('Vercel proxy rejects a malformed admin cookie', async () => {
  const response = await request(`${session}; __Host-sb_admin=broken`, new Response('{}'));
  assert.equal(response.status, 400);
  assert.equal(response.forwarded, undefined);
});

test('Vercel proxy forwards its validated public Origin for admin mutations', async () => {
  const site = 'https://secubridge-frontend.vercel.app';
  const response = await request(`${session}; ${admin}`, new Response('{}'), {
    method: 'POST', body: '{}', headers: {origin: site, 'x-secubridge-request': '1', 'content-type': 'application/json'},
  });
  assert.equal(response.status, 200);
  assert.equal(response.forwardedOrigin, site);
  const rejected = await request(session, new Response('{}'), {
    method: 'POST', body: '{}', headers: {origin: 'https://attacker.example', 'x-secubridge-request': '1', 'content-type': 'application/json'},
  });
  assert.equal(rejected.status, 403);
  assert.equal(rejected.forwardedOrigin, undefined);
});
