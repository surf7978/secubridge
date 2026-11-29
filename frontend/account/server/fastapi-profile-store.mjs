// Server-only. Identity comes exclusively from getChatGPTUser via the account handler.
export function createFastAPIProfileStore({ url, secret, fetcher = fetch }) {
  const origin = new URL(url);
  if (origin.origin !== 'https://proj3-d-179014930688.asia-northeast3.run.app' ||
      origin.pathname !== '/' || origin.search || origin.hash ||
      new TextEncoder().encode(secret || '').length < 32) throw Error('Account configuration unavailable');
  const encode = bytes => btoa(String.fromCharCode(...bytes)).replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_');
  const json = value => encode(new TextEncoder().encode(JSON.stringify(value)));
  async function request(userId, displayName, update = false) {
    if (typeof userId !== 'string' || !userId || userId.length > 128) throw Error('Invalid identity');
    const now = Math.floor(Date.now() / 1000) - 5;
    const signingInput = json({ alg: 'HS256', typ: 'JWT' }) + '.' + json({
      sub: userId, iss: 'secubridge-account-worker', aud: 'secubridge-account', iat: now, exp: now + 30 });
    const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(secret),
      { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
    const signature = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(signingInput));
    const response = await fetcher(new URL('/v1/account/profile', origin), {
      method: displayName === undefined ? 'GET' : update ? 'PATCH' : 'POST', redirect: 'manual',
      signal: AbortSignal.timeout(15000),
      headers: { Authorization: 'Bearer ' + signingInput + '.' + encode(new Uint8Array(signature)),
        'Content-Type': 'application/json' },
      ...(displayName === undefined ? {} : { body: JSON.stringify({ displayName }) }),
    });
    if (!response.ok) throw Error('Account storage unavailable');
    const data = await response.json();
    if (!data || !('profile' in data) || (data.profile && data.profile.userId !== userId))
      throw Error('Invalid account response');
    return data;
  }
  return { getProfile: async id => (await request(id)).profile,
    createProfile: (id, name) => request(id, name),
    updateProfile: async (id, name) => (await request(id, name, true)).profile };
}
