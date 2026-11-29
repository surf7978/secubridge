"""문서군 필터 규칙은 서비스와 공유한다. 평가 스크립트의 기존 import 경로를 유지한다."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from backend.rag.doc_filter import GROUPS, RULES, allowed, route  # noqa: E402,F401
