"""배포 도구는 미리보기에서 외부 명령을 실행하지 않아야 한다."""
import json
import importlib.util
from pathlib import Path
import sys

import pytest


def deployment_module():
    path = Path(__file__).resolve().parents[1] / "scripts/deploy_cloud_run.py"
    spec = importlib.util.spec_from_file_location("cloud_run_preview", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_preview_never_starts_external_commands(monkeypatch, capsys):
    module = deployment_module()
    monkeypatch.setattr(sys, "argv", ["deploy_cloud_run.py"])
    monkeypatch.setattr(module.shutil, "which", lambda name: None)
    def forbidden(*args, **kwargs):
        pytest.fail("미리보기에서 외부 명령이 실행됨")
    monkeypatch.setattr(module.subprocess, "run", forbidden)
    assert module.main() == 0
    assert "실제 업로드·배포는 하지 않았습니다" in capsys.readouterr().out


def test_deployment_targets_the_agreed_capacity():
    args = deployment_module().command_for("gcloud", "proj3-d", "proj3-d", "asia-northeast3")
    expected = {"--project": "proj3-d", "--region": "asia-northeast3", "--port": "8000",
                "--min-instances": "1", "--max-instances": "3", "--cpu": "2", "--memory": "2Gi"}
    for flag, value in expected.items():
        assert args[args.index(flag) + 1] == value


@pytest.mark.parametrize("name", [".env", "evals/dataset_v1.jsonl", "runtime/uploads/input.pdf",
                                 "data/corpus/raw.pdf", "backend/../private.py"])
def test_sensitive_or_unrelated_upload_paths_are_rejected(name):
    assert not deployment_module().allowed_file(name)


def test_official_chunks_are_allowed_without_raw_corpus():
    module = deployment_module()
    assert module.allowed_file("data/chunks.jsonl")
    assert module.allowed_file("data/manifest.jsonl")
    assert not module.allowed_file("data/corpus/raw.pdf")


def test_manifest_is_packaged_for_docker_and_gcloud():
    root = Path(__file__).resolve().parents[1]
    for name in (".dockerignore", ".gcloudignore"):
        assert "!data/manifest.jsonl" in (root / name).read_text(encoding="utf-8").splitlines()
    assert "COPY frontend/ui/ ./frontend/ui/" in (root / "Dockerfile").read_text(encoding="utf-8")


def test_public_ui_assets_are_allowlisted_but_backend_files_are_not():
    allowed_file = deployment_module().allowed_file
    assert allowed_file("frontend/ui/dashboard/index.html")
    assert allowed_file("frontend/ui/shared/fonts/PretendardVariable.woff2")
    assert not allowed_file("frontend/ui/dashboard/private.py")
    assert not allowed_file("frontend/ui/.env")


def test_required_runtime_assets_are_packaged_without_allowing_other_data():
    module = deployment_module()
    for path in module.RUNTIME_FILES:
        assert module.allowed_file(path)
        assert (module.ROOT / path).is_file()
        for name in (".dockerignore", ".gcloudignore"):
            assert "!" + path in (module.ROOT / name).read_text(encoding="utf-8").splitlines()
    assert not module.allowed_file("backend/workflow/rules/private.json")
    assert not module.allowed_file("backend/workflow/migrations/private.sql")
    assert "COPY db/02_user_memories.sql ./db/02_user_memories.sql" in (
        (module.ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
    )
    assert not module.allowed_file("db/private.sql")


def test_live_deploy_preserves_other_environment_settings():
    args = deployment_module().command_for("gcloud", "proj3-d", "proj3-d", "asia-northeast3", live=True)
    assert "--set-env-vars" not in args
    value = args[args.index("--update-env-vars") + 1]
    assert value.startswith("^##^")
    pairs = dict(item.split("=", 1) for item in value[len("^##^"):].split("##"))
    profiles = json.loads(pairs.pop("OPENROUTER_MODEL_PROFILES"))
    assert pairs == {
        "DEMO_MODE": "0", "DEEP_AGENT_ENABLED": "0", "MULTI_AGENT_ENABLED": "1",
        "OPENROUTER_CHAT_MODEL": "openai/gpt-oss-120b", "OPENROUTER_STANDARD_MODEL": "openai/gpt-4.1-mini",
        "OPENROUTER_DEEP_AGENT_MODEL": "openai/gpt-oss-120b", "OPENROUTER_EVIDENCE_MODEL": "openai/gpt-4.1-mini",
        "LLM_HEDGE_S": "6",
    }
    oss = profiles["openai/gpt-oss-120b"]
    assert oss["provider"]["order"][:2] == ["cerebras", "groq"] and oss["provider"]["require_parameters"] is True
    assert oss["structured_output"] == "json_schema" and oss["max_tokens_multiplier"] == 2
    assert oss["reasoning"] == {"effort": "low"} and oss["role_reasoning"]["fix_plan"] == {"effort": "medium"}
    assert args[args.index("--timeout") + 1] == "300"


def test_live_check_accepts_secret_references_and_rejects_empty_values():
    module = deployment_module()
    assert {"WORKFLOW_STORE", "GCP_TEAM_PROJECT_ID", "GOOGLE_OAUTH_CLIENT_ID",
            "WORKFLOW_BRIDGE_SECRET", "OPENROUTER_API_KEY2",
            "VOYAGE_API_KEY"} <= module.LIVE_VARIABLES
    env = [{"name": key, "valueFrom": {"secretKeyRef": {"name": "test-secret", "key": "1"}}}
           for key in module.LIVE_VARIABLES]
    description = {"spec": {"template": {"spec": {"containers": [{"env": env}]}}}}
    assert module.missing_live_variables(description) == []
    env[:] = [item for item in env if item["name"] != "AUTH_SECRET"]
    env.append({"name": "AUTH_SECRET", "value": ""})
    assert module.missing_live_variables(description) == ["AUTH_SECRET"]


def test_live_configuration_failure_stops_before_upload_or_deploy(monkeypatch):
    from types import SimpleNamespace
    module = deployment_module()
    monkeypatch.setattr(sys, "argv", ["deploy_cloud_run.py", "--live", "--execute"])
    monkeypatch.setattr(module.shutil, "which", lambda _: "gcloud")
    calls = []
    def describe_only(args, **kwargs):
        calls.append(args)
        assert args[1:4] == ["run", "services", "describe"]
        return SimpleNamespace(returncode=0, stdout='{}')
    monkeypatch.setattr(module.subprocess, "run", describe_only)
    with pytest.raises(SystemExit, match="Cloud Run 설정 누락"):
        module.main()
    assert len(calls) == 1

# Voyage-4 배포 회귀 검사: PR #326의 이미지 포함 설정과 배포 허용목록 동기화.
@pytest.mark.parametrize("name", [
    "data/emb_api/voyageai__voyage-4.npy",
    "data/emb_api/voyageai__voyage-4.json",
])
def test_voyage_assets_are_allowlisted_exactly(name):
    module = deployment_module()
    assert module.allowed_file(name)
    # Windows 경로 구분자도 정상적으로 처리한다.
    assert module.allowed_file(name.replace("/", "\\"))


@pytest.mark.parametrize("name", [
    "data/emb_api/private.json",
    "data/emb_api/other.npy",
    "data/emb_api/voyageai__voyage-4.npy.bak",
    "data/emb_api/voyageai__voyage-4.json.bak",
])
def test_voyage_allowlist_does_not_expose_other_files(name):
    assert not deployment_module().allowed_file(name)


def test_voyage_assets_are_packaged_and_match_verified_release_hashes():
    module = deployment_module()
    root = module.ROOT
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY data/ ./data/" in dockerfile
    assert "ENV DENSE_VECTOR_DIR=/app/data/emb_api" in dockerfile
    # 00058 배포 소스와 대조한 데이터 해시가 유지되는지 점검한다.
    for name, expected_sha in module.VOYAGE_VECTOR_SHA256.items():
        assert (root / name).is_file(), name
        assert module.normalized_asset_sha256(root / name) == expected_sha, name
        for ignore in (".dockerignore", ".gcloudignore"):
            lines = (root / ignore).read_text(encoding="utf-8").splitlines()
            assert "!" + name in lines, (ignore, name)
    module.check_voyage_assets(set(module.VOYAGE_VECTOR_SHA256))


def test_json_hash_is_stable_across_windows_line_endings(tmp_path):
    module = deployment_module()
    json_file = tmp_path / "vector.json"
    json_file.write_bytes(b'{"model":"voyage-4"}\n')
    lf_digest = module.normalized_asset_sha256(json_file)
    json_file.write_bytes(b'{"model":"voyage-4"}\r\n')
    # Windows Git 체크아웃의 CRLF 변환은 데이터 변경으로 오판하지 않는다.
    assert module.normalized_asset_sha256(json_file) == lf_digest


def test_voyage_preflight_rejects_missing_or_changed_assets(tmp_path, monkeypatch):
    module = deployment_module()
    filenames = [
        "data/emb_api/voyageai__voyage-4.npy",
        "data/emb_api/voyageai__voyage-4.json",
    ]
    for name in filenames:
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"vector" if name.endswith(".npy") else b'{"ok":true}\r\n')

    hashes = {name: module.normalized_asset_sha256(tmp_path / name) for name in filenames}
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "VOYAGE_VECTOR_SHA256", hashes)

    with pytest.raises(SystemExit, match="업로드 목록에 없습니다"):
        module.check_voyage_assets({filenames[0]})

    # 둘 다 포함돼 있고 파일 해시도 일치하면 통과한다.
    module.check_voyage_assets(set(filenames))

    # 내용이 변경되면 업로드 대상으로 표시돼도 거부한다.
    (tmp_path / filenames[1]).write_bytes(b'{"ok":false}\n')
    with pytest.raises(SystemExit, match="해시가 배포 기준과 다릅니다"):
        module.check_voyage_assets(set(filenames))


