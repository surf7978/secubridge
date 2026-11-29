"""Checkpoint configuration helpers for isolated workflow executions."""
from hashlib import sha256

from backend.contracts import Scope, scoped_thread_id


def checkpoint_config(scope: Scope, execution_id: str) -> dict[str, dict[str, str]]:
    """Return a user/project-scoped checkpoint key for a single workflow run.

    Derive ``scope`` from authenticated server context. Reuse the execution ID
    only when resuming the same run after an interrupt; new runs need new IDs.
    """
    scope = Scope.model_validate(scope)
    if (not isinstance(execution_id, str) or not execution_id.strip()
            or len(execution_id) > 128):
        raise ValueError("EXECUTION_ID_INVALID")
    return {
        "configurable": {
            "thread_id": scoped_thread_id(scope, execution_id.strip()),
        },
    }


def project_checkpoint_config(scope: Scope, execution_id: str) -> dict[str, dict[str, str]]:
    """Key reviewable executions by project so authorized reviewers can resume them.

    The initiating user's scope remains in graph state. The approval endpoint
    separately requires a project reviewer role before reading this checkpoint.
    """
    scope = Scope.model_validate(scope)
    if (not isinstance(execution_id, str) or not execution_id.strip()
            or len(execution_id) > 128):
        raise ValueError("EXECUTION_ID_INVALID")
    thread_id = sha256(
        ("project\0" + scope.project_id + "\0" + execution_id.strip()).encode()
    ).hexdigest()
    return {"configurable": {"thread_id": thread_id}}
