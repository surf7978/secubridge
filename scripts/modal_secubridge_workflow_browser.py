"""Run the real workbench on loopback against personal Supabase and Qwen."""

import os
from pathlib import Path
import re
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4

import modal


ROOT = Path(__file__).resolve().parents[1]
PLAYWRIGHT = "1.64.1"
app = modal.App("secubridge-workflow-browser-check")
image = (
    modal.Image.from_registry(f"mcr.microsoft.com/playwright/python:v{PLAYWRIGHT}-noble")
    .pip_install_from_requirements(str(ROOT / "backend/requirements.txt"))
    .pip_install(f"playwright=={PLAYWRIGHT}")
    .env({"PYTHONPATH": "/app", "LANGFUSE_ENABLED": "0", "DEMO_MODE": "0",
          "SECU_LLM_PROVIDER": "modal", "WORKFLOW_LLM_ENABLED": "1",
          "WORKFLOW_STORE": "postgres", "WORKFLOW_GRAPH_SCHEMA": "secubridge_graph",
          "WORKFLOW_LOCAL_AUTH": "1", "DEEP_AGENT_ENABLED": "0", "MULTI_AGENT_ENABLED": "0"})
    .workdir("/app")
    .add_local_dir(ROOT / "backend", "/app/backend", ignore=["**/__pycache__", "**/.env*", "**/*.pyc"])
    .add_local_dir(ROOT / "frontend/ui", "/app/frontend/ui")
)
for relative in ("data/chunks.jsonl", "data/manifest.jsonl", "db/02_user_memories.sql",
                 "scripts/modal_secubridge_workflow_browser.py"):
    image = image.add_local_file(ROOT / relative, f"/app/{relative}")


