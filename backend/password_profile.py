"""Private profile settings backed by the existing password identity."""
import json

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from psycopg import Error as PostgresError
from psycopg_pool import PoolTimeout
from starlette.concurrency import run_in_threadpool

from backend.password_auth import PasswordError, get_auth
from backend.password_hash import verify_password
from backend.services.password_accounts import _EMAIL


def _identity(request):
    auth = get_auth(request)
    user = auth.user(request)
    if not user:
        raise PasswordError(401, 'AUTHENTICATION_REQUIRED')
    return auth, user


def _read(auth, subject):
    with auth.store.pool.connection() as conn:
        row = conn.execute('SELECT display_name, avatar IS NOT NULL FROM public.sb_password_profiles WHERE subject=%s', (subject,)).fetchone()
    return {'displayName': row[0] if row else None, 'hasAvatar': bool(row and row[1])}


def _image_type(raw):
    if raw.startswith(b'\x89PNG\r\n\x1a\n') and len(raw) >= 24:
        width, height = int.from_bytes(raw[16:20], 'big'), int.from_bytes(raw[20:24], 'big')
        kind = 'image/png'
    elif raw.startswith(b'\xff\xd8\xff') and raw.endswith(b'\xff\xd9'):
        # The browser decodes the file before upload; the server limits payload size.
        width = height = 1
        kind = 'image/jpeg'
    else:
        raise PasswordError(415, 'INVALID_AVATAR')
    if not (1 <= width <= 4096 and 1 <= height <= 4096):
        raise PasswordError(422, 'INVALID_AVATAR')
    return kind


def install_profile(app):
    @app.get('/api/password/profile')
    async def profile(request: Request):
        try:
            def read():
                auth, user = _identity(request)
                return {'username': user['username'], 'email': user['email'], **_read(auth, user['id'])}
            return JSONResponse(await run_in_threadpool(read), headers={'Cache-Control': 'no-store'})
        except (PostgresError, PoolTimeout):
            raise PasswordError(503, 'ACCOUNT_STORAGE_UNAVAILABLE') from None

    @app.put('/api/password/profile')
    async def update_profile(request: Request):
        if request.headers.get('content-type', '').split(';')[0] != 'application/json':
            raise PasswordError(415, 'JSON_REQUIRED')
        raw = await request.body()
        if len(raw) > 1024:
            raise PasswordError(413, 'REQUEST_TOO_LARGE')
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeError):
            raise PasswordError(422, 'INVALID_REQUEST') from None
        if not isinstance(body, dict) or set(body) not in ({'displayName'}, {'email', 'password'}):
            raise PasswordError(422, 'INVALID_REQUEST')
        try:
            def save():
                auth, user = _identity(request)
                auth.check_origin(request)
                if 'displayName' in body:
                    from backend.services.password_nicknames import check_nickname_write, nickname_value
                    name = nickname_value(body['displayName'])
                    with auth.store.pool.connection() as conn:
                        check_nickname_write(conn, name, user['id'])
                        conn.execute('INSERT INTO public.sb_password_profiles(subject,display_name) VALUES(%s,%s) '
                                     'ON CONFLICT(subject) DO UPDATE SET display_name=excluded.display_name,updated_at=now()',
                                     (user['id'], name.strip()))
                else:
                    email, password = body['email'], body['password']
                    if not isinstance(email, str) or len(email) > 254 or not _EMAIL.fullmatch(email):
                        raise PasswordError(422, 'INVALID_EMAIL')
                    if not isinstance(password, str) or len(password) > 256:
                        raise PasswordError(422, 'INVALID_PASSWORD')
                    with auth.store.pool.connection() as conn:
                        row = conn.execute('SELECT password_hash FROM public.sb_password_accounts WHERE subject=%s FOR UPDATE', (user['id'],)).fetchone()
                        if not row or not verify_password(password, row[0]):
                            raise PasswordError(403, 'INVALID_CREDENTIALS')
                        conn.execute('UPDATE public.sb_password_accounts SET email=%s WHERE subject=%s', (email, user['id']))
                from backend.password_activity import record_activity
                record_activity(auth, user['id'], 'PROFILE_UPDATED')
                return {'saved': True}
            return JSONResponse(await run_in_threadpool(save), headers={'Cache-Control': 'no-store'})
        except ValueError as exc:
            code = str(exc)
            raise PasswordError(409 if code == 'NICKNAME_TAKEN' else 422, code) from None
        except (PostgresError, PoolTimeout):
            raise PasswordError(503, 'ACCOUNT_STORAGE_UNAVAILABLE') from None

    @app.get('/api/password/avatar')
    async def avatar(request: Request):
        try:
            def read():
                auth, user = _identity(request)
                with auth.store.pool.connection() as conn:
                    return conn.execute('SELECT avatar,avatar_mime FROM public.sb_password_profiles WHERE subject=%s', (user['id'],)).fetchone()
            row = await run_in_threadpool(read)
            if not row or row[0] is None:
                raise PasswordError(404, 'AVATAR_NOT_FOUND')
            return Response(bytes(row[0]), media_type=row[1], headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})
        except (PostgresError, PoolTimeout):
            raise PasswordError(503, 'ACCOUNT_STORAGE_UNAVAILABLE') from None

    @app.put('/api/password/avatar')
    async def upload_avatar(request: Request):
        raw = bytearray()
        async for part in request.stream():
            raw.extend(part)
            if len(raw) > 262144:
                raise PasswordError(413, 'AVATAR_TOO_LARGE')
        mime = _image_type(raw)
        try:
            def save():
                auth, user = _identity(request)
                auth.check_origin(request)
                with auth.store.pool.connection() as conn:
                    conn.execute('INSERT INTO public.sb_password_profiles(subject,display_name,avatar,avatar_mime) VALUES(%s,%s,%s,%s) '
                                 'ON CONFLICT(subject) DO UPDATE SET avatar=excluded.avatar,avatar_mime=excluded.avatar_mime,updated_at=now()',
                                 (user['id'], user['username'], bytes(raw), mime))
                from backend.password_activity import record_activity
                record_activity(auth, user['id'], 'AVATAR_UPDATED')
            await run_in_threadpool(save)
            return JSONResponse({'saved': True}, headers={'Cache-Control': 'no-store'})
        except (PostgresError, PoolTimeout):
            raise PasswordError(503, 'ACCOUNT_STORAGE_UNAVAILABLE') from None

    @app.delete('/api/password/avatar')
    async def delete_avatar(request: Request):
        try:
            def remove():
                auth, user = _identity(request)
                auth.check_origin(request)
                with auth.store.pool.connection() as conn:
                    conn.execute('UPDATE public.sb_password_profiles SET avatar=NULL,avatar_mime=NULL,updated_at=now() WHERE subject=%s', (user['id'],))
                from backend.password_activity import record_activity
                record_activity(auth, user['id'], 'AVATAR_UPDATED')
            await run_in_threadpool(remove)
            return JSONResponse({'deleted': True}, headers={'Cache-Control': 'no-store'})
        except (PostgresError, PoolTimeout):
            raise PasswordError(503, 'ACCOUNT_STORAGE_UNAVAILABLE') from None
