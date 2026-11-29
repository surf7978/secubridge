"use client";
import { useState } from "react";

const stages = [
  {
    name: "근거",
    caption: "출처에서 시작하는 확신.",
    detail: "어떤 기준에서 출발했는지, 근거를 따라 확인해요.",
    code: "01 / EVIDENCE",
    lines: ["공식 기준", "항목 · 판본 · 출처"],
  },
  {
    name: "수정",
    caption: "변화의 이유까지, 함께.",
    detail: "수정 전후의 코드와 바꾼 이유를 한 흐름으로 연결해요.",
    code: "02 / CHANGE",
    lines: ["수정 전 → 수정 후", "조건 · 변경 이유"],
  },
  {
    name: "검토",
    caption: "기록이 모여 만드는 신뢰.",
    detail: "증빙과 검토 이력을 모아 다음 사람이 읽을 수 있게 해요.",
    code: "03 / REVIEW",
    lines: ["검사 · 증빙 · 승인", "검토 가능한 기록"],
  },
];

export default function AccountBridge() {
  const [active, select] = useState(0);
  return (
    <div className="auth-bridge" data-stage={active}>
      <div className="auth-bridge-heading">
        <span>THE CONNECTED WORKSPACE</span>
        <span>직접 연결해 보세요 ↙</span>
      </div>
      <div className="auth-bridge-scene" aria-hidden="true">
        <svg className="auth-bridge-wires" viewBox="0 0 500 250" fill="none">
          <defs>
            <linearGradient id="auth-link-spectrum">
              <stop stopColor="#61d9fa" />
              <stop offset=".5" stopColor="#858bff" />
              <stop offset="1" stopColor="#db9cfc" />
            </linearGradient>
          </defs>
          <path
            className="auth-wire-grid"
            d="M0 180L250 30L500 180M0 210L250 60L500 210M0 240L250 90L500 240M65 250L315 100M125 250L375 100M190 250L440 100"
          />
          <path className="auth-wire-track" d="M65 165L175 98L307 173L435 94" />
          <path className="auth-wire-flow" d="M65 165L175 98L307 173L435 94" />
        </svg>
        {stages.map((stage, i) => (
          <div
            className={
              "auth-node auth-node-" + i + (active === i ? " is-selected" : "")
            }
            key={stage.name}
          >
            <span className="auth-node-number">
              0{i + 1}
              <i />
            </span>
            <strong>{stage.name}</strong>
            <div className="auth-node-lines">
              <span />
              <span />
              <span />
            </div>
            <small>{stage.lines[0]}</small>
            <span className="auth-node-bottom">{stage.lines[1]}</span>
          </div>
        ))}
        <span className="auth-bridge-orbit" />
      </div>
      <div
        className="auth-bridge-select"
        role="group"
        aria-label="작업 연결 미리보기"
      >
        {stages.map((stage, i) => (
          <button
            type="button"
            key={stage.name}
            aria-pressed={active === i}
            aria-controls="auth-bridge-description"
            onClick={() => select(i)}
          >
            <span>0{i + 1}</span>
            {stage.name}
            <span aria-hidden="true">↗</span>
          </button>
        ))}
      </div>
      <div
        id="auth-bridge-description"
        className="auth-bridge-description"
        role="status"
        aria-live="polite"
        aria-atomic="true"
      >
        <span>{stages[active].code}</span>
        <strong>{stages[active].caption}</strong>
        <p>{stages[active].detail}</p>
      </div>
      <span className="auth-bridge-disclaimer">
        서비스 흐름 미리보기 · 실제 검사 결과가 아닙니다
      </span>
    </div>
  );
}
