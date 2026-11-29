import { env } from "cloudflare:workers";
import { getChatGPTUser } from "../../../chatgpt-auth";
import { hasAdminSession } from "../../../admin-auth";

export const dynamic = "force-dynamic";

const MAX_REQUEST_BYTES = 64 * 1024;
const DEFAULT_API_ORIGIN = "https://proj3-d-179014930688.asia-northeast3.run.app";

export async function POST(request: Request) {
  return forward(request, "/v1/remediation/answer");
}

export async function forward(request: Request, path: string) {
  const user = await getChatGPTUser();
  if (!user) return json({ detail: { code: "AUTHENTICATION_REQUIRED" } }, 401);
  if (!(await hasAdminSession(request, user.userId))) return json({ detail: { code: "ADMIN_ACCESS_REQUIRED" } }, 403);

  const authorization = request.headers.get("authorization") ?? "";
  if (!/^Bearer\s+[^\s]+$/i.test(authorization) || authorization.length > 8192) {
    return json({ detail: { code: "AUTHENTICATION_REQUIRED" } }, 401);
  }
  if (!request.headers.get("content-type")?.toLowerCase().startsWith("application/json")) {
    return json({ detail: { code: "JSON_REQUIRED" } }, 415);
  }
  const declaredLength = Number(request.headers.get("content-length") ?? 0);
  if (declaredLength > MAX_REQUEST_BYTES) return json({ detail: { code: "REQUEST_TOO_LARGE" } }, 413);

  const body = await request.arrayBuffer();
  if (body.byteLength > MAX_REQUEST_BYTES) return json({ detail: { code: "REQUEST_TOO_LARGE" } }, 413);

  const configuredOrigin = env.FASTAPI_API_BASE_URL || DEFAULT_API_ORIGIN;
  let origin: URL;
  try { origin = new URL(configuredOrigin); }
  catch { return json({ detail: { code: "UPSTREAM_UNAVAILABLE" } }, 503); }
  if (origin.protocol !== "https:" || origin.hostname !== "proj3-d-179014930688.asia-northeast3.run.app" || origin.port || origin.username || origin.password || origin.search || origin.hash) {
    return json({ detail: { code: "UPSTREAM_UNAVAILABLE" } }, 503);
  }

  try {
    const upstream = await fetch(new URL(path, origin), {
      method: "POST",
      headers: { authorization, "content-type": "application/json", accept: "application/json" },
      body,
      redirect: "manual",
      signal: AbortSignal.timeout(30_000),
    });
    if (upstream.status >= 300 && upstream.status < 400) return json({ detail: { code: "UPSTREAM_UNAVAILABLE" } }, 502);
    const responseBody = await upstream.arrayBuffer();
    return new Response(responseBody, {
      status: upstream.status,
      headers: {
        "content-type": "application/json; charset=utf-8",
        "cache-control": "private, no-store",
        "x-content-type-options": "nosniff",
      },
    });
  } catch {
    return json({ detail: { code: "UPSTREAM_UNAVAILABLE" } }, 502);
  }
}

function json(value: unknown, status: number) {
  return Response.json(value, { status, headers: { "cache-control": "private, no-store", "x-content-type-options": "nosniff" } });
}
