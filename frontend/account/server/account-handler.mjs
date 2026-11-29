const response = (body, status = 200) => Response.json(body, {
  status, headers: { 'Cache-Control': 'private, no-store', Vary: 'Cookie' },
});
const view = (user, profile) => ({
  authenticated: true, registered: Boolean(profile),
  user: { name: profile?.displayName || user.fullName || user.email, email: user.email },
});

async function readPayload(request) {
  if (Number(request.headers.get('content-length')) > 1024) throw { status: 413 };
  const reader = request.body?.getReader();
  if (!reader) throw { status: 400 };
  const chunks = []; let length = 0;
  try {
    while (true) {
      const { value, done } = await reader.read(); if (done) break;
      length += value.length;
      if (length > 1024) { await reader.cancel(); throw { status: 413 }; }
      chunks.push(value);
    }
  } finally { reader.releaseLock(); }
  const bytes = new Uint8Array(length); let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
  let payload;
  try { payload = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes)); }
  catch { throw { status: 400 }; }
  if (!payload || Array.isArray(payload) || typeof payload !== 'object' ||
      Object.keys(payload).length !== 1 || typeof payload.displayName !== 'string') throw { status: 400 };
  const displayName = payload.displayName.trim();
  if (!displayName || [...displayName].length > 40 || /[\u0000-\u001f\u007f]/u.test(displayName)) throw { status: 400 };
  return displayName;
}

export function createAccountHandlers({ getUser, getProfile, createProfile, updateProfile }) {
  return {
    async GET() {
      try {
        const user = await getUser();
        return user ? response(view(user, await getProfile(user.userId))) : response({ authenticated: false });
      } catch { return response({ error: '계정 정보를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.' }, 503); }
    },
    async POST(request) {
      try {
        const user = await getUser();
        if (!user) return response({ error: '로그인이 필요합니다.' }, 401);
        if (request.headers.get('origin') !== new URL(request.url).origin) return response({ error: '허용되지 않은 요청입니다.' }, 403);
        if (request.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== 'application/json') return response({ error: 'JSON 형식으로 요청해 주세요.' }, 400);
        const displayName = await readPayload(request);
        const { profile, created } = request.method === 'PATCH'
          ? { profile: await updateProfile(user.userId, displayName), created: false }
          : await createProfile(user.userId, displayName);
        return response(view(user, profile), created ? 201 : 200);
      } catch (error) {
        if (error?.status === 413) return response({ error: '입력 크기가 너무 큽니다.' }, 413);
        if (error?.status === 400) return response({ error: '표시 이름을 1~40자로 입력해 주세요.' }, 400);
        return response({ error: '가입 정보를 저장하지 못했습니다. 다시 시도해 주세요.' }, 503);
      }
    },
  };
}
