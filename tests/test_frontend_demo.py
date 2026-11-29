"""공개 UI 데모 경로와 정적 자산을 확인한다."""
from fastapi.testclient import TestClient

from backend.main import app


def test_demo_and_assets_are_available_without_credentials():
    client = TestClient(app)
    page = client.get("/demo")
    assert page.status_code == 200
    assert "시큐브릿지" in page.text
    assert 'id="workflow-content"' in page.text
    for path, content_type in (
        ("app.js", "javascript"),
        ("account.js", "javascript"),
        ("style.css", "text/css"),
        ("workflow.mjs", "javascript"),
    ):
        response = client.get(f"/demo/assets/{path}")
        assert response.status_code == 200
        assert content_type in response.headers["content-type"]
    assert client.get("/", follow_redirects=False).headers["location"] == "/demo"


def test_demo_asset_mount_does_not_expose_backend_source():
    response = TestClient(app).get("/demo/assets/%2e%2e/main.py")
    assert response.status_code == 404
