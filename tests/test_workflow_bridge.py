"""Workflow bridge rejects tokens from browsers and other token domains."""
import time
import os
import shutil
import subprocess
import sys
from uuid import uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.workflow.api import install
from backend.workflow.bridge import AUDIENCE, ISSUER, workflow_bridge_identity

SECRET = "workflow-bridge-test-secret-32-bytes-long"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WORKFLOW_BRIDGE_SECRET", SECRET)
    monkeypatch.setenv("AUTH_SECRET", "different-account-secret-32-bytes-long")
    app = FastAPI()
    install(app)
    app.state.workflow_identity_provider = workflow_bridge_identity
    class Store:
        def list(self, actor):
            return [{"id": "fixture", "name": actor, "version": 1}]
    class Engine:
        store = Store()
    app.state.workflow_engine = Engine()
    class ReplayStore:
        def __init__(self): self.seen = set()
        def consume_workflow_token(self, token_id, _expiry):
            if token_id in self.seen: return False
            self.seen.add(token_id)
            return True
    app.state.workflow_token_replay_store = ReplayStore()
    with TestClient(app) as test_client:
        yield test_client


def token(**overrides):
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": "test-user", "iat": now,
              "exp": now + 30, "jti": uuid4().hex}
    claims.update(overrides)
    return jwt.encode(claims, SECRET, algorithm="HS256")


def test_verified_subject_is_used_instead_of_client_header(client):
    response = client.get("/api/workflow/projects", headers={
        "Authorization": "Bearer " + token(), "X-User-ID": "other-user"})
    assert response.status_code == 200
    assert response.json()[0]["name"] == "test-user"


@pytest.mark.parametrize("claims", [
    {"aud": "secubridge-account"}, {"iss": "secubridge-account-worker"},
    {"exp": 1}, {"sub": ""}, {"exp": int(time.time()) + 3600},
])
def test_wrong_domain_expired_or_oversized_lifetime_is_rejected(client, claims):
    response = client.get("/api/workflow/projects", headers={"Authorization": "Bearer " + token(**claims)})
    assert response.status_code == 401


def test_missing_or_forged_identity_is_rejected(client):
    assert client.get("/api/workflow/projects", headers={"X-User-ID": "test-user"}).status_code == 401
    forged = jwt.encode({"iss": ISSUER, "aud": AUDIENCE, "sub": "test-user",
                         "iat": int(time.time()), "exp": int(time.time()) + 30},
                        "wrong-secret-long-enough-for-test", algorithm="HS256")
    assert client.get("/api/workflow/projects", headers={"Authorization": "Bearer " + forged}).status_code == 401


def test_same_signed_token_cannot_be_replayed(client):
    signed = token()
    headers = {"Authorization": "Bearer " + signed}
    assert client.get("/api/workflow/projects", headers=headers).status_code == 200
    assert client.get("/api/workflow/projects", headers=headers).status_code == 401


def test_shared_account_secret_fails_closed(client, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", SECRET)
    assert client.get("/api/workflow/projects", headers={"Authorization": "Bearer " + token()}).status_code == 503


def test_short_bridge_secret_fails_closed(client, monkeypatch):
    monkeypatch.setenv("WORKFLOW_BRIDGE_SECRET", "short")
    assert client.get("/api/workflow/projects", headers={"Authorization": "Bearer " + token()}).status_code == 503


def test_main_installs_bridge_when_explicitly_configured():
    env = dict(os.environ, WORKFLOW_BRIDGE_SECRET=SECRET)
    result = subprocess.run([sys.executable, "-c", (
        "from backend.main import app; "
        "from backend.workflow.bridge import workflow_bridge_identity; "
        "assert app.state.workflow_identity_provider is workflow_bridge_identity"
    )], env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="Node is required for cross-runtime contract verification")
def test_sites_gateway_token_is_accepted_by_python_verifier(client):
    script = """
import { createWorkflowGateway } from './frontend/account/server/workflow-gateway.mjs';
let authorization;
const gateway = createWorkflowGateway({
  getUser: async () => ({userId: 'verified-user'}),
  getProfile: async () => ({userId: 'verified-user'}),
  url: 'https://proj3-d-179014930688.asia-northeast3.run.app',
  secret: process.env.G1_TEST_BRIDGE_SECRET,
  fetcher: async (_url, init) => { authorization = init.headers.Authorization; return Response.json([]); },
});
const response = await gateway(new Request('https://example.test/api/workflow/projects'));
if (response.status !== 200 || !authorization) process.exit(2);
process.stdout.write(authorization);
"""
    result = subprocess.run(["node", "--input-type=module", "-e", script],
                            env=dict(os.environ, G1_TEST_BRIDGE_SECRET=SECRET),
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    response = client.get("/api/workflow/projects", headers={"Authorization": result.stdout})
    assert response.status_code == 200
    assert response.json()[0]["name"] == "verified-user"
