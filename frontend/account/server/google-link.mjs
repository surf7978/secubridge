// Google account linking for an already authenticated Sites session.
// The encrypted short-lived cookie binds OAuth state, PKCE and nonce to that session.
const enc = new TextEncoder(), dec = new TextDecoder();
const COOKIE = '__Host-sb_google_link';
const SITE = 'https://secubridge-team-demo.govlgh777.chatgpt.site';
const CALLBACK = SITE + '/api/google-link/callback';
const encoded = bytes => btoa(String.fromCharCode(...bytes)).replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_');
const decoded = text => Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - text.length % 4) % 4)), c => c.charCodeAt(0));
const random = size => encoded(crypto.getRandomValues(new Uint8Array(size)));
const cookie = (value, age) => `${COOKIE}=${value}; Path=/; Max-Age=${age}; Secure; HttpOnly; SameSite=Lax`;
const headers = { 'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff' };
const error = (code, status = 503) => Response.json({ code }, { status, headers: { ...headers, 'Set-Cookie': cookie('', 0) } });

export function createGoogleLinkHandlers({ getUser, clientId, clientSecret, stateSecret, accountSecret, workflowSecret,
  linkIdentity, fetcher = fetch, clock = () => Date.now() }) {
  async function cipherKey() {
    if (!clientId?.endsWith('.apps.googleusercontent.com') || !clientSecret ||
        enc.encode(stateSecret || '').length < 32 || stateSecret === accountSecret || stateSecret === workflowSecret ||
        typeof linkIdentity !== 'function') throw Error('configuration');
    const digest = await crypto.subtle.digest('SHA-256', enc.encode(stateSecret));
    return crypto.subtle.importKey('raw', digest, 'AES-GCM', false, ['encrypt', 'decrypt']);
  }
  async function seal(payload, key) {
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const ciphertext = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, enc.encode(JSON.stringify(payload)));
    return encoded(iv) + '.' + encoded(new Uint8Array(ciphertext));
  }
  async function unseal(value, key) {
    const parts = value.split('.');
    if (parts.length !== 2 || !parts.every(p => /^[A-Za-z0-9_-]+$/.test(p))) throw Error('cookie');
    const iv = decoded(parts[0]);
    if (iv.length !== 12) throw Error('cookie');
    return JSON.parse(dec.decode(await crypto.subtle.decrypt({ name: 'AES-GCM', iv }, key, decoded(parts[1]))));
  }
  function userValid(user) { return typeof user?.userId === 'string' && user.userId.length > 0 && user.userId.length <= 128; }
  return {
    async start(request) {
      try {
        const key = await cipherKey(), url = new URL(request.url), user = await getUser();
        if (url.origin !== SITE || url.search) return error('INVALID_REQUEST', 400);
        if (!userValid(user)) return error('AUTHENTICATION_REQUIRED', 401);
        const state = random(32), nonce = random(32), verifier = random(32);
        const challenge = encoded(new Uint8Array(await crypto.subtle.digest('SHA-256', enc.encode(verifier))));
        const sealed = await seal({ state, nonce, verifier, sub: user.userId, exp: clock() + 600000 }, key);
        const google = new URL('https://accounts.google.com/o/oauth2/v2/auth');
        google.search = new URLSearchParams({ client_id: clientId, redirect_uri: CALLBACK, response_type: 'code',
          scope: 'openid email', state, nonce, code_challenge: challenge, code_challenge_method: 'S256' }).toString();
        return new Response(null, { status: 302, headers: { ...headers, Location: google.toString(), 'Set-Cookie': cookie(sealed, 600) } });
      } catch { return error('GOOGLE_LINK_UNAVAILABLE'); }
    },
    async callback(request) {
      try {
        const key = await cipherKey(), url = new URL(request.url), user = await getUser();
        if (url.origin !== SITE || !userValid(user)) return error('AUTHENTICATION_REQUIRED', 401);
        const entries = (request.headers.get('cookie') || '').split(';').map(s => s.trim()).filter(s => s.startsWith(COOKIE + '='));
        if (entries.length !== 1) return error('GOOGLE_LINK_EXPIRED', 400);
        const data = await unseal(entries[0].slice(COOKIE.length + 1), key);
        const states = url.searchParams.getAll('state'), codes = url.searchParams.getAll('code');
        if (states.length !== 1 || codes.length !== 1 || !codes[0] || codes[0].length > 4096 ||
            data.state !== states[0] || data.sub !== user.userId || typeof data.exp !== 'number' ||
            data.exp <= clock() || data.exp > clock() + 600000 ||
            !/^[A-Za-z0-9_-]{43}$/.test(data.nonce) || !/^[A-Za-z0-9_-]{43}$/.test(data.verifier))
          return error('GOOGLE_LINK_EXPIRED', 400);
        const result = await fetcher('https://oauth2.googleapis.com/token', { method: 'POST', redirect: 'error',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, signal: AbortSignal.timeout(15000),
          body: new URLSearchParams({ code: codes[0], client_id: clientId, client_secret: clientSecret,
            redirect_uri: CALLBACK, grant_type: 'authorization_code', code_verifier: data.verifier }) });
        if (!result.ok) return error('GOOGLE_LINK_FAILED', 502);
        const token = await result.json();
        if (typeof token.id_token !== 'string' || token.id_token.length > 16384) return error('GOOGLE_LINK_FAILED', 502);
        await linkIdentity({ userId: user.userId, idToken: token.id_token, nonce: data.nonce });
        return new Response(null, { status: 303, headers: { ...headers, Location: '/account?google_link=success', 'Set-Cookie': cookie('', 0) } });
      } catch { return error('GOOGLE_LINK_FAILED', 503); }
    },
  };
}