def run_workbench(page, actor, screenshots):
    from playwright.sync_api import expect
    from backend.services.llm import wait_for_modal_model

    def action(name, control, timeout=20000):
        with page.expect_response(lambda response: response.url.endswith(f"/actions/{name}")
                                  and response.request.method == "POST", timeout=timeout) as pending:
            control.click()
        response = pending.value
        payload = response.json()
        assert response.ok, (name, response.status, payload.get("code"))
        if name != "report":
            version = payload["version"]
            expect(page.locator("#wf-status")).to_contain_text(re.compile(rf"업무 v{version}\b|v{version} 저장됨"))
        print(f"BROWSER_ACTION {name} v{payload['version']}", flush=True)
        return payload

    def section(index):
        page.locator(f"#wf-tab-{index}").click()

    def save(form_name, group, values, action_name=None):
        section(group)
        form = page.locator(f'form[data-key="{form_name}"]')
        for name, value in values.items():
            control = form.locator(f'[name="{name}"]')
            if control.evaluate("node => node.tagName") == "SELECT":
                control.select_option(value)
            else:
                control.fill(value)
        return action(action_name or form_name, page.locator(f'[data-quick-save="{form_name}"]'))

    page.goto("http://127.0.0.1:8767/demo")
    page.get_by_role("button", name="조치 작업 공간", exact=True).click()
    expect(page.locator("#wf-status")).to_contain_text("업무 프로젝트를 만들거나 선택하세요")
    page.locator(".wf-new-project > summary").click()
    page.locator("#wf-project-name").fill(actor)
    page.get_by_label("승인 정책").select_option("OWNER_ONLY")
    page.get_by_role("button", name="프로젝트 만들기", exact=True).click()
    expect(page.locator("#wf-status")).to_contain_text("업무 v1")
    expect(page.locator("#wf-status")).to_contain_text("모델: 연결됨")
    print("BROWSER_PROJECT_CREATED", flush=True)

    save("environment", 0, {
        "Java": "17", "Spring": "5.3", "eGovFrame": "미사용", "MyBatis": "3.5",
        "security_requirements": "외부 입력값과 SQL 구문을 분리한다.", "constraints": "라이브러리 추가 없음",
        "standard_document": "소프트웨어 보안약점 진단가이드", "standard_edition": "2021",
    })
    fixed_code = '<select id="selectByName">SELECT id FROM users WHERE name = #{name}</select>'
    save("finding", 0, {
        "title": "MyBatis SQL 삽입", "description": "외부 입력값을 쿼리맵에 바인딩할 때 변수 바인딩 적용 기준은 무엇인가요?",
        "code_version": "before-v1", "before_code": '<select id="selectByName">SELECT id FROM users WHERE name = ${name}</select>',
        "binding_context": "VALUE", "parameter_type": "String",
    })
    section(1)
    retrieval = action("retrieve", page.get_by_role("button", name="현재 지적사항의 근거 검색", exact=True))
    assert retrieval["state"]["retrieval"]["sources"], "NO_EVIDENCE"
    expect(page.locator(".wf-source").first).to_be_visible()
    sources = page.locator(".wf-source-list button")
    assert sources.count() > 1
    feedback = page.locator(".wf-source:visible textarea")
    feedback.fill("탭과 근거 선택 사이에 유지할 검토 의견")
    sources.nth(1).click()
    expect(sources.nth(1)).to_have_attribute("aria-pressed", "true")
    page.locator("#wf-tab-1").focus()
    page.keyboard.press("ArrowLeft")
    expect(page.locator("#wf-tab-0")).to_be_focused()
    page.keyboard.press("ArrowRight")
    sources.first.click()
    expect(feedback).to_have_value("탭과 근거 선택 사이에 유지할 검토 의견")
    expect(page.locator(".wf-overview")).to_contain_text("미저장 입력")
    feedback.fill("")
    if screenshots is not None:
        page.evaluate("window.scrollTo(0, 0)")
        screenshots["workbench-desktop.png"] = page.screenshot(animations="disabled")
    print(f"BROWSER_MODEL_READY_SECONDS {wait_for_modal_model()}", flush=True)
    generated = action("generate", page.get_by_role("button", name="연결된 모델로 수정안 작성", exact=True), 600000)
    graph_result = generated["state"]["graph_result"]
    assert graph_result["mode"] == "live" and graph_result["llm_attempts"] > 0, "LIVE_MODEL_NOT_CALLED"
    assert graph_result["status"] == "pending_approval" and graph_result["claims"], graph_result["failure_reason"]
    expect(page.get_by_text(re.compile("LangGraph 초안"))).to_be_visible()
    expect(page.locator(".wf-claim-sources a").first).to_have_attribute("href", re.compile(r"^https?://"))
    page.locator('form[data-key="proposal"] fieldset input').first.check()
    save("proposal", 1, {
        "reason": "값 입력과 SQL 구문을 분리한다.", "conditions": "쿼리 값 매개변수에 한정한다.",
        "after_code": fixed_code, "application_reason": "공식 개발보안 기준의 변수 바인딩 적용 방향을 검토했다.",
        "retest_items": "정상 조회와 특수문자 입력이 값으로 전달되는지 확인한다.",
    })
    save("actual", 2, {"code_version": "fix-v1", "change_summary": "값 매개변수 바인딩 적용", "code": fixed_code})
    expect(page.locator(".wf-code-grid")).to_contain_text("fix-v1")
    assert page.locator(".wf-code-grid .wf-code").count() == 3
    initial_approval = save("approval", 3, {"note": "AI 초안과 적용한 수정 코드를 확인했다."}, "approve")
    assert initial_approval["approval_current"]
    section(2)
    page.locator("#wf-evidence").set_input_files({"name": "evidence.txt", "mimeType": "text/plain",
                                                "buffer": "합성 수동 재검사 증빙".encode()})
    retest = save("retest", 2, {"performed_at": "2026-01-01T01:00:00+09:00", "performed_by": "검증 담당자",
                                "tool": "수동 점검", "tool_version": "1", "summary": "사용자 제공 증빙", "result": "PASSED"})
    assert retest["state"]["retests"][-1]["provenance"] == "USER_PROVIDED_UNVERIFIED"
    assert not retest["approval_current"], "CHANGED_EVIDENCE_MUST_REQUIRE_REAPPROVAL"
    expect(page.locator(".wf-evidence-item")).to_contain_text("사용자 제공·미검증")
    section(3)
    expect(page.locator("#wf-approval .wf-meta").first).to_contain_text("재승인 필요")
    approved = save("approval", 3, {"note": "현재 코드와 재검사 기록을 확인했다."}, "approve")
    assert approved["approval_current"] and approved["state"]["graph_decisions"][-1]["decision"] == "approved"
    assert approved["state"]["approvals"][-1]["review_scope"] == "WORKSPACE_REVISION"
    assert len(approved["state"]["graph_decisions"]) == 1 and len(approved["state"]["approvals"]) == 2
    page.get_by_role("button", name="조치결과서", exact=True).click()
    action("inspect", page.locator("#wf-inspect-report"))
    expect(page.locator("#wf-report-target")).to_contain_text("보완·미확인")
    problem = page.locator("#wf-report-results .rr-result[open]").first
    section_name = problem.get_attribute("data-screen")
    problem.get_by_role("button", name="해당 화면에서 확인 →").click()
    expect(page.locator(f"#wf-{section_name} > summary")).to_be_focused()
    page.get_by_role("button", name="조치결과서", exact=True).click()
    with page.expect_download() as pending_download:
        report = action("report", page.locator("#wf-export-report"))
    markdown = Path(pending_download.value.path()).read_text(encoding="utf-8")
    assert all(value in markdown for value in ("USER_PROVIDED_UNVERIFIED", "fix-v1", "현재 내용", "WORKSPACE_REVISION"))
    assert report["approval_current"] and report["state"]["reports"][-1]["target_version"] == approved["version"] + 1
    page.reload()
    page.get_by_role("button", name="조치 작업 공간", exact=True).click()
    expect(page.locator(".wf-project-heading h2")).to_have_text(actor)
    section(3)
    expect(page.locator("#wf-approval .wf-meta").first).to_contain_text("현재 내용 승인됨")
    page.set_viewport_size({"width": 390, "height": 844})
    for theme, theme_label in (("dark", "다크 모드"), ("light", "라이트 모드")):
        page.get_by_role("button", name=theme_label, exact=True).click()
        expect(page.locator("html")).to_have_attribute("data-theme", theme)
        for index in range(5):
            section(index)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), (theme, index, "OVERFLOW")
        if screenshots is not None:
            section(1)
            page.evaluate("window.scrollTo(0, 0)")
            screenshots[f"workbench-mobile-{theme}.png"] = page.screenshot(animations="disabled")
    return {"claims": len(graph_result["claims"]), "llm_attempts": graph_result["llm_attempts"],
            "approved": True, "reapproved_after_retest": True, "downloaded": True, "restored": True,
            "keyboard": True, "mobile_width": 390, "themes": ["light", "dark"]}


