"""Same-origin password endpoints. No external identity headers are trusted."""
import json
import os
from contextlib import asynccontextmanager
from threading import Lock
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from psycopg import Error as PostgresError
from psycopg_pool import ConnectionPool, PoolTimeout
from starlette.concurrency import run_in_threadpool

from backend.db_errors import log_db_error
from backend.password_hash import hash_password
from backend.services.account_sessions import AccountSessions
from backend.services.password_accounts import PasswordAccounts
from backend.services.password_postgres import PasswordPostgres


class PasswordError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


def parse_origins(value):
    """쉼표로 구분한 허용 원점 목록을 검사해 돌려준다(예: Cloud Run 기본 주소 두 개).

    각 원점은 경로·쿼리·계정 정보가 없는 https여야 하며, http는 루프백에서만 허용한다.
    쿠키 이름과 secure 속성을 하나로 정하려고 모든 원점의 scheme이 같아야 한다.
    """
    origins = tuple(dict.fromkeys(
        part.strip().rstrip('/') for part in str(value or '').split(',') if part.strip()))
    if not origins:
        raise ValueError('INVALID_PASSWORD_AUTH_ORIGIN')
    for origin in origins:
        parsed = urlsplit(origin)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username
                or parsed.password or parsed.path or parsed.query or parsed.fragment
                or (parsed.scheme == 'http' and parsed.hostname not in ('localhost', '127.0.0.1', '::1'))):
            raise ValueError('INVALID_PASSWORD_AUTH_ORIGIN')
    if len({urlsplit(origin).scheme for origin in origins}) != 1:
        raise ValueError('INVALID_PASSWORD_AUTH_ORIGIN')
    return origins


class PasswordAuth:
    def __init__(self, pool, origin):
        self.origins = parse_origins(origin)
        self.origin, self.secure = self.origins[0], urlsplit(self.origins[0]).scheme == 'https'
        self.cookie = '__Host-sb_session' if self.secure else 'sb_local_session'
        self.store = PasswordPostgres(pool)
        self.sessions = AccountSessions(self.store)
        self.accounts = PasswordAccounts(self.store, self.sessions, hash_password(os.urandom(32).hex()))

    def check_origin(self, request):
        if (request.headers.get('origin') not in self.origins
                or request.headers.get('sec-fetch-site') == 'cross-site'
                or request.headers.get('x-secubridge-request') != '1'):
            raise PasswordError(403, 'REQUEST_ORIGIN_REJECTED')

    def user(self, request):
        subject = self.sessions.authenticate(request.cookies.get(self.cookie, ''))
        return self.store.read_user(subject) if subject else None

    def action(self, request, action, body):
        self.check_origin(request)
        from backend.password_activity import record_activity
        peer = request.client.host if request.client else 'unknown'
        if not self.store.consume_limit(action + ':ip:' + peer, 40 if action == 'availability' else 20):
            raise PasswordError(429, 'RATE_LIMITED')
        if action == 'logout':
            if body:
                raise PasswordError(422, 'INVALID_REQUEST')
            token = request.cookies.get(self.cookie, '')
            subject = self.sessions.authenticate(token)
            self.accounts.logout(token)
            record_activity(self, subject, 'LOGOUT_SUCCEEDED')
            result = JSONResponse({'ok': True})
            result.delete_cookie(self.cookie, path='/', secure=self.secure, httponly=True, samesite='lax')
            return result
        username = body.get('username')
        if action == 'availability':
            if set(body) != {'username'}:
                raise PasswordError(422, 'INVALID_REQUEST')
            return JSONResponse({'available': self.accounts.username_available(username)})
        if action == 'nickname-availability':
            from backend.services.password_nicknames import nickname_exists, nickname_value
            if set(body) != {'nickname'}:
                raise PasswordError(422, 'INVALID_REQUEST')
            name = nickname_value(body['nickname'])
            with self.store.pool.connection() as conn:
                available = not nickname_exists(conn, name)
            return JSONResponse({'available': available})
        password = body.get('password')
        if not isinstance(password, str) or len(password) > 256:
            raise PasswordError(422, 'INVALID_PASSWORD')
        if action == 'signup':
            if set(body) not in ({'username', 'password', 'passwordConfirm', 'email'}, {'username', 'password', 'passwordConfirm', 'email', 'nickname'}) or password != body['passwordConfirm']:
                raise PasswordError(422, 'INVALID_REGISTRATION')
            extra = {}
            if 'nickname' in body:
                from backend.services.password_nicknames import nickname_value
                extra['nickname'] = nickname_value(body['nickname'])
            if not self.accounts.register(username, password, body.get('email'), **extra):
                raise PasswordError(409, 'USERNAME_TAKEN')
            created = self.store.find_credentials(username)
            record_activity(self, created[0] if created else None, 'ACCOUNT_REGISTERED')
            return JSONResponse({'created': True}, status_code=201)
        if set(body) - {'username', 'password', 'keep'} or type(body.get('keep', False)) is not bool:
            raise PasswordError(422, 'INVALID_REQUEST')
        if not isinstance(username, str) or len(username) > 32:
            raise PasswordError(401, 'INVALID_CREDENTIALS')
        if not self.store.consume_limit('login:user:' + username, 10):
            raise PasswordError(429, 'RATE_LIMITED')
        token = self.accounts.login(username, password, body.get('keep', False))
        if token is None:
            raise PasswordError(401, 'INVALID_CREDENTIALS')
        credentials = self.store.find_credentials(username)
        record_activity(self, credentials[0] if credentials else None, 'LOGIN_SUCCEEDED')
        self.accounts.logout(request.cookies.get(self.cookie, ''))
        result = JSONResponse({'authenticated': True})
        result.set_cookie(self.cookie, token, path='/', secure=self.secure, httponly=True,
                          samesite='lax', max_age=2592000 if body.get('keep') else None)
        return result


