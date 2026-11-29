"""Resolve public flat asset URLs to the grouped frontend source files."""
import json
from pathlib import Path

from fastapi.staticfiles import StaticFiles

UI_ROOT = Path(__file__).resolve().parents[1] / 'frontend' / 'ui'
ASSET_MAP = json.loads((UI_ROOT / 'asset-map.json').read_text(encoding='utf-8'))

# 로그인·대시보드·관리자·승인 화면은 같은 주소의 파일만 불러온다(인라인 스크립트 없음).
# 인라인 style 속성과 <style>은 화면에 남아 있어 style-src만 'unsafe-inline'을 허용한다.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
HTML_SECURITY_HEADERS = {
    'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'same-origin', 'X-Frame-Options': 'DENY',
    'Content-Security-Policy': CONTENT_SECURITY_POLICY,
}


def ui_file(name: str) -> Path:
    return UI_ROOT / ASSET_MAP[name]


class UiStaticFiles(StaticFiles):
    def __init__(self):
        super().__init__(directory=UI_ROOT)

    def lookup_path(self, path: str):
        mapped = ASSET_MAP.get(path.replace('\\', '/'))
        if mapped is None:
            return None, None
        return super().lookup_path(mapped)
