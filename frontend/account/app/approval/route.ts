import html from './approval.html?raw';
import { getChatGPTUser, chatGPTSignInPath } from '../chatgpt-auth';
import { hasAdminSession } from '../admin-auth';
export const dynamic = 'force-dynamic';
export async function GET(request: Request) {
  const user = await getChatGPTUser();
  if (!user) {
    return Response.redirect(new URL(chatGPTSignInPath('/approval'), request.url), 302);
  }
  if (!(await hasAdminSession(request, user.userId))) return Response.redirect(new URL('/admin', request.url), 302);
  return new Response(html, { headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'private, no-store', 'Vary': 'Cookie' } });
}
