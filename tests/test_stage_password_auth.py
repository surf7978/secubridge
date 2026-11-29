from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import stage_password_auth as module


def test_only_temporary_checkout_allowed(tmp_path):
    with patch.object(module, 'ROOT', tmp_path):
        with pytest.raises(ValueError):
            module.stage(tmp_path / 'outside')


def test_original_dashboard_preserved_and_legacy_route_conflict_removed(tmp_path):
    source = Path(module.ROOT)
    target = tmp_path / 'tmp/source'
    (target / 'app/login').mkdir(parents=True)
    (target / 'package.json').write_text('{}')
    original = '<html>existing team dashboard</html>'
    (target / 'app/dashboard.html').write_text(original)
    (target / 'app/login/page.tsx').write_text('legacy')
    # Use a fixture root containing the reviewed source without changing the repo.
    import shutil
    shutil.copytree(source / 'frontend/account', tmp_path / 'frontend/account')
    (tmp_path / 'frontend/ui/auth').mkdir(parents=True)
    for name in ('password-login.css', 'password-login.mjs', 'password-account.mjs'):
        shutil.copyfile(source / 'frontend/ui/auth' / name, tmp_path / 'frontend/ui/auth' / name)
    with patch.object(module, 'ROOT', tmp_path):
        module.stage(target)
    assert (target / 'app/dashboard.html').read_text() == original
    assert not (target / 'app/login/page.tsx').exists()
    assert (target / 'app/login/route.ts').exists()
    assert not (target / '.env').exists()
