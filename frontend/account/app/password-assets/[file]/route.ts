import { passwordSite } from '../../../server/password-site';
export const dynamic = 'force-dynamic';
export async function GET(request: Request) { return passwordSite().handle(request); }
