// Called only from the validated OAuth callback, never directly from the browser.
const enc = bytes => btoa(String.fromCharCode(...bytes)).replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_');
const json = value => enc(new TextEncoder().encode(JSON.stringify(value)));
export function createGoogleLinkBackend({ url, secret, accountSecret, fetcher = fetch }) {
  return async ({ userId, idToken, nonce }) => {
    const target = new URL(url);
    if (target.origin !== 'https://proj3-d-179014930688.asia-northeast3.run.app' || target.pathname !== '/' ||
        target.username || target.password || target.search || target.hash || new TextEncoder().encode(secret || '').length < 32 ||
        (accountSecret && accountSecret === secret) || typeof userId !== 'string' || !userId || userId.length > 128 ||
        typeof idToken !== 'string' || !idToken || idToken.length > 16384 || !/^[A-Za-z0-9_-]{43}$/.test(nonce)) throw Error('configuration');
    const now = Math.floor(Date.now() / 1000);
    const input = json({ alg: 'HS256', typ: 'JWT' }) + '.' + json({ iss:'secubridge-sites-workflow',
      aud:'secubridge-google-link', sub:userId, nonce, iat:now, exp:now+30 });
    const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(secret), { name:'HMAC', hash:'SHA-256' }, false, ['sign']);
    const signature = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(input));
    const response = await fetcher(new URL('/api/workflow/google-link', target), { method:'POST', redirect:'error',
      headers:{ Authorization:'Bearer ' + input + '.' + enc(new Uint8Array(signature)), 'Content-Type':'application/json' },
      body:JSON.stringify({ id_token:idToken }), signal:AbortSignal.timeout(15000) });
    if (!response.ok || !(await response.json()).linked) throw Error('link unavailable');
  };
}
