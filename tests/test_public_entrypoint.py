"""소개 화면을 기본 주소에 두고 기존 대시보드 진입을 유지한다."""
from fastapi.testclient import TestClient
from backend.main import app


def test_public_root_redirects_to_dashboard():
    client = TestClient(app)
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/demo"
    assert "대시보드" in client.get("/").text


def test_each_intro_panel_has_its_own_color():
    scene = TestClient(app).get("/demo/assets/landing-3d-scene.js").text
    for color in ("0x3d86ff", "0x20d6ce", "0xa77bfa", "0xffa45d", "0x75e2a0"):
        assert color in scene
    assert "uCol:{value:new THREE.Color(panelPalette[i])}" in scene
