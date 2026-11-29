# 아키텍처

현재 구현의 요청 흐름과 별도의 비교 설계를 구분해 기록합니다. 발표와 `EVAL_REPORT.md`가 이 문서를 가리킵니다.

## 현재 구현의 요청 흐름

고정 연결은 실선, 상태·설정에 따른 조건부 연결은 점선이다. 라이브 모드의 루트 `supervisor`는 질문·요청 task(힌트)·선택 코드 조각을 LLM에 보내 허용 업무 또는 판정 불가와 이유를 받는다. 이 API의 task는 이미 세 값으로 제한되며 코드는 요청·응답 계약과 실행 경로를 검증한다. 즉 자유 텍스트 전체를 분류하는 라우터는 아니다. 데모 Supervisor는 LLM을 호출하지 않고 요청의 `task`를 그대로 반환하며 `reason=DEMO_REQUESTED_TASK`를 남긴다. 따라서 데모 선택을 LLM 판단으로 해석하지 않는다. 기존 `g4_multi_agent_supervisor`는 전문가 실행 조건을 검사하는 하위 코드 노드이며, 질문 의미를 선택하는 LLM Supervisor와 구분한다.

```mermaid
flowchart TD
    API[FastAPI 인증과 사용자·프로젝트 범위] --> SV[supervisor: LLM 업무 선택]
    SV -. 지원 업무 .-> SEARCH[현재 retriever 검색]
    SV -. 범위 밖·판정 불가·형식 오류 .-> NR[no_result와 원인 기록]
    SEARCH --> GRADE[LLM 청크별 채점과 묶음 충분성]
    GRADE -. 근거 부족·한도 이내 .-> REWRITE[LLM 질의 재작성]
    REWRITE -. 새 질의 .-> SEARCH
    REWRITE -. 동일 질의·한도 소진 .-> NR
    GRADE -. 충분·단일 또는 다른 task .-> WRITE[선택 업무의 답변 작성 LLM]
    GRADE -. fix_plan·멀티 ON .-> G4[코드: 전문가 실행 관리]
    G4 -. 실행 조건 충족 .-> STANDARD[기준·근거 전문 LLM]
    STANDARD -. 기준 결과 유효 .-> FIX[조치·재검사 전문 LLM과 후보 조회 도구]
    FIX -. 성공 .-> WRITE
    G4 -. 오류·예산 소진 .-> NR
    FIX -. 실패 .-> NR
    GRADE -. fix_plan·독립 Deep ON .-> DEEP[기존 Deep 분석]
    DEEP --> WRITE
    GRADE -. 계속 부족·형식 오류 .-> NR
    WRITE --> VERIFY[팀 복원 프롬프트의 검증 LLM]
    VERIFY -. 통과 .-> HUMAN[사람 승인 대기]
    VERIFY -. 실패·수정 1회 .-> REV[같은 근거로 답변 수정]
    REV -. 변경됨 .-> VERIFY
    REV -. 초안 동일 .-> NR
    VERIFY -. 재실패 .-> NR
    HUMAN -. 승인 .-> DONE[이력 저장과 완료]
    HUMAN -. 반려 .-> REJECT[반려 종료]
```

- 검색은 `backend/rag/hybrid.py`의 `hybrid_retrieve()`다(2026-11-16 `main` `0e074f9` 기준). 원 질문으로 문서군을 거르고, 현재 검색어로 BM25(문자 2-gram)와 voyage-4 dense를 각 20개 뽑아 RRF로 합친 뒤 Cohere `rerank-4-pro`로 재정렬해 상위 5개를 고르고, 그 5개의 순서만 `rerank-5-fast`로 다시 매긴다(2단계, D25). 벡터를 읽지 못하면 `bm25_only`, 재정렬이 실패하면 `hybrid_rrf`로 축소하고, 2단계만 실패하면 1단계 순서를 쓰며 `reorder_failed`로 표시한다. 축소 표시는 `retrieval_degraded`에 남긴다. 기존 `retrieve()`(BM25 단독)는 CI 검색 점수 게이트와 일부 평가 실행기가 쓴다.
- 근거 부족은 재검색, 검증 실패는 같은 근거의 답변 수정으로 구분한다. 동일 질의·동일 초안 반복 방지는 유지한다.
- 두 전문 역할은 채택된 동일 후보와 `retrieval_hash`를 사용한다. 부분 지원 청크도 보존하며 청크 하나가 질문 전체를 해결하도록 강제하지 않는다.
- 그림의 웹 검색·재질문은 이 패치의 신규 경로가 아니다. 상세 입력·출력은 아래 구현 계약을 따른다.

