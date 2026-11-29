// Server-only gateway. getUser and getProfile must come from the trusted Sites session.
const error = (code, status) => Response.json({ code }, {
  status, headers: { 'Cache-Control': 'private, no-store', Vary: 'Cookie' },
});
const encode = bytes => btoa(String.fromCharCode(...bytes)).replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_');
const json = value => encode(new TextEncoder().encode(JSON.stringify(value)));
const MAX_BODY = 1600000;
const PROJECT = '[0-9a-f]{32}';
const ACTIONS = 'environment|finding|retrieve|proposal|generate|actual|retest|citation_review|approve|reject|inspect|report';
const paths = [
  ['GET', /^\/api\/workflow\/projects$/],
  ['POST', /^\/api\/workflow\/projects$/],
  ['GET', new RegExp(`^/api/workflow/projects/${PROJECT}$`)],
  ['POST', new RegExp(`^/api/workflow/projects/${PROJECT}/actions/(?:${ACTIONS})$`)],
  ['GET', new RegExp(`^/api/workflow/projects/${PROJECT}/artifacts/${PROJECT}$`)],
  ['GET', new RegExp(`^/api/workflow/projects/${PROJECT}/sources/[^/]{1,512}(?:/pdf)?$`)],
];

async function boundedBody(request) {
  const size = Number(request.headers.get('content-length') || 0);
  if (!Number.isFinite(size) || size < 0 || size > MAX_BODY) throw 413;
  if (!request.body) throw 400;
  const reader = request.body.getReader(), chunks = [];
  let total = 0;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      total += value.length;
      if (total > MAX_BODY) { await reader.cancel(); throw 413; }
      chunks.push(value);
    }
  } finally { reader.releaseLock(); }
  const body = new Uint8Array(total); let offset = 0;
  for (const chunk of chunks) { body.set(chunk, offset); offset += chunk.length; }
  return body;
}

export function createWorkflowGateway({ getUser, getProfile, url, secret, accountSecret, fetcher = fetch }) {
  return async function handle(request) {
    try {
      const target = new URL(url), incoming = new URL(request.url);
      if (target.origin !== 'https://proj3-d-179014930688.asia-northeast3.run.app' ||
          target.username || target.password || target.pathname !== '/' || target.search || target.hash ||
          new TextEncoder().encode(secret || '').length < 32 || (accountSecret && accountSecret === secret))
        return error('AUTH_BRIDGE_NOT_CONFIGURED', 503);
      if (incoming.search || !paths.some(([method, pattern]) => method === request.method && pattern.test(incoming.pathname)))
        return error('NOT_FOUND', 404);
      // Encoded separators and dot segments must not change the backend route.
      const decoded = decodeURIComponent(incoming.pathname);
      if (decoded.includes('\\') || decoded.includes('//') || decoded.split('/').some(part => part === '.' || part === '..') ||
          decoded.split('/').length !== incoming.pathname.split('/').length)
        return error('NOT_FOUND', 404);
      const user = await getUser();
      if (!user || typeof user.userId !== 'string' || !user.userId || user.userId.length > 128)
        return error('AUTHENTICATION_REQUIRED', 401);
      const profile = await getProfile(user.userId);
      if (!profile || profile.userId !== user.userId) return error('PROFILE_REQUIRED', 403);
      let body;
      if (request.method === 'POST') {
        if (request.headers.get('origin') !== incoming.origin) return error('ORIGIN_REJECTED', 403);
        if (request.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== 'application/json')
          return error('JSON_REQUIRED', 415);
        body = await boundedBody(request);
      }
      const now = Math.floor(Date.now() / 1000);
      const input = json({ alg: 'HS256', typ: 'JWT' }) + '.' + json({
        iss: 'secubridge-sites-workflow', aud: 'secubridge-workflow', sub: user.userId,
        iat: now, exp: now + 30, jti: crypto.randomUUID(),
      });
      const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(secret),
        { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
      const signature = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(input));
      const headers = { Authorization: 'Bearer ' + input + '.' + encode(new Uint8Array(signature)) };
      if (body) headers['Content-Type'] = 'application/json';
      const upstream = await fetcher(new URL(incoming.pathname, target), {
        method: request.method, headers, body, redirect: 'error', signal: AbortSignal.timeout(300000),
      });
      const resultHeaders = new Headers({ 'Cache-Control': 'private, no-store', Vary: 'Cookie', 'X-Content-Type-Options': 'nosniff' });
      for (const name of ['content-type', 'content-disposition']) {
        const value = upstream.headers.get(name); if (value) resultHeaders.set(name, value);
      }
      return new Response(upstream.body, { status: upstream.status, headers: resultHeaders });
    } catch (err) {
      if (err === 413) return error('REQUEST_SIZE_LIMIT', 413);
      if (err === 400) return error('INVALID_REQUEST', 400);
      if (err instanceof URIError) return error('NOT_FOUND', 404);
      return error('WORKFLOW_GATEWAY_UNAVAILABLE', 503);
    }
  };
}
