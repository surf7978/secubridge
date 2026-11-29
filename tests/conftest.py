"""Keep the test process isolated from local application credentials and services."""
import os

# Application modules load the repository .env during import. Tests must behave like
# CI even when a developer has production credentials in that file or shell.
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["DEMO_MODE"] = "1"
os.environ["LANGFUSE_ENABLED"] = "0"
for _name in (
    "DATABASE_URL",
    "OPENROUTER_API_KEY",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
    "LANGFUSE_BASE_URL",
    "WORKFLOW_BRIDGE_SECRET",
    "WORKFLOW_STORE",
):
    os.environ.pop(_name, None)

import pytest
from types import SimpleNamespace as Row
from backend.services import langfuse_service


@pytest.fixture(autouse=True)
def offline_tracing(monkeypatch):
    monkeypatch.setenv("LANGFUSE_ENABLED", "0")
    monkeypatch.delenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", raising=False)
    clear = langfuse_service.get_client.cache_clear
    clear()
    yield
    clear()


@pytest.fixture
def recorder(monkeypatch):
    calls = []
    class Context:
        def __enter__(self):
            return Row(trace_id="fixture-trace", id="fixture-span", update=lambda **kw: calls.append(("update", kw)))
        def __exit__(self, *error):
            calls.append(("exit", error))
    def start(**kw):
        calls.append(("start", kw))
        return Context()
    monkeypatch.setattr(langfuse_service, "get_client", lambda: Row(
        start_as_current_observation=start, flush=lambda: calls.append(("flush", None))))
    return calls