## Deep Agent ON/OFF 비교 설계 (보완안)

비교 목적은 동일한 상류 검색 근거와 공통 답변 작성기·검증기를 사용하면서 `fix_plan`에 Deep Agent 분석을 추가했을 때의 품질·지연·비용 변화를 측정하는 것입니다. 평가에서는 분류·검색·근거 판정을 한 번 수행해 동일 상태를 OFF/ON에 복제하고, 검색 근거 스냅샷을 바꾸지 않습니다.

```mermaid
flowchart LR
    U[사용자 요청] --> API[FastAPI·인증·프로젝트 범위 확인]
    API --> PREP[공통 분류·검색·근거 판정]
    PREP -. 근거 부족·재검색 최대 2회 .-> RW[질의 재작성 후 검색]
    RW --> PREP
    PREP -. 계속 부족 .-> NR[no_result]
    PREP -. OFF 또는 다른 task .-> DRAFT[공통 답변 작성기]
    PREP -. fix_plan·ON .-> DA[Deep Agent 분석 메모]
    DA -. 완료·3회 시도 이내 .-> DRAFT
    DA -. 오류·예산 초과 .-> FB[부분 메모 폐기·공통 작성기 폴백]
    FB --> DRAFT
    DRAFT --> VERIFY[공통 검증기]
    VERIFY -. 실패·수정 1회 .-> REV[답변만 수정·같은 근거 유지]
    REV --> VERIFY
    VERIFY -. 재실패 .-> VF[no_result·verification_failed]
    VERIFY -. 통과 .-> DEST{실행 종류}
    DEST -. 평가 .-> EVAL[승인 전 초안 평가·추적]
    DEST -. 실서비스 .-> INT[담당자 승인 interrupt]
    INT --> SAVE[승인 이력 저장 및 응답]
    PREP -. 청크 본문 해시 포함 retrieval_hash .-> DA
    DA -. 실제 요청 시도·토큰·비용 .-> TRACE[Langfuse]
    VERIFY -. 결과 점수·폴백 .-> TRACE
```

| 실험 구성 | 논리적 모델 사용 단계 | 의미 |
|---|---:|---|
| OFF 기준선 | 공통 LLM 역할 4개 | Supervisor, 근거 채점, 답변 작성, 검증; Deep Agent 호출 0회 |
| ON 실험군 | 공통 4개＋Deep 분석 | 공통 역할에 Deep Agent 분석 추가 |

위 역할 수는 실제 공급자 API 호출 수가 아닙니다. 조건부 질의 재작성·답변 수정과 도구 반복은 별도로 발생할 수 있습니다. Deep Agent 내부 반복과 재시도 때문에 ON의 호출 수는 실행마다 달라집니다. 내부 요청 시도는 요청당 최대 3회로 제한하며, 전체 호출·비용도 별도로 계측하고 사전 등록한 예산 상한에서 중단합니다.

독립 Deep Agent ON/OFF 비교 경로와 G4 경로는 별도 런타임 모드입니다. 두 경로 모두 Deep Agents SDK를 사용하지만, G4에서는 조치·재검사 전문 에이전트의 내부 구현으로 호출합니다. G4 모드에서 `DEEP_AGENT_ENABLED`를 켤 필요는 없습니다. SDK의 기본 `general-purpose` 하위 에이전트와 파일·셸·웹 도구는 비활성화하고, 모델에는 요청 후보 청크만 읽는 도구를 노출합니다. SDK 호출은 `backend/services/llm.py` 단일 LLM 경계와 `workflow_run_usage` 예산을 통과합니다. 독립 실험 ON/OFF 분기는 요청별 서버 runtime 설정을 사용하고 기본값은 OFF입니다.

검증 실패 재시도는 근거 부족 재검색과 분리합니다. 답변만 같은 근거로 최대 1회 수정하며, 다시 실패하면 검증기가 지적한 주장만 빼고 1회 재검증합니다(RF-04). 남는 주장이 없거나 또 실패하면 승인·응답하지 않고 `verification_failed`로 종료합니다. 실험은 승인 전 초안에서 점수를 측정하고 승인 이력 저장을 실행하지 않습니다. 실제 서비스에서는 검증 통과 후에만 담당자 승인 interrupt로 이동합니다.

