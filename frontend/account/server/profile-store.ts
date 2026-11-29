import { env } from 'cloudflare:workers';
import { createFastAPIProfileStore } from './fastapi-profile-store.mjs';
function store() {
  const config = env as unknown as Record<string, string>;
  return createFastAPIProfileStore({ url: config.FASTAPI_API_BASE_URL ||
    'https://proj3-d-179014930688.asia-northeast3.run.app', secret: config.AUTH_SECRET });
}
export async function getProfile(userId: string) { return store().getProfile(userId); }
export async function createProfile(userId: string, displayName: string) {
  return store().createProfile(userId, displayName);
}

export async function updateProfile(userId: string, displayName: string) {
  return store().updateProfile(userId, displayName);
}
