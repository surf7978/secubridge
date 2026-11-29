from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.ui_assets import ASSET_MAP, UI_ROOT, UiStaticFiles, ui_file


def test_every_legacy_asset_url_resolves_to_grouped_frontend_source():
    assert not (UI_ROOT.parents[1] / 'backend/ui').exists()
    assert all((UI_ROOT / relative).is_file() for relative in ASSET_MAP.values())
    assert ui_file('index.html').parent.name == 'dashboard'
    app = FastAPI()
    app.mount('/demo/assets', UiStaticFiles())
    client = TestClient(app)
    for name in ('app.js', 'password-login.css', 'workflow.mjs',
                 'secubridge-logo.png', 'fonts/PretendardVariable.woff2'):
        response = client.get('/demo/assets/' + name)
        assert response.status_code == 200, name
        assert response.content == (UI_ROOT / ASSET_MAP[name]).read_bytes()
    assert client.get('/demo/assets/missing.js').status_code == 404