이 Deep Agent ON/OFF 비교 그래프는 아래 G4 멀티에이전트 경로와 별도 런타임 모드입니다. G4 조치·재검사 전문 에이전트도 SDK를 사용하지만, 독립 비교 실험의 호출·품질 결과를 G4 멀티에이전트 결과로 해석하지 않습니다. 현재 동결 v1은 30건이므로 예비 비교용이며, G5 공식 평가에는 정답을 바꾸지 않은 별도 50건 이상 균형 v2가 필요합니다.

상세 계약과 AC는 [`Deep Agent ON/OFF 비교 실험 Spec`](./specs/deep-agent-toggle-experiment.md)에 기록합니다. 주 지표·기대 범위·비용 상한은 결과를 보기 전에 `evals/PREREGISTER.md`에 등록합니다.

## G4 멀티에이전트 경로

`MULTI_AGENT_ENABLED`는 G4 제출용 경로를 선택하는 서버 설정이며 기본값은 OFF입니다. 실제 모드(`DEMO_MODE=0`)에서는 `DEEP_AGENT_ENABLED`가 선택하는 독립 비교 경로와 동시에 켤 수 없습니다. G4 경로가 선택되면 조치·재검사 전문 에이전트가 Deep Agents SDK를 내부에서 사용하므로 독립 비교 경로 플래그를 켤 필요가 없습니다. 데모 모드에서는 `DEEP_AGENT_ENABLED`를 무시하고 기록 응답을 재생합니다. 클라이언트 요청에서 설정을 토글할 수 없습니다.

```mermaid
flowchart LR
    API[FastAPI 인증·범위 확인] --> ROOT[LLM Supervisor·공통 RAG·근거 판정]
    ROOT -. fix_plan·근거 충분·멀티 OFF .-> SINGLE[기존 fix_plan 작성기]
    ROOT -. fix_plan·근거 충분·멀티 ON .-> G4[코드: 전문가 실행 관리]
    ROOT -. 근거 부족 .-> NR[no_result 또는 제한된 재검색]
    G4 -. 실행 조건 충족 .-> STD[기준·근거 전문 에이전트]
    STD -. 기준 결과 유효 .-> FIX[조치계획·재검사 전문 에이전트<br/>Deep Agents SDK]
    FIX --> WRITER[기존 fix_plan 작성기]
    SINGLE --> VERIFY[기존 인용·주장 검증]
    WRITER --> VERIFY
    VERIFY -. 통과 .-> APPROVAL[사람 승인 interrupt]
    VERIFY -. 실패 .-> NR
    G4 -. 전문가 오류·공유 예산 소진 .-> NR
```

두 전문 에이전트는 동일한 검색 스냅샷과 `workflow_run_usage` 예산을 공유합니다. 두 번째 전문 에이전트의 SDK 호출과 공급자 재시도도 같은 상한에 포함합니다. 실패하면 부분 결과를 폐기하고 기존 단일 작성기로 폴백하지 않습니다. trace에는 역할별 상태·실제 공급자 호출 수와 workflow 최종 실패 요약을 남기고 원문 프롬프트·코드·청크는 복사하지 않습니다. 상세 계약은 [`G4 멀티에이전트 오케스트레이션 Spec`](./specs/g4-multi-agent-orchestration.md), 검증 범위는 [`G4 멀티에이전트 검증 기록`](./G4_MULTI_AGENT_VALIDATION_20261103.md)을 참조합니다.

## 설계 결정과 데이터 경계

