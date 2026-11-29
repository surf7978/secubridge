import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.portfolio_retrieval import EXAMPLE_QUESTION, evaluation_questions
from backend.public_preview import app


client = TestClient(app)
EXAMPLE_HEADERS = {"X-SecuBridge-Example": "1"}


class Storage(dict):
    def put(self, key, value, *, skip_if_exists=False):
        if skip_if_exists and key in self:
            return False
        self[key] = value
        return True


def test_public_portfolio_is_the_default_entry():
    response = client.get("/")

    assert response.status_code == 200
    assert response.url.path == "/portfolio"
    assert "SecuBridge · RAG 답변 품질 개선" in response.text
    assert 'href="/demo">프로젝트 사이트' in response.text
    assert 'href="#evaluation">50문항 평가 실험 내역' in response.text
    visible_html = re.sub(r"<!--.*?-->", "", response.text, flags=re.DOTALL)
    assert re.findall(r'<details class="experiment" id="([^"]+)" open>', visible_html) == [
        "hybrid-search",
        "model-tests",
    ]
    assert "평가문은 v2를 확정해서 동결했고, r1,2,3은 사람 판정입니다." in visible_html
    assert "백엔드 워크플로우 구현" in response.text
    assert 'class="button header-cta"' not in visible_html
    assert 'id="example-title"' not in visible_html
    assert "모바일에서 넓은 표" not in visible_html
    assert 'href="https://jp.cloud.langfuse.com/project/' in visible_html
    assert client.get("/demo/assets/portfolio.css").status_code == 200
    for asset in ("portfolio-workflow.png", "portfolio-langfuse.png"):
        assert f'src="/demo/assets/{asset}"' in response.text
        image = client.get(f"/demo/assets/{asset}")
        assert image.status_code == 200
        assert image.headers["content-type"] == "image/png"
    assert client.get("/demo/assets/portfolio/index.html").status_code == 404


def test_public_dashboard_and_assets_open_without_credentials():
    response = client.get("/demo")

    assert response.status_code == 200
    assert 'data-public-preview="true"' in response.text
    assert re.findall(r'data-view="([^"]+)"', response.text) == ["search", "approval"]
    assert "관리자 승인" in response.text
    assert "사람 승인" not in response.text
    assert "에이전트 · 검증 완료" in response.text
    assert "Qwen" not in response.text
    default_question = dict(evaluation_questions())[2]
    assert re.search(r'<textarea[^>]+name="question"[^>]+>' + re.escape(default_question), response.text)
    assert 'href="/portfolio">프로젝트 소개' in response.text
    assert re.findall(r'<option[^>]+>([0-9]{2})\.', response.text) == ["02", "11"]
    assert f'<option value="{default_question}" selected>' in response.text
    assert 'id="generation-dialog"' in response.text
    assert "첫 호출과 초안 작성에는 약 2~3분 걸립니다. 검색한 청크는 미리 확인할 수 있습니다." in response.text
    assert "/demo/assets/account.js?" not in response.text
    assert "/demo/assets/workflow.mjs?" not in response.text
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert client.get("/demo/assets/portfolio-demo.css").status_code == 200
    assert client.get("/demo/assets/portfolio-demo.mjs").status_code == 200
    assert client.get("/demo/assets/portfolio/demo.html").status_code == 404
    assert client.get("/demo/assets/fonts/PretendardVariable.woff2").status_code == 200
    assert client.get("/health").json() == {"status": "ok", "mode": "public-preview"}


def test_portfolio_demo_film_has_seekable_video_and_korean_captions():
    portfolio = client.get("/portfolio").text
    assert 'id="secubridge-film"' in portfolio
    assert 'srclang="ko" label="한국어" default' in portfolio
    assert len(re.findall(r'data-film-start="\d+(?:\.\d+)?"', portfolio)) == 3

    video = client.get("/demo/assets/secubridge-demo.mp4", headers={"Range": "bytes=0-255"})
    assert video.status_code == 206
    assert video.headers["content-type"] == "video/mp4"
    assert video.headers["content-range"].startswith("bytes 0-255/")
    assert b"ftyp" in video.content[:32]

    captions = client.get("/demo/assets/secubridge-demo.ko.vtt")
    assert captions.status_code == 200
    assert captions.text.startswith("WEBVTT\n")
    assert "승인 완료 상태를 확인합니다." in captions.text


@pytest.mark.parametrize(
    "path",
    [
        "/login",
        "/approval",
        "/admin",
        "/api/workflow/projects",
        "/openapi.json",
        "/demo/assets/password-admin.html",
        "/demo/assets/workflow/no-such-file.mjs",
    ],
)
def test_preview_does_not_expose_product_workflows(path):
    assert client.get(path).status_code == 404


