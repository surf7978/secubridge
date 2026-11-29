"""Extra admin-code gate bound to the existing password session."""
import base64
import hashlib
import hmac
import os
import time

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from backend.password_auth import PasswordError, get_auth, password_user

TTL = 8 * 60 * 60


def _cookie(request):
    return '__Host-sb_admin' if get_auth(request).secure else 'sb_local_admin'


def _key():
    digest = os.getenv('ADMIN_ACCESS_CODE_SHA256', '')
    if len(digest) != 64:
        return None
    try:
        return bytes.fromhex(digest)
    except ValueError:
        return None


def _session_hash(request):
    token = request.cookies.get(get_auth(request).cookie, '')
    return hashlib.sha256(token.encode()).hexdigest() if token else ''


def is_admin(request, user):
    key = _key()
    if not key or not user:
        return False
    value = request.cookies.get(_cookie(request), '')
    try:
        payload, signature = value.split('.')
        expected = hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return False
        raw = base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)).decode()
        subject, session_hash, expiry = raw.split('|')
        return (hmac.compare_digest(subject, user['id']) and
                hmac.compare_digest(session_hash, _session_hash(request)) and
                int(expiry) > time.time())
    except (ValueError, UnicodeError):
        return False


def _issue(request, user):
    raw = f"{user['id']}|{_session_hash(request)}|{int(time.time()) + TTL}"
    payload = base64.urlsafe_b64encode(raw.encode()).decode().rstrip('=')
    return payload + '.' + hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()


def install(app):
    @app.get('/api/password/admin')
    async def status(request: Request):
        user = await password_user(request)
        if not user:
            raise PasswordError(401, 'AUTHENTICATION_REQUIRED')
        return JSONResponse({'admin': is_admin(request, user), 'configured': _key() is not None},
                            headers={'Cache-Control': 'no-store'})

    @app.post('/api/password/admin')
    async def activate(request: Request):
        user = await password_user(request)
        if not user:
            raise PasswordError(401, 'AUTHENTICATION_REQUIRED')
        get_auth(request).check_origin(request)
        if request.headers.get('content-type', '').split(';')[0] != 'application/json':
            raise PasswordError(415, 'JSON_REQUIRED')
        raw = await request.body()
        if len(raw) > 1024:
            raise PasswordError(413, 'REQUEST_TOO_LARGE')
        import json
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeError):
            raise PasswordError(422, 'INVALID_REQUEST') from None
        if not isinstance(body, dict) or set(body) != {'code'} or not isinstance(body['code'], str):
            raise PasswordError(422, 'INVALID_REQUEST')
        key = _key()
        if not key:
            raise PasswordError(503, 'ADMIN_CODE_NOT_CONFIGURED')
        def verify():
            store = get_auth(request).store
            peer = request.client.host if request.client else 'unknown'
            limit_key = 'admin:' + hashlib.sha256(f"{user['id']}:{peer}".encode()).hexdigest()
            if not store.consume_limit(limit_key, 5):
                raise PasswordError(429, 'RATE_LIMITED')
            actual = hashlib.sha256(body['code'].strip().encode()).digest()
            return hmac.compare_digest(actual, key)
        if not await run_in_threadpool(verify):
            raise PasswordError(401, 'INVALID_ADMIN_CODE')
        result = JSONResponse({'admin': True}, headers={'Cache-Control': 'no-store'})
        result.set_cookie(_cookie(request), _issue(request, user), max_age=TTL, secure=get_auth(request).secure,
                          httponly=True, samesite='lax', path='/')
        return result

    @app.delete('/api/password/admin')
    async def revoke(request: Request):
        user = await password_user(request)
        if not user:
            raise PasswordError(401, 'AUTHENTICATION_REQUIRED')
        get_auth(request).check_origin(request)
        result = JSONResponse({'admin': False}, headers={'Cache-Control': 'no-store'})
        result.delete_cookie(_cookie(request), secure=get_auth(request).secure,
                             httponly=True, samesite='lax', path='/')
        return result
