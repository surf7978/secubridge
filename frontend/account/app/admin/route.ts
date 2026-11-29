import html from './admin.html?raw';
import { getChatGPTUser, chatGPTSignInPath } from '../chatgpt-auth';

export const dynamic = 'force-dynamic';

export async function GET(request: Request) {
  if (!(await getChatGPTUser())) {
    return Response.redirect(new URL(chatGPTSignInPath('/admin'), request.url), 302);
  }
  return new Response(html, { headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'private, no-store', 'Vary': 'Cookie' } });
}
