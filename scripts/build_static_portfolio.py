"""Build the SecuBridge portfolio and team showcase for static hosting."""

import argparse
import json
import re
import shutil
from pathlib import Path


UI_ROOT = Path(__file__).resolve().parents[1] / "frontend" / "ui"
LIVE_DEMO = "https://surf7978--secubridge.us-east.modal.run/demo"
TEAM_PREVIEW = "https://secubridge-portfolio-static.vercel.app/team-preview/"
DEPENDENCIES = (
    "bridge-geometry.mjs",
    "fonts/OFL.txt",
    "fonts/PretendardVariable.woff2",
    "report-review.mjs",
    "spectral-math.mjs",
    "workflow-action-recovery.mjs",
    "workflow-base.css",
    "workflow-client.mjs",
    "workflow-compact.css",
    "workflow-forms.mjs",
    "workflow-generate-progress.mjs",
    "workflow-navigation.mjs",
    "workflow-render.mjs",
    "workflow-report.css",
    "workflow-showcase.mjs",
)


def replace_once(page: str, pattern: str, value: str) -> str:
    page, count = re.subn(pattern, lambda _: value, page)
    if count != 1:
        raise ValueError(f"Expected one match, got {count}: {pattern}")
    return page


def build_intro() -> str:
    page = (UI_ROOT / "portfolio/index.html").read_text(encoding="utf-8")
    page = replace_once(page, 'href="/portfolio"', 'href="/"')
    page = replace_once(page, 'href="/demo"', f'href="{LIVE_DEMO}"')
    return replace_once(page, re.escape(f'href="{TEAM_PREVIEW}"'), 'href="/team-preview/"')


def build_dashboard() -> str:
    page = (UI_ROOT / "dashboard/index.html").read_text(encoding="utf-8")
    page = replace_once(page, "<body>", '<body data-public-preview="true">')
    page = replace_once(
        page,
        "<head>",
        """<head>
 <link rel="icon" href="/demo/assets/secubridge-login-favicon.png">
 <meta name="secubridge-workflow-mode" content="showcase">
 <meta http-equiv="Content-Security-Policy" content="default-src 'self'; connect-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; form-action 'none'">""",
    )
    page = replace_once(page, "<title>[^<]*</title>", "<title>SecuBridge 팀 프로젝트 · 프런트 미리보기</title>")
    page = replace_once(page, r'<script defer src="/demo/assets/account\.js\?[^"]+"></script>', "")
    page = replace_once(page, r'<script type="module" src="/demo/assets/member-activity\.mjs\?[^"]+"></script>', "")
    page = replace_once(page, r'<a class="nav-item approval-link" [^\n]*?</a>', "")
    page = replace_once(
        page,
        r'<span class="demo-pill">.*?</details>',
        '<span>프런트 미리보기</span>',
    )
    page = replace_once(
        page,
        r'(<div class="demo-notice"><span class="notice-icon">i</span>)<span>[^<]+</span>',
        '<div class="demo-notice"><span class="notice-icon">i</span><span>팀 프로젝트 화면입니다. 샘플 지적사항과 조치 단계를 둘러볼 수 있습니다. 로그인, 실제 저장, AI 생성과 승인은 제공하지 않습니다.</span>',
    )
    return replace_once(page, 'aria-label="서버 저장 조치 작업 공간"', 'aria-label="샘플 조치 작업 공간"')


def build(output: Path) -> None:
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"Use an empty output directory: {output}")
    intro = build_intro()
    dashboard = build_dashboard()
    pages = {"index.html": intro, "team-preview/index.html": dashboard}
    mapping = json.loads((UI_ROOT / "asset-map.json").read_text(encoding="utf-8"))
    assets = set(DEPENDENCIES)
    assets.update(re.findall(r'(?:src|href|poster)="/demo/assets/([^"?]+)', intro + dashboard))
    for name in sorted(assets):
        target = output / "demo" / "assets" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(UI_ROOT / mapping[name], target)
    for name, page in pages.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Empty directory for the static site")
    build(parser.parse_args().output)
