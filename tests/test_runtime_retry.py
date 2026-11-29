"""시작 때 DB 연결 한도에 막혀도 업무 런타임·기억 저장소를 다시 시도해 연다(11/17 운영 503 재발 방지)."""
import threading
from types import SimpleNamespace

import backend.main as main
from backend.contracts import ComponentNotConfigured


def _app():
    return SimpleNamespace(state=SimpleNamespace(
        graph=None, database_pool=None, memory_pool=None, memory_store=None,
        workflow_error=None, execution_lock=lambda key: main._no_lock(),
    ))


def test_workflow_runtime_retry_recovers_after_connection_failure(monkeypatch):
    calls = []
    graph, pool = object(), SimpleNamespace(conninfo="x")

    def fake_runtime():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("EMAXCONNSESSION")
        return pool, graph

    monkeypatch.setattr(main, "create_workflow_runtime", fake_runtime)
    monkeypatch.setattr("backend.warmup.warm_runtime", lambda: None)
    app = _app()

    assert main._open_workflow_runtime(app) is False
    assert app.state.workflow_error == "WORKFLOW_RUNTIME"
    assert app.state.graph is None

    stop = threading.Event()
    thread = main._retry_in_background("workflow_runtime", lambda: main._open_workflow_runtime(app), stop, delays=(0.01,))
    thread.join(timeout=5)
    stop.set()

    assert not thread.is_alive()
    assert len(calls) == 3
    assert app.state.graph is graph
    assert app.state.database_pool is pool
    assert app.state.workflow_error is None


def test_workflow_runtime_config_error_is_not_retried(monkeypatch):
    calls = []

    def missing_config():
        calls.append(1)
        raise ComponentNotConfigured("OPENROUTER_API_KEY")

    monkeypatch.setattr(main, "create_workflow_runtime", missing_config)
    app = _app()

    assert main._open_workflow_runtime(app) is True
    assert app.state.workflow_error == "OPENROUTER_API_KEY"
    assert len(calls) == 1


def test_memory_store_retry_recovers(monkeypatch):
    calls = []
    store, pool = object(), object()

    def fake_memory(url, schema):
        calls.append(url)
        if len(calls) < 2:
            raise RuntimeError("EMAXCONNSESSION")
        return pool, store

    monkeypatch.setattr(main, "create_memory_store", fake_memory)
    monkeypatch.setattr(main, "log_db_error", lambda *a, **k: None)
    app = _app()

    assert main._open_memory_store(app, "postgresql://example") is False
    stop = threading.Event()
    thread = main._retry_in_background("memory_store", lambda: main._open_memory_store(app, "postgresql://example"), stop, delays=(0.01,))
    thread.join(timeout=5)
    stop.set()

    assert app.state.memory_store is store
    assert app.state.memory_pool is pool


def test_retry_stops_on_shutdown_without_attempting():
    attempts = []
    stop = threading.Event()
    stop.set()
    thread = main._retry_in_background("workflow_runtime", lambda: attempts.append(1) or False, stop, delays=(5,))
    thread.join(timeout=2)

    assert not thread.is_alive()
    assert attempts == []