def test_deploy_command_does_not_run_if_voyage_is_missing_from_upload_list(monkeypatch):
    from types import SimpleNamespace

    module = deployment_module()
    monkeypatch.setattr(sys, "argv", ["deploy_cloud_run.py", "--execute"])
    monkeypatch.setattr(module.shutil, "which", lambda _: "gcloud")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["meta", "list-files-for-upload"]:
            # Voyage-4 두 파일이 빠진 업로드 목록을 가정한다.
            return SimpleNamespace(returncode=0, stdout="Dockerfile\nbackend/main.py\n")
        pytest.fail("Voyage-4 파일 누락 상태에서 실제 배포 명령을 실행함")

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    with pytest.raises(SystemExit, match="Voyage-4 파일이 업로드 목록에 없습니다"):
        module.main()
    assert len(calls) == 1


def test_deploy_command_checks_hash_and_rejects_changed_data(monkeypatch):
    from types import SimpleNamespace

    module = deployment_module()
    monkeypatch.setattr(sys, "argv", ["deploy_cloud_run.py", "--execute"])
    monkeypatch.setattr(module.shutil, "which", lambda _: "gcloud")
    # 가상 업로드 목록은 두 파일이 포함돼 있지만 배포 기준 해시가 달라진 상황.
    assets = set(module.VOYAGE_VECTOR_SHA256)
    altered = dict(module.VOYAGE_VECTOR_SHA256)
    altered["data/emb_api/voyageai__voyage-4.npy"] = "0" * 64
    monkeypatch.setattr(module, "VOYAGE_VECTOR_SHA256", altered)
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["meta", "list-files-for-upload"]:
            return SimpleNamespace(returncode=0, stdout="Dockerfile\nbackend/main.py\n" + "\n".join(sorted(assets)))
        pytest.fail("파일 해시 불일치 상태에서 실제 배포 명령을 실행함")

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    with pytest.raises(SystemExit, match="Voyage-4 파일 해시가 배포 기준과 다릅니다"):
        module.main()
    assert len(calls) == 1


