import { env } from 'cloudflare:workers';
import { createPasswordProxy } from './password-proxy.mjs';

export function passwordSite() {
  const config = env as unknown as Record<string, string>;
  return createPasswordProxy({
    backendOrigin: config.PASSWORD_API_BASE_URL || 'https://password-login---proj3-d-npjhzxlslq-du.a.run.app',
    siteOrigin: 'https://secubridge-team-demo.govlgh777.chatgpt.site',
  });
}
