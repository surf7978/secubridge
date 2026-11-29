const { Readable } = require("node:stream");
const { pipeline } = require("node:stream/promises");

const MAX_WORKFLOW_BODY = 1_600_000;
const MAX_PASSWORD_BODY = 4_096;
const SESSION_COOKIE = /^__Host-sb_session=[A-Za-z0-9_-]{43}$/;
const ADMIN_COOKIE = /^__Host-sb_admin=[A-Za-z0-9_-]+\.[a-f0-9]{64}$/;

function fail(res, status, code) {
  res.statusCode = status;
  res.setHeader("Cache-Control", "private, no-store");
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.end(JSON.stringify({ code }));
}

function backendOrigin() {
  const value = process.env.GCP_API_ORIGIN || "";
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    return null;
  }
  if (
    parsed.protocol !== "https:" ||
    !parsed.hostname.endsWith(".run.app") ||
    parsed.origin !== value ||
    parsed.username ||
    parsed.password ||
    parsed.pathname !== "/" ||
    parsed.search ||
    parsed.hash
  ) {
    return null;
  }
  return parsed.origin;
}

function sameOrigin(req) {
  const host = String(req.headers.host || "").trim().toLowerCase();
  if (!host || req.headers.origin !== `https://${host}`) return false;
  const fetchSite = String(req.headers["sec-fetch-site"] || "").toLowerCase();
  return fetchSite !== "cross-site";
}

function targetUrl(req, origin) {
  const raw = String(req.url || "");
  if (!raw.startsWith("/") || raw.startsWith("//") || raw.includes("\\") || raw.length > 4_096) {
    return null;
  }
  let target;
  let request;
  let decoded;
  try {
    request = new URL(raw, origin);
    const routedPaths = request.searchParams.getAll("__sb_path");
    if (
      (request.pathname !== "/api/proxy" && !/^\/api\/(?:password|workflow)(?:\/|$)/.test(request.pathname)) ||
      routedPaths.length !== 1
    ) {
      return null;
    }
    let routedPath = routedPaths[0];
    if (routedPath.startsWith("/")) routedPath = routedPath.slice(1);
    if (routedPath.startsWith("api/")) routedPath = routedPath.slice(4);
    if (
      !routedPath ||
      routedPath.startsWith("/") ||
      routedPath.includes("\\") ||
      routedPath.includes("?") ||
      routedPath.includes("#") ||
      routedPath.length > 2_048
    ) {
      return null;
    }
    const decodedRoutedPath = decodeURIComponent(routedPath);
    if (
      decodedRoutedPath.includes("\\") ||
      decodedRoutedPath.includes("//") ||
      decodedRoutedPath.includes("?") ||
      decodedRoutedPath.includes("#") ||
      decodedRoutedPath.split("/").some((part) => part === "." || part === "..")
    ) {
      return null;
    }
    target = new URL(`/api/${routedPath}`, origin);
    decoded = decodeURIComponent(target.pathname);
  } catch {
    return null;
  }
  if (
    target.origin !== origin ||
    !/^\/api\/(?:password|workflow)(?:\/|$)/.test(target.pathname) ||
    decoded.includes("\\") ||
    decoded.includes("//") ||
    decoded.split("/").length !== target.pathname.split("/").length ||
    decoded.split("/").some((part) => part === "." || part === "..")
  ) {
    return null;
  }
  if (request.pathname !== "/api/proxy" && request.pathname !== target.pathname) {
    return null;
  }
  const forwardedQuery = new URLSearchParams();
  for (const [key, value] of request.searchParams) {
    if (key !== "__sb_path") forwardedQuery.append(key, value);
  }
  target.search = forwardedQuery.toString();
  return target;
}

async function readBody(req, limit) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > limit) throw Object.assign(new Error("REQUEST_TOO_LARGE"), { status: 413 });
    chunks.push(chunk);
  }
  return Buffer.concat(chunks, size);
}

function sessionCookie(header) {
  const values = String(header || "")
    .split(";")
    .map((value) => value.trim())
    .filter((value) => value.startsWith("__Host-sb_session="));
  if (values.length > 1 || (values.length === 1 && !SESSION_COOKIE.test(values[0]))) return null;
  const admin = String(header || "").split(";").map((value) => value.trim())
    .filter((value) => value.startsWith("__Host-sb_admin="));
  if (admin.length > 1 || (admin.length === 1 && !ADMIN_COOKIE.test(admin[0]))) return null;
  return [values[0], admin[0]].filter(Boolean).join("; ");
}

