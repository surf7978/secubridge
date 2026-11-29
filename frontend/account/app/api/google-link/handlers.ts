import { env } from 'cloudflare:workers';
import { getChatGPTUser } from '../../chatgpt-auth';
import { createGoogleLinkHandlers } from '../../../server/google-link.mjs';
import { createGoogleLinkBackend } from '../../../server/google-link-backend.mjs';

export function handlers() {
  const config = env as unknown as Record<string, string>;
  return createGoogleLinkHandlers({
    getUser: getChatGPTUser,
    clientId: config.GOOGLE_OAUTH_CLIENT_ID,
    clientSecret: config.GOOGLE_OAUTH_CLIENT_SECRET,
    stateSecret: config.GOOGLE_LINK_STATE_SECRET,
    accountSecret: config.AUTH_SECRET,
    workflowSecret: config.WORKFLOW_BRIDGE_SECRET,
    linkIdentity: createGoogleLinkBackend({
      url: config.FASTAPI_API_BASE_URL || 'https://proj3-d-179014930688.asia-northeast3.run.app',
      secret: config.WORKFLOW_BRIDGE_SECRET,
      accountSecret: config.AUTH_SECRET,
    }),
  });
}
