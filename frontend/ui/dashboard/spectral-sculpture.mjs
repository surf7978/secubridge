import { waveHeight, spectralColor, clamp } from "./spectral-math.mjs?v=4";
mountSculpture();

function mountSculpture() {
  const old = document.querySelector("#spectrum-bridge"),
    banner = document.querySelector(".project-banner");
  if (!old || !banner) return;
  const ns = "http://www.w3.org/2000/svg";
  const node = (tag, attrs = {}) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
    return n;
  };
  const svg = node("svg", {
    id: "spectral-sculpture",
    viewBox: "0 0 420 250",
    xmlns: ns,
    role: "img",
    "aria-label": "사운드 그래프형 스펙트럼 오브젝트",
    "aria-describedby": "bridge-instructions",
  });
  const defs = node("defs"),
    gradient = node("linearGradient", {
      id: "sc-surface",
      x1: "0%",
      y1: "0%",
      x2: "100%",
      y2: "30%",
    });
  gradient.append(
    node("stop", { offset: "0%", "stop-color": "#54e9ee" }),
    node("stop", { offset: "55%", "stop-color": "#a682fa" }),
    node("stop", { offset: "100%", "stop-color": "#faa690" }),
  );
  defs.append(gradient);
  const edgeGradient = node("linearGradient", {
    id: "sc-edge-spectrum",
    gradientUnits: "userSpaceOnUse",
    x1: 45,
    y1: 70,
    x2: 380,
    y2: 165,
  });
  const edgeStops = Array.from({ length: 8 }, (_, i) =>
    node("stop", {
      offset: `${(i / 7) * 100}%`,
      "stop-color": spectralColor(i / 7),
    }),
  );
  edgeGradient.append(...edgeStops);
  defs.append(edgeGradient);
  svg.append(defs);
  const scene = node("g", { "data-scene": "true" });
  svg.append(scene);
  const frame = node("path", {
    d: "M52 55L197 18L370 52L370 152L225 207L52 172Z M52 55L225 90L370 52 M225 90V207",
    fill: "none",
    stroke: "url(#sc-edge-spectrum)",
    "stroke-opacity": ".82",
    "stroke-width": "1.25",
    "data-outline": "spectrum",
  });
  const topFace = node("path", {
    d: "M52 55L197 18L370 52L225 90Z",
    stroke: "none",
  });
  const frontFace = node("path", {
    d: "M52 55L225 90L225 207L52 172Z",
    stroke: "none",
  });
  const rightFace = node("path", {
    d: "M225 90L370 52L370 152L225 207Z",
    stroke: "none",
  });
  scene.append(topFace, frontFace, rightFace);
  const rearFill = node("path", {
      fill: "url(#sc-surface)",
      "fill-opacity": ".055",
      stroke: "none",
    }),
    frontFill = node("path", {
      fill: "url(#sc-surface)",
      "fill-opacity": ".065",
      stroke: "none",
    });
  scene.append(rearFill);
  const back = node("g", { class: "sc-bars sc-bars-back" }),
    front = node("g", { class: "sc-bars sc-bars-front" });
  scene.append(back, frontFill, front, frame);
  const count = 48,
    bars = [[], []];
  for (let side = 0; side < 2; side++)
    for (let i = 0; i < count; i++) {
      const line = node("line", {
        "stroke-width": side ? 1.05 : 1.65,
        "stroke-linecap": "butt",
        "data-bar": `${side}-${i}`,
      });
      bars[side].push(line);
      (side ? back : front).append(line);
    }
  old.replaceWith(svg);
  const instructions = document.querySelector("#bridge-instructions");
  if (instructions)
    instructions.textContent =
      "마우스를 올리면 파형 색이 밝아집니다. 재생과 초기화는 조작 버튼을 사용하세요. 오디오를 수집하지 않는 합성 파형입니다.";
  const hint = document.querySelector(".bridge-interaction-hint");
  if (hint) hint.textContent = "마우스를 올려 색의 반응을 살펴보세요";
  const caption = document.querySelector(".art-caption");
  if (caption) caption.textContent = "SYNTHETIC SPECTRUM · NO AUDIO INPUT";
  const controls = document.createElement("div");
  controls.className = "sc-controls";
  controls.setAttribute("role", "group");
  controls.setAttribute("aria-label", "스펙트럼 조작");
  const primaryRow = document.createElement("div");
  primaryRow.className = "sc-control-row sc-control-row-primary";
  const transportRow = document.createElement("div");
  transportRow.className = "sc-control-row sc-control-row-transport";
  controls.append(primaryRow, transportRow);
  let buttonTarget = primaryRow;
  const makeButton = (label, fn) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.addEventListener("click", fn);
    buttonTarget.append(b);
    return b;
  };
  let mode = 0,
    palette = 0,
    gain = 1,
    time = 0,
    frameId = 0,
    last = 0,
    visible = true,
    over = false,
    hover = -1,
    impulse = 0;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)"),
    small = matchMedia("(max-width:600px)");
  let paused = reduced.matches;
  const rhythmNames = ["잔물결", "비트", "공명", "DJ 볼륨"],
    rhythmDescriptions = [
      "잔물결 · 부드럽게 이어지는 파형",
      "비트 · 막대가 박자에 맞춰 함께 뜁니다.",
      "공명 · 넓은 파동이 옆면을 가로지릅니다.",
      "DJ 볼륨 · 막대 묶음의 높이가 크게 바뀝니다.",
    ],
    paletteNames = ["스펙트럼", "오로라", "선셋", "코발트", "라임"];
  const rhythm = makeButton("리듬 · 잔물결", () => {
    mode = (mode + 1) % rhythmNames.length;
    rhythm.textContent = "리듬 · " + rhythmNames[mode];
    noteText.textContent = rhythmDescriptions[mode];
    render();
  });
  const colors = makeButton("색 · 스펙트럼", () => {
    palette = (palette + 1) % paletteNames.length;
    colors.textContent = "색 · " + paletteNames[palette];
    render();
  });
  makeButton("조합 뽑기", () => {
    mode = Math.floor(Math.random() * rhythmNames.length);
    palette = Math.floor(Math.random() * paletteNames.length);
    gain = 0.6 + Math.random() * 0.65;
    time = Math.random() * 20;
    impulse = 0.6;
    rhythm.textContent = "리듬 · " + rhythmNames[mode];
    colors.textContent = "색 · " + paletteNames[palette];
    noteText.textContent = `${rhythmNames[mode]} × ${paletteNames[palette]} · 새로운 합성 조합`;
    render();
  });
  buttonTarget = transportRow;
  const play = makeButton("멈춤", () => {
    paused = !paused;
    sync();
  });
  makeButton("초기화", reset);
  const note = document.createElement("div");
  note.className = "sc-note";
  const noteText = document.createElement("span");
  noteText.setAttribute("role", "status");
  noteText.textContent = "마이크 없이 만드는, 나만의 리듬.";
  const capture = document.createElement("button");
  capture.type = "button";
  capture.className = "sc-capture-action";
  capture.textContent = "모양 캡처";
  capture.addEventListener("click", captureShape);
  note.append(noteText, capture);
  controls.append(note);
  banner.querySelector(".banner-content").append(controls);
  let tips = [[], []];
  let edgePalette = "",
    blue = document.documentElement.dataset.theme === "light";
  function sceneTheme() {
    blue = document.documentElement.dataset.theme === "light";
    render();
  }
  const themeObserver = new MutationObserver(sceneTheme);
  themeObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  function render() {
    const edgeKey = palette + ":" + blue;
    if (edgePalette !== edgeKey) {
      edgePalette = edgeKey;
      const lightFaces = [
        ["#AAB8F4", "#C1CCFA", "#B6A7F2"],
        ["#A2DEDC", "#B8E8E1", "#89D3D1"],
        ["#F4BEA4", "#F8D3B0", "#EEA2B5"],
        ["#A9C9EE", "#C4D8F4", "#A8B7F0"],
        ["#E0ED9B", "#DEF0C3", "#AFE3C9"],
      ];
      const faceColors = blue ? lightFaces[palette] : ["#7189b2", "#536c9a", "#324f7c"];
      [topFace, frontFace, rightFace].forEach((face, i) => {
        face.setAttribute("fill", faceColors[i]);
        face.setAttribute("fill-opacity", blue ? ".26" : [".10", ".13", ".18"][i]);
      });
      [...gradient.children].forEach((stop, i) =>
        stop.setAttribute("stop-color", spectralColor(i / 2, palette, 0, blue)),
      );
      edgeStops.forEach((stop, i) =>
        stop.setAttribute("stop-color", spectralColor(i / 7, palette, 0, blue)),
      );
    }
    frame.setAttribute("stroke-opacity", over ? "1" : ".82");
    const paths = [[], []];
    tips = [[], []];
    for (let side = 0; side < 2; side++)
      for (let i = 0; i < count; i++) {
        const u = i / (count - 1),
          x = (side ? 225 : 52) + (side ? 145 : 173) * u,
          base = (side ? 207 : 172) + (side ? -55 : 35) * u,
          waveU = side ? 1 - u : u;
        const sideDelay = side && mode === 0 ? u * 0.62 : side && mode === 2 ? 0.18 : 0;
        const height =
            waveHeight(
              waveU,
              time + sideDelay,
              mode,
              hover,
              impulse,
              gain,
            ) * (side && mode === 0 ? 1 - u * 0.12 : 1),
          top = base - Math.min(height, side ? 114 - 17 * u : 114);
        const active =
          over && hover >= 0 ? Math.exp(-(((waveU - hover) / 0.15) ** 2)) : 0;
        const line = bars[side][i];
        for (const [key, value] of Object.entries({
          x1: x,
          y1: base,
          x2: x,
          y2: top,
          stroke: spectralColor(waveU, palette, active, blue),
          "stroke-opacity": blue ? (side ? 0.68 : 0.9) + active * 0.1 : side ? 0.46 + active * 0.25 : 0.7 + active * 0.3,
          "stroke-width": blue ? (side ? 1.2 : 1.8) + active * 0.45 : side ? 1.05 + active * 0.45 : 1.65 + active * 0.85,
        }))
          line.setAttribute(key, String(value));
        tips[side].push({ x, y: top, base, u: waveU });
        paths[side].push(`${i ? "L" : "M"}${x.toFixed(2)} ${top.toFixed(2)}`);
      }
    frontFill.setAttribute("d", paths[0].join(" ") + " L225 207 L52 172Z");
    rearFill.setAttribute("d", paths[1].join(" ") + " L370 152 L225 207Z");
    svg.dataset.rhythm = rhythmNames[mode];
    svg.dataset.palette = paletteNames[palette];
    svg.dataset.paused = String(paused);
    svg.classList.toggle("sc-active", over);
  }
  function stop() {
    if (frameId) cancelAnimationFrame(frameId);
    frameId = 0;
    last = 0;
  }
  function animate(now) {
    frameId = 0;
    if (paused || reduced.matches || document.hidden || !visible) return;
    const dt = small.matches ? 66 : 33;
    if (!last || now - last >= dt) {
      const elapsed = last ? Math.min(now - last, 80) / 1000 : 0.033;
      time += elapsed * (mode === 3 ? 0.62 : 1);
      last = now;
      impulse *= 0.93;
      render();
    }
    frameId = requestAnimationFrame(animate);
  }
  function sync() {
    stop();
    play.textContent = paused ? "재생" : "멈춤";
    play.disabled = reduced.matches;
    play.title = reduced.matches
      ? "동작 줄이기 설정에서는 자동 재생하지 않습니다."
      : "";
    render();
    if (!paused && !reduced.matches && !document.hidden && visible)
      frameId = requestAnimationFrame(animate);
  }
  function reset() {
    mode = palette = 0;
    gain = 1;
    time = 0;
    hover = -1;
    over = false;
    impulse = 0;
    rhythm.textContent = "리듬 · 잔물결";
    colors.textContent = "색 · 스펙트럼";
    render();
  }
  function point(event) {
    const m = svg.getScreenCTM();
    if (!m) return null;
    const p = svg.createSVGPoint();
    p.x = event.clientX;
    p.y = event.clientY;
    return p.matrixTransform(m.inverse());
  }
  function locate(p) {
    let best = 65,
      result = -1;
    for (const side of tips)
      for (const bar of side) {
        const distance = Math.hypot(
          p.x - bar.x,
          p.y - clamp(p.y, bar.y, bar.base),
        );
        if (distance < best) {
          best = distance;
          result = bar.u;
        }
      }
    return result;
  }
  svg.addEventListener("pointermove", (event) => {
    const p = point(event);
    if (!p) return;
    over = true;
    hover = locate(p);
    if (paused || reduced.matches) render();
  });
  svg.addEventListener("pointerleave", () => {
    hover = -1;
    over = false;
    if (paused || reduced.matches) render();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      stop();
    } else sync();
  });
  const observer = new IntersectionObserver((entries) => {
    visible = entries[0]?.isIntersecting ?? true;
    sync();
  });
  observer.observe(svg);
  document.addEventListener("secubridge:view-change", (event) => {
    visible = event.detail.view === "overview";
    sync();
  });
  document.addEventListener("secubridge:sculpture", (event) => {
    if (event.detail?.action === "pulse") {
      impulse = 1;
      over = true;
      hover = 0.5;
      render();
    }
  });
  reduced.addEventListener("change", () => {
    if (reduced.matches) paused = true;
    sync();
  });
  async function captureShape() {
    capture.disabled = true;
    try {
      render();
      const copy = svg.cloneNode(true);
      copy.removeAttribute("tabindex");
      copy.removeAttribute("id");
      copy.removeAttribute("class");
      copy.removeAttribute("aria-keyshortcuts");
      copy.removeAttribute("aria-describedby");
      copy.setAttribute("role", "img");
      copy.setAttribute("aria-label", "합성 스펙트럼 이미지");
      copy.setAttribute("width", "1260");
      copy.setAttribute("height", "750");
      copy.insertBefore(
        node("rect", { width: "420", height: "250", fill: blue ? "#edf3fb" : "#142033" }),
        copy.firstChild,
      );
      const text = new XMLSerializer().serializeToString(copy);
      const url = URL.createObjectURL(
        new Blob([text], { type: "image/svg+xml" }),
      );
      const a = document.createElement("a");
      a.href = url;
      a.download = "SecuBridge-spectrum.svg";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      note.textContent =
        "이 모양을 저장했어요. 프로젝트 정보는 포함하지 않습니다.";
    } finally {
      capture.disabled = false;
    }
  }
  sceneTheme();
  sync();
}
