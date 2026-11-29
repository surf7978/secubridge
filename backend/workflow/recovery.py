"""Audited, operator-confirmed resolution for ambiguous graph operations."""
from __future__ import annotations

import psycopg
from psycopg.rows import dict_row


def resolve_operation(
    database_url: str,
    *,
    project_id: str,
    actor_id: str,
    request_id: str,
    resolution: str,
    operator_id: str,
    reason: str,
    confirmed: bool,
) -> dict:
    resolution = resolution.upper()
    if resolution not in ('RETRY', 'ABANDON'):
        raise ValueError('RESOLUTION_INVALID')
    if not confirmed:
        raise ValueError('OPERATOR_CONFIRMATION_REQUIRED')
    if not operator_id or len(operator_id) > 128:
        raise ValueError('OPERATOR_ID_INVALID')
    if not reason or not reason.strip() or len(reason.strip()) > 1000:
        raise ValueError('RECOVERY_REASON_INVALID')
    status_after = 'FAILED_RETRYABLE' if resolution == 'RETRY' else 'ABANDONED'
    with psycopg.connect(database_url, row_factory=dict_row, connect_timeout=8) as conn:
        conn.execute('SET LOCAL search_path TO g1_workflow, pg_catalog')
        locked = conn.execute(
            "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0)) AS locked",
            ('g1-graph:' + project_id,),
        ).fetchone()['locked']
        if not locked:
            raise ValueError('GRAPH_OPERATION_IN_PROGRESS')
        operation = conn.execute(
            'SELECT status FROM wf_graph_operations WHERE project_id=%s AND actor_id=%s AND request_id=%s FOR UPDATE',
            (project_id, actor_id, request_id),
        ).fetchone()
        if not operation or operation['status'] != 'RECOVERY_REQUIRED':
            raise ValueError('RECOVERY_OPERATION_NOT_FOUND')
        conn.execute(
            "UPDATE wf_graph_operations SET status=%s,graph_call_started_at=CASE WHEN %s='RETRY' THEN NULL ELSE graph_call_started_at END, "
            'recovery_resolved_at=now(),recovery_resolved_by=%s,recovery_resolution=%s,recovery_reason=%s '
            'WHERE project_id=%s AND actor_id=%s AND request_id=%s AND status=\'RECOVERY_REQUIRED\'',
            (status_after, resolution, operator_id, resolution, reason.strip(), project_id, actor_id, request_id),
        )
        conn.execute(
            'INSERT INTO wf_graph_operation_recovery_events '
            '(project_id,actor_id,request_id,status_before,status_after,resolution,operator_id,reason) '
            "VALUES (%s,%s,%s,'RECOVERY_REQUIRED',%s,%s,%s,%s)",
            (project_id, actor_id, request_id, status_after, resolution, operator_id, reason.strip()),
        )
    return {'project_id': project_id, 'actor_id': actor_id, 'request_id': request_id,
            'status_before': 'RECOVERY_REQUIRED', 'status_after': status_after, 'resolution': resolution}
