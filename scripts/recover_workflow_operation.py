"""Resolve one ambiguous workflow operation after an operator verifies its outcome."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-id', required=True)
    parser.add_argument('--actor-id', required=True)
    parser.add_argument('--request-id', required=True)
    parser.add_argument('--resolution', required=True, choices=('retry', 'abandon'))
    parser.add_argument('--operator-id', required=True)
    parser.add_argument('--reason', required=True)
    parser.add_argument('--confirm-outcome-reviewed', action='store_true')
    parser.add_argument('--apply', action='store_true', help='perform the audited database update')
    parser.add_argument('--allow-remote', action='store_true', help='allow --apply against a non-local database')
    args = parser.parse_args(argv)

    load_dotenv(ROOT / '.env', override=False)
    database_url = os.getenv('DATABASE_URL', '').strip()
    if not database_url:
        parser.error('DATABASE_URL is not configured')
    target = urlsplit(database_url)
    local = target.hostname in ('127.0.0.1', 'localhost', '::1')
    if args.apply and not local and not args.allow_remote:
        parser.error('remote writes require --allow-remote')
    if args.apply and not args.confirm_outcome_reviewed:
        parser.error('review the graph checkpoint and approval history, then pass --confirm-outcome-reviewed')

    if not args.apply:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(database_url, row_factory=dict_row, connect_timeout=8) as conn:
            conn.execute('SET LOCAL search_path TO g1_workflow, pg_catalog')
            operation = conn.execute(
                'SELECT project_id,actor_id,request_id,action,execution_id,status,graph_call_started_at,last_failure_code '
                'FROM wf_graph_operations WHERE project_id=%s AND actor_id=%s AND request_id=%s',
                (args.project_id, args.actor_id, args.request_id),
            ).fetchone()
        if not operation:
            parser.error('operation was not found')
        print(json.dumps({'dry_run': True, 'operation': operation, 'resolution': args.resolution.upper()}, default=str))
        return 0

    from backend.workflow.recovery import resolve_operation

    result = resolve_operation(
        database_url,
        project_id=args.project_id,
        actor_id=args.actor_id,
        request_id=args.request_id,
        resolution=args.resolution,
        operator_id=args.operator_id,
        reason=args.reason,
        confirmed=args.confirm_outcome_reviewed,
    )
    print(json.dumps({'dry_run': False, 'result': result}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
