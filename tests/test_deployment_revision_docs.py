"""README 상단의 운영 리비전이 배포 문서의 현재 운영 표와 같은지 본다(docs/specs/deployment-revision-record.md AC)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_revision_matches_current_deployment_table():
    deployment = (ROOT / "docs" / "DEPLOYMENT.md").read_text(encoding="utf-8")
    current = re.search(r"\| 트래픽 100% 리비전 \| `([^`]+)`", deployment).group(1)
    readme_head = "\n".join((ROOT / "README.md").read_text(encoding="utf-8").splitlines()[:12])
    assert f"`{current}`" in readme_head
    report_head = "\n".join((ROOT / "EVAL_REPORT.md").read_text(encoding="utf-8").splitlines()[:5])
    assert f"`{current}`" in report_head
