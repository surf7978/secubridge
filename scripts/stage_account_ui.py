"""Stage reviewed account source into an existing hosting checkout; never deploy."""
import argparse
from pathlib import Path
import shutil
import json

ROOT = Path(__file__).resolve().parents[1]


def stage_account_ui(target: Path) -> None:
    target = target.resolve()
    if not any(target.is_relative_to(ROOT / name) and target != ROOT / name
               for name in ('tmp', 'output')):
        raise ValueError('Target must be inside repository tmp/ or output/')
    source = ROOT / 'frontend/account'
    # Explicit code/asset roots; never copy .env, hosting identity, user data or DB state.
    for folder, suffixes in [('app', {'.ts', '.tsx', '.html'}),
                             ('server', {'.ts', '.mjs'})]:
        for path in (source / folder).rglob('*'):
            if path.is_file() and path.suffix in suffixes:
                dest = target / path.relative_to(source)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, dest)
    ui_root = ROOT / 'frontend/ui'
    asset_map = json.loads((ui_root / 'asset-map.json').read_text(encoding='utf-8'))
    for name, relative in asset_map.items():
        path = ui_root / relative
        if path.suffix not in {'.js', '.mjs', '.css', '.png', '.svg', '.woff2'}:
            continue
        dest = target / 'public/demo/assets' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    for path in (source / 'public').rglob('*'):
        if not path.is_file() or path.suffix not in {'.js', '.mjs', '.css', '.png', '.svg'}:
            continue
        relative = path.relative_to(source / 'public')
        if relative.parts[0] == 'account-entry':
            relative = Path('demo/assets') / relative
        dest = target / 'public' / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    dest = target / 'public/demo/assets/account-entry/logo.png'
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ui_root / asset_map['secubridge-logo.png'], dest)
    raw_types = source / 'raw-html.d.ts'
    if raw_types.exists():
        shutil.copyfile(raw_types, target / raw_types.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', required=True, type=Path)
    stage_account_ui(parser.parse_args().stage)
    print('Account source staged. No credentials copied; no deployment performed.')
