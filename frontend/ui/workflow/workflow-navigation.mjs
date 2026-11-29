// Presentation only. Forms and server decisions remain owned by workflow.mjs.
export function mountWorkspaceNavigation({
  shell,
  top,
  steps,
  grid,
  cards,
  forms,
  sourceCards,
  getProject,
}) {
  const groups = [
    {
      title: "프로젝트·지적사항",
      short: "입력",
      icon: "grid",
      hint: "기술 버전과 적용 기준을 저장한 뒤 지적사항을 등록하세요.",
      keys: ["environment", "finding"],
    },
    {
      title: "근거 검토·수정안",
      short: "근거·수정안",
      icon: "book",
      hint: "공식 근거를 검색하고, AI 초안과 출처를 확인한 뒤 수정안을 저장하세요.",
      keys: ["sources", "proposal"],
    },
    {
      title: "실제 수정·재검사",
      short: "수정·검증",
      icon: "code",
      hint: "검토안과 실제 코드를 비교하고 해당 코드 버전의 증빙을 등록하세요.",
      keys: ["actual", "retest"],
    },
    {
      title: "담당자 승인·제출",
      short: "승인·제출",
      icon: "check",
      hint: "현재 버전의 승인 상태와 제출 준비 항목을 확인하세요.",
      keys: ["approval", "inspection"],
    },
    { title: "버전·검토 이력", short: "이력", keys: ["history"], icon: "clock", hint: "최근 저장부터 변경 내용과 수행자를 확인하세요." },
  ];
  let active = 0;
  const make = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const navButton = (text, fn) => {
    const b = make("button", text, "secondary");
    b.type = "button";
    b.dataset.previewNavigation = "true";
    b.addEventListener("click", fn);
    return b;
  };
  shell.classList.add("wf-compact");
  const projectTitle = top.querySelector("h2");
  const projectDescription = top.querySelector(".wf-project-heading p");
  const row = top.querySelector(".wf-project-row");
  const creation = make("details", undefined, "wf-new-project");
  creation.append(make("summary", "새 프로젝트 만들기"));
  const creationFields = make("div", undefined, "wf-project-row");
  for (const node of [...row.children].slice(1)) creationFields.append(node);
  creation.append(creationFields);
  row.append(creation);
  const overview = make("div", undefined, "wf-overview");
  overview.setAttribute("aria-live", "polite");
  row.after(overview);
  steps.replaceChildren();
  steps.setAttribute("role", "tablist");
  steps.setAttribute("aria-label", "조치 작업 단계");
  grid.id = "wf-active-panel";
  grid.setAttribute("role", "tabpanel");
  const toolbar = make("div", undefined, "wf-stage-toolbar");
  const title = make("h2"),
    meta = make("span", undefined, "wf-stage-description");
  const heading = make("div");
  heading.append(title, meta);
  const navigation = make("div", undefined, "wf-actions");
  const previous = navButton("이전 단계", () => activate(active - 1, true));
  const next = navButton("다음 단계", () => activate(active + 1, true));
  navigation.append(previous, next);
  toolbar.append(heading, navigation);
  shell.insertBefore(toolbar, grid);
  const savebar = make("div", undefined, "wf-quick-save");
  savebar.setAttribute("aria-label", "현재 단계 빠른 저장");
  shell.append(savebar);
  const tabs = groups.map((group, index) => {
    const tab = navButton(group.short, () => activate(index));
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const use = document.createElementNS(svg.namespaceURI, "use");
    use.setAttribute("href", `#${group.icon}`);
    svg.setAttribute("aria-hidden", "true");
    svg.append(use);
    tab.prepend(svg);
    tab.id = "wf-tab-" + index;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", grid.id);
    tab.addEventListener("keydown", (event) => {
      let target;
      if (event.key === "ArrowRight") target = (index + 1) % groups.length;
      if (event.key === "ArrowLeft")
        target = (index + groups.length - 1) % groups.length;
      if (event.key === "Home") target = 0;
      if (event.key === "End") target = groups.length - 1;
      if (target !== undefined) {
        event.preventDefault();
        activate(target, true);
      }
    });
    steps.append(tab);
    return tab;
  });
  const evidence = make("div", undefined, "wf-evidence-layout");
  const sourceList = make("div", undefined, "wf-source-list");
  sourceList.setAttribute("role", "group");
  sourceList.setAttribute("aria-label", "검색한 근거 선택");
  sourceCards.classList.add("wf-source-reader");
  sourceCards.before(evidence);
  evidence.append(sourceList, sourceCards);
  let selectedSource;
  let firstSource;
  function chooseSource(id) {
    selectedSource = id;
    for (const card of sourceCards.children) card.hidden = card.dataset.sourceId !== id;
    for (const control of sourceList.children)
      control.setAttribute("aria-pressed", String(control.dataset.sourceId === id));
  }
  const sourceFeedback = new Map();
  const feedbackKey = (id) =>
    `${getProject()?.id}:${getProject()?.state.proposal?.version}:${id}`;
  sourceCards.addEventListener("input", (event) => {
    const input = event.target.closest("textarea");
    if (input)
      sourceFeedback.set(
        feedbackKey(input.closest(".wf-source")?.dataset.sourceId),
        input.value,
      );
  });
  function activate(index, focus = false) {
    if (index < 0 || index >= groups.length) return;
    active = index;
    for (const [key, card] of Object.entries(cards)) {
      card.hidden = !groups[active].keys.includes(key);
      if (!card.hidden) card.open = true;
    }
    tabs.forEach((tab, i) => {
      tab.setAttribute("aria-selected", String(i === active));
      tab.tabIndex = i === active ? 0 : -1;
    });
    grid.setAttribute("aria-labelledby", tabs[active].id);
    title.textContent = groups[active].title;
    meta.textContent = groups[active].hint;
    previous.hidden = active === 0;
    next.hidden = active === groups.length - 1;
    savebar.replaceChildren();
    for (const key of groups[active].keys) {
      const form = forms[key === "approval" ? "approval" : key];
      if (!form) continue;
      const saveNames = {
        environment: "환경 저장",
        finding: "지적사항 저장",
        proposal: "수정안 저장",
        actual: "실제 수정 저장",
        retest: "증빙 등록",
        approval: "현재 내용 검토·승인",
      };
      const save = make("button", saveNames[key] || "저장", "secondary");
      save.type = "button";
      save.dataset.quickSave = key;
      save.addEventListener("click", () => {
        cards[key].open = true;
        form.requestSubmit();
      });
      savebar.append(save);
    }
    savebar.hidden = !savebar.children.length;
    update();
    if (focus) tabs[active].focus();
  }
  function update() {
    const project = getProject();
    toolbar.hidden = savebar.hidden = steps.hidden = grid.hidden = !project;
    overview.hidden = !project;
    projectTitle.textContent = project?.name || "업무 프로젝트";
    projectDescription.textContent = project?.state.finding?.title || (project ? "지적사항 등록 전" : "프로젝트를 선택하거나 새로 만드세요.");
    if (!project) return;
    const sources = [...sourceCards.children];
    evidence.hidden = sources.length === 0;
    if (sourceCards.firstElementChild !== firstSource) {
      firstSource = sourceCards.firstElementChild;
      sourceList.replaceChildren();
      for (const card of sources) {
        const id = card.dataset.sourceId;
        const control = navButton(card.querySelector("h3").textContent, () => chooseSource(id));
        control.dataset.sourceId = id;
        if (card.dataset.location) control.append(make("small", card.dataset.location));
        sourceList.append(control);
        const input = card.querySelector("textarea");
        if (input && sourceFeedback.has(feedbackKey(id))) input.value = sourceFeedback.get(feedbackKey(id));
      }
      chooseSource(sources.some((card) => card.dataset.sourceId === selectedSource) ? selectedSource : sources[0]?.dataset.sourceId);
    }
    const pendingNotes = [...sourceCards.querySelectorAll("textarea")].filter(
      (input) => {
        const id = input.closest(".wf-source")?.dataset.sourceId;
        return (
          sourceFeedback.has(feedbackKey(id)) &&
          input.value !== (project.citation_support?.[id]?.rationale || "")
        );
      },
    ).length;
    const dirty =
      Object.values(forms).filter((form) => form._dirty).length + pendingNotes;
    savebar.hidden = ![...savebar.children].some((save) => forms[save.dataset.quickSave]?._dirty);
    overview.replaceChildren(
      make("span", `업무 v${project.version}`, "wf-version"),
      make(
        "span",
        dirty ? `미저장 입력 ${dirty}개` : "입력 저장됨",
        dirty ? "wf-unsaved" : "",
      ),
      make(
        "span",
        project.approval_current ? "현재 내용 승인됨" : project.state.approvals?.length ? "재승인 필요" : "승인 대기",
        project.approval_current ? "wf-approved" : "",
      ),
    );
    for (const save of savebar.querySelectorAll("button")) {
      const form = forms[save.dataset.quickSave];
      save.disabled = !!form?.querySelector('button[type="submit"]')?.disabled;
      save.className = form?._dirty ? "primary" : "secondary";
    }
  }
  shell.addEventListener("input", () => update());
  activate(0);
  return {
    update,
    reset() {
      sourceFeedback.clear();
      selectedSource = undefined;
      activate(0);
    },
    reveal(key) {
      const index = groups.findIndex((group) => group.keys.includes(key));
      if (index >= 0) activate(index);
    },
  };
}
