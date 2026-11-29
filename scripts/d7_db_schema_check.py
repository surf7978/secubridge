"""D7 진단용: 운영 DB의 g1_workflow 스키마에 필요한 테이블이 있는지 읽기 전용으로 확인한다.

접속 문자열은 GCP Secret Manager(proj3-d-database-url)에서 읽고 출력하지 않는다.
테이블·컬럼 이름과 Supabase 마이그레이션 버전만 출력한다. 데이터 행은 읽지 않는다.

실행: python scripts/d7_db_schema_check.py   (psycopg 필요: pip install "psycopg[binary]")
"""
import subprocess

import psycopg

EXPECTED = {
    "20261105015900": ["wf_projects", "wf_versions", "wf_artifacts", "wf_requests"],
    "20261105020005": ["wf_google_links"],
    "20261105020836": ["wf_graph_operations", "wf_bridge_tokens"],
}


def main():
    url = subprocess.run(["gcloud", "secrets", "versions", "access", "latest", "--secret", "proj3-d-database-url",
                          "--project", "proj3-d"], capture_output=True, text=True).stdout.strip()
    if not url:
        raise SystemExit("Secret 조회 실패(gcloud 로그인·권한 확인). 접속은 하지 않았습니다.")
    with psycopg.connect(url, connect_timeout=10) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        tables = {r[0] for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='g1_workflow'").fetchall()}
        cols = [r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='g1_workflow' "
            "AND table_name='wf_graph_operations' ORDER BY ordinal_position").fetchall()]
        try:
            versions = sorted(r[0] for r in conn.execute(
                "SELECT version FROM supabase_migrations.schema_migrations").fetchall() if r[0].startswith("2026110"))
        except psycopg.Error:
            versions = None
    print("g1_workflow 테이블:", sorted(tables))
    for version, names in EXPECTED.items():
        missing = [n for n in names if n not in tables]
        print(f"{version}: {'있음' if not missing else '없음 → ' + ', '.join(missing)}")
    print("wf_graph_operations 컬럼:", cols or "(테이블 없음)")
    print("기록된 Supabase 마이그레이션(11/0x):", versions if versions is not None else "(기록 테이블 없음)")


if __name__ == "__main__":
    main()
