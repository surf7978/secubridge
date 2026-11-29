"""Real PostgreSQL tests; never use the operational DATABASE_URL."""
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import ConnectionPool

from backend.password_auth import PasswordAuth, install
from backend.password_admin import install as install_admin
from backend.password_activity import install_activity
from backend.password_profile import install_profile
from backend.password_site import install_pages

ORIGIN = 'http://127.0.0.1:8027'
HEADERS = {'Origin': ORIGIN, 'X-SecuBridge-Request': '1'}
MIGRATION = Path(__file__).resolve().parents[1] / 'backend/workflow/migrations/003_password_accounts.sql'
PROFILE_MIGRATION = MIGRATION.with_name('004_password_profiles.sql')
ACTIVITY_MIGRATION = MIGRATION.with_name('005_member_activity.sql')


@pytest.fixture
def db():
    url = os.getenv('PASSWORD_TEST_DATABASE_URL')
    if not url:
        pytest.skip('PASSWORD_TEST_DATABASE_URL is not configured')
    settings = conninfo_to_dict(url)
    assert settings['host'] == '127.0.0.1' and settings['dbname'].startswith('sb_password_test_'), 'Dedicated local test DB required'
    with ConnectionPool(url, min_size=1, max_size=4) as pool:
        with pool.connection() as conn:
            conn.execute(MIGRATION.read_text(encoding='utf-8'))
            conn.execute(MIGRATION.read_text(encoding='utf-8'))
            conn.execute(PROFILE_MIGRATION.read_text(encoding='utf-8'))
            conn.execute(ACTIVITY_MIGRATION.read_text(encoding='utf-8'))
            conn.execute('TRUNCATE public.sb_member_activity, public.sb_password_profiles, public.sb_password_sessions, public.sb_password_accounts, public.sb_password_limits')
        yield pool


@pytest.fixture
def client(db):
    app = FastAPI()
    install_admin(app)
    install_profile(app)
    install_activity(app)
    install(app)
    install_pages(app)
    app.state.password_auth = PasswordAuth(db, ORIGIN)
    with TestClient(app, base_url=ORIGIN) as client:
        yield client


def signup(client, name='member1'):
    password = secrets.token_urlsafe(18)
    response = client.post('/api/password/signup', headers=HEADERS,
                           json={'username': name, 'password': password, 'passwordConfirm': password, 'email': 'member@example.test'})
    assert response.status_code == 201
    return password


def login(client, password, **extra):
    return client.post('/api/password/login', headers=HEADERS, json={'username': 'member1', 'password': password, **extra})


def test_profile_edits_persist_and_require_password(client, db):
    assert client.get('/api/password/profile').status_code == 401
    assert client.put('/api/password/profile', headers=HEADERS, json={'displayName': '다른 사람'}).status_code == 401
    password = signup(client)
    assert login(client, password).status_code == 200
    assert client.put('/api/password/profile', headers=HEADERS, json={'displayName': '보안 담당자'}).status_code == 200
    assert client.put('/api/password/profile', headers=HEADERS,
                      json={'email': 'changed@example.test', 'password': 'wrong-password'}).status_code == 403
    assert client.put('/api/password/profile', headers=HEADERS,
                      json={'email': 'changed@example.test', 'password': password}).status_code == 200
    profile = client.get('/api/password/profile').json()
    assert profile['displayName'] == '보안 담당자'
    assert profile['email'] == 'changed@example.test'
    with db.connection() as conn:
        assert conn.execute('SELECT email FROM public.sb_password_accounts WHERE username=%s', ('member1',)).fetchone()[0] == profile['email']


def test_avatar_is_private_and_rejects_unsafe_file(client):
    assert client.get('/api/password/avatar').status_code == 401
    password = signup(client)
    login(client, password)
    assert client.put('/api/password/avatar', headers=HEADERS, content=b'<svg></svg>').status_code == 415
    assert client.put('/api/password/avatar', headers=HEADERS, content=b'X' * 262145).status_code == 413
    png = b'\x89PNG\r\n\x1a\n' + b'\x00' * 8 + (1).to_bytes(4, 'big') * 2 + b'data'
    assert client.put('/api/password/avatar', headers=HEADERS, content=png).status_code == 200
    assert client.get('/api/password/avatar').content == png
    assert client.delete('/api/password/avatar', headers=HEADERS).status_code == 200
    assert client.get('/api/password/avatar').status_code == 404


def test_profile_isolation_and_origin(client):
    first_password = signup(client)
    login(client, first_password)
    assert client.put('/api/password/profile', json={'displayName': '위조 요청'}).status_code == 403
    assert client.put('/api/password/profile', headers=HEADERS, json={'displayName': '첫 계정'}).status_code == 200
    second_password = signup(client, 'member2')
    assert client.post('/api/password/login', headers=HEADERS,
                       json={'username': 'member2', 'password': second_password}).status_code == 200
    assert client.get('/api/password/profile').json()['displayName'] is None
    assert client.get('/api/password/avatar').status_code == 404


