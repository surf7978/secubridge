// Compact presentation of server results. This module makes no readiness decisions.
export function mountReportReview({ jump }) {
  const make = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const review = document.querySelector("#workflow-report-content");
  const preview = document.querySelector("#reports-content");
  const container = document.querySelector("#wf-report-results");
  review.querySelector("h2").textContent = "제출 준비 검사";
  const rail = make("nav", undefined, "rr-tabs");
  rail.setAttribute("role", "tablist");
  rail.setAttribute("aria-label", "결과서 보기");
  preview.before(rail);
  const panels = [review, preview],
    names = ["제출 준비 검사", "샘플 문서 미리보기"];
  let active = 0,
    project = null,
    check = null,
    showcase = false,
    filter = "attention",
    page = 0;
  const tabs = names.map((name, index) => {
    const tab = make("button", name);
    tab.type = "button";
    tab.id = "rr-tab-" + index;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", panels[index].id);
    tab.addEventListener("click", () => activate(index));
    tab.addEventListener("keydown", (event) => {
      let next;
      if (["ArrowLeft", "ArrowRight"].includes(event.key)) next = 1 - index;
      if (event.key === "Home") next = 0;
      if (event.key === "End") next = 1;
      if (next !== undefined) {
        event.preventDefault();
        activate(next);
        tabs[next].focus();
      }
    });
    rail.append(tab);
    panels[index].setAttribute("role", "tabpanel");
    panels[index].setAttribute("aria-labelledby", tab.id);
    return tab;
  });
  function isVisible() {
    return document
      .querySelector('.nav-item[data-view="reports"]')
      ?.classList.contains("active");
  }
  function activate(index) {
    active = index;
    const visible = isVisible();
    rail.hidden = !visible;
    panels.forEach((panel, i) => (panel.hidden = !visible || i !== active));
    tabs.forEach((tab, i) => {
      tab.setAttribute("aria-selected", String(i === active));
      tab.tabIndex = i === active ? 0 : -1;
    });
  }
  document.addEventListener("secubridge:view-change", (event) => {
    activate(active);
    if (event.detail.view === "reports")
      rail.scrollIntoView({ block: "nearest" });
  });
  function draw(focusFilter) {
    container.replaceChildren();
    if (!check) {
      container.append(
        make(
          "p",
          project
            ? "제출 준비 검사를 실행하면 누락·미확인 항목을 여기에 표시합니다."
            : "조치 작업 공간에서 업무 프로젝트를 선택하면 검사를 진행할 수 있습니다.",
          "rr-empty",
        ),
      );
      return;
    }
    if (showcase)
      container.append(
        make(
          "p",
          "화면 예시 · 실제 서버 검사는 수행하지 않았습니다.",
          "wf-status",
        ),
      );
    container.append(
      make(
        "p",
        `검사 대상 v${check.target_version} · ${check.performed_at} · ${check.ruleset}`,
        "wf-meta",
      ),
    );
    if (check.target_content_hash !== project.content_hash)
      container.append(
        make(
          "p",
          "검사 이후 내용이 바뀌었습니다. 다시 검사하세요.",
          "wf-status",
        ),
      );
    const items = check.items || [];
    const filters = [
      ["attention", "보완·미확인"],
      ["all", "전체"],
      ["보완 필요", "보완 필요"],
      ["미확인", "미확인"],
      ["확인 완료", "확인 완료"],
      ["해당 없음", "해당 없음"],
    ];
    const matches = (item, key) =>
      key === "all" ||
      (key === "attention"
        ? ["보완 필요", "미확인"].includes(item.status)
        : item.status === key);
    const controls = make("div", undefined, "rr-filters");
    controls.setAttribute("role", "group");
    controls.setAttribute("aria-label", "검사 결과 상태");
    for (const [key, label] of filters) {
      const b = make(
        "button",
        `${label} ${items.filter((item) => matches(item, key)).length}`,
      );
      b.type = "button";
      b.dataset.reportFilter = key;
      b.setAttribute("aria-pressed", String(filter === key));
      b.addEventListener("click", () => {
        filter = key;
        page = 0;
        draw(key);
      });
      controls.append(b);
    }
    container.append(controls);
    const filtered = items.filter((item) => matches(item, filter)),
      pages = Math.max(1, Math.ceil(filtered.length / 5));
    page = Math.min(page, pages - 1);
    const list = make("div", undefined, "wf-results rr-results");
    for (const [index, item] of filtered
      .slice(page * 5, page * 5 + 5)
      .entries()) {
      const row = make("details", undefined, "wf-result rr-result");
      row.dataset.status = item.status;
      row.dataset.screen = item.screen;
      row.name = "report-readiness-detail";
      row.open = index === 0;
      const summary = make("summary");
      summary.append(make("h3", item.label), make("strong", item.status));
      const detail = make("div", undefined, "rr-detail");
      const link = make("button", "해당 화면에서 확인 →", "rr-jump");
      link.type = "button";
      link.addEventListener("click", () => jump(item.screen));
      detail.append(make("p", item.reason), make("p", item.fix), link);
      row.append(summary, detail);
      list.append(row);
    }
    if (!filtered.length)
      list.append(
        make(
          "p",
          items.length
            ? "선택한 상태의 항목이 없습니다. 전체 탭에서 다른 상태도 확인하세요."
            : "서버에서 검사 항목을 받지 못했습니다. 검사 결과를 확인할 수 없습니다.",
          "rr-empty",
        ),
      );
    container.append(list);
    const pager = make("nav", undefined, "rr-pager");
    pager.setAttribute("aria-label", "검사 항목 페이지");
    const text = make(
      "span",
      `${filtered.length}개 항목 · ${page + 1} / ${pages} 페이지`,
    );
    text.tabIndex = -1;
    text.className = "rr-page-status";
    const move = (label, direction) => {
      const b = make("button", label);
      b.type = "button";
      b.disabled = direction < 0 ? page === 0 : page === pages - 1;
      b.addEventListener("click", () => {
        page += direction;
        draw();
        container
          .querySelector(".rr-page-status")
          .focus({ preventScroll: true });
      });
      return b;
    };
    pager.append(move("← 이전", -1), text, move("다음 →", 1));
    container.append(pager, make("p", check.disclaimer, "rr-disclaimer"));
    if (focusFilter)
      [...controls.children]
        .find((b) => b.dataset.reportFilter === focusFilter)
        ?.focus({ preventScroll: true });
  }
  activate(0);
  return {
    render(nextCheck, nextProject, nextShowcase) {
      if (nextProject?.id !== project?.id) {
        filter = "attention";
        page = 0;
      }
      if (nextCheck?.performed_at !== check?.performed_at) page = 0;
      check = nextCheck;
      project = nextProject;
      showcase = nextShowcase;
      draw();
    },
  };
}