@pytest.fixture
def live_jobs(monkeypatch):
    from backend.portfolio_jobs import release_job

    storage = Storage()
    launched = []
    decisions = []
    claims = [{
        "text": "SQL 매개변수를 바인딩합니다.",
        "sources": [{"title": "KISA", "page": "517쪽", "chunk_id": "doc-0691-c00001", "text": "원문 청크"}],
    }]

    def launch(key, submitted_at, question):
        launched.append(key)
        storage[("query", *key)] = question

    def decide(key, choice):
        decisions.append((key, choice))
        return choice

    def complete():
        key = launched[-1]
        storage.put(("run", *key), {"status": "complete", "claims": claims})
        release_job(storage, key)

    monkeypatch.setattr(app.state, "storage", storage, raising=False)
    monkeypatch.setattr(app.state, "launch", launch, raising=False)
    monkeypatch.setattr(app.state, "decide", decide, raising=False)
    return launched, decisions, claims, complete


def submit_search(browser, question=EXAMPLE_QUESTION, job_id=None):
    return browser.post("/api/portfolio/search", json={
        "question": question, "job_id": job_id or uuid4().hex,
    }, headers=EXAMPLE_HEADERS)


def test_search_starts_a_live_job_and_keeps_unrelated_queries_retrieval_only(live_jobs):
    launched, _, claims, complete = live_jobs
    with TestClient(app, base_url="https://testserver") as browser:
        assert browser.post("/api/portfolio/search", json={
            "question": EXAMPLE_QUESTION, "job_id": uuid4().hex,
        }).status_code == 403

        first = submit_search(browser).json()
        assert len(first["sources"]) == 5
        assert all(set(source) == {"title", "page", "text", "chunk_id"} for source in first["sources"])
        assert all(source["text"].strip() for source in first["sources"])
        job_id = first["draft"]["job_id"]
        assert first["draft"] == {"status": "queued", "job_id": job_id}
        assert len(launched) == 1
        assert submit_search(browser, EXAMPLE_QUESTION).json()["draft"] == first["draft"]
        other_question = evaluation_questions()[1][1]
        assert submit_search(browser, other_question).status_code == 409
        assert len(launched) == 1
        status = "/api/portfolio/example?job_id=" + job_id
        assert browser.get(status).json() == {"status": "queued", "claims": []}
        complete()
        assert browser.get(status).json() == {"status": "complete", "claims": claims}
        assert submit_search(browser, job_id=job_id).json()["draft"]["status"] == "complete"
        assert len(launched) == 1
        assert submit_search(browser, other_question).json()["draft"]["job_id"] != job_id
        assert len(launched) == 2
        assert app.state.storage[("query", *launched[-1])] == other_question

        other = submit_search(browser, "비밀번호 해시 저장").json()
        assert other["draft"] is None
        assert other["sources"] and other["sources"] != first["sources"]
        assert submit_search(browser, "zxqzxqzzzxq").json()["sources"] == []


def test_model_fallback_cannot_be_read_or_reviewed(live_jobs):
    launched, _, _, _ = live_jobs
    with TestClient(app, base_url="https://testserver") as browser:
        job_id = submit_search(browser).json()["draft"]["job_id"]
        app.state.storage[("run", *launched[-1])] = {
            "status": "unavailable", "mock_result": {"status": "complete", "claims": ["internal"]},
            "claims": ["internal"],
        }
        assert browser.get(f"/api/portfolio/example?job_id={job_id}").json() == {
            "status": "unavailable", "claims": [],
        }
        assert browser.get(f"/api/portfolio/review?job_id={job_id}").status_code == 409


def test_admin_review_resumes_the_same_job_once_and_isolates_browsers(live_jobs):
    launched, decisions, claims, complete = live_jobs
    with TestClient(app, base_url="https://testserver") as first, TestClient(app, base_url="https://testserver") as other:
        submitted = submit_search(first)
        assert "HttpOnly" in submitted.headers["set-cookie"]
        job_id = submitted.json()["draft"]["job_id"]
        url = "/api/portfolio/review"
        detail_url = f"{url}?job_id={job_id}"
        assert first.get(detail_url).status_code == 409
        complete()
        assert other.get(detail_url).status_code == 404
        assert first.get(detail_url).json() == {"status": "pending", "claims": claims}
        body = {"job_id": job_id, "decision": "approved"}
        assert first.post(url, json=body).status_code == 403
        assert other.post(url, json=body, headers=EXAMPLE_HEADERS).status_code == 404
        for _ in range(2):
            assert first.post(url, json=body, headers=EXAMPLE_HEADERS).json() == {"status": "approved"}
        assert decisions == [(launched[0], "approved")]
        assert first.post(url, json={**body, "decision": "rejected"}, headers=EXAMPLE_HEADERS).status_code == 409
        assert first.get(detail_url).json()["status"] == "approved"
