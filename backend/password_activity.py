"""Minimal, content-free member activity history stored in PostgreSQL."""
import json
import logging

from fastapi import Request
from fastapi.responses import JSONResponse
from psycopg import Error as PostgresError
from psycopg_pool import PoolTimeout
from starlette.concurrency import run_in_threadpool

from backend.password_auth import PasswordError, get_auth, password_user
from backend.password_admin import is_admin

logger = logging.getLogger(__name__)

EVENTS = {
    'ACCOUNT_REGISTERED', 'LOGIN_SUCCEEDED', 'LOGOUT_SUCCEEDED',
    'PROFILE_UPDATED', 'AVATAR_UPDATED', 'VIEW_DASHBOARD',
    'VIEW_FINDINGS', 'VIEW_EVIDENCE', 'VIEW_REPORTS',
    'VIEW_REMEDIATION', 'VIEW_APPROVAL',
}
VIEW_EVENTS = EVENTS - {'ACCOUNT_REGISTERED', 'LOGIN_SUCCEEDED', 'LOGOUT_SUCCEEDED',
                        'PROFILE_UPDATED', 'AVATAR_UPDATED'}


def record_activity(auth, subject, event):
    if not subject or event not in EVENTS:
        return
    try:
        with auth.store.pool.connection() as conn:
            conn.execute('INSERT INTO public.sb_member_activity(subject,event_code) VALUES(%s,%s)',
                         (subject, event))
    except (PostgresError, PoolTimeout) as exc:
        # Never include the request body, account values, or secret material in logs.
        logger.warning('member_activity_write_failed event=%s error_type=%s', event, type(exc).__name__)


