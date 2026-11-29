const get = id => document.getElementById(id);
const root = "/api/portfolio";
const form = get("search-form");
const question = get("question");
const searchButton = get("search-button");
const evaluation = get("evaluation-question");
const generationDialog = get("generation-dialog");
const searchFeedback = get("search-feedback");
const results = get("search-results");
const reviewFeedback = get("review-feedback");
const reviewState = get("review-status");
const menu = [...document.querySelectorAll("[data-view]")];
const reviewActions = ["approve-button", "reject-button", "reset-review"].map(get);
const sessionKey = "secubridge-live-job";
let poll;
let searchVersion = 0;
let noticedVersion = -1;
let jobId;
let reviewBusy = false;
try { jobId = sessionStorage.getItem(sessionKey); } catch { /* A single page still works. */ }

async function request(path, method = "GET", body) {
    const headers = { "X-SecuBridge-Example": "1" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const response = await fetch(root + path, { method, headers, body: JSON.stringify(body) });
    if (!response.ok) {
        const error = new Error("portfolio request failed");
        error.status = response.status;
        throw error;
    }
    return response.json();
}

function rememberJob(id) {
    jobId = id;
    try {
        if (id) sessionStorage.setItem(sessionKey, id);
        else sessionStorage.removeItem(sessionKey);
    } catch { /* The current in-memory job is sufficient. */ }
}

function sourceItem(source) {
    const item = document.createElement("li");
    const disclosure = document.createElement("details");
    const title = document.createElement("summary");
    title.textContent = [source.title, source.page].filter(Boolean).join(" · ");
    const id = document.createElement("p");
    id.className = "metadata chunk-id";
    id.textContent = source.chunk_id;
    const excerpt = document.createElement("p");
    excerpt.className = "chunk-text";
    excerpt.textContent = source.text;
    disclosure.append(title, id, excerpt);
    item.append(disclosure);
    return item;
}

function renderSources(sources, elapsedMs) {
    get("search-sources").replaceChildren(...sources.map(source => sourceItem(source)));
    if (sources.length) get("search-sources").querySelector("details").open = true;
    get("search-timing").textContent = sources.length + "개 청크" + (elapsedMs === undefined ? "" : " · " + elapsedMs + "ms");
    get("sources-card").hidden = !sources.length;
}

function renderClaims(list, claims) {
    list.replaceChildren(...claims.map(claim => {
        const item = document.createElement("li");
        const statement = document.createElement("p");
        statement.textContent = claim.text;
        const citations = document.createElement("ul");
        citations.className = "citations";
        citations.append(...claim.sources.map(sourceItem));
        item.append(statement, citations);
        return item;
    }));
}

const progress = {
    queued: "에이전트를 호출 중입니다.",
    preparing_model: "에이전트를 호출 중입니다.",
    generating: "근거를 검토하고 AI 초안을 작성·검증 중입니다.",
};
const statuses = {
    pending: "승인 대기", processing: "승인 처리 중",
    approved: "승인 완료", rejected: "반려 완료",
};

function showDraft(draft, version) {
    if (version !== searchVersion) return;
    if (progress[draft.status]) {
        const message = progress[draft.status];
        searchFeedback.textContent = message;
        get("generation-status").textContent = message;
        if (noticedVersion !== version && !get("search-panel").hidden) {
            noticedVersion = version;
            generationDialog.showModal();
        }
        poll = setTimeout(() => refreshDraft(version), 6000);
        return;
    }
    if (generationDialog.open) generationDialog.close();
    searchButton.disabled = evaluation.disabled = false;
    if (draft.status === "complete" && draft.claims) {
        if (draft.sources?.length) renderSources(draft.sources);
        renderClaims(get("draft-claims"), draft.claims);
        results.hidden = false;
        get("draft-card").hidden = false;
        searchFeedback.textContent = "에이전트가 작성한 AI 조치안이 검증을 통과했습니다.";
    } else if (draft.status === "no_result") {
        searchFeedback.textContent = "질문에 답할 충분한 근거를 검증하지 못했습니다.";
    } else {
        rememberJob(null);
        searchFeedback.textContent = "AI 조치안을 받지 못했습니다. 잠시 뒤 다시 검색해 주세요.";
    }
}

async function refreshDraft(version) {
    if (!jobId || version !== searchVersion) return;
    try {
        showDraft(await request("/example?job_id=" + jobId), version);
    } catch (error) {
        if (version !== searchVersion) return;
        if (error.status === 404) showDraft({status: "unavailable"}, version);
        else poll = setTimeout(() => refreshDraft(version), 6000);
    }
}

form.addEventListener("submit", async event => {
    event.preventDefault();
    if (searchButton.disabled) return;
    clearTimeout(poll);
    const version = ++searchVersion;
    searchButton.disabled = true;
    evaluation.disabled = true;
    results.hidden = true;
    get("draft-card").hidden = true;
    searchFeedback.textContent = "공식 문서에서 검색 중입니다.";
    try {
        const { sources, elapsed_ms, draft } = await request("/search", "POST", {
            question: question.value,
            job_id: crypto.randomUUID().replaceAll("-", ""),
        });
        renderSources(sources, elapsed_ms);
        results.hidden = sources.length === 0 && !draft;
        if (draft) {
            rememberJob(draft.job_id);
            showDraft(draft, version);
        } else {
            rememberJob(null);
            searchFeedback.textContent = sources.length
                ? "문서 근거를 찾았습니다. AI 조치안은 예시 질문을 선택해 체험할 수 있습니다."
                : "일치하는 근거가 없습니다. 다른 예시 질문을 선택할 수 있습니다.";
            searchButton.disabled = evaluation.disabled = false;
        }
    } catch (error) {
        searchFeedback.textContent = error.status === 409
            ? "다른 탭에서 조치안을 생성 중입니다. 완료된 뒤 다시 검색해 주세요."
            : "검색 결과를 불러오지 못했습니다. 다시 시도해 주세요.";
        searchButton.disabled = evaluation.disabled = false;
    }
});

evaluation.addEventListener("change", () => {
    if (evaluation.value) question.value = evaluation.value;
});
question.addEventListener("input", () => { evaluation.value = question.value; });

function showDecision(status) {
    reviewState.textContent = statuses[status];
    reviewState.dataset.state = status;
    get("review-actions").hidden = status !== "pending";
    get("reset-review").hidden = status === "pending" || status === "processing";
}

function renderReview(draft) {
    renderClaims(get("review-claims"), draft.claims);
    showDecision(draft.status);
    get("review-card").hidden = false;
}

async function review(action) {
    if (reviewBusy) return;
    if (!jobId) {
        get("review-card").hidden = true;
        reviewFeedback.textContent = "RAG 검색에서 AI 조치안을 생성하면 여기에서 검토할 수 있습니다.";
        return;
    }

    const selectedJob = jobId;
    reviewBusy = true;
    let focusTarget;
    reviewActions.forEach(button => { button.disabled = true; });
    reviewFeedback.textContent = "";
    try {
        const reviewPath = "/review?job_id=" + selectedJob;
        if (action === "load") {
            reviewFeedback.textContent = "검토용 초안을 불러오는 중입니다.";
            renderReview(await request(reviewPath));
            reviewFeedback.textContent = "";
        } else {
            const saved = await request("/review", "POST", { job_id: selectedJob, decision: action });
            showDecision(saved.status);
            if (saved.status !== "processing") focusTarget = get("reset-review");
        }
    } catch (error) {
        if (action === "load") get("review-card").hidden = true;
        if (error.status === 409 || error.status === 404) {
            reviewFeedback.textContent = "RAG 검색에서 검증된 조치안이 준비된 뒤 다시 열어 주세요.";
        } else {
            reviewFeedback.textContent = "승인 상태를 확인하지 못했습니다. 다시 시도해 주세요.";
        }
    } finally {
        reviewBusy = false;
        reviewActions.forEach(button => { button.disabled = false; });
        if (!get("approval-panel").hidden) focusTarget?.focus();
    }
}

get("approve-button").addEventListener("click", () => review("approved"));
get("reject-button").addEventListener("click", () => review("rejected"));
get("reset-review").addEventListener("click", () => {
    rememberJob(null);
    location.hash = "search";
    get("draft-card").hidden = true;
    get("search-results").hidden = true;
    searchFeedback.textContent = "";
    question.focus();
});

function showView(view, focus = false) {
    menu.forEach(link => {
        if (link.dataset.view === view) link.setAttribute("aria-current", "page");
        else link.removeAttribute("aria-current");
        get(link.dataset.view + "-panel").hidden = link.dataset.view !== view;
    });
    if (focus) get(view + "-title").focus();
    if (view === "approval") review("load");
}

window.addEventListener("hashchange", () => {
    if (location.hash === "#approval" || location.hash === "#search") {
        showView(location.hash.slice(1), true);
    }
});
showView(location.hash === "#approval" ? "approval" : "search");
searchButton.disabled = false;
evaluation.disabled = false;
if (jobId) {
    searchButton.disabled = evaluation.disabled = true;
    get("sources-card").hidden = true;
    refreshDraft(searchVersion);
}