| 질문 | 답 |
|---|---|
| 왜 그래프인가(분기, 반복, 승인이 왜 필요한가) | 한 요청 안에 세 종류의 갈림과 한 번의 멈춤이 있어서다(`backend/graph/build.py:build_graph`). (1) 분기: Supervisor가 업무를 고르지 못하면 검색 없이 끝내고(`SUPERVISOR_NO_ROUTE`), 근거가 충분하면 업무별 작성기로, `fix_plan`이면서 서버 설정이 멀티 ON이면 G4 서브그래프로 보낸다(`choose_after_grade`). (2) 반복: 근거 부족은 검색어 재작성 후 재검색(`MAX_REWRITES=2`, 검색 최대 3회), 검증 실패는 같은 근거로 1회 수정(`answer_flow.py` `MAX_VERIFICATION_REVISIONS=1`) 뒤 지적된 주장만 빼고 1회 재검증(`prune_rejected_claims`). 모든 반복에 상한이 있고 넘으면 `no_result`다. (3) 승인: 검증을 통과한 초안만 `approval_interrupt`에서 멈추고, 다른 요청(검토자 API)으로 이어 가야 하므로 checkpoint가 필요하다. 시험: `tests/test_workflow_feedback.py::test_no_route_and_invalid_route_never_search_or_fall_back`, `tests/test_g4_orchestration_integration.py::test_insufficient_evidence_never_enters_multi_agent_route`, `::test_multi_agent_route_synthesizes_memo_before_writer_and_verification_retry`. |
| Supervisor와 서브에이전트는 각각 무엇을 책임지고, 무엇을 서로 모르게 하는가(컨텍스트 격리) | Supervisor는 두 단계다. 루트 `supervisor`(`build.py`)는 LLM `task_router` 출력(`TaskDecision`)으로 세 업무 중 하나를 고르거나 `task=null`로 멈춘다. 멀티 경로 선택(단일·Deep Agent·G4)은 모델이 아니라 서버 runtime context(`multi_agent_enabled`)가 정한다. G4 서브그래프의 `supervisor`(`multi_agent_flow.py:create_multi_agent_subgraph`)는 `fix_plan`·근거 충분·검색 해시 일치일 때만 기준·근거 에이전트를 먼저 부르고, 적용 요건이 1개 이상일 때만 조치·재검사 에이전트를 부른다(없으면 `g4_evidence_only_memo`). 격리: 서브그래프는 `G4Input`(업무·질문·코드·후보·해시 등)만 받고 `G4Output`(`multi_agent_*`)만 돌려준다. 각 전문가 입력은 `_agent_input`이 업무·질문·후보 복사본·`retrieval_hash`로 줄이며, 코드 조각은 조치·재검사에만 준다. 사용자 범위(`scope`)·기억·초안은 전문가 입력에 없다. 도구는 기준·근거 없음, 조치·재검사 `read_candidate_chunk`만(`multi_agent_contracts.py:G4_SUBAGENT_TOOLS`). 후보 밖 청크 인용은 결과 전체를 버린다(`G4_SUBAGENT_CITATION_OUTSIDE_CANDIDATES`). 시험: `tests/test_multi_agent_flow.py::test_specialists_run_serially_with_least_privilege_inputs_and_shared_snapshot`, `::test_subgraph_returns_only_its_output_keys`, `::test_unknown_candidate_citation_discards_first_result_and_stops`, `::test_no_applicable_requirement_routes_to_evidence_only_memo`. 기록: [단일 대 멀티 v2 재측정](../evals/results/single_multi_v2_20261111/README.md) 멀티 3회×fix_plan 9 = 27건 중 정상 경로 18, 오분류(조치 경로 누락) 0, 검색 단계 차단 6, 실행 실패 3. 반대 방향 오분류는 그 평가셋으로 잴 수 없다. |
| LLM Supervisor를 선택한 이유와 대가는 무엇인가 | 프로젝트 요구사항이 라이브 Supervisor에 LLM 사용을 명시한다. API의 `task`는 이미 세 값 중 하나인 enum이지만, 라이브 Supervisor 프롬프트에서는 이를 힌트로 취급하고 질문의 주된 의도·선택 코드 조각과 함께 읽어 허용 업무 중 하나 또는 `null`과 설명 `reason`을 돌려준다. 즉 자유 텍스트 전체를 분류하는 모델이라기보다 요청 힌트와 문맥을 대조하는 의미 라우터다. 데모 Supervisor는 LLM을 호출하지 않고 입력 `task`를 그대로 선택하며 `reason=DEMO_REQUESTED_TASK`를 반환한다. 코드가 입력 task, `TaskDecision` 스키마와 허용 경로를 검증한다. 선택 이유 표시는 설계상 기대이며 모델 설명 자체가 독립 검증 근거는 아니다. 규칙 기반 분류보다 정확하거나 빠르다는 비교 측정은 없고, 라이브 LLM 호출 지연·비용이 추가된다. ([요청 계약](../backend/contracts.py), [결정 계약](../backend/graph/workflow_contracts.py), [Supervisor 노드](../backend/graph/build.py), [프롬프트 어댑터](../backend/graph/llm_adapters.py)) |
| 어디서 사람 승인(interrupt)을 받는가, 왜 거기인가 | 인용·주장 검증을 통과한 뒤 한 곳이다(`backend/graph/answer_flow.py:approval_interrupt`, `route_verification`이 `valid=True`일 때만 진입). 근거 부족·검증 실패로 끝난 답은 사람에게 가지 않는다. 승인 전에 기계 검증을 끝내 두어 검토자는 통과한 초안과 인용만 본다. interrupt 값은 `draft_id`·업무·주장·인용이다. 재개는 `POST /v1/remediation/answer/{execution_id}/approval`(`backend/main.py:resume_approval`)이며 `project_reviewer` 역할과 해당 프로젝트 권한이 필요하다. 같은 실행에 대한 동시 결정은 잠금으로 하나만 진행한다. 화면 경로도 같은 `_resume_locked`와 잠금을 쓴다(`backend/workflow/graph_bridge.py:_call`). 시험: `tests/test_approval_concurrency.py::test_lock_lets_only_one_decision_resume_the_graph`, `::test_decision_after_completion_is_idempotent_or_conflicts`. 기록: [D7 3-2](./D7_DEPLOY_TRUST_BOUNDARY_20261111.md) 배포 주소 승인 중복 7/7(역할 없음 403, draft_id 불일치 409, 동시 반려 1건만 200, 번복 409, 다른 프로젝트 검토자 404). |
| 체크포인트에서 무엇이 저장되고 어떻게 재개되는가 | 서비스는 `PostgresSaver`에 그래프 State와 승인 interrupt를 저장한다. 승인 API는 같은 프로젝트·실행 ID의 checkpoint를 읽어 대기 상태와 `draft_id`를 확인한 뒤 `Command(resume=...)`로 이어 간다. 프로세스 재시작을 포함한 확인은 [G4-03 재개 기록](./G4_APPROVAL_RESUME_20261102.md)을 참조한다. |
| 로그인한 사용자 id가 thread와 Store namespace에 어떻게 들어가는가 | 사용자 id는 서버가 검증한 JWT의 `sub`에서만 온다(`backend/auth.py:current_principal`). `scope_for()`가 토큰의 `project_ids`에 있는 프로젝트만 `Scope(user_id, project_id)`로 만들어 준다. thread: 서비스 checkpoint 키는 `project_checkpoint_config()`(`backend/graph/checkpointing.py`)로 `sha256("project\0" + project_id + "\0" + execution_id)`이며 **user_id는 thread 키에 들어가지 않는다**. 같은 프로젝트의 검토자가 다른 사람의 실행을 승인할 수 있게 하려는 설계이고, 시작 사용자 범위는 State의 `scope`에 남긴다. 재개 때 저장된 `scope.project_id`가 요청 프로젝트와 다르면 403이다(`main.py:_resume_locked`). user_id를 섞는 `checkpoint_config()`·`scoped_thread_id()`(`backend/contracts.py`)도 있으나 현재 서비스 경로에서 호출하지 않는다(`tests/test_api_contracts.py::test_thread_keys_preserve_identity_and_separate_scopes`는 이 함수만 시험). Store: LangGraph Store가 아니라 Postgres 테이블 `public.user_memories`(`db/02_user_memories.sql`, 기본키 `user_id, project_id, kind, key`)다. `project_context`는 `(user_id, project_id)`, `answer_preference`는 `(user_id, '*')` 범위이고, API는 본문의 사용자 id를 받지 않는다(`backend/memory.py:MemoryStore`, `main.py:save_memory`). 시험: `tests/test_memory_isolation.py::test_memory_api_isolated_by_authenticated_user_and_project`, `tests/test_workflow_memory_api.py::test_users_never_see_or_delete_each_others_memories`. 기록: [D7 3-1](./D7_DEPLOY_TRUST_BOUNDARY_20261111.md) 배포 주소 계정 2개 기억 격리 8/8. |
| 무엇을 State에 두고 무엇을 Store에 두는가 | State(`backend/graph/state.py:AgentState`, checkpoint 저장)에는 한 실행의 값만 둔다. 업무·질문·코드 조각·`scope`·검색 후보와 `retrieval_hash`·근거 판정·재작성/수정 횟수·전문가 메모·초안·인용·검증 결과·승인 상태와 검토자 id. 기억은 State에 넣지 않는다. 요청마다 `user_memories`에서 그 사용자·프로젝트 범위만 읽어(최대 5개·1000자) runtime context의 `memory_context`로만 넘기므로 checkpoint에 남지 않는다(`main.py:_memory_prompt_for_request`, `_runtime_context`, `memory.py:format_for_prompt`). 사용량 예산(`workflow_run_usage`)·검토자 id·멀티 설정도 context다(`AgentRuntimeContext`). Store(Postgres 테이블)에는 실행을 넘어 남는 사용자 승인 기억만 둔다. `project_context`는 마지막 수정 뒤 90일 만료, `answer_preference`는 만료 없음, 범위당 20개, 비밀값·개인정보 패턴은 저장 거부. 승인 이력은 별도 테이블 `remediation_approval_history`(`backend/services/workflow_runtime.py`). 시험: `tests/test_memory_isolation.py::test_graph_receives_only_requesting_users_memory_and_checkpoints_exclude_it`, `::test_project_context_expires_after_ttl_but_answer_preference_does_not`, `::test_deleted_memory_is_not_reinjected_into_next_prompt`(세 시험 모두 `G4_TEST_DATABASE_URL`이 필요해 2026-11-16 로컬 실행에서는 건너뜀). |
| 벡터DB는 무엇이고 왜 골랐는가(선택 이유와 한계) | 별도 벡터DB 없이 voyage-4 임베딩을 `data/emb_api/voyageai__voyage-4.npy`로 이미지에 넣고 메모리에서 내적으로 찾는다. 코퍼스가 1만여 청크라 검색 지연이 작고 배포 의존성이 없다. 한계는 코퍼스가 바뀌면 벡터 파일을 다시 만들어 이미지를 재배포해야 한다는 점이다(벡터 메타의 청크 ID 목록 해시가 현재 코퍼스와 다르면 `bm25_only`로 축소). |
| 신뢰 경계: 코퍼스 안의 지시문(간접 인젝션)은 어디서 막는가 | 네 겹이다. (1) 근거 판정·검증 프롬프트가 후보 본문을 지시가 아닌 데이터로 다룬다. (2) 근거 판정이 충분하다고 본 경우 답변 가능한 청크만 작성기에 넘긴다. (3) 작성기 출력은 주장마다 후보 청크 ID 인용이 필요한 구조화 형식이며, 후보 밖 인용 주장은 빼거나 차단한다. (4) 검증기가 인용부호 문구를 원문과 대조한다. 전후 비교는 [방어 전후 비교](../evals/results/trust_boundary_ablation_20261112/README.md)에 있다. |

