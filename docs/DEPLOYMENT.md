# D0 FastAPI 공개 배포

> 팀 Cloud Run 배포 이력입니다. 개인 공개 포트폴리오의 실행 절차는 [포트폴리오 실행 가이드](PORTFOLIO_RUNBOOK.md)에 있습니다.

## 팀 운영 배포 (확인: 2026-11-17 01:17 KST)

| 항목 | 확인 결과 |
|---|---|
| Cloud Run 서비스 주소 | [운영 서비스](https://proj3-d-npjhzxlslq-du.a.run.app) |
| 트래픽 100% 리비전 | `proj3-d-main-bb0d821-11170056` (태그 `main-bb0d821`, 2026-11-17 00:57 KST 생성, 00:58 KST 전환) |
| 기준 코드 | `main` `bb0d821` (`868272c` 이후 #409·#410 G4 재읽기·근거 범위 수정, #416 로그인 허용 원점 여러 개) |
| 이미지 | `asia-northeast3-docker.pkg.dev/proj3-d/cloud-run-source-deploy/proj3-d@sha256:8474b8b9fece1786f4fd868c1594820b1095e111bf5fba923026a0515c1c258a` |
| 모델 설정 | `OPENROUTER_CHAT_MODEL`·`STANDARD`·`DEEP_AGENT` = `openai/gpt-4.1-mini` (00100-wej와 같음) |
| 검색 구성 | `hybrid_retrieve()`: BM25 + voyage-4 dense(RRF) → Cohere `rerank-4-pro` 상위 5 → `rerank-5-fast`로 5개 순서만 재정렬 (0e074f9와 같음) |
| 로그인 허용 원점 | `PASSWORD_AUTH_ORIGIN`에 숫자 주소와 `proj3-d-npjhzxlslq-du.a.run.app` 두 주소 |
| 공개 경로 (01:17 KST) | `/health` 200, `/scaffold/status` 200, 비로그인 `/demo` 303, 비인증 `/api/workflow/projects` 401 |
| 롤백 대상 | `proj3-d-00100-wej` (main `868272c`, 트래픽 0%, 태그 `d10-restart`) |
| 트래픽 0% 태그 리비전 | `rag-smoke`(00091-ziz), `d10-restart`(00100-wej), `main-d9a2f9e`, `q033-1116123113`. 운영 포함 5개라 업무 저장소 503(풀러 연결 한도) 위험 구간이다(아래 이전 절 참고) |
| 미확인 | 이 리비전에서 로그인 후 실제 질문·초안·승인 흐름 |

## 이전 운영 배포 (확인: 2026-11-17 00:44 KST)

| 항목 | 확인 결과 |
|---|---|
| Cloud Run 서비스 주소 | [운영 서비스](https://proj3-d-npjhzxlslq-du.a.run.app) |
| 트래픽 100% 리비전 | `proj3-d-00100-wej` (태그 `d10-restart`, 2026-11-16 23:44 KST 생성) |
| 기준 코드 | `main` `868272c` (#396~#404 포함, `gpt-4.1-mini` 전환) |
| 이미지 | `asia-northeast3-docker.pkg.dev/proj3-d/cloud-run-source-deploy/proj3-d@sha256:e7ab72ddb8d52072807368efa1cfac6aad2d6ed2e9cd924c42d4ecbff1352a4b` |
| 모델 설정 | `OPENROUTER_CHAT_MODEL`·`STANDARD`·`DEEP_AGENT` = `openai/gpt-4.1-mini`, `OPENROUTER_API_KEY2`는 Secret `proj3-openrouter-api-key2` 참조 |
| 검색 구성 | `hybrid_retrieve()`: BM25 + voyage-4 dense(RRF) → Cohere `rerank-4-pro` 상위 5 → `rerank-5-fast`로 5개 순서만 재정렬 (0e074f9와 같음) |
| 배포 경위 | `python scripts/deploy_cloud_run.py --live --execute`로 `00073-j8j` 생성 → 상속된 시험 설정(`PASSWORD_AUTH_ORIGIN` 등) 정리한 `00098-wab` → D10 재시작 시험용으로 같은 이미지에 표식 변수 `D10_RESTART_MARK=20261116`만 추가한 `00100-wej`로 23:45 KST 100% 전환. 자세한 순서는 [D7~D10 재확인 기록](../evals/results/d7_d10_recheck_20261116/README.md) 1·4절 |
| 공개 경로 (00:44 KST) | `/health` 200, `/scaffold/status` 200, 비로그인 `/demo` 303(`/login`), 비인증 `/api/workflow/projects` 401 |
| 롤백 대상 | `proj3-d-00098-wab` (같은 이미지) → 그 전 `proj3-d-q033-1116123113` (팀원 배포, 채팅 모델 `google/gemini-3.1-flash-lite`) |
| 트래픽 0% 태그 리비전 | `rag-smoke`(00091-ziz), `q033-1116123113`, `main-d9a2f9e`(`proj3-d-main-d9a2f9e-11170039`, 2026-11-17 00:41 KST 생성). 태그 리비전은 최소 인스턴스를 유지해 Supabase 풀러 연결 한도(15)를 쓴다. 11/16 23:46 KST의 503 `WORKFLOW_STORE_UNAVAILABLE`은 태그 리비전 누적이 원인으로 추정되며(DB 직접 조회 안 함) 태그 3개 제거 뒤 회복됐다 |
| 이후 | 00:58 KST `proj3-d-main-bb0d821-11170056`으로 전환(위 현재 절) |

## 이전 운영 배포 (확인: 2026-11-16 09:20 KST)

| 항목 | 확인 결과 |
|---|---|
| Cloud Run 서비스 주소 | [운영 서비스](https://proj3-d-npjhzxlslq-du.a.run.app) (같은 서비스의 `https://proj3-d-179014930688.asia-northeast3.run.app`도 응답) |
| 트래픽 100% 리비전 | `proj3-d-main-0e074f9-11160918` (태그 `main-0e074f9`, 2026-11-16 09:20 KST 생성) |
| 기준 코드 | `main` `0e074f9` (PR [#389](https://github.com/aihuman-7th/proj3-d/pull/389) 병합, 2단계 재정렬) |
| 이미지 | `asia-northeast3-docker.pkg.dev/proj3-d/cloud-run-source-deploy/proj3-d@sha256:822d95cfb111a69151f3bb393c82817558200a288227dd25b6fd8b5bba31d48e` |
| 검색 구성 | `hybrid_retrieve()`: BM25 + voyage-4 dense(RRF) → Cohere `rerank-4-pro` 상위 5 → `rerank-5-fast`로 5개 순서만 재정렬 |
| 배포 방법 | `0e074f9`를 checkout한 작업트리에서 `gcloud run deploy proj3-d --project proj3-d --region asia-northeast3 --source . --no-traffic --tag main-0e074f9 --revision-suffix main-0e074f9-11160918`, 태그 주소 점검 뒤 `gcloud run services update-traffic proj3-d --to-revisions proj3-d-main-0e074f9-11160918=100` |
| 공개 경로 | 두 주소 모두 `/health`, `/scaffold/status` HTTP 200, 비로그인 `/demo`는 `/login`으로 303, 비인증 `/api/workflow/projects` 401. 새 리비전 ERROR 로그 0건(전환 직후 조회) |
| 롤백 대상 | 직전 운영 `proj3-d-00058-zhd` (이미지 `sha256:f053f102…`, 트래픽 0%) |
| 미확인 | 평가 계정으로 로그인한 실제 질의에서 2단계 재정렬 동작과 응답 시간. 병합 코드의 실제 모드 검색 1회는 로컬에서 확인했다([재확인 기록](../evals/results/d10_recheck_20261116/README.md)). |

## 이전 운영 배포 (확인: 2026-11-13 KST)

| 항목 | 확인 결과 |
|---|---|
| Cloud Run 서비스 주소 | [운영 서비스](https://proj3-d-npjhzxlslq-du.a.run.app) |
| 트래픽 100% 리비전 | `proj3-d-00058-zhd` |
| 이미지 | `asia-northeast3-docker.pkg.dev/proj3-d/cloud-run-source-deploy/proj3-d@sha256:f053f10220fe1c448f990cd3eb8a44da083713a52f2697c8d080b73072f64bfc` |
| 공개 경로 | `/login`, `/health`, `/docs`, `/scaffold/status` HTTP 200. 비로그인 `/demo`는 같은 호스트의 `/login`으로 HTTP 303 응답. |

서비스 주소와 트래픽은 `gcloud run services describe proj3-d --project proj3-d --region asia-northeast3`로, 이미지 digest는 `gcloud run revisions describe proj3-d-00058-zhd --project proj3-d --region asia-northeast3`로 확인했습니다.

## 이전 운영 배포 (확인: 2026-11-12 KST)

| 항목 | 값 |
|---|---|
| 평가 주소 | `https://proj3-d-179014930688.asia-northeast3.run.app` (같은 서비스의 `proj3-d-npjhzxlslq-du.a.run.app`도 응답) |
| 트래픽 100% 리비전 | `proj3-d-main-c2ec9dc-11121017` (태그 `main-c2ec9dc`, 2026-11-12 10:18 KST 생성) |
| 이미지 | `asia-northeast3-docker.pkg.dev/proj3-d/cloud-run-source-deploy/proj3-d@sha256:a1cf6829…` |
| 기준 코드 | `main` `c2ec9dc`. 이후 `main` `5d0902c`까지의 차이는 #346~#348의 `docs/`·`evals/` 자료뿐이라 운영 서비스 코드와 `main` 서비스 코드가 같다. |
| 검색 구성 | `hybrid_retrieve()`: BM25 + voyage-4 dense(RRF) + Cohere `rerank-4-pro`. 이미지 안 `data/emb_api/voyageai__voyage-4.npy` SHA-256 `29f97745…`가 `main`과 같다(`docker run`으로 확인). |
| 상태 API | `/health` `{"status":"ok"}`, `/scaffold/status`: `retriever: wired`, `db_checkpointer: connected`, `approval_store: connected`, `multi_agent: enabled`, `langfuse: configured` |
| 롤백 대상 | 직전 운영 `proj3-d-main-70f8e8b-11120928` (태그 `main-70f8e8b`, 트래픽 0%) |

확인 방법: `gcloud run services describe proj3-d --project proj3-d --region asia-northeast3`, 이미지 안 파일은 `docker run --rm --entrypoint sh <이미지> -c 'sha256sum /app/data/emb_api/*.npy'`.
미확인: 로그인한 평가 계정으로 실제 질의했을 때 `retrieval_method`가 `hybrid_rerank`로 기록되는지(인증 필요). 첫 배포 시도는 Supabase 풀러 session mode 연결 한도(`EMAXCONNSESSION`)로 실패했고, 최소 인스턴스 1인 예전 태그 2개를 정리한 뒤 성공했다. 풀 크기 축소 등 근본 대책은 아직 적용하지 않았다.

아래 절들은 이전 확인 시점의 기록이다.

## Vercel·GCP·Supabase 연결 (마지막 외부 확인: 2026-11-10)

> 2026-11-12부터 평가·시연 주소는 Cloud Run `/demo`다. Vercel `secubridge-frontend.vercel.app`은 삭제된 `vercel-preview` 태그를 가리켜 `/login`·`/api`가 404이므로 쓰지 않는다. 아래는 이력으로만 남긴다.

> 이 절은 2026-11-10에 확인한 배포 스냅샷이다. 저장소 `main`은 2026-11-11 `575e4cc`까지 진행됐지만, 이 문서 동기화에서는 Vercel·GCP·Supabase를 다시 조회하지 않았다. 따라서 `READY`, traffic 비율, revision, migration 상태는 아래 확인 시점에 귀속하며, 최신 `main`이 현재 배포됐다는 뜻이 아니다. Vercel production 산출물의 기록된 소스 커밋 `41753e7`은 배포 이력으로 보존한다.

| 구간 | 주소/상태 | 설명 |
|---|---|---|
| 사용자 Vercel 프로젝트 | `https://secubridge-frontend.vercel.app` | `secubridge-frontend`, project `prj_LwpkDQ67YAtEjncyr3wO628WFCUB`, production deployment `dpl_47pV8NPQKzL4mEhCNfEVgtTj52hk` (READY; main `41753e7` 기준 정적 산출물 수동 배포) |
| GCP 운영 | `https://proj3-d-npjhzxlslq-du.a.run.app` | Cloud Run revision `proj3-d-00037-guf`, 트래픽 100% |
| 기존 로그인 후보 | `https://password-login---proj3-d-npjhzxlslq-du.a.run.app` | revision `proj3-d-00042-nob`; 로그인 전용이라 workflow 대상이 아님 |
| Vercel 연결 GCP 후보 | `https://vercel-preview---proj3-d-npjhzxlslq-du.a.run.app` | revision `proj3-d-00045-qov`, tag 전용, production traffic 0%; API 라우트 수정 PR [#274](https://github.com/aihuman-7th/proj3-d/pull/274)의 `74ddd90` 포함 |
| Supabase | project ref `glvfmaiferdqcyjbslfm` | GCP Secret Manager `proj3-d-database-url`의 기존 `DATABASE_URL` 사용; `005_member_activity.sql` 적용 완료 |

- 사용자 Vercel 프로젝트의 기본 `production` alias를 사용한다. 이 프로젝트의 alias는 기존 팀원 Vercel 프로젝트와 별개다. Vercel `GCP_API_ORIGIN`의 Production/Preview 값은 GCP 운영 주소가 아니라 revision 45 tag 주소다.
- Vercel 정적 산출물은 GitHub `main` `41753e7`에서 만들었으며 PR [#280](https://github.com/aihuman-7th/proj3-d/pull/280)의 검증된 브라우저 Origin 전달 수정을 포함한다. Production deployment `dpl_47pV8NPQKzL4mEhCNfEVgtTj52hk`는 READY이고, 사용자가 배포 후 로그아웃 동작을 확인했다. GCP 후보 revision 45에는 PR [#274](https://github.com/aihuman-7th/proj3-d/pull/274)에서 main에 병합된 비밀번호 API 라우트 등록 수정이 포함된다. Cloud Run production은 revision 37이 100% traffic을 유지한다.
- 기존 Supabase 프로젝트에 `005_member_activity.sql`을 적용했다. `public.sb_member_activity` 테이블과 인덱스를 추가하고 RLS를 켰으며 `anon`·`authenticated` 역할의 직접 권한은 부여하지 않았다. GCP 후보는 기존 `proj3-d-database-url` Secret을 사용한다. 평가 계정으로 인증된 데이터 읽기·쓰기는 아직 검증하지 않았다.
- Vercel 브라우저 코드에는 Supabase URL/비밀번호/service-role key를 넣지 않는다. 데이터 흐름은 `Vercel → GCP revision 45 tag → 기존 Secret Manager DATABASE_URL → Supabase`다.
- `/api/:path*`는 Vercel rewrite로 `/api/proxy.js` Function에 전달하고, 캡처 경로를 `__sb_path` 쿼리로 보존한다. Function은 검증한 password/workflow 경로만 GCP 후보로 전달한다. 변경 요청에서 브라우저 Origin과 요청 host를 확인하고 host-only session cookie, workflow marker, JSON 본문만 전달한다. 검증된 브라우저 Origin을 GCP에 전달하므로 GCP `PASSWORD_AUTH_ORIGIN`은 `https://secubridge-frontend.vercel.app`과 일치해야 한다.
- `/login`, `/signup`, `/account`, `/approval`, `/password-assets/*`, `/demo/assets/*`는 GCP 후보로 rewrite한다. `/demo` HTML과 workflow marker가 있는 `workflow-client.mjs`는 Vercel에서 제공한다.
- API Function은 서울 `icn1`, 최대 300초다. G4 workflow 요청은 Vercel 외부 rewrite 120초 상한을 피하도록 Function을 사용한다. [Vercel 외부 proxy 제한](https://vercel.com/docs/limits), [Function duration 설정](https://vercel.com/docs/functions/configuring-functions/duration).
- Vercel 계정은 Hobby이고 소스 저장소는 GitHub 조직 저장소이므로, 자동 Git 연결 대신 Vercel API로 파일을 수동 배포한다. 최신 Vercel 제한은 [Git 저장소 연결 규칙](https://vercel.com/docs/limits)을 확인한다.

### 연결 확인 결과

2026-11-10 외부 비로그인 요청 확인: Vercel `/login`, `/signup`, `/demo`, `/demo/assets/workflow-client.mjs`, `/demo/assets/member-activity.mjs?v=4`, `/demo/assets/password-dashboard.css?v=8`가 200이다. `/api/password/me`는 200 및 `{authenticated:false}`이며 `/api/password/admin/activity`, `/api/password/profile`, `/api/workflow/projects`는 401 `AUTHENTICATION_REQUIRED`다. GCP 후보 `/health`, `/login`, `/signup`, `/demo/assets/member-activity.mjs?v=4`는 200이고, 인증이 필요한 `/api/password/admin/activity`는 401이다. Vercel production은 30분 오류 로그가 없었고 구성된 drain은 없다. 계정 로그인, Supabase의 인증된 읽기·쓰기, 프로젝트·기억 격리, 승인·재개와 workflow mutation은 아직 수행하지 않았다.

### 남은 연결 확인

1. 평가 계정 2개로 로그인해 실제 Supabase 프로젝트 조회·생성, 프로젝트 및 기억 격리, workflow 승인·재개를 확인한다. 현재 배포는 기존 Supabase 프로젝트를 사용하므로 기록을 생성하는 검증은 평가용 계정과 데이터 범위를 확인한 뒤 진행한다.
2. 별도 환경의 재검사, 제출 준비 검사, 결과서 생성 기록을 확인한다.
3. 평가 접근에 이 Vercel URL을 사용할지 확정하고, 3분 이내 정상·실패 경로 시연을 녹화한다.

## 범위와 확인 상태
- 프로젝트·서비스: `proj3-d`, 리전: 서울 `asia-northeast3`.
- D0에 사용자 콘솔에서 공개 서비스와 발급 URL을 확인했다.
- 주소: https://proj3-d-179014930688.asia-northeast3.run.app/
- D0 확인 범위는 안내 화면과 기본 API였다. 11/10의 공개 상태 API와 운영 연결 확인 범위는 [운영 검증 기록](G4_OPERATIONS_20261110.md#cloud-run-운영-상태-확인)에 있다.

## 로컬 확인
프로젝트 루트에서 실행한다.
```powershell
docker compose up --build
```
`http://localhost:8000/`에서 안내 화면, `/health`에서 `status=ok`를 확인한다.
다른 컴퓨터에서도 10분 이내 한 줄 기동이 되는지는 별도 재현 시험 대상이다.

## 배포 미리보기
```powershell
python .\scripts\deploy_cloud_run.py
```
기본 실행은 명령을 출력할 뿐 로그인·업로드·배포를 실행하지 않는다.
기본 사양은 사용자가 선택한 최소 1·최대 3, 인스턴스당 CPU 2·메모리 2GiB다.
명시한 사양은 실제 배포 시 대상 서비스에 적용되므로 기존 서비스의 설정을 먼저 확인한다.
최소 1은 대기 비용이 발생하며 최대 3은 청구 금액 상한이 아니다.
별도 CPU 상시 할당 옵션은 지정하지 않는다. 기존 서비스의 결제 방식은 콘솔에서 확인한다.

## 실제 배포
프로젝트·결제 계정·공개 범위를 확인한 사용자가 실행한다.
```powershell
gcloud.cmd auth login
python .\scripts\deploy_cloud_run.py --execute
```
- `--project`, `--service`, `--region`으로 대상을 바꿀 수 있다.
- API 활성화·저장소 생성 질문은 내용을 확인하고 진행한다.
- 빌드 계정 권한 오류는 공식 가이드의 Cloud Run Builder 역할을 확인한다. Owner를 일괄 부여하지 않는다.
- `.gcloudignore`와 업로드 목록 검사로 코드·필수 파일만 포함한다. 비밀값 하드코딩 검토는 별도로 필요하다.
- `.env`, Git, 가상환경, 평가셋·시험 기록, 업로드, 원문·이미지·캐시는 제외한다.
- Cloud Run에는 API만 배포하며 compose의 로컬 Postgres는 포함하지 않는다.
- 인증 없는 공개 접근은 준비용 API에 한정한다. 실제 민감 자료를 받는 업무 API에는 인증이 필요하다.

## DB 연결 한도와 시험용 태그 리비전
- 운영 DB 연결은 Supabase Supavisor 세션 모드(포트 5432)이며, 계정·DB당 동시 연결이 15개로 제한된다(NANO, 대시보드 Database Settings).
- 배포 스크립트의 `--min-instances 1`은 리비전 설정이라, 태그만 붙인 시험 리비전도 인스턴스 1개를 항상 켜 두고 DB 연결을 잡는다. 시험용 태그 리비전은 `--min-instances 0`으로 만들고 끝나면 태그를 지운다.
- 11/17 21:56~22:40에는 상시 인스턴스 여러 개가 연결을 나눠 잡아, 새 운영 인스턴스가 시작할 때 `EMAXCONNSESSION`으로 업무 런타임을 열지 못했다. 초안 생성은 503 `WORKFLOW_STORE_UNAVAILABLE`로 실패했다. 지금은 시작 때 연결에 실패하면 백그라운드에서 다시 시도한다(`backend/main.py`).
- 배포 뒤 `/scaffold/status`의 `stage`가 `WORKFLOW_CONFIGURED`이고 `db_checkpointer`가 `connected`인지 확인한다.

## 배포 후 확인
- 실제 발급 URL의 `/`, `/health`, `/docs`, `/scaffold/status` 확인.
- 다른 기기·네트워크에서도 접속하고 URL·시각·코드 버전을 증거로 남긴다.
- 안내 화면 공개와 최종 G1의 평가용 로그인·핵심 시나리오 충족은 구분한다.
- Cloud Run 외에 빌드·이미지 저장·네트워크와 같은 결제 계정의 다른 프로젝트 비용도 확인한다.
- 발표 이후 유지·종료 여부는 팀이 결정한다. 자동 종료·삭제는 등록하지 않는다.

## 공식 참고
- https://docs.cloud.google.com/run/docs/deploying-source-code
- https://docs.cloud.google.com/run/docs/configuring/services/build-service-account
- https://docs.cloud.google.com/run/docs/configuring/min-instances
- https://cloud.google.com/run/pricing

## 공식 청크 검색 연결
공식 `data/chunks.jsonl`만 이미지에 추가하며 원문·평가셋·업로드는 제외한다.
서비스 그래프는 `hybrid_retrieve()`를 쓰고, `retrieve`(BM25 단독)는 같은 BM25 계산을 공유한다. 공식 필드는 두 경로 모두 보존한다.
2026-11-12부터 voyage-4 벡터 파일(`data/emb_api/`)도 이미지에 들어가며 Dockerfile이 `DENSE_VECTOR_DIR=/app/data/emb_api`를 지정한다.
