"""Lifecycle of a single anonymous portfolio workflow."""
import logging
import time


ACTIVE = {"queued", "preparing_model", "generating"}
JOB_TIMEOUT_SECONDS = 25 * 60
_LOGGER = logging.getLogger(__name__)


def job_state(storage, key):
    state = storage.get(("run", *key))
    if state and state["status"] in ACTIVE and time.time() - state["submitted_at"] > JOB_TIMEOUT_SECONDS:
        return {"status": "unavailable"}
    return state


def start_job(storage, spawn, session, job_id, question):
    key = (session, job_id)
    existing = job_state(storage, key)
    if existing is not None:
        return job_id, existing
    active_key = ("active", session)
    accepted_at = time.time()
    reservation = {"job_id": job_id, "submitted_at": accepted_at, "question": question}
    active = storage.get(active_key)
    # Legacy reservations without a question can outlive a rolling deploy.
    if (active and ("question" not in active or accepted_at - active["submitted_at"] > JOB_TIMEOUT_SECONDS)
            and storage.put(("reclaim", session, active["job_id"]), True, skip_if_exists=True)):
        release_job(storage, (session, active["job_id"]))
    if not storage.put(active_key, reservation, skip_if_exists=True):
        active = storage.get(active_key)
        if active is None:
            # A worker released the lock between the reservation attempt and the lookup.
            if not storage.put(active_key, reservation, skip_if_exists=True):
                raise RuntimeError("PORTFOLIO_JOB_RESERVATION_RACE")
        else:
            if active.get("question") != question:
                return None
            return active["job_id"], job_state(storage, (session, active["job_id"])) or {"status": "queued"}

    queued = {"status": "queued", "submitted_at": accepted_at}
    try:
        storage.put(("run", *key), queued)
        spawn(key, accepted_at, question)
    except Exception as exc:
        _LOGGER.warning("portfolio_example_start_failed error_type=%s", type(exc).__name__)
        queued = {"status": "unavailable"}
        storage.put(("run", *key), queued)
        release_job(storage, key)
    return job_id, queued


def release_job(storage, key):
    session, job_id = key
    active_key = ("active", session)
    active = storage.get(active_key)
    if active and active["job_id"] == job_id:
        storage.pop(active_key, None)

