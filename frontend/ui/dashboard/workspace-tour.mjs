mountTour();

function mountTour() {
  const make = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const card = make("aside", undefined, "sc-tour");
  card.hidden = true;
  card.setAttribute("aria-label", "시큐브릿지 체험 가이드");
  const heading = make("div", undefined, "sc-tour-heading"),
    number = make("span");
  const close = make("button", "닫기 · Esc");
  close.type = "button";
  close.addEventListener("click", stop);
  heading.append(number, close);
  const title = make("h2"),
    description = make("p");
  description.id = "sc-tour-description";
  card.setAttribute("aria-describedby", description.id);
  const footer = make("div", undefined, "sc-tour-actions"),
    previous = make("button", "← 이전"),
    next = make("button", "다음 →");
  previous.type = next.type = "button";
  footer.append(previous, next);
  card.append(heading, title, description, footer);
  document.body.append(card);
  const steps = [
    {
      view: "overview",
      target: ".sc-controls",
      title: "움직임을 직접 만들어보세요.",
      text: "옆면에 마우스를 올려 색의 반응을 살펴보세요. 리듬과 색감, 조합을 바꾸고 마음에 드는 모양은 이미지로 저장할 수 있어요.",
    },
    {
      target: ".exp-tools button",
      title: "찾는 기능까지, 한 번에.",
      text: "상단 빠른 실행이나 Ctrl+K를 눌러보세요. 화면 이름과 설정을 검색할 수 있어요. 실행창을 닫으면 가이드를 이어갈 수 있습니다.",
    },
    {
      target: ".exp-tools button:nth-child(2)",
      title: "작업과 잠깐의 쉼 사이.",
      text: "집중 데스크에서 시간을 고르고 시작해보세요. 집중 화면을 켜면 사이드바가 잠시 사라집니다. 실제 업무 기록과는 별개인 개인 도구예요.",
    },
    {
      view: "workflow",
      target: "#workflow-content",
      title: "복잡한 작업도, 한 단계씩.",
      text: "프로젝트를 선택하면 입력·근거·수정·검증·제출을 탭으로 오갈 수 있어요. 실제 연결 여부와 미확인 상태는 각 화면에서 확인하세요.",
    },
  ];
  let active = 0,
    highlight = null,
    returnFocus = null;
  function clear() {
    highlight?.classList.remove("sc-tour-target");
    highlight = null;
  }
  function show() {
    clear();
    const step = steps[active];
    if (step.view) window.showView?.(step.view);
    number.textContent = `WORKSPACE TOUR / ${String(active + 1).padStart(2, "0")} OF ${steps.length}`;
    title.textContent = step.title;
    description.textContent = step.text;
    previous.hidden = active === 0;
    next.textContent =
      active === steps.length - 1 ? "둘러보기 마치기" : "다음 →";
    highlight = document.querySelector(step.target);
    highlight?.classList.add("sc-tour-target");
    highlight?.scrollIntoView({ block: "nearest", behavior: "instant" });
    next.focus({ preventScroll: true });
  }
  function stop() {
    clear();
    card.hidden = true;
    returnFocus?.focus?.({ preventScroll: true });
  }
  previous.addEventListener("click", () => {
    if (active > 0) {
      active--;
      show();
    }
  });
  next.addEventListener("click", () => {
    if (active === steps.length - 1) stop();
    else {
      active++;
      show();
    }
  });
  document.addEventListener("secubridge:guided-tour", () => {
    returnFocus = document.activeElement;
    active = 0;
    card.hidden = false;
    show();
  });
  document.addEventListener(
    "keydown",
    (event) => {
      if (
        !card.hidden &&
        event.key === "Escape" &&
        !document.querySelector("dialog[open]")
      ) {
        event.preventDefault();
        event.stopImmediatePropagation();
        stop();
      }
    },
    true,
  );
  document.documentElement.dataset.guidedTour = "ready";
}
