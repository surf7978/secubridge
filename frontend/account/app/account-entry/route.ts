import html from './entry.html?raw';
import { getChatGPTUser } from '../chatgpt-auth';
export const dynamic = 'force-dynamic';
export async function GET(request: Request) {
  const user = await getChatGPTUser();
  if (user) return new Response(null, {status:307,headers:{Location:new URL('/login',request.url).toString(),'Cache-Control':'private, no-store',Vary:'Cookie'}});
  return new Response(html,{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'private, no-store',Vary:'Cookie'}});
}