function responseHeaders(upstream, res) {
  for (const name of ["content-type", "content-disposition", "retry-after"]) {
    const value = upstream.headers.get(name);
    if (value) res.setHeader(name, value);
  }
  res.setHeader("Cache-Control", "private, no-store");
  res.setHeader("Vary", "Cookie");
  res.setHeader("X-Content-Type-Options", "nosniff");

  const cookies = upstream.headers.getSetCookie?.() || [];
  const safeCookies = cookies.filter(
    (value) => /^__Host-sb_(?:session|admin)=/.test(value) && !/;\s*Domain=/i.test(value),
  );
  if (safeCookies.length) res.setHeader("Set-Cookie", safeCookies);

  const location = upstream.headers.get("location");
  if (location) {
    const backend = backendOrigin();
    try {
      const redirect = new URL(location, backend);
      if (redirect.origin === backend) {
        res.setHeader("Location", redirect.pathname + redirect.search + redirect.hash);
      }
    } catch {
      // Invalid upstream redirect locations are dropped.
    }
  }
}

module.exports = async function handler(req, res) {
  const method = String(req.method || "").toUpperCase();
  if (!["GET", "HEAD", "POST", "DELETE"].includes(method)) {
    return fail(res, 405, "METHOD_NOT_ALLOWED");
  }

  const origin = backendOrigin();
  if (!origin) return fail(res, 503, "GCP_API_NOT_CONFIGURED");

  const target = targetUrl(req, origin);
  if (!target) return fail(res, 404, "NOT_FOUND");

  const cookie = sessionCookie(req.headers.cookie);
  if (cookie === null) return fail(res, 400, "INVALID_SESSION_COOKIE");

  const mutation = method === "POST" || method === "DELETE";
  if (mutation) {
    if (!sameOrigin(req)) return fail(res, 403, "REQUEST_ORIGIN_REJECTED");
    if (req.headers["x-secubridge-request"] !== "1") {
      return fail(res, 403, "REQUEST_ORIGIN_REJECTED");
    }
  }

  const headers = new Headers({ Accept: String(req.headers.accept || "application/json") });
  if (cookie) headers.set("Cookie", cookie);
  if (req.headers["x-secubridge-request"] === "1") {
    headers.set("X-SecuBridge-Request", "1");
  }

  let body;
  if (method === "POST") {
    const contentType = String(req.headers["content-type"] || "");
    if (contentType.split(";")[0].trim().toLowerCase() !== "application/json") {
      return fail(res, 415, "JSON_REQUIRED");
    }
    const limit = target.pathname.startsWith("/api/password/")
      ? MAX_PASSWORD_BODY
      : MAX_WORKFLOW_BODY;
    try {
      body = await readBody(req, limit);
    } catch (error) {
      return fail(res, error.status || 400, error.status === 413 ? "REQUEST_TOO_LARGE" : "INVALID_REQUEST");
    }
    headers.set("Content-Type", "application/json");
  } else if (method === "DELETE" && Number(req.headers["content-length"] || 0) > 0) {
    return fail(res, 400, "INVALID_REQUEST");
  }

  if (mutation) {
    // PASSWORD_AUTH_ORIGIN on GCP is the public Vercel site; forward only the validated browser Origin.
    headers.set("Origin", req.headers.origin);
  }

  let upstream;
  try {
    upstream = await fetch(target, {
      method,
      headers,
      ...(body ? { body } : {}),
      redirect: "manual",
      signal: AbortSignal.timeout(295_000),
    });
  } catch {
    return fail(res, 502, "GCP_API_UNAVAILABLE");
  }

  res.statusCode = upstream.status;
  responseHeaders(upstream, res);
  if (method === "HEAD" || !upstream.body) return res.end();
  try {
    await pipeline(Readable.fromWeb(upstream.body), res);
  } catch {
    if (!res.headersSent) return fail(res, 502, "GCP_API_UNAVAILABLE");
    res.destroy();
  }
};

module.exports.config = { api: { bodyParser: false } };
