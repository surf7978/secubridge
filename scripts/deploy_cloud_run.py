"""Cloud Run D0 배포안. 기본은 로컬 미리보기이며 --execute가 실제 업로드·배포다."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_FILES = {"backend/workflow/rules/java_mybatis_sql_v1.json",
                 "backend/workflow/migrations/001_workflow.sql",
                 "db/02_user_memories.sql"}
# Cloud Run 00058 배포 소스에서 확인한 Voyage-4 데이터 기준 해시.
# 의도적으로 벡터를 교체하는 경우 두 파일과 이 기준 해시를 함께 검토·갱신한다.
# JSON은 Windows 체크아웃의 CRLF 차이를 제외하고 비교한다.
VOYAGE_VECTOR_SHA256 = {
    "data/emb_api/voyageai__voyage-4.npy":
        "3eeb10f1d736d3800a3d0dea8ca184d838409f6156c5ce6501ad5ffda4e0ed6b",
    "data/emb_api/voyageai__voyage-4.json":
        "546d9073ff0c63b137cb43a3d36553536d09ed4c9a5415bcdd8de0581051af72",
}
LIVE_VARIABLES = {"DATABASE_URL", "OPENROUTER_API_KEY", "OPENROUTER_API_KEY2", "VOYAGE_API_KEY",
                  "OPENROUTER_CHAT_MODEL",
                  "AUTH_SECRET", "LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY",
                  "WORKFLOW_STORE", "GCP_TEAM_PROJECT_ID", "GOOGLE_OAUTH_CLIENT_ID",
                  "WORKFLOW_BRIDGE_SECRET"}
# 실제 배포의 채팅 모델(docs/specs/model-mix-oss.md, 비공식 측정 d37). 근거 채점과 G4 기준·근거 에이전트는 4.1-mini,
# 나머지 역할은 gpt-oss-120b. 기준·근거 에이전트는 11/17 gpt-oss가 근거 ID 숫자를 바꿔 반환(4/4회)해 운영에서 4.1-mini로 바꿨다.
# 두 모델 모두 ZDR 계정에서 도구 호출을 지원하는 공급자로 호출한다(4o-mini의 ZDR 엔드포인트는 도구 미지원).
LIVE_CHAT_MODEL = "openai/gpt-oss-120b"
LIVE_EVIDENCE_MODEL = "openai/gpt-4.1-mini"
LIVE_STANDARD_MODEL = "openai/gpt-4.1-mini"
LIVE_MODEL_PROFILES = json.dumps({
    LIVE_CHAT_MODEL: {
        # Cerebras가 요청 한도(429)에 걸리면 비슷한 속도의 Groq, 그다음 Nebius·Crusoe로 넘긴다.
        # require_parameters로 json_schema·도구 호출을 지원하는 공급자만 쓴다. ZDR은 코드가 항상 강제한다.
        "provider": {"order": ["cerebras", "groq", "nebius", "crusoe"], "only": ["cerebras", "groq", "nebius", "crusoe"],
                     "allow_fallbacks": True, "require_parameters": True},
        "reasoning": {"effort": "low"},
        "role_reasoning": {role: {"effort": "medium"} for role in ("fix_plan", "map_standard", "recheck_items")},
        # gpt-oss는 추론 토큰도 출력 한도 안에서 쓴다. 4.1-mini 기준 한도로는 길이 초과가 났다(d31).
        "max_tokens_multiplier": 2,
        "structured_output": "json_schema",
    },
}, separators=(",", ":"))
# 값에 쉼표가 들어가므로 gcloud 구분자를 ##로 바꾼다(^##^).
LIVE_ENV = "^##^" + "##".join([
    "DEMO_MODE=0", "DEEP_AGENT_ENABLED=0", "MULTI_AGENT_ENABLED=1",
    f"OPENROUTER_CHAT_MODEL={LIVE_CHAT_MODEL}",
    f"OPENROUTER_STANDARD_MODEL={LIVE_STANDARD_MODEL}",
    f"OPENROUTER_DEEP_AGENT_MODEL={LIVE_CHAT_MODEL}",
    f"OPENROUTER_EVIDENCE_MODEL={LIVE_EVIDENCE_MODEL}",
    f"OPENROUTER_MODEL_PROFILES={LIVE_MODEL_PROFILES}",
    # 채팅 요청이 6초 안에 끝나지 않으면 같은 요청을 하나 더 보낸다(backend/services/llm.py _HedgeTransport).
    "LLM_HEDGE_S=6",
])


def allowed_file(name: str) -> bool:
    name = name.replace("\\", "/").removeprefix("./")
    if name in RUNTIME_FILES or name in VOYAGE_VECTOR_SHA256 or name in {"Dockerfile", ".dockerignore", ".gcloudignore", "backend/requirements.txt", "data/README.md", "data/chunks.jsonl",
                "data/manifest.jsonl", "data/demo_recordings.jsonl"}:
        return True
    parts = Path(name).parts
    if name.startswith("frontend/ui/"):
        return (len(parts) >= 3
                and not any(part.startswith(".") or part == "__pycache__" for part in parts)
                and Path(name).suffix.lower() in {".css", ".html", ".js", ".mjs", ".png", ".svg", ".txt", ".json", ".woff2"})
    return (name.startswith("backend/") and name.endswith(".py")
            and not any(part.startswith(".") or part == "__pycache__" for part in parts))


def normalized_asset_sha256(path: Path) -> str:
    """벡터 파일 해시. JSON만 LF/CRLF 줄바꿈 차이를 정규화한다."""
    data = path.read_bytes()
    if path.suffix == ".json":
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def check_voyage_assets(uploaded: set[str]) -> None:
    """배포 전에 Voyage-4 파일의 업로드 포함 여부·데이터 무결성을 확인한다."""
    for name, expected_sha256 in VOYAGE_VECTOR_SHA256.items():
        if name not in uploaded:
            raise SystemExit("Voyage-4 파일이 업로드 목록에 없습니다: " + name)
        try:
            digest = normalized_asset_sha256(ROOT / name)
        except OSError:
            raise SystemExit("Voyage-4 파일을 읽을 수 없습니다: " + name) from None
        if digest != expected_sha256:
            raise SystemExit("Voyage-4 파일 해시가 배포 기준과 다릅니다: " + name)


def command_for(gcloud: str, project: str, service: str, region: str, *, live=False) -> list[str]:
    for value in (project, service, region):
        if not re.fullmatch(r"[a-z][a-z0-9-]{1,62}", value):
            raise ValueError("프로젝트·서비스·리전 형식이 올바르지 않습니다.")
    return [
        gcloud, "run", "deploy", service, "--project", project, "--region", region,
        "--source", ".", "--port", "8000", "--allow-unauthenticated",
        "--min-instances", "1", "--max-instances", "3",
        "--cpu", "2", "--memory", "2Gi", "--timeout", "300" if live else "60",
        "--update-env-vars",
        LIVE_ENV if live else "DEMO_MODE=1,MULTI_AGENT_ENABLED=0",
    ]


def missing_live_variables(description):
    containers = description.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])
    env = containers[0].get("env", []) if containers else []
    present = set()
    for item in env:
        ref = item.get("valueFrom", {}).get("secretKeyRef", {})
        if str(item.get("value", "")).strip() or (ref.get("name") and ref.get("key")):
            present.add(item.get("name"))
    return sorted(LIVE_VARIABLES - present)


def check_live_configuration(gcloud, project, service, region):
    result = subprocess.run(
        [gcloud, "run", "services", "describe", service, "--project", project,
         "--region", region, "--format=json"], capture_output=True, text=True, encoding="utf-8")
    if result.returncode:
        raise SystemExit("배포 설정 조회 실패. 비밀값을 출력하지 않고 중단합니다.")
    try:
        missing = missing_live_variables(json.loads(result.stdout))
    except (ValueError, AttributeError, TypeError):
        raise SystemExit("배포 설정 형식 확인 실패. 실제 배포는 시작하지 않았습니다.") from None
    if missing:
        raise SystemExit("Cloud Run 설정 누락: " + ", ".join(missing)
                         + ". 값을 설정한 뒤 진행하세요. 배포·모델 호출은 실행하지 않았습니다.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default="proj3-d")
    parser.add_argument("--service", default="proj3-d")
    parser.add_argument("--region", default="asia-northeast3")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--live", action="store_true", help="실제 업무 모드. 배포 전 필수 설정 존재 여부를 확인한다.")
    args = parser.parse_args()
    gcloud = shutil.which("gcloud.cmd") or shutil.which("gcloud")
    command = command_for(gcloud or "gcloud", args.project, args.service, args.region, live=args.live)
    print("배포 대상:", args.project, "/", args.region, "/", args.service)
    print("배포 명령:", subprocess.list2cmdline(command))
    print("범위:", "실제 업무 API. 기존 보안 비밀 참조를 유지합니다." if args.live else "D0 데모 모드.")
    print("최소 1·최대 3 인스턴스는 확장 설정이며 청구 금액 상한이 아닙니다.")
    if not args.execute:
        print("미리보기만 완료했습니다. 실제 업로드·배포는 하지 않았습니다.")
        return 0
    if not gcloud:
        raise SystemExit("Google Cloud CLI를 찾지 못했습니다.")
    if args.live:
        check_live_configuration(gcloud, args.project, args.service, args.region)
    if not (ROOT / ".gcloudignore").is_file():
        raise SystemExit(".gcloudignore가 없어 배포를 중단합니다.")
    # 목록 조회는 업로드가 아니다. 조건 밖 파일이 보이면 배포하지 않는다.
    check = subprocess.run([gcloud, "meta", "list-files-for-upload"], cwd=ROOT,
                           capture_output=True, text=True, encoding="utf-8")
    if check.returncode:
        raise SystemExit("업로드 목록 확인 실패. CLI 로그인·설정을 확인하세요.")
    names = [line.strip() for line in check.stdout.splitlines() if line.strip()]
    if not names or any(not allowed_file(name) for name in names):
        raise SystemExit("업로드 목록에 허용 범위 밖 파일이 있어 배포를 중단합니다.")
    uploaded = {name.replace("\\", "/").removeprefix("./") for name in names}
    # 업로드 목록과 로컬 파일의 해시를 검사한 후에만 실제 배포한다.
    check_voyage_assets(uploaded)
    required = {"Dockerfile", "backend/main.py", "backend/contracts.py",
                "backend/requirements.txt", "data/README.md", "data/chunks.jsonl",
                "data/manifest.jsonl", "frontend/ui/asset-map.json", "frontend/ui/dashboard/index.html", "frontend/ui/dashboard/app.js",
                "frontend/ui/auth/account.js", "frontend/ui/dashboard/style.css", "frontend/ui/workflow/workflow.mjs",
                "data/demo_recordings.jsonl"} | RUNTIME_FILES | VOYAGE_VECTOR_SHA256.keys()
    if not required <= uploaded:
        raise SystemExit("배포에 필요한 파일이 업로드 목록에 없습니다.")
    print("확인한 업로드 파일 수:", len(names))
    print("소스 업로드·공개 배포를 시작합니다. 빌드·저장소·실행 비용이 발생할 수 있습니다.")
    return subprocess.run(command, cwd=ROOT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
