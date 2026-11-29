"""Password login and existing dashboard, served from one FastAPI origin."""
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, FileResponse
from backend.ui_assets import HTML_SECURITY_HEADERS, UiStaticFiles, ui_file

from backend.password_auth import PasswordError, get_auth, install, password_user
from backend.password_admin import is_admin, install as install_admin
from backend.password_profile import install_profile
from backend.password_activity import install_activity, record_activity

ROOT = Path(__file__).resolve().parents[1]


def install_pages(app):
    @app.middleware('http')
    async def pages(request: Request, call_next):
        path = request.url.path
        if path.startswith('/demo/assets/') and path.endswith('.html'):
            return JSONResponse({'code': 'NOT_FOUND'}, status_code=404)
        if path == '/' and request.method in ('GET', 'HEAD'):
            return RedirectResponse('/login', status_code=307)
        if path in ('/login', '/signup', '/demo', '/account', '/admin', '/approval') and request.method in ('GET', 'HEAD'):
            try:
                user = await password_user(request)
            except PasswordError as exc:
                if path in ('/demo', '/account', '/admin', '/approval'):
                    return JSONResponse({'code': exc.code}, status_code=exc.status, headers={'Cache-Control': 'no-store'})
                user = None  # Login page still exposes a readable storage error on submit.
            if path in ('/demo', '/account', '/admin', '/approval') and not user:
                return RedirectResponse('/login', status_code=303, headers={'Cache-Control': 'no-store'})
            if path == '/approval':
                if not is_admin(request, user):
                    return RedirectResponse('/admin', status_code=303, headers={'Cache-Control': 'no-store'})
                from starlette.concurrency import run_in_threadpool
                await run_in_threadpool(record_activity, get_auth(request), user['id'], 'VIEW_APPROVAL')
                return await call_next(request)
            if path in ('/login', '/signup') and user:
                return RedirectResponse('/demo', status_code=303, headers={'Cache-Control': 'no-store'})
            if path == '/demo':
                from starlette.concurrency import run_in_threadpool
                await run_in_threadpool(record_activity, get_auth(request), user['id'], 'VIEW_DASHBOARD')
                html = ui_file('index.html').read_text(encoding='utf-8')
                html = html.replace('/demo/assets/account.js?v=2', '/demo/assets/password-account.mjs?v=4')
                html = html.replace('Demo workspace', '보안 조치 작업 공간')
                html = html.replace('<a id="account-profile-link"', '<a id="account-admin-link" href="/admin" hidden>관리자 권한 관리</a><a id="account-profile-link"')
                html = html.replace('href="/account">내 계정</a>', 'href="/account">프로필</a>')
                html = html.replace('<head>', '<head><link rel="icon" type="image/png" href="/password-assets/secubridge-favicon.png?v=3">')
                html = html.replace('</head>', '<link rel="stylesheet" href="/demo/assets/password-dashboard.css?v=4"></head>')
            elif path == '/admin':
                html = ui_file('password-admin.html').read_text(encoding='utf-8')
            else:
                html = ui_file('password-login.html').read_text(encoding='utf-8')
            return HTMLResponse(html, headers=HTML_SECURITY_HEADERS)
        response = await call_next(request)
        if path.startswith('/api/password/'):
            response.headers['Cache-Control'] = 'no-store'
            response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.get('/password-assets/secubridge-favicon.png', include_in_schema=False)
    def favicon():
        return FileResponse(ui_file('secubridge-login-favicon.png'), media_type='image/png')

    # Preserve the existing server-to-server bridge while adding cookie identity.
    previous = getattr(app.state, 'workflow_identity_provider', None)

    async def session_identity(request):
        if request.headers.get('authorization') and previous:
            import inspect
            result = previous(request)
            return await result if inspect.isawaitable(result) else result
        from starlette.concurrency import run_in_threadpool
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            await run_in_threadpool(lambda: get_auth(request).check_origin(request))
        user = await password_user(request)
        if not user:
            raise PasswordError(401, 'AUTHENTICATION_REQUIRED')
        return 'password:' + user['id']
    app.state.workflow_identity_provider = session_identity


def create_app():
    load_dotenv(ROOT / '.env', override=False)
    app = FastAPI(title='SecuBridge 계정')
    install_admin(app)
    install_profile(app)
    install_activity(app)
    install(app)
    install_pages(app)
    app.mount('/demo/assets', UiStaticFiles(), name='assets')

    @app.api_route('/api/workflow/{path:path}', methods=['GET', 'POST'])
    def workflow_unavailable(path: str):
        return JSONResponse({'code': 'WORKFLOW_NOT_CONNECTED'}, status_code=503, headers={'Cache-Control': 'no-store'})
    return app


app = create_app()
