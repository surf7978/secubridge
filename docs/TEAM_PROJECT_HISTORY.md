# SecuBridge 팀 프로젝트 이력

> 2026년 11월 팀 README의 기록입니다. 배포 상태와 평가 수치는 본문에 적힌 확인 시점과 리비전을 기준으로 읽습니다. 현행 공개 체험과 실행 방법은 [포트폴리오 README](../README.md)에서 확인할 수 있습니다.

## AI Human 7기 3차 프로젝트: RAG와 LangGraph 에이전트 서비스

이 저장소는 **3차 프로젝트 조별 공간**입니다. 조원 전원이 write 권한을 갖습니다.
그 산업의 공개 문서를 코퍼스로 삼아, 근거를 붙여 답하고, 필요하면 되묻고 재검색하며, 사람의 승인이 필요한 행동 앞에서 멈추는 에이전트형 RAG 서비스를 만듭니다.

## 4조 SecuBridge(시큐브릿지) · 공공 SI 개발보안 조치 지원

**팀 운영 배포 확인 2026-11-17 01:17 (KST) · Cloud Run 리비전 `proj3-d-main-bb0d821-11170056` (`main` `bb0d821`)**

Cloud Run 서비스 조회(`gcloud run services describe proj3-d`)에서 `proj3-d-main-bb0d821-11170056`이 운영 트래픽 100%를 받는 것을 확인했습니다. 롤백 대상은 직전 운영 `proj3-d-00100-wej`(main `868272c`)입니다. 배포 절차와 이전 이력은 [배포 기록](../docs/DEPLOYMENT.md)에 있습니다.

보안진단 지적사항을 받은 공공 SI 개발자와 검토자가 **공식 기준을 찾고, Java 코드의 조치 방안과 재검사 항목을 검토**하는 서비스입니다. 지적사항과 선택 입력인 코드 조각을 바탕으로 출처가 붙은 초안을 작성합니다. 검증을 통과하면 담당자 승인 단계에서 멈추고, 승인 후 같은 실행을 이어받아 이력을 남깁니다. [프로젝트 주제서](../docs/TOPIC.md)

### 팀 프로젝트 평가·시연 이력

