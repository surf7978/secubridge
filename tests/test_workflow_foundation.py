"""Foundation-only AC checks; no engine, API, provider, or operational DB."""
import sqlite3
import pytest
from backend.workflow.models import ActionRequest, ProjectCreate
from backend.workflow.store import Store, WorkflowError

@pytest.fixture
def project(tmp_path):
    store = Store(tmp_path / "records.sqlite3")
    item = store.create("owner", ProjectCreate(name="Synthetic", approval_policy="OWNER_ONLY"))
    return store, item["id"]

@pytest.mark.parametrize("operation", ["read", "mutate", "artifact"])
def test_other_user_cannot_access_project(project, operation):
    store, pid = project
    with pytest.raises(WorkflowError) as error:
        if operation == "read": store.read(pid, "other")
        elif operation == "artifact": store.artifact(pid, "unknown", "other")
        else: store.mutate(pid, "other", "edit", ActionRequest(expected_version=1, request_id="request-0001"), lambda *args: None)
    assert (error.value.status, error.value.code) == (403, "PROJECT_ACCESS_DENIED")

def test_versions_idempotency_and_reopen_preserve_history(project):
    store, pid = project
    request = ActionRequest(expected_version=1, request_id="request-0001")
    def change(state, version, db): state["environment"]["constraints"] = "no new libraries"
    saved = store.mutate(pid, "owner", "edit", request, change)
    assert store.mutate(pid, "owner", "edit", request, lambda *args: pytest.fail("duplicate executed")) == saved
    with pytest.raises(WorkflowError) as error:
        store.mutate(pid, "owner", "edit", request.model_copy(update={"data": {"changed": True}}), change)
    assert error.value.code == "IDEMPOTENCY_KEY_REUSED"
    with pytest.raises(WorkflowError) as error:
        store.mutate(pid, "owner", "edit", request.model_copy(update={"request_id": "request-0002"}), change)
    assert error.value.code == "STALE_VERSION"
    restored = Store(store.path).read(pid, "owner")
    assert restored["version"] == 2
    assert [entry["version"] for entry in restored["history"]] == [1, 2]
    assert restored["state"]["environment"]["constraints"] == "no new libraries"
    assert Store(store.path).list("other") == []

def test_migration_preserves_existing_table_and_runs_once(tmp_path):
    path = tmp_path / "existing.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE existing_records (value TEXT)")
        db.execute("INSERT INTO existing_records VALUES ('keep')")
    assert Store(path).list("owner") == Store(path).list("owner") == []
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT value FROM existing_records").fetchone()[0] == "keep"
        assert db.execute("SELECT count(*) FROM wf_schema").fetchone()[0] == 1