def test_deploy_command_accepts_complete_verified_upload_without_real_gcloud(monkeypatch):
    from types import SimpleNamespace

    module = deployment_module()
    monkeypatch.setattr(sys, "argv", ["deploy_cloud_run.py", "--execute", "--live"])
    monkeypatch.setattr(module.shutil, "which", lambda _: "gcloud")
    # 이 테스트는 live 설정 조회를 대체하며 실제 Cloud Run에는 접근하지 않는다.
    monkeypatch.setattr(module, "check_live_configuration", lambda *args: None)
    required = {
        "Dockerfile", "backend/main.py", "backend/contracts.py",
        "backend/requirements.txt", "data/README.md", "data/chunks.jsonl",
        "data/manifest.jsonl", "frontend/ui/asset-map.json",
        "frontend/ui/dashboard/index.html", "frontend/ui/dashboard/app.js",
        "frontend/ui/auth/account.js", "frontend/ui/dashboard/style.css",
        "frontend/ui/workflow/workflow.mjs", "data/demo_recordings.jsonl",
    } | module.RUNTIME_FILES | module.VOYAGE_VECTOR_SHA256.keys()
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ["meta", "list-files-for-upload"]:
            return SimpleNamespace(returncode=0, stdout="\n".join(sorted(required)))
        assert args[1:3] == ["run", "deploy"]
        assert "--update-env-vars" in args
        assert args[args.index("--update-env-vars") + 1] == module.LIVE_ENV
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    assert module.main() == 0
    assert len(calls) == 2