**배포 주소:** [로그인](https://proj3-d-npjhzxlslq-du.a.run.app/login) · [작업 공간](https://proj3-d-npjhzxlslq-du.a.run.app/demo) · [상태 확인](https://proj3-d-npjhzxlslq-du.a.run.app/health) · [API 문서](https://proj3-d-npjhzxlslq-du.a.run.app/docs)

평가와 시연에는 위 Cloud Run 서비스 주소를 사용합니다. 작업 공간은 로그인 후 열립니다.

**시연 영상 (G7, 2분 52초, 자막 포함):** [docs/deliverables/secubridge_demo_g7.mp4](../docs/deliverables/secubridge_demo_g7.mp4) · 운영 Cloud Run(리비전 `main-ee8e1c6-std41m`)에서 11/17 녹화. 정상 경로(지적사항 입력 → 근거 검색 → LangGraph 초안 → 수정·재검사 → 제출 준비 검사 → 감사 이력)와 실패 경로 2개(검증기가 인용 불일치로 1차 초안 거절, GCP 팀원이 아닌 계정의 승인 요청 403 거부)를 담았습니다. 대기 구간은 잘라내고 1.2~4배속으로 편집했습니다.

11/16 비로그인 확인에서 `/health`·`/scaffold/status`는 200, `/demo`는 로그인으로 303, 비인증 API는 401이었습니다([재확인 기록](../evals/results/d10_recheck_20261116/README.md)). 11/12 비로그인 확인에서 `/health`는 `{"status":"ok"}`, `/scaffold/status`는 `retriever: wired`, `db_checkpointer: connected`, `multi_agent: enabled`, `langfuse: configured`를 보고했습니다. 11/11에는 전용 로컬 PostgreSQL에서 합성 사용자 기억의 재시작 보존·그래프 주입·저장소 삭제 범위를 확인했지만, 운영 평가 계정의 로그인·프로젝트/기억 격리·승인 흐름과 실제 계정·프로젝트 삭제 연동은 미확인입니다. 운영 데이터를 쓰기 전 [배포 문서](../docs/DEPLOYMENT.md)의 남은 확인 항목을 따르세요.

### 로컬에서 바로 실행

Docker Desktop을 켠 뒤 저장소 루트의 VS Code 터미널에서 실행합니다. 새로 복제한 폴더에서는 `.env`와 모델 API 키 없이 데모 모드가 기본 적용됩니다.

```powershell
docker compose up -d
docker compose ps
```

브라우저에서 [데모 화면](http://localhost:8000/demo)을 엽니다. [상태 확인](http://localhost:8000/health)에서 `{"status":"ok"}`, [API 문서](http://localhost:8000/docs)에서 엔드포인트를 확인할 수 있습니다. [구성 상태](http://localhost:8000/scaffold/status)의 `model`이 `demo_replay`이면 기록된 응답을 재생하는 모드입니다. 사용을 마치면 `docker compose stop`을 실행합니다.

| 실행 환경 | 기동과 저장 방식 |
|---|---|
| 로컬 데모 | Compose가 PostgreSQL의 준비 상태를 확인한 뒤 FastAPI를 띄웁니다. 데모 그래프는 저장된 응답을 재생하고, 실행 중간 상태는 메모리에 둡니다. |
| 운영 구성 | Cloud Run의 FastAPI가 설정된 모델과 PostgreSQL 체크포인터를 사용합니다. 관측을 설정한 실행은 Langfuse에서 추적합니다. [현재 상태 API](https://proj3-d-npjhzxlslq-du.a.run.app/scaffold/status) · [배포 문서](../docs/DEPLOYMENT.md) |

### 요청이 초안과 승인으로 이어지는 과정

아래는 실제 모드의 대표 흐름입니다. 검색 근거가 부족하면 질의를 최대 두 번 다시 쓰고, 초안 검증이 실패하면 **같은 근거로** 답변을 한 번 수정합니다.

```mermaid
flowchart TD
    REQ["보안진단 지적사항 · 질문 · 선택 Java 코드"] --> API["FastAPI · 사용자와 프로젝트 권한 확인"]
    API --> SV["Supervisor · 업무 분류"]
    SV --> SEARCH["하이브리드 검색 · 문서군 필터 → BM25·voyage-4 각 20개 → RRF → Cohere rerank-4-pro로 상위 5개 → rerank-5-fast로 5개 순서 재정렬"]
    SEARCH --> GRADE{"답변 근거가 충분한가?"}
    GRADE -->|부족·한도 이내| REWRITE["질의 재작성"]
    REWRITE --> SEARCH
    GRADE -->|계속 부족| NONE["근거 또는 검증 실패로 종료"]
    GRADE -->|조치 계획·멀티 모드| G4["기준·근거 검토 후 필요 시 조치·재검사 분석"]
    G4 -->|성공| DRAFT["업무별 답변 작성 · 출처 연결"]
    G4 -->|실패| NONE
    GRADE -->|그 밖의 충분한 근거| DRAFT
    DRAFT --> VERIFY{"인용과 주장 검증"}
    VERIFY -->|첫 실패| REVISE["같은 근거로 답변 수정"]
    REVISE --> VERIFY
    VERIFY -->|재실패| NONE
    VERIFY -->|통과| WAIT["사람 승인 대기 · 체크포인트 저장"]
    WAIT -->|승인·재개| DONE["승인 이력 저장"]
    WAIT -->|반려| REJECT["반려 종료"]
```

**에이전트 구성도**: Supervisor와 검색·작성·검증 에이전트, 사람 승인(interrupt)까지의 노드와 엣지입니다. 실선은 항상 가는 길(`add_edge`), 파선은 조건이 맞을 때만 가는 길(`add_conditional_edges`)입니다. 그림의 노드·엣지는 `backend/graph/build.py`를 기준으로 그렸습니다(측정 코드 `8051691` 기준).

![4조 에이전트 흐름: Supervisor와 검색·작성·검증 에이전트, 사람 승인](../docs/images/agent_flow_supervisor.png)

검색은 `backend/rag/hybrid.py`의 `hybrid_retrieve()`입니다. 벡터 파일(`DENSE_VECTOR_DIR`)을 읽지 못하면 BM25 단독(`bm25_only`)으로, 재정렬이 실패하면 RRF 순위(`hybrid_rrf`)로, 2단계 순서 재정렬만 실패하면 1단계 순서(`reorder_failed`)로 축소하고 그 사실을 `retrieval_degraded`와 `retrieval_method`에 남깁니다. 근거 판정이 충분하다고 본 경우 답변 가능한 청크만 작성기에 넘깁니다.

`backend/graph/`는 이 흐름을 실행하고, `data/`는 검색할 청크와 출처를 제공합니다. `evals/`에는 동결 평가셋과 측정 결과가 있습니다. 독립 Deep Agent 설정과 G4 전문가 분기의 전체 계약은 [아키텍처](../docs/ARCHITECTURE.md)에 있습니다.

**구조 선택 이유**: 기준 매핑(`map_standard`)과 조치 계획(`fix_plan`)은 입력과 산출물이 다르므로, Supervisor가 먼저 업무를 분류하고 조치 계획만 기준·근거 검토 → 조치·재검사 역할 노드로 나눠 각 노드가 자기 입력만 보게 했습니다. 기준 매핑은 전문가 분기를 건너뛰어 단일 경로와 같습니다.
동결 v2 단일 대 멀티 재측정(11/11, 조건별 3회, 자동 판정)은 **차이 없음**입니다. fix_plan 9문항 정답 근거 중앙값은 단일 1·멀티 0, 과잉 거절은 6→8이었고, 멀티는 fix_plan에서 호출 약 1.5배·비용 약 1.6배·지연 약 1.8배였습니다.
Supervisor 경로 선택은 27건 중 정상 18, **오분류(조치 경로 누락) 0**, 검색 단계 차단 6, 실행 실패 3이라 오분류 입력 예는 없습니다. 기대 경로는 사람 라벨이 아니라 작업 매핑으로 정했고, 반대 방향 오분류는 이 평가셋으로 잴 수 없습니다.
정답이 낮은 주원인은 멀티가 아니라 공통 경로의 근거 판정 무효(`EVIDENCE_REVIEW_INVALID`)와 수정 단계 정체(`DRAFT_UNCHANGED`)입니다. [재측정 기록](../evals/results/single_multi_v2_20261111/README.md)

### 주요 개발 이력과 최신 main 반영

아래 표는 현재 main(`0e074f9`, 2026-11-16)에 들어 있는 내용입니다. V1/V2/V3 동결 정보와 비공식 결과의 경계는 [평가 리포트](../EVAL_REPORT.md)에 정리했습니다.

| 영역 | 현재 `main`에 포함된 내용 |
|---|---|
| 검색 | 서비스 그래프가 하이브리드 검색기를 호출합니다([#318](https://github.com/aihuman-7th/proj3-d/pull/318)). Cohere `rerank-4-pro` 재정렬은 [#325](https://github.com/aihuman-7th/proj3-d/pull/325)로 `main`에 다시 반영했고, voyage-4 벡터 파일과 Dockerfile `DENSE_VECTOR_DIR`는 [#326](https://github.com/aihuman-7th/proj3-d/pull/326)로 이미지에 들어갑니다. 이 구성(d31)은 동결 v3 묶음 기준 Recall@5 **0.877**·MRR **0.705**, 그래프 인용 **23/25**(스냅샷 `8051691`, 5회, 비공식)를 기록했습니다. 11/16 [#389](https://github.com/aihuman-7th/proj3-d/pull/389)로 상위 5개의 순서만 `rerank-5-fast`로 다시 매기는 2단계 재정렬을 더했습니다. 동결 v3 r2 판정 기준 Recall@5 **0.897**(그대로), MRR **0.735 → 0.903**, 답변 50문항×5회 묶음 인용 중앙 24 유지·과잉 거절 1→0(비공식). [D25 기록](../evals/results/rerank_stage2_d25_20261114/README.md) · [평가 리포트](../EVAL_REPORT.md) |
| 평가셋 | v1, v2(11/05 동결, 50문항: 관련 25·비관련 25), v3(곽호준 판정 기준) 해시가 [동결 기록](../evals/FROZEN.json)과 일치합니다. |
| 답변 검증 | 작성기는 후보 밖 인용 주장만 빼고 진행합니다([#319](https://github.com/aihuman-7th/proj3-d/pull/319)). 검증기는 인용부호 안 문구를 인용 청크 원문과 대조합니다([#328](https://github.com/aihuman-7th/proj3-d/pull/328)). |
| 단일 대 멀티 | 동결 v2 재측정과 Supervisor 선택 이유는 [#333](https://github.com/aihuman-7th/proj3-d/pull/333) 기록에 있습니다. [결과](../evals/results/single_multi_v2_20261111/README.md) |
| 신뢰 경계 | 운영 리비전에서 간접 인젝션 3건과 정상 대조 1건을 실행했고, 정상 대조는 실패로 남겼습니다. 사후 비교에서 이 공격 문구는 방어 없는 단순 RAG에도 통하지 않았고, 더 강한 공격에서는 단순 RAG 5/5 노출 대 서비스 작성기 0/5였습니다(비공식). [운영 실측](../evals/results/deployment_trust_boundary_live_20261111.md) · [방어 전후 비교](../evals/results/trust_boundary_ablation_20261112/README.md) · [PR #357 최신 main 재검증](../evals/results/pr_candidate_c0758fe_20261112/README.md) |
| CI·관측 | CI 검색 점수 게이트와 변이 확인([#329](https://github.com/aihuman-7th/proj3-d/pull/329)), Langfuse 점수 연결과 대시보드 스크린샷 3장([#330](https://github.com/aihuman-7th/proj3-d/pull/330))이 있습니다. 기준 main b025d6a 로컬 확인은 588 passed·31 skipped였습니다. PR #357을 최신 main c0758fe 위에서 검증한 로컬 후보는 604 passed·33 skipped, BM25 게이트 PASS(Recall@5 0.250·MRR 0.197917)입니다. [변이 기록](../evals/results/ci_gate_mutation_20261112/README.md) · [기준 main 원인 조사](../evals/results/main_b025d6a_20261112/README.md) · [PR 후보 검증](../evals/results/pr_candidate_c0758fe_20261112/README.md) · [스크린샷](../docs/images/g6/) |

이전 이력: 하이브리드 코어 [#217](https://github.com/aihuman-7th/proj3-d/pull/217), G4 라우팅 [#224](https://github.com/aihuman-7th/proj3-d/pull/224)·근거 전달 [#234](https://github.com/aihuman-7th/proj3-d/pull/234), 오류 계약 [#230](https://github.com/aihuman-7th/proj3-d/pull/230), 점수 연결 [#240](https://github.com/aihuman-7th/proj3-d/pull/240), 장기기억 수명주기 [#309](https://github.com/aihuman-7th/proj3-d/pull/309).

| 영역 | `c63ba8a` 시점 기록(보존) |
|---|---|
| 에이전트 | G4 입력 라우팅과 근거 전달 변경이 병합됐습니다. `c63ba8a`에서 검증 실패 진단을 같은 근거로 답변을 수정하는 단계에 연결했습니다. [라우팅 PR #224](https://github.com/aihuman-7th/proj3-d/pull/224) · [근거 전달 PR #234](https://github.com/aihuman-7th/proj3-d/pull/234) |
| API·관측 | 공개 FastAPI 오류 응답을 최상위 `code`로 통일했고, 평가 점수의 Langfuse 트레이스 연결과 운영 트레이스 식별자 전달을 추가했습니다. [오류 계약 PR #230](https://github.com/aihuman-7th/proj3-d/pull/230) · [점수 연결 PR #240](https://github.com/aihuman-7th/proj3-d/pull/240) |

### 모델 구성과 팀 저장소의 평가 결과

| 구분 | 저장소에서 확인한 구성과 결과 |
|---|---|
| 실제 실행의 LLM 설정 | 공통 역할은 `OPENROUTER_CHAT_MODEL`을 사용합니다. G4 기준·근거는 `OPENROUTER_STANDARD_MODEL`, 조치·재검사와 독립 Deep 분석은 `OPENROUTER_DEEP_AGENT_MODEL`로 지정할 수 있습니다. 역할별 설정이 비어 있으면 공통 모델을 사용합니다. 실제 배포 스크립트(`scripts/deploy_cloud_run.py --live`)는 공통·조치 역할을 `openai/gpt-oss-120b`, G4 기준·근거(`OPENROUTER_STANDARD_MODEL`)와 근거 채점(`OPENROUTER_EVIDENCE_MODEL`)을 `openai/gpt-4.1-mini`로 지정합니다. Cohere 재정렬은 `OPENROUTER_API_KEY2`, voyage-4 질의 임베딩은 `VOYAGE_API_KEY`로 호출합니다. [설정 예시](../.env.example) |
| D2 임베딩 기준 | 팀 평가 리포트는 `voyageai/voyage-4`를 D2 dense 기준으로 선정하고 `nlpai-lab/KURE-v1`을 비교 기준으로 기록했습니다. v1 관련 15문항에서 Voyage 4는 Recall@10 **0.900**, MRR **0.533**이었습니다. [평가 리포트](../EVAL_REPORT.md) |
| v2 검색 구성 탐색 | `openai/gpt-6-luna`로 근거를 채점하고 다른 역할은 `openai/gpt-4o-mini`를 사용했습니다. 기준 검색과 `cohere/rerank-4-pro`를 포함한 검색 구성은 v2 50문항을 각각 3회 실행했습니다. 관련 25문항의 정답 근거 인용 중앙값은 **17 → 19건**, 과잉 거절은 **0 → 2건**으로 늘어 탐색 기준을 충족하지 못했습니다. [실험 기록](../evals/PREREGISTER_35_retriever_cohere.md) · [원시 결과](../evals/results/retriever_cohere_20261105/) |

### 팀 테스트와 운영 확인

| 구분 | 확인한 결과 |
|---|---|
| GitHub Actions 기록 (11/10 `c63ba8a`) | 해당 커밋의 **CI와 Secret Scan 모두 실행 시작 전 중단**됐습니다. GitHub가 결제 또는 지출 한도 관련 사유를 표시해 `pytest`와 `gitleaks` 단계의 실행 결과는 없습니다. [CI 실행](https://github.com/aihuman-7th/proj3-d/actions/runs/42730065670) · [Secret Scan 실행](https://github.com/aihuman-7th/proj3-d/actions/runs/42730066018). 11/9 16:40 이후 Actions 무료 한도가 소진돼 자동 검사가 멈췄으므로, 그 뒤 커밋은 아래 로컬 pytest 기록으로 대신합니다. |
| 로컬 CI 단계 실행 (11/17, `b314fcb`) | `ci.yml` 두 job을 같은 명령으로 로컬 실행. 검색 점수 게이트 PASS, 서비스 경로 게이트 3 통과, 서비스 경로 점수 게이트(v3 r2 0.897/0.903) PASS, 전체 **686 통과, 37 건너뜀, 실패 0**, pgvector 컨테이너 재개 시험 1 통과. Python 3.11(CI는 3.12). [실행 기록](../evals/results/ci_local_run_20261117/README.md) |
| 로컬 pytest (11/16, `0e074f9`) | 새 venv(`backend/requirements-dev.txt`)에서 **619 통과, 37 건너뜀, 실패 0**. 키 없는 새 clone 기동은 첫 `/health` 200까지 **57.3초**. [재확인 기록](../evals/results/d10_recheck_20261116/README.md) |
| 로컬 pytest (11/12, `5d0902c` + 시험 수정) | **581 통과, 32 건너뜀, 실패 0**. `main` 그대로는 1 실패(`test_verifier_output_contract`, 답변 근거 계약 이후 낡은 시험 입력)였고, 시험 입력만 고쳤습니다. [실행 기록](../evals/results/pytest_local_20261112/README.md) |
| 앞선 팀 `main`의 GitHub Actions | 조회한 실행 중 `6de7816`의 **CI·Secret Scan은 11/09에 성공**했습니다. [CI 실행](https://github.com/aihuman-7th/proj3-d/actions/runs/42539827175) · [Secret Scan 실행](https://github.com/aihuman-7th/proj3-d/actions/runs/42539827236) |
| 팀 저장소에 남은 테스트 | 11/02 키 없는 새 복제본 기동 기록은 **62.773초**입니다. 11/03 G4 기록의 PR 후보(`6a6c027` 기반)는 합성 어댑터 전체 시험 **277건 통과·1건 건너뜀**, G4 하위 에이전트 관련 **15건 통과**를 기록했습니다. [기동 기록](../docs/G2_SMOKE_20261102.md) · [G4 검증 기록](../docs/G4_MULTI_AGENT_VALIDATION_20261103.md) |
| Langfuse와 운영 | 동결 v2 평가 점수의 트레이스 연결, 사용자·세션 필드, 단계별 지연을 [G6 기록](../docs/G6_LANGFUSE_SMOKE_20261109.md)과 대시보드 스크린샷 3장([`docs/images/g6/`](../docs/images/g6/), [#330](https://github.com/aihuman-7th/proj3-d/pull/330))으로 남겼습니다. CI 검색 점수 게이트는 BM25 변수를 바꾸면 FAIL(exit 1)이 나는 것을 [변이 기록](../evals/results/ci_gate_mutation_20261112/README.md)으로 확인했습니다. 11/12 Cloud Run 상태 API는 DB 체크포인터·승인 저장소 연결과 Langfuse 설정을 보고했습니다. |

## 팀 정보 (킥오프에서 조장이 작성)

| 항목 | 내용 |
|---|---|
| 프로젝트 | proj3 |
| 조 | 4조 SecuBridge(시큐브릿지) |
| 주제와 산업 | 공공 SI 개발보안: 보안진단 지적사항에 공식 기준 근거와 Java 조치·재검사 초안을 붙이고 담당자 승인을 받는 에이전트 |
| 배포 주소 | [로그인](https://proj3-d-npjhzxlslq-du.a.run.app/login) · [작업 공간](https://proj3-d-npjhzxlslq-du.a.run.app/demo) |
| GCP 백엔드 | [상태 API](https://proj3-d-npjhzxlslq-du.a.run.app/scaffold/status) · [API 문서](https://proj3-d-npjhzxlslq-du.a.run.app/docs) (화면과 같은 주소) |
| 이전 Vercel 경로 | 이전 진입 경로(Vercel → GCP 후보 revision 45 tag, 11/10 확인 기록). 현재 평가 진입 경로가 아닙니다. |

## 조원 소개: 첫 과제

**조원 각자가 자기 행을 브랜치 → PR → 리뷰 → merge로 직접 추가하세요.** (전원 필수)
이 첫 PR이 협업 흐름 연습입니다. 같은 표를 여러 명이 수정하면 충돌이 날 수 있는데, 그것까지가 연습입니다(아래 "충돌이 났을 때" 참고).

| 이름 | GitHub | 역할 | 맡는 축 | 한마디 |
|---|---|---|---|---|
| 하주성 | @leeony2636 | 회의 후 결정 | 회의 후 결정 | 잘 부탁드립니다 |
| 윤태현 | @surf7978 | 백엔드 개발·서비스 통합 | FastAPI·LangGraph API와 워크플로, RAG 근거 계약·Langfuse 평가 추적, GCP·Vercel·Supabase 연동 및 배포 검증 | 잘 부탁드립니다 |
| 곽호준 | @kwak317 | 회의 후 결정 | 회의 후 결정 | 잘 부탁드립니다 |
| 서문유신 | @govlgh777-ui | 회의 후 결정 | 회의 후 결정 | 잘 부탁드립니다 |

## 일정

| 날짜 | 해야 할 일 |
|---|---|
| 10/29(목) | 주제서 1장 제출 (강사에게 별도 DM. 제출한 내용을 `docs/TOPIC.md`로 옮겨 둔다) |
| 10/30(금) 오후 | 킥오프(D0). 빈 FastAPI가 compose로 뜨고 배포 주소가 열린다 |
| 11/3(화) | 평가셋 v1 30건 사람 판정과 동결, 베이스라인 점수 |
| 11/6(금) | 평가셋 v2 50건 이상 동결, Supervisor와 서브에이전트 분리, 중간 점검 |
| 11/16(월) 24:00 | 코드와 설정 동결 |
| 11/17(화) 24:00 | 최종 제출 |
| 11/18(수) | 발표와 수료식 |

일별 목표는 3차 프로젝트 가이드의 일정 표를 따릅니다. 이 표는 이 저장소에서 꼭 지켜야 할 날짜만 뽑았습니다.

## 필수 게이트 (못 지키면 해당 점수만큼 고정 감점)

| 번호 | 조건 | 감점 |
|---|---|---:|
| G1 | 배포된 주소가 있고 평가용 계정으로 핵심 시나리오를 끝까지 볼 수 있다(또는 영상) | -5 |
| G2 | `docker compose up` 한 줄로 10분 안에 뜬다(키 없이 뜨는 데모 모드 포함) | -5 |
| G3 | 서로 다른 청크 1만 개 이상, 서로 다른 문서 50건 이상, 문서 파싱 1종 이상 | -10 |
| G4 | LangGraph 상태 그래프, 멀티에이전트 최소형(Supervisor와 서브에이전트 2개 이상), 체크포인트, 사람 승인(interrupt), 로그인과 사용자별 기억 | -10 |
| G5 | 평가셋 50건 이상으로 개선 전후를 두 번 이상 재서 회귀를 숫자로 보인다 | -10 |
| G6 | Langfuse(또는 동급)로 트레이스가 남고 평가 점수가 연결된다 | -5 |
| G7 | README, `.env.example`, 비밀값 커밋 없음, 3분 이내 시연 영상(정상 경로와 실패 경로) | -5 |

각 게이트를 이 저장소 어디에서 채우는지는 **[docs/GATES.md](.././docs/GATES.md)**에 있습니다. 정의의 정본은 3차 프로젝트 가이드입니다.

## 협업 규칙 (필독)

1. **`main`에 직접 push 금지**: 모든 변경은 브랜치 → PR로만 합칩니다.
2. 브랜치명: `feat/{작업내용}` (예: `feat/hybrid-search`, 버그 수정은 `fix/{내용}`)
3. PR은 **조원 1명 이상의 approve를 받은 뒤** merge합니다. 리뷰 없는 merge는 감사 리포트에 잡힙니다.
4. **제출물 = 마감 시점의 `main`**: 마감 시각에 강사가 전체 조 저장소에 태그를 일괄 생성합니다. 태그 이후 커밋은 평가 대상이 아닙니다.
5. **커밋은 본인 계정으로**: 자기가 한 작업은 자기 계정으로 커밋해야 이 저장소가 본인 포트폴리오 증빙이 됩니다. 함께 작업했다면 커밋 메시지에 `Co-authored-by:`를 추가하세요.
6. 다른 조 저장소도 읽을 수 있습니다. 보고 배우는 것은 권장, 복사 제출은 금지입니다.
7. **동결한 평가셋은 고치지 않습니다.** v1과 v2를 동결한 뒤에 정답을 바꾸면 측정이 아니라 맞추기가 됩니다(`evals/README.md`).

## 폴더 구조

```
backend/            FastAPI 서버
  main.py             진입점 (/health)
  graph/              LangGraph: 상태, Supervisor, 서브에이전트        (G4)
  rag/                문서 파싱, 청킹, 인덱싱, 하이브리드 검색, 리랭킹  (G3)
  auth.py             로그인과 사용자 식별                              (G4)
  memory.py           사용자별 장기 기억 (Store namespace)              (G4)
  services/llm.py     LLM 호출은 여기 한 곳. 데모 모드 재생도 여기      (G2, G6)
data/               corpus/ 원문 스냅샷, manifest                       (G3)
evals/              평가셋 v1, v2, 동결 스크립트, 사전 등록              (G5)
tests/              회귀 테스트 (CI가 PR마다 실행)
db/init.sql         pgvector 확장 생성
docs/               주제서, 아키텍처, 게이트 점검, 제출물, Spec
EVAL_REPORT.md      개선 전후 지표 (제출물)
extras/mcp_skill/   MCP 서버와 Skill (가산 선택)
Dockerfile, docker-compose.yml   `docker compose up` 한 줄 실행
```

각 폴더가 무엇이고 무엇을 채우는지는 **[docs/SCAFFOLD.md](.././docs/SCAFFOLD.md)**에 있습니다. 쓰지 않는 것은 지워도 됩니다.

## 시크릿 규칙 (위반 시 전원에게 노출됩니다)

- API 키와 비밀번호는 **`.env` 파일에만** 두세요. `.env`는 `.gitignore`에 이미 등록되어 커밋되지 않습니다.
- 코드나 문서에 키를 직접 적으면 안 됩니다. 이 org는 상호 공개라 **커밋된 키는 7기 전원이 볼 수 있습니다.**
- 평가용 계정의 비밀번호도 이 저장소에 적지 않습니다. 강사에게 별도 DM으로 제출합니다.
- 모든 push는 **Secret Scan**(GitHub Actions)이 자동 검사합니다. 검사가 실패하면 키가 커밋된 것입니다. 즉시 강사에게 알리고 **해당 키를 재발급**하세요. 히스토리에서 지워도 유출된 것으로 간주합니다.
- 필요한 키 목록은 `.env.example`에 값 없이 적어 공유하세요.
- LLM 키는 조당 하나이고 한도가 있습니다. 코드에서 무한 재시도하는 루프가 한도를 소진시키지 않게 상한을 두세요.

## 작업 흐름

```bash
# 1. 최신 main에서 작업 브랜치 생성
git switch main && git pull
git switch -c feat/hybrid-search

# 2. 작업 후 커밋과 push
git add .
git commit -m "feat: 하이브리드 검색 추가"
git push -u origin feat/hybrid-search

# 3. GitHub에서 PR 생성 → 조원 리뷰 → approve 후 merge
```

## 충돌(conflict)이 났을 때

PR 화면에 "This branch has conflicts"가 뜨면:

```bash
git switch main && git pull          # 최신 main 받기
git switch feat/내브랜치
git merge main                       # 충돌 발생 지점이 파일에 표시됨
# 파일 열어 <<<<<<< ======= >>>>>>> 사이에서 남길 내용 선택 후 저장
git add . && git commit              # 충돌 해결 커밋
git push                             # PR이 자동 갱신됨
```

당황하지 마세요. 충돌은 사고가 아니라 협업의 일상입니다. 막히면 조원 또는 강사를 부르세요.

## 질문

강사 확인이 필요한 질문은 이 저장소의 **Issues**에 남기고 강사를 멘션하세요.