def cleanup(actor, database_url, pool):
    import psycopg
    from langgraph.checkpoint.postgres import PostgresSaver
    from backend.contracts import Scope
    from backend.graph.checkpointing import project_checkpoint_config

    with psycopg.connect(database_url) as db:
        ids = [row[0] for row in db.execute("SELECT id FROM g1_workflow.wf_projects WHERE owner_id=%s", (actor,))]
        for project in ids:
            calls = db.execute("SELECT DISTINCT execution_id FROM g1_workflow.wf_graph_operations WHERE project_id=%s", (project,))
            if pool is not None:
                for execution_id, in calls:
                    key = project_checkpoint_config(Scope(user_id=actor, project_id=project), execution_id)
                    PostgresSaver(pool).delete_thread(key["configurable"]["thread_id"])
            db.execute("DELETE FROM public.remediation_approval_history WHERE project_id=%s AND user_id=%s", (project, actor))
            for table in ("wf_graph_operation_recovery_events", "wf_graph_operations", "wf_requests", "wf_artifacts", "wf_versions"):
                db.execute(f"DELETE FROM g1_workflow.{table} WHERE project_id=%s", (project,))
            db.execute("DELETE FROM g1_workflow.wf_projects WHERE id=%s AND owner_id=%s", (project, actor))


@app.function(image=image, cpu=2, memory=4096, timeout=1050, max_containers=1, include_source=False,
              secrets=[modal.Secret.from_name("secubridge-postgres"), modal.Secret.from_name("secubridge-model-client")])
def check_browser(capture=False):
    from playwright.sync_api import sync_playwright
    import uvicorn
    from backend.services.personal_database import personal_database_url

    actor = f"modal-browser-check-{uuid4().hex}"
    database_url = personal_database_url()
    os.environ.update(DATABASE_URL=database_url, WORKFLOW_DEV_USER=actor)
    from backend.main import app as api

    server = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=8767, access_log=False, proxy_headers=False))
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 45
        while not server.started and thread.is_alive() and monotonic() < deadline:
            sleep(0.1)
        assert server.started and api.state.graph is not None, "WORKBENCH_RUNTIME_UNAVAILABLE"
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(args=["--disable-dev-shm-usage"])
            try:
                page = browser.new_page(accept_downloads=True, viewport={"width": 1440, "height": 1000})
                errors = []
                screenshots = {} if capture else None
                page.on("pageerror", lambda error: errors.append(str(error)))
                result = run_workbench(page, actor, screenshots)
                assert not errors, errors
            finally:
                browser.close()
    finally:
        try:
            cleanup(actor, database_url, getattr(api.state, "database_pool", None))
        finally:
            server.should_exit = True
            thread.join(timeout=10)
    print("MODAL_WORKBENCH_BROWSER_RESULT", result, flush=True)
    return result, screenshots


@app.local_entrypoint()
def smoke(artifacts: str = ""):
    result, screenshots = check_browser.remote(bool(artifacts))
    if screenshots:
        path = Path(artifacts)
        path.mkdir(parents=True, exist_ok=True)
        for name, content in screenshots.items():
            (path / name).write_bytes(content)
    print(result)
