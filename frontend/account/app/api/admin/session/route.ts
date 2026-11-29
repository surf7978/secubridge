import { getChatGPTUser } from "../../../chatgpt-auth";
import { adminCodeConfigured, clearAdminCookie, createAdminCookie, hasAdminSession, verifyAdminCode } from "../../../admin-auth";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const user = await getChatGPTUser();
  if (!user) return json({ admin: false }, 401);
  return json({ admin: await hasAdminSession(request, user.userId) }, 200);
}

export async function POST(request: Request) {
  const user = await getChatGPTUser();
  if (!user) return json({ error: "로그인한 사용자만 관리자 인증을 할 수 있습니다." }, 401);
  if (request.headers.get("origin") !== new URL(request.url).origin) return json({ error: "요청 출처를 확인할 수 없습니다." }, 403);
  if (!request.headers.get("content-type")?.toLowerCase().startsWith("application/json")) return json({ error: "JSON 요청만 허용됩니다." }, 415);
  if (!adminCodeConfigured()) return json({ error: "관리자 코드가 아직 설정되지 않았습니다. 사이트 관리자에게 문의하세요." }, 503);
  const raw = await request.text();
  if (raw.length > 1024) return json({ error: "요청 크기가 너무 큽니다." }, 413);
  let code: unknown;
  try { code = (JSON.parse(raw) as { code?: unknown })?.code; }
  catch { return json({ error: "입력 형식을 확인해 주세요." }, 400); }
  if (!(await verifyAdminCode(code))) return json({ error: "관리자 코드가 올바르지 않습니다." }, 401);
  return new Response(JSON.stringify({ admin: true }), {
    status: 200,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "private, no-store", "set-cookie": await createAdminCookie(user.userId), "x-content-type-options": "nosniff" },
  });
}

export async function DELETE(request: Request) {
  if (!(await getChatGPTUser())) return json({ error: "로그인이 필요합니다." }, 401);
  if (request.headers.get("origin") !== new URL(request.url).origin) return json({ error: "요청 출처를 확인할 수 없습니다." }, 403);
  return new Response(null, { status: 204, headers: { "cache-control": "private, no-store", "set-cookie": clearAdminCookie() } });
}

function json(value: unknown, status: number) {
  return Response.json(value, { status, headers: { "cache-control": "private, no-store", "x-content-type-options": "nosniff" } });
}
