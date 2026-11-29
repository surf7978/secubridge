// Same-origin gateway. Forward only the password session, never platform identity.
export function createPasswordProxy({ backendOrigin, siteOrigin, fetchImpl = fetch }) {
  const backend = new URL(backendOrigin), site = new URL(siteOrigin);
  if (backend.protocol !== 'https:' || !backend.hostname.endsWith('.run.app') || backend.origin !== backendOrigin ||
      site.protocol !== 'https:' || site.origin !== siteOrigin || backend.username || backend.password) {
    throw new Error('INVALID_PASSWORD_PROXY_CONFIG');
  }
  const failure = (status, code) => Response.json({ code }, {status, headers: {'Cache-Control': 'no-store'}});
  function sessionCookie(request) {
    const values = (request.headers.get('cookie') || '').split(';').map(v => v.trim())
      .filter(v => v.startsWith('__Host-sb_session='));
    if (values.length !== 1 || !/^__Host-sb_session=[A-Za-z0-9_-]{43}$/.test(values[0])) return '';
    return values[0];
  }
  async function forward(request, path) {
    const method = request.method;
    if (new URL(request.url).origin !== site.origin) return failure(403, 'REQUEST_ORIGIN_REJECTED');
    if (method !== 'GET' && method !== 'POST') return failure(405, 'METHOD_NOT_ALLOWED');
    const mutation = method === 'POST';
    if (mutation && (request.headers.get('origin') !== site.origin ||
        request.headers.get('sec-fetch-site') === 'cross-site' ||
        request.headers.get('content-type')?.split(';')[0] !== 'application/json')) {
      return failure(403, 'REQUEST_ORIGIN_REJECTED');
    }
    if (mutation && path.startsWith('/api/password/') && request.headers.get('x-secubridge-request') !== '1') {
      return failure(403, 'REQUEST_ORIGIN_REJECTED');
    }
    const headers = new Headers({'Accept': request.headers.get('accept') || 'application/json'});
    const cookie = sessionCookie(request);
    if (cookie) headers.set('Cookie', cookie);
    let body;
    if (mutation) {
      const chunks = []; let size = 0;
      const reader = request.body?.getReader();
      if (reader) {
        while (true) {
          const part = await reader.read();
          if (part.done) break;
          size += part.value.byteLength;
          const limit = path.startsWith('/api/password/') ? 4096 : 262144;
          if (size > limit) { await reader.cancel(); return failure(413, 'REQUEST_TOO_LARGE'); }
          chunks.push(part.value);
        }
      }
      body = new Uint8Array(size); let position = 0;
      for (const chunk of chunks) { body.set(chunk, position); position += chunk.byteLength; }
      headers.set('Content-Type', 'application/json');
      headers.set('Origin', backend.origin);
      headers.set('X-SecuBridge-Request', '1');
    }
    try {
      const result = await fetchImpl(new URL(path, backend.origin), {
        method, headers, body, redirect: 'manual', signal: AbortSignal.timeout(20000),
      });
      const output = new Headers({'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'});
      for (const key of ['content-type', 'retry-after', 'x-frame-options', 'referrer-policy']) {
        if (result.headers.has(key)) output.set(key, result.headers.get(key));
      }
      const cookies = result.headers.getSetCookie?.() || [result.headers.get('set-cookie')].filter(Boolean);
      for (const value of cookies) {
        if (/^__Host-sb_session=/.test(value) && !/;\s*Domain=/i.test(value)) output.append('Set-Cookie', value);
      }
      if (result.headers.has('location')) {
        const redirect = new URL(result.headers.get('location'), backend.origin);
        if (redirect.origin !== backend.origin || !['/login', '/signup', '/demo', '/account'].includes(redirect.pathname)) {
          return failure(502, 'UPSTREAM_REDIRECT_REJECTED');
        }
        output.set('Location', redirect.pathname + redirect.search);
      }
      return new Response(result.body, {status: result.status, headers: output});
    } catch { return failure(502, 'ACCOUNT_SERVER_UNAVAILABLE'); }
  }
  return {
    async handle(request) {
      const path = new URL(request.url).pathname;
      const allowed = ['/login', '/signup', '/account', '/api/password/me', '/api/password/availability',
        '/api/password/signup', '/api/password/login', '/api/password/logout', '/password-assets/secubridge-favicon.png'];
      if (!allowed.includes(path) && !/^\/api\/workflow\/(?:projects|projects\/[^?#]+)$/.test(path)) return failure(404, 'NOT_FOUND');
      return forward(request, path);
    },
    async dashboard(request, html) {
      const response = await forward(new Request(request, {method: 'GET', body: undefined}), '/api/password/me');
      if (!response.ok) return response;
      let account;
      try { account = await response.json(); } catch { return failure(502, 'ACCOUNT_SERVER_UNAVAILABLE'); }
      if (!account.authenticated) return new Response(null, {status: 303, headers: {Location: '/login', 'Cache-Control': 'no-store'}});
      html = html.replace(/\/demo\/assets\/account\.js(?:\?[^"']*)?/g, '/demo/assets/password-account.mjs?v=1');
      return new Response(html, {headers: {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'private, no-store', 'Vary': 'Cookie'}});
    },
  };
}
