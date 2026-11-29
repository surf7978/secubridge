"""Prepare a source-only login preview package; does not deploy or migrate."""
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


def prepare(target: Path):
    target = target.resolve()
    if not target.is_relative_to(ROOT / 'tmp') or target == ROOT / 'tmp' or target.exists():
        raise ValueError('Use a new directory below this checkout tmp/')
    target.mkdir(parents=True)
    sources = ['backend/ui_assets.py', 'backend/password_auth.py', 'backend/password_site.py', 'backend/password_hash.py',
               'backend/password_admin.py', 'backend/password_profile.py', 'backend/password_activity.py',
               'backend/services/password_accounts.py', 'backend/services/password_postgres.py',
               'backend/services/account_sessions.py']
    for name in sources:
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest)
    migration = 'backend/workflow/migrations/005_member_activity.sql'
    dest = target / migration
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / migration, dest)
    for path in (ROOT / 'frontend/ui').rglob('*'):
        if path.is_file() and path.suffix in {'.html', '.js', '.mjs', '.css', '.svg', '.png', '.woff2', '.txt', '.json'}:
            dest = target / path.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
    (target / 'requirements.txt').write_text(
        'fastapi==0.162.2\nuvicorn==0.54.0\npsycopg[binary,pool]==3.3.8\npython-dotenv==1.2.4\n', encoding='utf-8')
    (target / 'Dockerfile').write_text(
        'FROM python:3.12-slim\nWORKDIR /app\n'
        'COPY requirements.txt .\nRUN pip install --no-cache-dir -r requirements.txt\n'
        'COPY backend ./backend\nCOPY frontend/ui ./frontend/ui\nENV PORT=8080\n'
        'CMD ["sh", "-c", "exec uvicorn backend.password_site:app --host 0.0.0.0 --port $PORT --no-access-log"]\n', encoding='utf-8')
    exclusions = '.git/\n.env\n.env.*\n*.log\n__pycache__/\n.venv/\n'
    for filename in ('.dockerignore', '.gcloudignore'):
        (target / filename).write_text(exclusions, encoding='utf-8')
    manifest = {str(p.relative_to(target)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in target.rglob('*') if p.is_file()}
    return manifest


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', type=Path, required=True)
    args = parser.parse_args()
    manifest = prepare(args.target)
    output = ROOT / 'output/password-preview'
    output.mkdir(parents=True, exist_ok=True)
    (output / 'source-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(f'Prepared {len(manifest)} source files. No database, credential, user data or deployment included.')