def install_activity(app):
    @app.post('/api/password/activity')
    async def record_view(request: Request):
        user = await password_user(request)
        if not user:
            raise PasswordError(401, 'AUTHENTICATION_REQUIRED')
        get_auth(request).check_origin(request)
        if request.headers.get('content-type', '').split(';')[0] != 'application/json':
            raise PasswordError(415, 'JSON_REQUIRED')
        raw = await request.body()
        if len(raw) > 256:
            raise PasswordError(413, 'REQUEST_TOO_LARGE')
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeError):
            raise PasswordError(422, 'INVALID_REQUEST') from None
        if (not isinstance(body, dict) or set(body) != {'event'} or
                not isinstance(body['event'], str) or body['event'] not in VIEW_EVENTS):
            raise PasswordError(422, 'INVALID_ACTIVITY_EVENT')
        auth = get_auth(request)
        await run_in_threadpool(record_activity, auth, user['id'], body['event'])
        return JSONResponse({'recorded': True}, headers={'Cache-Control': 'no-store'})

    @app.get('/api/password/admin/activity')
    async def list_activity(request: Request, limit: int = 50, before: int | None = None):
        user = await password_user(request)
        if not user:
            raise PasswordError(401, 'AUTHENTICATION_REQUIRED')
        if not is_admin(request, user):
            raise PasswordError(403, 'ADMIN_REQUIRED')
        if not 1 <= limit <= 100 or (before is not None and before < 1):
            raise PasswordError(422, 'INVALID_ACTIVITY_PAGE')

        def read():
            auth = get_auth(request)
            with auth.store.pool.connection() as conn:
                rows = conn.execute(
                    'SELECT a.id,ac.username,COALESCE(p.display_name,ac.username),a.event_code,a.created_at '
                    'FROM public.sb_member_activity a '
                    'JOIN public.sb_password_accounts ac ON ac.subject=a.subject '
                    'LEFT JOIN public.sb_password_profiles p ON p.subject=a.subject '
                    'WHERE a.created_at >= now() - interval \'180 days\' '
                    'AND (%s::bigint IS NULL OR a.id < %s::bigint) ORDER BY a.id DESC LIMIT %s',
                    (before, before, limit + 1)).fetchall()
            has_more = len(rows) > limit
            rows = rows[:limit]
            items = [{'username': r[1], 'displayName': r[2], 'event': r[3],
                      'occurredAt': r[4].isoformat()} for r in rows]
            return {'items': items, 'nextBefore': rows[-1][0] if has_more and rows else None}

        try:
            return JSONResponse(await run_in_threadpool(read), headers={'Cache-Control': 'no-store'})
        except (PostgresError, PoolTimeout):
            raise PasswordError(503, 'ACTIVITY_STORAGE_UNAVAILABLE') from None

    @app.get('/api/password/admin/members/{username}')
    async def member_detail(username: str, request: Request):
        user = await password_user(request)
        if not user:
            raise PasswordError(401, 'AUTHENTICATION_REQUIRED')
        if not is_admin(request, user):
            raise PasswordError(403, 'ADMIN_REQUIRED')
        def read():
            with get_auth(request).store.pool.connection() as conn:
                return conn.execute('SELECT ac.username, ac.email, COALESCE(p.display_name, ac.username) FROM public.sb_password_accounts ac LEFT JOIN public.sb_password_profiles p ON p.subject=ac.subject WHERE ac.username=%s', (username,)).fetchone()
        try:
            row = await run_in_threadpool(read)
        except (PostgresError, PoolTimeout):
            raise PasswordError(503, 'MEMBER_STORAGE_UNAVAILABLE') from None
        if not row:
            raise PasswordError(404, 'MEMBER_NOT_FOUND')
        return JSONResponse({'username': row[0], 'email': row[1], 'displayName': row[2], 'realName': None}, headers={'Cache-Control': 'no-store'})


    @app.get('/api/password/admin/activity/members')
    async def list_members(request: Request, limit: int = 20, before: int | None = None):
        await require_activity_admin(request)
        if not 1 <= limit <= 100 or (before is not None and before < 1):
            raise PasswordError(422, 'INVALID_ACTIVITY_PAGE')
        def read():
            with get_auth(request).store.pool.connection() as conn:
                rows = conn.execute(
                    'SELECT ac.username,COALESCE(p.display_name,ac.username),count(*),max(a.id) '
                    'FROM public.sb_member_activity a '
                    'JOIN public.sb_password_accounts ac ON ac.subject=a.subject '
                    'LEFT JOIN public.sb_password_profiles p ON p.subject=ac.subject '
                    "WHERE a.created_at >= now() - interval '180 days' "
                    'GROUP BY ac.username,p.display_name '
                    'HAVING (%s::bigint IS NULL OR max(a.id)<%s::bigint) '
                    'ORDER BY max(a.id) DESC LIMIT %s', (before, before, limit + 1)).fetchall()
            return {'items': [{'username': r[0], 'displayName': r[1], 'count': r[2]} for r in rows[:limit]],
                    'nextBefore': rows[limit-1][3] if len(rows) > limit else None}
        return await activity_response(read)

    @app.get('/api/password/admin/members/{username}/activity')
    async def member_activity(username: str, request: Request, limit: int = 50,
                              before: int | None = None, kind: str = 'all'):
        await require_activity_admin(request)
        if not 1 <= limit <= 100 or (before is not None and before < 1) or kind not in ('all', 'view', 'account'):
            raise PasswordError(422, 'INVALID_ACTIVITY_PAGE')
        def read():
            with get_auth(request).store.pool.connection() as conn:
                if not conn.execute('SELECT 1 FROM public.sb_password_accounts WHERE username=%s', (username,)).fetchone():
                    raise PasswordError(404, 'MEMBER_NOT_FOUND')
                rows = conn.execute(
                    'SELECT a.id,a.event_code,a.created_at FROM public.sb_member_activity a '
                    'JOIN public.sb_password_accounts ac ON ac.subject=a.subject '
                    "WHERE ac.username=%s AND a.created_at >= now() - interval '180 days' "
                    'AND (%s::bigint IS NULL OR (a.created_at,a.id) < '
                    '(SELECT created_at,id FROM public.sb_member_activity WHERE id=%s::bigint AND subject=ac.subject)) '
                    "AND (%s='all' OR (%s='view' AND a.event_code=ANY(%s)) "
                    "OR (%s='account' AND NOT a.event_code=ANY(%s))) "
                    'ORDER BY a.created_at DESC,a.id DESC LIMIT %s',
                    (username, before, before, kind, kind, sorted(VIEW_EVENTS), kind, sorted(VIEW_EVENTS), limit + 1)).fetchall()
            return {'items': [{'event': r[1], 'occurredAt': r[2].isoformat()} for r in rows[:limit]],
                    'nextBefore': rows[limit-1][0] if len(rows) > limit else None}
        return await activity_response(read)


async def require_activity_admin(request):
    user = await password_user(request)
    if not user:
        raise PasswordError(401, 'AUTHENTICATION_REQUIRED')
    if not is_admin(request, user):
        raise PasswordError(403, 'ADMIN_REQUIRED')


async def activity_response(read):
    try:
        return JSONResponse(await run_in_threadpool(read), headers={'Cache-Control': 'no-store'})
    except (PostgresError, PoolTimeout):
        raise PasswordError(503, 'ACTIVITY_STORAGE_UNAVAILABLE') from None
