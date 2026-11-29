import time
import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.services.gcp_iam_membership import MembershipUnavailable
from backend.services.google_identity import GoogleIdentity, GoogleIdentityInvalid
from backend.workflow.api import install
from backend.workflow.google_link import AUDIENCE, ISSUER, GoogleLinkService

SECRET = 'workflow-google-link-test-secret-is-32-bytes'
NONCE = 'x' * 43


class Store:
    def __init__(self): self.links = []
    def link_google(self, *args): self.links.append(args)


class Verifier:
    def verify(self, token, nonce):
        if token != 'good-token' or nonce != NONCE: raise GoogleIdentityInvalid()
        return GoogleIdentity(subject='google-123', email='member@example.com')


class Membership:
    def __init__(self, result=True): self.result = result
    def is_direct_member(self, email):
        assert email == 'member@example.com'
        if self.result is None: raise MembershipUnavailable()
        return self.result


def bearer(**overrides):
    now = int(time.time())
    payload = {'iss':ISSUER, 'aud':AUDIENCE, 'sub':'site-user', 'nonce':NONCE, 'iat':now, 'exp':now+30}
    payload.update(overrides)
    return {'Authorization':'Bearer '+jwt.encode(payload, SECRET, algorithm='HS256')}


def client(monkeypatch, member=True):
    monkeypatch.setenv('WORKFLOW_BRIDGE_SECRET', SECRET)
    monkeypatch.setenv('AUTH_SECRET', 'different-account-secret-over-32-bytes')
    app = FastAPI(); install(app)
    store = Store()
    app.state.google_link_service = GoogleLinkService(store, Verifier(), Membership(member))
    return TestClient(app), store


def test_verified_site_google_and_team_are_bound(monkeypatch):
    app, store = client(monkeypatch)
    response = app.post('/api/workflow/google-link', headers=bearer(), json={'id_token':'good-token'})
    assert response.status_code == 200
    assert response.json() == {'linked':True}
    assert store.links == [('site-user','google-123','member@example.com')]


@pytest.mark.parametrize('headers,token', [
    ({}, 'good-token'), (bearer(aud='secubridge-workflow'), 'good-token'),
    (bearer(nonce='wrong'), 'good-token'), (bearer(), 'bad-token'),
])
def test_bad_identity_never_links(monkeypatch, headers, token):
    app, store = client(monkeypatch)
    response = app.post('/api/workflow/google-link', headers=headers, json={'id_token':token})
    assert response.status_code == 401
    assert store.links == []


@pytest.mark.parametrize('membership,status', [(False,403),(None,503)])
def test_membership_denial_and_unavailable_fail_closed(monkeypatch, membership, status):
    app, store = client(monkeypatch, membership)
    response = app.post('/api/workflow/google-link', headers=bearer(), json={'id_token':'good-token'})
    assert response.status_code == status
    assert store.links == []
