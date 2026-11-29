"""서버 시작 때 첫 요청이 대신 치르던 준비 작업을 미리 한다.

새 인스턴스의 첫 수정안 작성 요청은 채팅 모델 모듈 import(약 2.4초), 검색 색인·벡터 읽기(약 4초),
업무 그래프 모듈 import(약 1초)를 기다렸다(11/17 태그 리비전 진단). 결과·응답 내용은 바뀌지 않는다.
실패해도 서버 시작은 막지 않고, 첫 요청이 예전처럼 늦게 준비한다.
"""
from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)


def _chat_model_module() -> None:
    from langchain_openai import ChatOpenAI  # noqa: F401


def _search_index() -> None:
    from backend.rag.retrieve import load_index

    load_index()


def _dense_vectors() -> None:
    from backend.rag.hybrid import warm_dense_vectors

    warm_dense_vectors()


def _workflow_bridge() -> None:
    from backend.workflow import graph_bridge  # noqa: F401


STEPS = (
    ("chat_model_module", _chat_model_module),
    ("search_index", _search_index),
    ("dense_vectors", _dense_vectors),
    ("workflow_bridge", _workflow_bridge),
)


def warm_runtime(steps=STEPS) -> dict[str, str]:
    """단계별 결과를 ok 또는 예외 클래스 이름으로 돌려준다. 예외 본문은 남기지 않는다."""
    results: dict[str, str] = {}
    for name, step in steps:
        started = time.perf_counter()
        try:
            step()
            results[name] = "ok"
        except Exception as exc:  # noqa: BLE001 - 준비 실패가 서버 시작을 막으면 안 된다
            results[name] = type(exc).__name__
        logger.info("warmup step=%s result=%s seconds=%.2f",
                    name, results[name], time.perf_counter() - started)
    return results