def get_auth(request):
    with request.app.state.password_auth_lock:
        if request.app.state.password_auth is None:
            url = os.getenv('DATABASE_URL', '').strip()
            origin = os.getenv('PASSWORD_AUTH_ORIGIN', '').strip().rstrip('/')
            if not url or not origin:
                raise PasswordError(503, 'PASSWORD_AUTH_NOT_CONFIGURED')
            try:
                pool = ConnectionPool(url, min_size=0, max_size=4, timeout=5,
                                      kwargs={'connect_timeout': 5}, open=False)
                auth = PasswordAuth(pool, origin)
                pool.open()
            except ValueError:
                raise PasswordError(503, 'PASSWORD_AUTH_NOT_CONFIGURED') from None
            request.app.state.password_auth_pool = pool
            request.app.state.password_auth = auth
        return request.app.state.password_auth


async def password_user(request):
    def read():
        return get_auth(request).user(request)
    try:
        return await run_in_threadpool(read)
    except (PostgresError, PoolTimeout):
        raise PasswordError(503, 'ACCOUNT_STORAGE_UNAVAILABLE') from None


def install(app):
    app.state.password_auth_lock = Lock()
    app.state.password_auth = None
    app.state.password_auth_pool = None
    old_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with old_lifespan(application):
            try:
                yield
            finally:
                if application.state.password_auth_pool:
                    application.state.password_auth_pool.close()
    app.router.lifespan_context = lifespan

    @app.exception_handler(PasswordError)
    async def password_error(_request, exc):
        headers = {'Cache-Control': 'no-store'}
        if exc.status == 503:
            log_db_error(exc.code, exc)
        if exc.status == 429:
            headers['Retry-After'] = '600'
        return JSONResponse({'code': exc.code}, status_code=exc.status, headers=headers)

    router = APIRouter()

    @router.get('/api/password/me')
    async def me(request: Request):
        user = await password_user(request)
        return JSONResponse({'authenticated': user is not None, 'user': user}, headers={'Cache-Control': 'no-store'})

    @router.post('/api/password/{action}')
    async def mutate(action: str, request: Request):
        if action not in ('availability', 'nickname-availability', 'signup', 'login', 'logout'):
            raise PasswordError(404, 'NOT_FOUND')
        if request.headers.get('content-type', '').split(';')[0] != 'application/json':
            raise PasswordError(415, 'JSON_REQUIRED')
        raw = bytearray()
        async for part in request.stream():
            raw.extend(part)
            if len(raw) > 4096:
                raise PasswordError(413, 'REQUEST_TOO_LARGE')
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeError):
            raise PasswordError(422, 'INVALID_REQUEST') from None
        if not isinstance(body, dict):
            raise PasswordError(422, 'INVALID_REQUEST')
        try:
            result = await run_in_threadpool(lambda: get_auth(request).action(request, action, body))
            result.headers['Cache-Control'] = 'no-store'
            return result
        except ValueError as exc:
            code = str(exc)
            if code in ('NICKNAME_TAKEN', 'INVALID_DISPLAY_NAME'):
                raise PasswordError(409 if code == 'NICKNAME_TAKEN' else 422, code) from None
            raise PasswordError(422, 'INVALID_REQUEST') from None
        except (PostgresError, PoolTimeout):
            raise PasswordError(503, 'ACCOUNT_STORAGE_UNAVAILABLE') from None
    app.include_router(router)
