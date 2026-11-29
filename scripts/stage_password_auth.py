"""Apply reviewed password overlay to an existing temporary Sites checkout."""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


def stage(target):
    target = Path(target).resolve()
    if not target.is_relative_to(ROOT / 'tmp') or target == ROOT / 'tmp':
        raise ValueError('Existing source checkout below tmp/ required')
    if not (target / 'package.json').is_file() or not (target / 'app/dashboard.html').is_file():
        raise ValueError('Sites source package and dashboard are required')
    # Retain the dashboard already deployed by the team; only its route is gated.
    originals = (target / 'app/dashboard.html').read_bytes()
    for name in ('login', 'signup', 'account'):
        legacy = target / f'app/{name}/page.tsx'
        if legacy.is_file():
            legacy.unlink()
    files = ['server/password-proxy.mjs', 'server/password-site.ts', 'app/route.ts',
             'app/login/route.ts', 'app/signup/route.ts', 'app/account/route.ts',
             'app/demo/route.ts', 'app/api/password/[action]/route.ts',
             'app/api/workflow/[...path]/route.ts', 'app/password-assets/[file]/route.ts']
    for name in files:
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / 'frontend/account' / name, dest)
    for name in ('password-login.css', 'password-login.mjs', 'password-account.mjs'):
        dest = target / 'public/demo/assets' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / 'frontend/ui/auth' / name, dest)
    assert (target / 'app/dashboard.html').read_bytes() == originals


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=Path, required=True)
    stage(parser.parse_args().stage)
    print('Password source staged; original dashboard preserved. Not published.')