## 조원 간 계약서 (병렬로 일하기 전에 먼저 씁니다)

3명이 동시에 일하면 함수 시그니처만 맞춰서는 부족합니다. DART 실험에서 한쪽이 코퍼스 파일(242청크)에서 기업 목록을 만들어 두어, 코퍼스를 키우자 새 기업을 전부 "없는 기업"으로 거절할 구조가 되었습니다. 시그니처에 보이지 않는 의존이 문제였습니다.

| 항목 | 내용 |
|---|---|
| 각자 수정할 수 있는 경로 | 경로별 소유를 나눈 합의 문서는 없다. 모든 변경은 브랜치 → PR → 리뷰로 들어오고, 여러 모듈에 걸친 계약 변경은 팀장이 최종 확인한다(AGENTS.md). 실제 작업 분포(2026-11-16 `main`, 병합 커밋 제외, git 작성자 기준)는 다음과 같다. `backend/graph/`·`backend/services/`는 surf7978·code_alice·Kwak-hojun·JUSEONGHA, `backend/rag/`·`data/`는 Kwak-hojun, `evals/`는 Kwak-hojun·surf7978, `frontend/`·`docs/`는 govlgh777-ui다. |
| 모듈 사이의 함수와 시그니처 | 검색: `backend/rag/hybrid.py` `hybrid_retrieve(query, *, question, k=5) -> SearchResult`(list이며 `degraded`·`rerank_calls`·`rerank_cost_usd`를 함께 가짐). `query`는 재작성된 검색어, `question`은 문서군 필터용 원 질문이다. BM25 단독 `backend/rag/retrieve.py` `retrieve(question, *, k=5) -> list[dict]`는 CI 게이트와 진단용이다. 그래프: `backend/graph/build.py` `build_graph(retriever=None, checkpointer=None, *, task_router, evidence_grader, query_rewriter, …, approval_recorder)`. `retriever`를 주지 않으면 `hybrid_retrieve`를 쓰고, 주면 `retriever(query, k=…)`로 부른다. 모델 호출: `backend/services/llm.py`의 `complete(messages, *, model, …)`, `embed(texts, *, model)`, `rerank(query, documents, *, model)`만 쓴다(AGENTS.md 규칙 2). 서비스 경로 계약은 `tests/test_service_retrieval_ci_gate.py`가 CI에서 확인한다. |
| 의존하는 파일과 환경변수 | 파일: `data/chunks.jsonl`·`data/manifest.jsonl`(검색·데모 재생), `data/emb_api/voyageai__voyage-4.npy`·`.json`(dense, `DENSE_VECTOR_DIR`가 가리킴. 청크 ID 목록 해시가 다르면 dense를 끔), `data/demo_recordings.jsonl`(데모 재생), `backend/workflow/rules/java_mybatis_sql_v1.json`, `backend/workflow/migrations/001_workflow.sql`, `db/02_user_memories.sql`. `data/corpus/`(원본)는 원문 PDF 보기(`backend/workflow/sources.py`, 파일 해시가 맞을 때만)에 쓰며 배포 이미지에는 넣지 않는다(`.dockerignore`·`.gcloudignore` 허용 목록). 환경변수: `DEMO_MODE`(기본 1), `OPENROUTER_API_KEY`, `OPENROUTER_CHAT_MODEL`, `OPENROUTER_STANDARD_MODEL`, `OPENROUTER_DEEP_AGENT_MODEL`, `DENSE_VECTOR_DIR`, `MULTI_AGENT_ENABLED`, `DEEP_AGENT_ENABLED`, `DATABASE_URL`, `AUTH_SECRET`, `PASSWORD_AUTH_ORIGIN`, `WORKFLOW_STORE`·`WORKFLOW_LLM_ENABLED`·`WORKFLOW_LLM_MODEL`·`WORKFLOW_BRIDGE_SECRET`·`WORKFLOW_LOCAL_AUTH`·`WORKFLOW_DEV_USER`, `LANGFUSE_ENABLED`·`LANGFUSE_BASE_URL`·`LANGFUSE_PUBLIC_KEY`·`LANGFUSE_SECRET_KEY`·`LANGFUSE_ENVIRONMENT`·`LANGFUSE_CAPTURE_GENERATION_CONTENT`·`LANGFUSE_CAPTURE_WORKFLOW_REVIEW`, `LANGGRAPH_STRICT_MSGPACK`. 배포 시 업로드 허용 목록과 벡터 해시는 `scripts/deploy_cloud_run.py`가 검사한다. |
| 오프라인 규칙 | 키가 없으면 `DEMO_MODE=1`(기본값)로 뜬다. LLM 역할은 manifest 해시와 입력 해시가 맞는 `data/demo_recordings.jsonl` 기록만 재생한다. 맞는 기록이 없으면 출력을 지어내지 않고 `None`을 돌려 안전한 대체 경로로 넘긴다(`backend/services/llm.py` `replay_demo_output`). 데모에서는 `embed`·`rerank`가 호출되지 않으므로 검색은 BM25로 축소되고 결과에 `bm25`로 표시된다. 로컬 모델은 쓰지 않아 내려받을 것이 없다. 데모 결과를 실제 모델 성능으로 해석하지 않는다. |

