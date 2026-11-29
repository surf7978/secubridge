import { env } from "cloudflare:workers";

const COOKIE_NAME = "sb_admin_session";
const SESSION_TTL_SECONDS = 8 * 60 * 60;
const encoder = new TextEncoder();

export function adminCodeConfigured() {
  return Boolean(env.ADMIN_ACCESS_CODE && env.ADMIN_ACCESS_CODE.length >= 20);
}

export async function verifyAdminCode(code: unknown) {
  const expected = env.ADMIN_ACCESS_CODE;
  if (!expected || expected.length < 20 || typeof code !== "string" || code.length > 256) return false;
  const [actualHash, expectedHash] = await Promise.all([
    crypto.subtle.digest("SHA-256", encoder.encode(code.trim())),
    crypto.subtle.digest("SHA-256", encoder.encode(expected)),
  ]);
  const actual = new Uint8Array(actualHash);
  const target = new Uint8Array(expectedHash);
  let mismatch = 0;
  for (let i = 0; i < target.length; i++) mismatch |= actual[i] ^ target[i];
  return mismatch === 0;
}

export async function createAdminCookie(userId: string) {
  const expiresAt = Math.floor(Date.now() / 1000) + SESSION_TTL_SECONDS;
  const payload = base64url(encoder.encode(`${userId}|${expiresAt}`));
  const signature = await sign(payload);
  return `${COOKIE_NAME}=${payload}.${signature}; Path=/; Max-Age=${SESSION_TTL_SECONDS}; HttpOnly; Secure; SameSite=Lax`;
}

export async function hasAdminSession(request: Request, userId: string) {
  const token = cookieValue(request.headers.get("cookie"), COOKIE_NAME);
  if (!token) return false;
  const [payload, signature, extra] = token.split(".");
  if (!payload || !signature || extra !== undefined) return false;
  const expected = await sign(payload);
  if (!constantTimeTextEqual(signature, expected)) return false;
  try {
    const decoded = new TextDecoder().decode(fromBase64url(payload));
    const separator = decoded.lastIndexOf("|");
    const tokenUserId = decoded.slice(0, separator);
    const expiresAt = Number(decoded.slice(separator + 1));
    return separator > 0 && tokenUserId === userId && Number.isSafeInteger(expiresAt) && expiresAt > Date.now() / 1000;
  } catch {
    return false;
  }
}

export function clearAdminCookie() {
  return `${COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax`;
}

function cookieValue(header: string | null, name: string) {
  for (const item of (header ?? "").split(";")) {
    const [key, ...value] = item.trim().split("=");
    if (key === name) return value.join("=");
  }
  return null;
}

async function sign(payload: string) {
  const secret = env.ADMIN_ACCESS_CODE;
  if (!secret || secret.length < 20) return "";
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return base64url(new Uint8Array(await crypto.subtle.sign("HMAC", key, encoder.encode(payload))));
}

function constantTimeTextEqual(a: string, b: string) {
  if (a.length !== b.length) return false;
  let mismatch = 0;
  for (let i = 0; i < a.length; i++) mismatch |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return mismatch === 0;
}

function base64url(bytes: Uint8Array) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function fromBase64url(value: string) {
  const base64 = value.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(base64 + "=".repeat((4 - base64.length % 4) % 4));
  return Uint8Array.from(binary, (character) => character.charCodeAt(0));
}
