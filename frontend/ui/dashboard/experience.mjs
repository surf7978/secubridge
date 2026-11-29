// Optional presentation layer. Never receives code, evidence, or account data.
const mainUrl = new URL(location.href);
if (mainUrl.searchParams.has("experience")) {
  mainUrl.searchParams.delete("experience");
  history.replaceState(history.state, "", mainUrl);
}
enhance();

function enhance() {
  const root = document.documentElement;
  root.dataset.experience = "enhanced";
  const make = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const btn = (text, action, cls = "exp-button") => {
    const n = make("button", text, cls);
    n.type = "button";
    n.addEventListener("click", action);
    return n;
  };
  const navigate = (view) => {
    window.showView?.(view);
    document.querySelector("#page-title")?.scrollIntoView({ block: "start" });
  };
  const tools = make("div", undefined, "exp-tools");
  tools.setAttribute("aria-label", "개인 작업 도구");
  const commandButton = btn("빠른 실행", openCommands);
  commandButton.setAttribute("aria-label", "빠른 실행 Ctrl+K");
  commandButton.append(make("kbd", "Ctrl K"));
  const focusButton = btn("집중 데스크", () => toggleDesk());
  focusButton.setAttribute("aria-label", "집중 데스크");
  tools.append(commandButton, focusButton);
  document.querySelector(".topbar-right")?.prepend(tools);

  // The spectrum renderer owns the graphic; no pointer-following background light.
  const banner = document.querySelector(".project-banner");
  const content = banner?.querySelector(".banner-content");
  if (content) {
    content
      .querySelector("h2")
      .replaceChildren(
        document.createTextNode("근거를 잇고,"),
        make("br"),
        document.createTextNode("흐름을 움직이다."),
      );
    content.querySelector("p").textContent =
      "흩어진 근거와 조치 기록을 하나의 흐름으로.";
  }
  function playFlow() {
    document.dispatchEvent(
      new CustomEvent("secubridge:sculpture", { detail: { action: "pulse" } }),
    );
  }

  // Private, in-tab timer: deadline math prevents drifting when the tab is hidden.
  const desk = make("aside", undefined, "exp-desk");
  desk.id = "exp-desk";
  desk.hidden = true;
  desk.setAttribute("aria-label", "집중 데스크");
  const deskHeader = make("div", undefined, "exp-desk-heading");
  deskHeader.append(
    make("span", "FOCUS DESK", "exp-eyebrow"),
    btn("닫기", () => toggleDesk(false), "exp-text-button"),
  );
  const deskTitle = make("h2", "잠깐, 한 가지에만 집중해요.");
  const timer = make("output", "25:00", "exp-timer");
  timer.setAttribute("aria-label", "남은 집중 시간");
  timer.setAttribute("role", "timer");
  timer.setAttribute("aria-live", "off");
  const timerMessage = make("p", "시간은 이 탭에서만 유지됩니다.", "exp-muted");
  timerMessage.setAttribute("role", "status");
  const durationLabel = make("label", "집중 시간", "exp-duration");
  const duration = make("select");
  duration.setAttribute("aria-label", "집중 시간");
  for (const m of [25, 10, 5]) duration.append(new Option(`${m}분`, String(m)));
  durationLabel.append(duration);
  let total = 1500,
    remaining = 1500,
    deadline = 0,
    running = false,
    clock = 0;
  const start = btn(
    "시작",
    () => {
      if (running) {
        remaining = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
        running = false;
        clearTimeout(clock);
        timerMessage.textContent = "일시정지했어요. 준비되면 이어가세요.";
      } else {
        if (!remaining) remaining = total;
        deadline = Date.now() + remaining * 1000;
        running = true;
        timerMessage.textContent = "하나의 작업에 천천히 집중해 보세요.";
      }
      tick();
    },
    "exp-primary",
  );
  const reset = btn("초기화", () => {
    running = false;
    clearTimeout(clock);
    remaining = total;
    timerMessage.textContent = "시간은 이 탭에서만 유지됩니다.";
    tick();
  });
  const timerActions = make("div", undefined, "exp-desk-actions");
  timerActions.append(start, reset);
  const focusLabel = make("label", undefined, "exp-focus-switch");
  const focusCheck = make("input");
  focusCheck.type = "checkbox";
  focusCheck.addEventListener("change", () =>
    document.body.classList.toggle("exp-focus", focusCheck.checked),
  );
  focusLabel.append(
    focusCheck,
    document.createTextNode("집중 화면 · 사이드바 잠시 숨기기"),
  );
  desk.append(
    deskHeader,
    deskTitle,
    timer,
    durationLabel,
    timerActions,
    timerMessage,
    focusLabel,
  );
  document.body.append(desk);
  focusButton.setAttribute("aria-controls", desk.id);
  focusButton.setAttribute("aria-expanded", "false");
  function toggleDesk(force) {
    const open = force === undefined ? desk.hidden : force;
    desk.hidden = !open;
    focusButton.setAttribute("aria-expanded", String(open));
    if (open) start.focus();
    else focusButton.focus();
  }
  function tick() {
    clearTimeout(clock);
    if (running)
      remaining = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    if (running && !remaining) {
      running = false;
      timerMessage.textContent = "한 구간을 마쳤어요. 잠시 숨을 고르세요.";
    }
    timer.textContent = `${String(Math.floor(remaining / 60)).padStart(2, "0")}:${String(remaining % 60).padStart(2, "0")}`;
    start.textContent = running
      ? "일시정지"
      : remaining === total
        ? "시작"
        : remaining
          ? "이어서 시작"
          : "다시 시작";
    duration.disabled = running;
    focusButton.textContent = running
      ? `집중 ${timer.textContent}`
      : "집중 데스크";
    if (running && !document.hidden) clock = setTimeout(tick, 500);
  }
  duration.addEventListener("change", () => {
    total = remaining = Number(duration.value) * 60;
    running = false;
    tick();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      clearTimeout(clock);
    } else tick();
  });

  // Search only selects allowlisted UI actions. No user text is executed or saved.
  const palette = make("dialog", undefined, "exp-palette");
  palette.id = "exp-palette";
  palette.setAttribute("aria-label", "빠른 실행");
  const paletteHead = make("div", undefined, "exp-palette-heading");
  paletteHead.append(
    make("span", "QUICK SWITCH", "exp-eyebrow"),
    btn("닫기 · Esc", () => palette.close(), "exp-text-button"),
  );
  const input = make("input");
  input.type = "search";
  input.placeholder = "화면이나 기능을 검색하세요";
  input.setAttribute("aria-label", "빠른 실행 검색");
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-controls", "exp-results");
  const results = make("div", undefined, "exp-results");
  results.id = "exp-results";
  results.setAttribute("role", "listbox");
  results.setAttribute("aria-label", "실행할 항목");
  const help = make("div", "↑↓ 선택   ↵ 실행   Esc 닫기", "exp-palette-help");
  palette.append(paletteHead, input, results, help);
  document.body.append(palette);
  const actions = [
    [
      "사이트 둘러보기",
      "가이드 · 직접 체험하는 네 단계",
      "tour guide 안내",
      () => document.dispatchEvent(new CustomEvent("secubridge:guided-tour")),
    ],
    [
      "대시보드",
      "화면 · 프로젝트 현황",
      "home dashboard",
      () => navigate("overview"),
    ],
    [
      "조치 작업 공간",
      "화면 · 입력부터 제출까지",
      "workflow 작업",
      () => navigate("workflow"),
    ],
    [
      "진단 지적사항",
      "화면 · 샘플 목록",
      "finding sql",
      () => navigate("findings"),
    ],
    [
      "근거 라이브러리",
      "화면 · 근거 확인",
      "evidence source",
      () => navigate("sources"),
    ],
    [
      "조치결과서",
      "화면 · 초안과 제출 검사",
      "report 결과",
      () => navigate("reports"),
    ],
    [
      "집중 데스크 열기",
      "도구 · 타이머와 집중 화면",
      "focus timer 시간",
      () => toggleDesk(true),
    ],
    [
      "라이트 모드",
      "설정 · 밝고 정갈한 화면",
      "light theme",
      () => document.querySelector('[data-theme-choice="light"]')?.click(),
    ],
    [
      "다크 모드",
      "설정 · 차분한 화면",
      "dark theme",
      () => document.querySelector('[data-theme-choice="dark"]')?.click(),
    ],
    [
      "스펙트럼 반응 주기",
      "인터랙션 · 합성 파형 강조",
      "bridge play",
      () => {
        navigate("overview");
        playFlow();
      },
    ],
  ];
  let filtered = [],
    selected = 0,
    previousFocus,
    executing = false;
  function draw() {
    const q = input.value.trim().toLocaleLowerCase();
    filtered = actions.filter((a) =>
      a.slice(0, 3).join(" ").toLocaleLowerCase().includes(q),
    );
    selected = Math.min(selected, Math.max(0, filtered.length - 1));
    results.replaceChildren();
    if (!filtered.length)
      results.append(
        make(
          "p",
          "찾는 항목이 없어요. 다른 단어로 검색해 보세요.",
          "exp-no-results",
        ),
      );
    filtered.forEach((action, index) => {
      const row = btn("", () => run(index), "exp-command");
      row.id = "exp-command-" + index;
      row.setAttribute("role", "option");
      row.setAttribute("aria-selected", String(index === selected));
      row.tabIndex = -1;
      row.append(
        make("strong", action[0]),
        make("small", action[1]),
        make("span", "↗", "exp-command-arrow"),
      );
      results.append(row);
    });
    input.setAttribute(
      "aria-activedescendant",
      filtered.length ? "exp-command-" + selected : "",
    );
  }
  function run(index) {
    const action = filtered[index];
    if (action) {
      executing = true;
      palette.close();
      action[3]();
    }
  }
  function openCommands() {
    if (palette.open) return;
    executing = false;
    previousFocus = document.activeElement;
    input.value = "";
    selected = 0;
    draw();
    palette.showModal();
    input.setAttribute("aria-expanded", "true");
    input.focus();
  }
  input.addEventListener("input", () => {
    selected = 0;
    draw();
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (filtered.length)
        selected =
          (selected + (event.key === "ArrowDown" ? 1 : filtered.length - 1)) %
          filtered.length;
      draw();
      results.children[selected]?.scrollIntoView({ block: "nearest" });
    }
    if (event.key === "Enter") {
      event.preventDefault();
      run(selected);
    }
  });
  palette.addEventListener("close", () => {
    input.setAttribute("aria-expanded", "false");
    if (!executing) previousFocus?.focus?.();
    executing = false;
  });
  palette.addEventListener("click", (event) => {
    if (event.target === palette) {
      const r = palette.getBoundingClientRect();
      if (
        event.clientX < r.left ||
        event.clientX > r.right ||
        event.clientY < r.top ||
        event.clientY > r.bottom
      )
        palette.close();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented) return;
    if (
      (event.ctrlKey || event.metaKey) &&
      event.key.toLowerCase() === "k" &&
      !event.altKey
    ) {
      if (document.querySelector("dialog[open]") && !palette.open) return;
      event.preventDefault();
      if (palette.open) palette.close();
      else openCommands();
    }
    if (
      event.key === "Escape" &&
      !palette.open &&
      !document.querySelector("dialog[open]")
    ) {
      if (!desk.hidden) toggleDesk(false);
      else if (focusCheck.checked) {
        focusCheck.checked = false;
        document.body.classList.remove("exp-focus");
      }
    }
  });
}
