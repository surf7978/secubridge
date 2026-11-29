from contextlib import contextmanager
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.account import router, account_subject, account_pool
from backend.api_errors import install_api_error_handlers


@pytest.fixture
def profile_client():
    records = {"owner": "Before", "other": "Other"}

    class Connection:
        def execute(self, sql, params):
            if sql.startswith("UPDATE"):
                name, issuer, subject = params
                assert issuer == "chatgpt"
                self.row = (subject,) if subject in records else None
                if self.row:
                    records[subject] = name
            else:
                issuer, subject = params
                self.row = (subject, records[subject], datetime.now(timezone.utc)) if subject in records else None
            return self

        def fetchone(self):
            return self.row

    class Pool:
        @contextmanager
        def connection(self):
            yield Connection()

    app = FastAPI()
    app.include_router(router)
    install_api_error_handlers(app)
    app.dependency_overrides[account_subject] = lambda: "owner"
    app.dependency_overrides[account_pool] = lambda: Pool()
    return TestClient(app), records


def test_update_only_authenticated_profile(profile_client):
    client, records = profile_client
    response = client.patch('/v1/account/profile', json={"displayName": "  After  "})
    assert response.status_code == 200
    assert response.json()["profile"]["displayName"] == "After"
    assert records == {"owner": "After", "other": "Other"}
    assert client.get('/v1/account/profile').json()["profile"]["displayName"] == "After"


def test_missing_profile_not_created(profile_client):
    client, records = profile_client
    del records["owner"]
    assert client.patch('/v1/account/profile', json={"displayName": "After"}).status_code == 404
    assert "owner" not in records


@pytest.mark.parametrize("body", [{"displayName": ""}, {"displayName": "x" * 41},
    {"displayName": "After", "userId": "other"}, {"displayName": "A\u0000B"}])
def test_invalid_update_preserves_profile(profile_client, body):
    client, records = profile_client
    assert client.patch('/v1/account/profile', json=body).status_code == 422
    assert records["owner"] == "Before"