## 결정 기록

바꿀 때마다 한 줄씩 남깁니다. `날짜 | 무엇을 | 왜 | 대안`

| 날짜 | 무엇을 | 왜 | 대안 |
|---|---|---|---|
| 10/28 | chunker v2: 법령은 조 단위, Markdown은 제목 단위, PDF·HTML은 최대 800자, 겹침 없음 | v1(쪽 경계 분할)은 짧은 청크가 많았다 | v1(13,296개) 폐기 |
| 10/30 | 임베딩 `voyageai/voyage-4`(API) | 사전 등록 #5·#6에서 dense만 바꿔 v1 관련 15건을 비교했다(EVAL_REPORT 1장) | `nlpai-lab/KURE-v1`(로컬)은 비교 기준으로 유지 |
| 11/05 | 평가셋 v2 50문항 동결(PR #190) | 개선 전후를 같은 기준으로 재기 위해서다 | 동결 없이 계속 수정 |
| 11/10 | 평가셋 v3 동결(정답 묶음·동등 근거) | v2는 정본이 아닌 같은 내용의 청크를 실패로 센다 | v2만 유지. v2와 v3를 나란히 보고한다 |
| 11/11 | 벡터DB 없이 메모리 내적으로 dense 검색 | 청크가 1만여 개라 정렬 p50 0.003초이고 배포 의존성이 없다 | pgvector 등 별도 DB |
| 11/11 | 재정렬기 `gpt-4o-mini` → `cohere/rerank-4-pro`, 입력에 문서명·섹션 추가(PR #325) | v3 r1 묶음 R@5 0.668 → 0.777 → 0.877 | `gpt-4o-mini` 점수 재정렬 |
| 11/11 | 청크 최대 800자 유지(CHUNK-02) | 500·1,200자 모두 BM25 평균이 낮고 1,200자는 입력 비용이 1.5배 | 500·1,200자 |
| 11/12 | 청크 잡음 정리(d34, PR #365~#370) | 그래프 답변의 묶음 인용 중앙 23→24, #31 0/5→5/5. 검색 묶음 지표는 변화 없음 | 정리 안 함. BM25 MRR은 0.326→0.299로 내려갔다(EVAL_REPORT 5-2) |
| 11/16 | 상위 5개 순서만 `cohere/rerank-5-fast`로 재정렬(D25, PR #389) | R@5 유지, MRR(r2) 0.735→0.903, 답변 손실 0 | 상위 5 집합을 바꾸는 후보 B·C(v2 R@5 하락), 1단계 전체 교체 D23 |
| 11/16 | CI에 서비스 검색 경로 계약 시험 추가(PR #378) | 점수 게이트(BM25 8문항)만으로는 기본 경로가 하이브리드·재정렬에서 빠져도 모른다 | 키를 CI에 넣고 실제 호출(비용·비밀값 문제로 안 함) |

## 2026-11-05 연결 보완 계약

| 단계 | 입력·출력과 책임 |
|---|---|
| LLM Supervisor | 질문·요청 task 힌트·선택 코드 → `task`, `reason`. 세 업무 중 선택하거나 `task=null`로 판정 불가 표시. 코드가 허용 경로와 형식을 확인한다. |
| LLM 청크 채점 | 원 질문·질의·업무·후보 → `sufficient`, `reason`, `chunk_reviews`. 후보마다 ID·`direct/partial/none`·짧은 이유를 반환한다. |
| 채택 근거 전달 | 충분할 때 direct·partial만 순서를 유지해 전달. 원 검색 해시는 `pregrade_retrieval_hash`, 채택 집합은 새 `retrieval_hash`로 구분한다. |
| 전문·작성·검증 | 문서명·URL·판본·전달된 페이지 범위도 사용 가능. 페이지의 원문 일치나 최신 효력을 이 전달만으로 입증하지 않는다. |
| 검증 기준 | 팀 PR #182의 실제 측정 후 복원 문구를 그대로 사용. 안내는 300자, 코드가 사유를 보존하는 최대 길이는 1200자다. 웹GPT의 검증 강화 문구는 적용하지 않는다. |
| 기록 | 같은 trace의 노드에 라우팅·청크 채점·전문 결과를 연결. 상세 판정은 기존 `LANGFUSE_CAPTURE_WORKFLOW_REVIEW=1`에서만, 기본은 상태·개수·ID·해시다. |

분류 1회 추가에 맞춰 전체 모델 요청 상한은 기존 9회에서 10회로 조정한다. 다른 재검색·수정·도구·재시도 한도를 늘리지 않는다. 청크별 판정 출력 한도는 실제 모드 1800토큰이며 기존 묶음 판정 데모는 450토큰을 유지한다. 이는 출력 상한이며 실제 지연·사용 토큰·판정 정확도는 외부 실측 대기다.

데모 Supervisor는 요청 `task`를 그대로 반환하고 `reason=DEMO_REQUESTED_TASK`를 남긴다. 이 선택은 LLM 의미 라우팅의 실측이 아니다. 다른 역할은 기존 입력 형식의 녹화 응답을 재생한다. 주입한 기존 묶음 채점 콜백은 호환되지만 `evidence_review_status=not_provided`로 구분한다. 실제 모드 어댑터는 새 청크별 계약을 필수로 검증한다.

동결 기준은 팀 PR #190의 `evals/FROZEN.json`과 `dataset_v2.jsonl`이다. 평가용 관련·비관련 라벨과 정답 청크는 모델 입력에 전달하지 않는다. 검색 지표와 관련 답변·비관련 거절 품질의 분모를 유지한다.
