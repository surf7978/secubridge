import { handlers } from '../handlers';
export const dynamic = 'force-dynamic';
export async function GET(request: Request) { return handlers().callback(request); }
