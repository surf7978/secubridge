import secrets

from test_password_api import db, client, signup, login, HEADERS


def test_member_history_counts_dates_pages_and_admin(client, db, monkeypatch):
    import hashlib
    endpoints = ['/api/password/admin/activity/members', '/api/password/admin/members/member1/activity']
    for path in endpoints:
        assert client.get(path).status_code == 401
    password = signup(client)
    login(client, password)
    for path in endpoints:
        assert client.get(path).status_code == 403
    code = secrets.token_urlsafe(32)
    monkeypatch.setenv('ADMIN_ACCESS_CODE_SHA256', hashlib.sha256(code.encode()).hexdigest())
    assert client.post('/api/password/admin', headers=HEADERS, json={'code': code}).status_code == 200
    signup(client, 'member2')
    with db.connection() as conn:
        subject = conn.execute("SELECT subject FROM public.sb_password_accounts WHERE username='member1'").fetchone()[0]
        for index in range(55):
            conn.execute("INSERT INTO public.sb_member_activity(subject,event_code,created_at) VALUES(%s,%s,now() - %s * interval '1 day')",
                         (subject, 'VIEW_DASHBOARD' if index % 2 else 'LOGIN_SUCCEEDED', index % 3))
        conn.execute("INSERT INTO public.sb_member_activity(subject,event_code,created_at) VALUES(%s,'VIEW_REPORTS',now()-interval '181 days')", (subject,))
    page = client.get(endpoints[0] + '?limit=1').json()
    assert page['items'] == [{'username': 'member1', 'displayName': 'member1', 'count': 57}]
    older = client.get(endpoints[0] + '?limit=1&before=' + str(page['nextBefore'])).json()
    assert older['items'][0]['username'] == 'member2'
    detail = client.get(endpoints[1] + '?limit=50').json()
    assert len(detail['items']) == 50 and detail['nextBefore']
    rest = client.get(endpoints[1] + '?before=' + str(detail['nextBefore'])).json()
    assert len(rest['items']) == 7 and rest['nextBefore'] is None
    assert len({event['occurredAt'][:10] for event in detail['items']}) == 3
    views = client.get(endpoints[1] + '?kind=view').json()['items']
    assert len(views) == 27 and all(item['event'] == 'VIEW_DASHBOARD' for item in views)
    assert client.get('/api/password/admin/members/missing/activity').status_code == 404
    assert client.get(endpoints[1] + '?kind=invalid').status_code == 422
    assert client.get(endpoints[0] + '?limit=0').status_code == 422
