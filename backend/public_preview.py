"""Public SecuBridge portfolio and scoped search and review demo."""
from html import escape
import re
from secrets import token_urlsafe
from time import perf_counter
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, StringConstraints

from backend.portfolio_jobs import job_state, start_job
from backend.portfolio_retrieval import evaluation_questions, find_sources, live_question
from backend.ui_assets import ASSET_MAP, HTML_SECURITY_HEADERS, UI_ROOT, UiStaticFiles


class PreviewStaticFiles(UiStaticFiles):
    def lookup_path(self, path: str):
        mapped = ASSET_MAP.get(path.replace("\\", "/"))
        if mapped is None or mapped.endswith(".html"):
            return None, None
        return super().lookup_path(path)


_JOB_ID = r"^[a-f0-9]{32}$"
_SESSION_COOKIE = "__Secure-secubridge-live"
_SESSION_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
# v2 cases that produced verified, cited drafts on the live public model.
_DEMO_QUESTION_IDS = (2, 11)


class SearchInput(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=240)]
    job_id: Annotated[str, StringConstraints(pattern=_JOB_ID)]


class ReviewInput(BaseModel):
    job_id: Annotated[str, StringConstraints(pattern=_JOB_ID)]
    decision: Literal["approved", "rejected"]


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/demo/assets", PreviewStaticFiles(), name="preview-assets")


def _page(name: str) -> HTMLResponse:
    html = (UI_ROOT / "portfolio" / name).read_text(encoding="utf-8")
    if name == "demo.html":
        questions = dict(evaluation_questions())
        default_number = _DEMO_QUESTION_IDS[0]
        options = []
        for number in _DEMO_QUESTION_IDS:
            question = escape(questions[number])
            selected = " selected" if number == default_number else ""
            options.append(f'<option value="{question}"{selected}>{number:02d}. {question}</option>')
        html = html.replace("{{EXAMPLE_QUESTION}}", escape(questions[default_number]))
        html = html.replace("{{EVALUATION_OPTIONS}}", "\n".join(options))
    return HTMLResponse(html, headers=HTML_SECURITY_HEADERS)


def _json(state: dict, status_code: int = 200) -> JSONResponse:
    return JSONResponse(state, status_code=status_code, headers={"Cache-Control": "no-store"})


def _check_header(request: Request) -> None:
    if request.headers.get("X-SecuBridge-Example") != "1":
        raise HTTPException(403)


def _storage(request: Request):
    storage = getattr(request.app.state, "storage", None)
    if storage is None:
        raise HTTPException(503, "PORTFOLIO_NOT_AVAILABLE")
    return storage


def _session(request: Request) -> str | None:
    value = request.cookies.get(_SESSION_COOKIE, "")
    return value if _SESSION_TOKEN.fullmatch(value) else None


def _get_job(request: Request, job_id: str):
    session = _session(request)
    if session is None:
        raise HTTPException(404, "PORTFOLIO_JOB_MISSING")
    storage = _storage(request)
    key = (session, job_id)
    state = job_state(storage, key)
    if state is None:
        raise HTTPException(404, "PORTFOLIO_JOB_MISSING")
    return storage, key, state


@app.get("/")
def home():
    return RedirectResponse("/portfolio")


@app.get("/portfolio")
def portfolio():
    return _page("index.html")


@app.get("/demo")
def dashboard():
    return _page("demo.html")


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    return {"status": "ok", "mode": "public-preview"}


@app.post("/api/portfolio/search")
def search(body: SearchInput, request: Request):
    _check_header(request)
    started = perf_counter()
    sources = find_sources(body.question)
    elapsed_ms = round((perf_counter() - started) * 1000)
    payload = {"sources": sources, "elapsed_ms": elapsed_ms, "draft": None}

    question = live_question(body.question)
    if question is None:
        return _json(payload)
    session = _session(request) or token_urlsafe(32)
    run = start_job(_storage(request), request.app.state.launch, session, body.job_id, question)
    if run is None:
        raise HTTPException(409, "PORTFOLIO_JOB_ACTIVE")
    job_id, draft = run
    payload["draft"] = {"job_id": job_id, "status": draft["status"]}
    response = _json(payload)
    if _session(request) is None:
        response.set_cookie(_SESSION_COOKIE, session, path="/api/portfolio",
                            secure=True, httponly=True, samesite="lax")
    return response


@app.get("/api/portfolio/example")
def example_status(request: Request, job_id: Annotated[str, Query(pattern=_JOB_ID)]):
    _, _, state = _get_job(request, job_id)
    complete = state["status"] == "complete"
    payload = {"status": state["status"], "claims": state.get("claims", []) if complete else []}
    if complete and "sources" in state:
        payload["sources"] = state["sources"]
    return _json(payload)


@app.get("/api/portfolio/review")
def get_review(request: Request, job_id: Annotated[str, Query(pattern=_JOB_ID)]):
    storage, key, draft = _get_job(request, job_id)
    if draft["status"] != "complete":
        raise HTTPException(409, "EXAMPLE_NOT_READY")
    decision = storage.get(("review", *key))
    return _json({"claims": draft["claims"], "status": decision["status"] if decision else "pending"})


@app.post("/api/portfolio/review")
def submit_review(body: ReviewInput, request: Request):
    _check_header(request)
    storage, key, draft = _get_job(request, body.job_id)
    if draft["status"] != "complete":
        raise HTTPException(409, "EXAMPLE_NOT_READY")
    decision_key = ("review", *key)
    processing = {"status": "processing", "decision": body.decision}
    if not storage.put(decision_key, processing, skip_if_exists=True):
        current = storage.get(decision_key)
        if current is None or current["decision"] != body.decision:
            raise HTTPException(409, "REVIEW_ALREADY_DECIDED")
        return _json({"status": current["status"]}, status_code=202 if current["status"] == "processing" else 200)
    try:
        decision = request.app.state.decide(key, body.decision)
        if decision != body.decision:
            raise RuntimeError("PORTFOLIO_DECISION_FAILED")
    except Exception as exc:
        storage.pop(decision_key, None)
        raise HTTPException(502, "REVIEW_UNAVAILABLE") from exc
    storage.put(decision_key, {"status": decision, "decision": decision})
    return _json({"status": decision})