def test_signup_login_refresh_logout(client, db):
    assert client.get('/', follow_redirects=False).headers['location'] == '/login'
    assert client.get('/demo', follow_redirects=False).headers['location'] == '/login'
    password = signup(client)
    assert not client.cookies
    available = client.post('/api/password/availability', headers=HEADERS, json={'username': 'member1'})
    assert available.json() == {'available': False}
    assert login(client, password + 'wrong').status_code == 401
    result = login(client, password)
    assert result.status_code == 200
    assert 'HttpOnly' in result.headers['set-cookie']
    assert 'SameSite=lax' in result.headers['set-cookie']
    assert password not in result.text
    assert client.get('/api/password/me').json()['user']['emailVerified'] is False
    assert client.get('/demo').status_code == 200
    assert client.get('/account').status_code == 200
    cookie = dict(client.cookies)
    # New app/process-style session lookup uses persisted PostgreSQL records.
    other = FastAPI(); install(other)
    other.state.password_auth = PasswordAuth(db, ORIGIN)
    with TestClient(other, base_url=ORIGIN) as browser:
        browser.cookies.update(cookie)
        assert browser.get('/api/password/me').json()['authenticated'] is True
    assert client.post('/api/password/logout', headers=HEADERS, json={}).status_code == 200
    client.cookies.update(cookie)
    assert client.get('/api/password/me').json()['authenticated'] is False
    assert client.get('/demo', follow_redirects=False).status_code == 303


def test_csrf_validation_and_rate_limit(client):
    assert client.post('/api/password/login', json={}).status_code == 403
    assert client.post('/api/password/login', headers={**HEADERS, 'Origin': 'https://other.example'}, json={}).status_code == 403
    assert client.post('/api/password/login', headers=HEADERS, content='x').status_code == 415
    assert client.post('/api/password/login', headers={**HEADERS, 'Content-Type': 'application/json'}, content='x'*4097).status_code == 413
    assert client.post('/api/password/signup', headers=HEADERS, json={'username': '<img>', 'password': 'x'}).status_code == 422
    password = secrets.token_urlsafe(18)
    for _ in range(10):
        assert login(client, password).status_code == 401
    blocked = login(client, password)
    assert blocked.status_code == 429 and blocked.headers['retry-after'] == '600'


def test_concurrent_duplicate_and_revocation(client, db):
    auth = client.app.state.password_auth
    password = secrets.token_urlsafe(18)
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda _: auth.accounts.register('member1', password, 'm@example.test'), range(2)))
    assert sorted(results) == [False, True]
    first = login(client, password)
    previous = dict(client.cookies)
    assert first.status_code == 200
    second = login(client, password, keep=True)
    assert 'Max-Age=2592000' in second.headers['set-cookie']
    current = dict(client.cookies)
    client.cookies.clear(); client.cookies.update(previous)
    assert client.get('/api/password/me').json()['authenticated'] is False
    client.cookies.clear(); client.cookies.update(current)
    assert client.get('/api/password/me').json()['authenticated'] is True
    with db.connection() as conn:
        conn.execute("UPDATE public.sb_password_sessions SET expires_at=now()-interval '1 second'")
    assert client.get('/api/password/me').json()['authenticated'] is False


def test_users_are_separate_and_hashes_only(client, db):
    password = signup(client)
    signup(client, 'member2')
    login(client, password)
    user = client.get('/api/password/me').json()['user']
    assert user['username'] == 'member1'
    assert set(user) == {'id', 'username', 'email', 'emailVerified'}
    with db.connection() as conn:
        hashes = conn.execute('SELECT password_hash FROM public.sb_password_accounts').fetchall()
        tokens = conn.execute('SELECT token_hash FROM public.sb_password_sessions').fetchall()
        assert all(row[0].startswith('scrypt$') and password not in row[0] for row in hashes)
        assert all(len(row[0]) == 32 for row in tokens)
        assert conn.execute("SELECT relrowsecurity FROM pg_class WHERE relname='sb_password_accounts'").fetchone()[0]


def test_identity_cannot_be_forged(client):
    response = client.get('/api/password/me', headers={'oai-authenticated-user-id': 'admin', 'authorization': 'Bearer fake'})
    assert response.json()['authenticated'] is False
    client.cookies.set('sb_local_session', 'forged')
    assert client.get('/api/password/me').json()['authenticated'] is False
    assert client.get('/demo', follow_redirects=False).status_code == 303
    assert client.get('/demo/assets/index.html').status_code == 404


def test_production_cookie_settings(db):
    app = FastAPI(); install(app)
    app.state.password_auth = PasswordAuth(db, 'https://secubridge.example')
    headers = {**HEADERS, 'Origin': 'https://secubridge.example'}
    with TestClient(app, base_url='https://secubridge.example') as browser:
        password = secrets.token_urlsafe(18)
        assert browser.post('/api/password/signup', headers=headers, json={'username': 'member1', 'password': password, 'passwordConfirm': password, 'email': 'm@example.test'}).status_code == 201
        response = browser.post('/api/password/login', headers=headers, json={'username': 'member1', 'password': password})
        cookie = response.headers['set-cookie']
        assert '__Host-sb_session=' in cookie and 'Secure' in cookie and 'Domain=' not in cookie
        assert browser.get('/api/password/me').json()['authenticated'] is True


