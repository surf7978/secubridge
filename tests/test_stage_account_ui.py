import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('stage_account_ui', ROOT / 'scripts/stage_account_ui.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_staging_only_copies_source_and_public_assets(tmp_path, monkeypatch):
    monkeypatch.setattr(module, 'ROOT', tmp_path)
    source = tmp_path / 'frontend/account'
    (source / 'app').mkdir(parents=True)
    (source / 'app/example.ts').write_text('export {};')
    (source / 'app/dashboard.html').write_text('<meta name="secubridge-workflow-mode" content="live">')
    (source / 'app/google-link-notice.tsx').write_text('export default function Notice() { return null; }')
    (source / 'app/private.env').write_text('not-for-export')
    (source / 'public/account-entry').mkdir(parents=True)
    (source / 'public/account-entry/scene.js').write_text('/* public */')
    (tmp_path / 'frontend/ui/shared').mkdir(parents=True)
    (tmp_path / 'frontend/ui/workflow').mkdir(parents=True)
    (tmp_path / 'frontend/ui/shared/secubridge-logo.png').write_bytes(b'public-logo')
    (tmp_path / 'frontend/ui/workflow/workflow.mjs').write_text('export const work = true;')
    (tmp_path / 'frontend/ui/asset-map.json').write_text(json.dumps({
        'secubridge-logo.png': 'shared/secubridge-logo.png',
        'workflow.mjs': 'workflow/workflow.mjs',
    }))
    target = tmp_path / 'tmp/stage'
    module.stage_account_ui(target)
    assert (target / 'app/example.ts').exists()
    assert 'content="live"' in (target / 'app/dashboard.html').read_text()
    assert (target / 'app/google-link-notice.tsx').exists()
    assert not (target / 'app/private.env').exists()
    assert (target / 'public/demo/assets/account-entry/scene.js').exists()
    assert (target / 'public/demo/assets/workflow.mjs').read_text() == 'export const work = true;'
    with pytest.raises(ValueError):
        module.stage_account_ui(tmp_path / 'elsewhere')
