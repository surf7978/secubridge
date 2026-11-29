"""운영 DB에 빠진 Supabase 마이그레이션 20261106010000_g1_graph_operation_recovery.sql을 적용한다.

기본은 점검만 한다(쓰기 없음): 컬럼이 이미 있는지, 상태가 STARTED인 행이 몇 개인지 출력.
--apply를 주면 파일 전체를 한 트랜잭션으로 실행하고, 실패하면 전부 되돌린다.
주의: 이 마이그레이션은 STARTED 행을 RECOVERY_REQUIRED로 바꾼다(점검 단계에서 개수 확인).

접속 문자열은 GCP Secret Manager(proj3-d-database-url)에서 읽고 출력하지 않는다.
실행: python scripts/d7_apply_recovery_migration.py [--apply]
"""
import argparse
import subprocess
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = "supabase/migrations/20261106010000_g1_graph_operation_recovery.sql"


def migration_sql():
    # 로컬 작업 트리가 오래되어도 머지된 origin/main의 파일을 쓴다.
    result = subprocess.run(["git", "-C", str(ROOT), "show", "origin/main:" + MIGRATION],
                            capture_output=True, text=True, encoding="utf-8")
    if result.returncode or "graph_call_started_at" not in result.stdout:
        raise SystemExit("origin/main에서 마이그레이션 파일을 읽지 못했습니다(git fetch 확인).")
    return result.stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    sql = migration_sql()
    url = subprocess.run(["gcloud", "secrets", "versions", "access", "latest", "--secret", "proj3-d-database-url",
                          "--project", "proj3-d"], capture_output=True, text=True).stdout.strip()
    if not url:
        raise SystemExit("Secret 조회 실패. 접속하지 않았습니다.")
    with psycopg.connect(url, connect_timeout=10) as conn:
        has_column = conn.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema='g1_workflow' "
            "AND table_name='wf_graph_operations' AND column_name='graph_call_started_at'").fetchone() is not None
        counts = dict(conn.execute(
            "SELECT status, count(*) FROM g1_workflow.wf_graph_operations GROUP BY status").fetchall())
        print("graph_call_started_at 컬럼:", "있음(이미 적용됨)" if has_column else "없음")
        print("wf_graph_operations 상태별 행 수:", counts or "{}")
        if has_column:
            print("이미 적용되어 있어 아무것도 하지 않습니다.")
            return
        if not args.apply:
            print(f"점검만 했습니다. 적용하면 STARTED 행 {counts.get('STARTED', 0)}개가 RECOVERY_REQUIRED로 바뀝니다.")
            return
        with conn.transaction():
            conn.execute(sql)
        after = conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='g1_workflow' "
            "AND table_name='wf_graph_operations' ORDER BY ordinal_position").fetchall()
        print("적용 완료. 컬럼:", [r[0] for r in after])


if __name__ == "__main__":
    main()