def test_storage_failure_does_not_issue_cookie(client, db):
    with db.connection() as conn:
        conn.execute('ALTER TABLE public.sb_password_accounts RENAME TO hidden_accounts')
    try:
        assert login(client, secrets.token_urlsafe(18)).status_code == 503
        assert not client.cookies
    finally:
        with db.connection() as conn:
            conn.execute('ALTER TABLE public.hidden_accounts RENAME TO sb_password_accounts')


def test_admin_code_gate_is_bound_to_password_session(client, monkeypatch):
    import hashlib
    monkeypatch.setenv('ADMIN_ACCESS_CODE_SHA256', hashlib.sha256(b'local-test-admin-code-with-24-characters').hexdigest())
    assert client.get('/admin', follow_redirects=False).status_code == 303
    assert client.get('/api/password/admin').status_code == 401
    password = signup(client)
    login(client, password)
    assert client.get('/api/password/admin').json() == {'admin': False, 'configured': True}
    assert client.get('/approval', follow_redirects=False).headers['location'] == '/admin'
    assert client.post('/api/password/admin', json={'code': 'wrong'}).status_code == 403
    assert client.post('/api/password/admin', headers=HEADERS, json={'code': 'wrong'}).status_code == 401
    ok = client.post('/api/password/admin', headers=HEADERS,
                     json={'code': 'local-test-admin-code-with-24-characters'})
    assert ok.status_code == 200
    assert 'HttpOnly' in ok.headers['set-cookie']
    assert client.get('/api/password/admin').json()['admin'] is True
    assert client.delete('/api/password/admin', headers=HEADERS).status_code == 200
    assert client.get('/api/password/admin').json()['admin'] is False
    client.post('/api/password/admin', headers=HEADERS,
                json={'code': 'local-test-admin-code-with-24-characters'})
    assert client.post('/api/password/logout', headers=HEADERS, json={}).status_code == 200
    assert client.get('/api/password/admin').status_code == 401


def test_admin_activity_first_page_without_before(client, monkeypatch):
    import hashlib
    code = 'local-test-admin-code-with-24-characters'
    monkeypatch.setenv('ADMIN_ACCESS_CODE_SHA256', hashlib.sha256(code.encode()).hexdigest())
    login(client, signup(client))
    assert client.post('/api/password/admin', headers=HEADERS, json={'code': code}).status_code == 200
    first = client.get('/api/password/admin/activity')  # 화면의 첫 요청처럼 before 없이 호출
    assert first.status_code == 200
    assert [item['event'] for item in first.json()['items']][:2] == ['LOGIN_SUCCEEDED', 'ACCOUNT_REGISTERED']
    assert client.get('/api/password/admin/activity?before=1').json()['items'] == []


def test_nickname_signup_profile_duplicates_and_length(client, db):
    password = secrets.token_urlsafe(18)
    payload = {'username': 'member1', 'password': password, 'passwordConfirm': password,
               'email': 'm@example.test', 'nickname': '보안담당'}
    assert client.post('/api/password/signup', headers=HEADERS, json=payload).status_code == 201
    assert login(client, password).status_code == 200
    assert client.get('/api/password/profile').json()['displayName'] == '보안담당'
    assert client.put('/api/password/profile', headers=HEADERS, json={'displayName': '보안담당'}).status_code == 200
    for name in ('가', '가' * 11):
        assert client.put('/api/password/profile', headers=HEADERS, json={'displayName': name}).status_code == 422
    check = client.post('/api/password/nickname-availability', headers=HEADERS, json={'nickname': '보안담당'})
    assert check.json() == {'available': False}
    duplicate = client.post('/api/password/signup', headers=HEADERS, json={**payload, 'username': 'member2'})
    assert duplicate.status_code == 409 and duplicate.json()['code'] == 'NICKNAME_TAKEN'
    signup(client, 'member2')
    duplicate = client.put('/api/password/profile', headers=HEADERS, json={'displayName': 'member2'})
    assert duplicate.status_code == 409
    assert client.get('/api/password/profile').json()['displayName'] == '보안담당'
    assert client.put('/api/password/profile', headers=HEADERS, json={'displayName': '가' * 10}).status_code == 200
    assert client.post('/api/password/nickname-availability', json={'nickname': '사용가능'}).status_code == 403
    with db.connection() as conn:
        conn.execute("UPDATE public.sb_password_profiles SET display_name=%s", ('예전의긴닉네임을보존합니다',))
    assert client.get('/api/password/profile').json()['displayName'] == '예전의긴닉네임을보존합니다'


def test_concurrent_nickname_signup_allows_only_one(client, db):
    auth = client.app.state.password_auth
    def register(username):
        try:
            return auth.accounts.register(username, secrets.token_urlsafe(18), 'm@example.test', '같은닉네임')
        except ValueError as error:
            return str(error)
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(register, ['member1', 'member2']))
    assert results.count(True) == 1 and results.count('NICKNAME_TAKEN') == 1
    with db.connection() as conn:
        assert conn.execute('SELECT count(*) FROM public.sb_password_accounts').fetchone()[0] == 1
