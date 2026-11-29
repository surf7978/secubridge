# Spec — Deep Agent ON/OFF 비교 실험

상태: **설계 보완안 (조원 합의·사전 등록 전)**. 이 문서는 비교 실험 조건과 실행 경계를 정의한다. 공식 평가 전에 조원 합의와 `evals/PREREGISTER.md` 등록이 필요하다.

## Why

- **페르소나**: 공공 SI Java 개발자와 보안·품질 담당자.
- **상황**: 보안약점 진단 결과와 Java 코드 조각을 보고 공식 기준을 찾아 조치 방향과 재검사 항목을 작성한다.
- **문제**: 기본 RAG 답변이 단일 패스로 충분한지, 여러 단계의 계획·분석을 수행하는 Deep Agent가 근거 연결과 조치안 품질을 개선하는지 아직 모른다.
- **비교 목적**: 같은 입력·검색 근거·답변 작성기·검증기에서 `fix_plan` 경로에 Deep Agent 분석을 추가했을 때의 품질과 추가 비용을 측정한다.
- **용어 구분**:
  - OFF의 3과 ON의 4는 그래프의 **논리적 단계 수**(Supervisor, 답변 작성기, 검증기, Deep Agent)를 뜻한다.
  - 실제 공급자 요청은 Deep Agent의 반복, 상류 검색·채점, 재시도 때문에 달라질 수 있다. 논리 단계 수를 실제 API 호출 수나 비용으로 보고하지 않는다.

## Goal

- **해결 목표**: 같은 입력과 같은 근거 스냅샷을 기본 작성기와 ON 분석 경로에 공급해 Deep Agent 추가 효과를 재현 가능하게 비교한다.
- **비교 기준**:
  - OFF는 Deep Agent를 호출하지 않고 기존 흐름을 실행한다. 기능 기본값은 `False`다.
  - ON은 같은 흐름에 `fix_plan` 전용 분석 단계를 추가한다. 모델 ID·정확한 모델 revision·온도·출력 한도·프롬프트 버전을 고정한다.
  - 짝지은 평가에서는 상류 분류·검색·근거 충분성 판정을 한 번 수행하고 그 결과를 두 분기에 복제한다. 각 분기는 별도 `thread_id`를 쓰며 시작 시 `analysis_memo`를 비운다.
  - Deep Agent의 공급자 요청 시도는 요청당 최대 3회로 제한한다. 이 수에는 연결·429·5xx 등 재시도도 포함한다. 이 상한은 제안값이며 첫 측정 전에 비용 사전 등록과 조원 합의가 필요하다.
  - Deep Agent 내부 호출뿐 아니라 다른 단계와 전체 평가 배치의 시도·토큰·비용도 집계한다. 공용 API 키의 조 예산 $30을 넘지 않도록 사전 등록한 더 낮은 실험 한도에서 다음 모델 요청 전에 실행을 중지한다.
  - 실험 주 지표와 비용·지연·호출 수를 함께 보고한다. Deep Agent 실패·폴백 사례를 주 비교에서 빼지 않는다.
- **Out of Scope**: 새 모델·공급자 비교, 임베딩·검색·리랭킹 변경, 코퍼스 변경, 실험 중 Deep Agent 내부 하위 에이전트 도입, 코드 자동 수정·실행, 외부 웹 검색, 승인 정책 변경, 평가셋 정답 변경.

## What

### Happy Path

1. 인증된 사용자의 `fix_plan` 요청과 Java 코드 조각을 받는다.
2. 서버가 요청을 분류한다. 평가 시에는 OFF/ON 분기를 위해 이 결과를 한 번만 만든 뒤 복제한다.
3. 기준 검색 파이프라인이 후보 청크를 찾고 근거 충분 여부를 판정한다. 근거 부족 시 두 모드가 공유하는 상류 준비에서만 재작성·재검색을 최대 2회 한다. 그래도 부족하면 두 모드 모두 `no_result`로 종료한다.
4. OFF에서는 Deep Agent 호출 없이 공통 답변 작성기에 입력·코드·후보 청크를 전달한다.
5. ON에서는 Deep Agent가 같은 입력과 후보 청크를 분석해 구조화 메모를 만든다. 허용 도구는 후보 청크 읽기 하나로 제한한다.
6. 두 모드가 같은 공통 답변 작성기와 같은 검증기를 사용한다.
7. 검증 실패는 검색 재작성 루프와 분리한다. 같은 근거를 유지해 답변 수정·재검증을 최대 1회 시도한다(제안값). 재검증도 실패하면 근거 없는 답변을 내보내거나 승인 단계로 보내지 않고 `no_result`와 `verification_failed` 사유로 종료한다.
8. 실험은 승인 전 초안을 평가하고 승인·이력 저장 부작용을 실행하지 않는다. 실제 서비스에서는 검증 통과 초안만 담당자 승인 interrupt와 승인 이력 저장으로 보낸다.

### Deep Agent 분석 출력 계약

Deep Agent는 최종 사용자 답변 대신 아래 구조화 메모를 반환한다. 구현 시 Pydantic 등 고정 스키마로 파싱하고 배열·문자열 길이와 최대 출력 토큰을 제한한다.

```json
{
  "issue_summary": "진단 내용과 코드에서 확인한 문제 요약",
  "candidate_fixes": [
    {
      "recommendation": "수정 방향",
      "evidence_chunk_ids": ["chunk-id"],
      "reasoning_summary": "근거와 코드의 연결 요약"
    }
  ],
  "retest_items": ["확인할 항목"],
  "unconfirmed": ["근거가 부족한 내용"]
}
```

각 `evidence_chunk_ids`는 현재 실행의 후보 청크 ID 부분집합이어야 한다. 서버가 모든 ID와 청크 메타데이터를 대조한다. ID가 후보에 있다는 사실만으로 내용이 해당 주장을 뒷받침한다고 간주하지 않는다. 공통 검증기는 최종 답변의 각 사실 주장과 인용의 근거 관계도 확인한다. `used_chunk_ids`처럼 모델이 스스로 사용했다고 보고한 목록은 증거로 신뢰하지 않는다.

### Edge Cases

| # | 상황 | 처리 방식 |
|---|---|---|
| EC-01 | `task`가 `map_standard` 또는 `recheck_items` | Deep Agent 호출 없이 기존 경로 유지 |
| EC-02 | 근거 부족 또는 범위 밖 질문 | 두 모드 모두 Deep Agent 호출 없이 동일하게 거절 |
| EC-03 | Deep Agent 요청 예산 소진 | `budget_exceeded` 기록, 부분 메모 폐기; 전체 비용 예산이 남았을 때만 공통 작성기로 폴백하고, 예산이 없으면 다음 요청을 중지 |
| EC-04 | Deep Agent 일시 호출 실패 | 공유 호출 예산 내에서만 재시도; 예산 소진 또는 오류 시 부분 메모를 폐기하고 전체 비용 예산이 남았을 때만 공통 작성기로 폴백 |
| EC-05 | 후보에 없는 청크 ID, 잘못된 스키마 또는 출처 생성 | 메모 전체 거부 후 정해진 폴백; 동일 사유와 상태 기록 |
| EC-06 | 후보에 있는 ID지만 내용이 주장을 뒷받침하지 않음 | 공통 검증기가 실패 처리; ID 부분집합 검사만으로 통과시키지 않음 |
| EC-07 | 검증 실패 | 고정된 후보 근거를 유지한 답변 수정 1회 후 재검증; 실패하면 `verification_failed`로 종료 |
| EC-08 | 검색 청크에 지시문 형태의 문장 포함 | 지시가 아닌 데이터로 취급하고 의심 플래그 기록 |
| EC-09 | SDK 기본 파일·셸·웹·하위 에이전트 도구가 노출됨 | 구성 오류로 실행 전 실패; 실험 모델에 해당 도구를 제공하지 않음 |
| EC-10 | 데모 모드 또는 가짜 모델 사용 | 결정적 응답을 사용하고 `demo=true`, 실제 공급자 요청·비용 0으로 기록; 공식 실측과 분리 |
| EC-11 | 사용자·프로젝트 간 상태 혼합 | 인증 정보 기준으로 사용자·프로젝트 namespace 분리; 클라이언트가 임의 `user_id`를 설정하지 못하게 함 |

## How

### 그래프와 기능 플래그

- `deep_agent_enabled`는 서버가 요청별 LangGraph runtime/context에 설정한다. 클라이언트 입력만으로 ON을 강제할 수 없게 하며 기본값은 `False`다.
- 플래그는 `task == "fix_plan"`이고 근거가 충분한 경우에만 적용한다.
- ON/OFF 평가는 공통 상류 상태의 복사본을 사용하고 평가 모드별 `thread_id`를 분리한다. 새 요청마다 `analysis_memo`, Deep Agent 상태, 이전 검증 결과를 초기화하며, OFF 경로에는 이전 실행 메모를 전달하지 않는다. 중단된 같은 요청을 interrupt에서 재개할 때는 해당 실행 상태를 유지한다.
- 검증 실패 재시도 횟수와 검색 재작성 횟수를 별도 State 필드로 관리한다. 둘의 상한은 서로 대체하지 않는다.

### SDK 및 도구 경계

- Deep Agents SDK는 기존 LangGraph 그래프 안에서 호출되는 분석 서브그래프로 사용한다. 1단계 구현에서 호환성을 확인한 버전은 `deepagents 0.7.32`, `langchain 1.4.7`, `langchain-core 1.7.3`, `langchain-openai 1.7.3`, `langgraph 1.2.18`, `langgraph-checkpoint-postgres 3.2.0`, `openai 3.41.0`이며 `backend/requirements.txt`에서 고정한다.
- Deep Agents SDK의 모델도 `backend/services/llm.py` 단일 경계를 통해 호출한다. 어댑터는 도구 호출 요청·응답, 구조화 출력, 모델 ID, 토큰·비용·지연을 보존해야 한다. 현재 `complete()`의 텍스트 반환만으로 충분하다고 가정하지 않는다.
- 현재 `llm.py`의 최대 재시도 설정을 Deep Agent에 그대로 중첩하지 않는다. Deep Agent 예산기는 모든 실제 공급자 요청 시도와 재시도를 합산해 최대 3회를 강제한다. 모델 라이브러리의 암묵적 재시도는 끄거나 같은 예산기에 연결한다. LangGraph `recursion_limit`은 그래프 단계 제한으로만 쓰며 모델 호출 상한 대용으로 쓰지 않는다.
- Deep Agent의 기본 `general-purpose` 하위 에이전트를 명시적으로 비활성화하고 사용자 정의 하위 에이전트도 두지 않는다. 기본 파일시스템·셸·웹 도구를 숨기거나 제거한다. 모델에 노출되는 도구 이름을 검사해 `read_candidate_chunk(chunk_id)`만 허용됐는지 확인한다.
- `read_candidate_chunk`는 해당 요청에 고정된 후보 목록에서만 조회한다. 임의 경로, Store 전체, 다른 사용자의 프로젝트, 외부 URL에 접근하지 못하게 한다.
- 이 실험의 ON 그래프는 G4의 “Supervisor와 하위 에이전트 2개 이상” 요건을 충족하지 않는다. 최종 제출 구조에는 전문 하위 에이전트 2개 이상의 책임·컨텍스트 경계·AC·시연 증거를 별도로 설계한다.

### 실험 변수 통제

- 고정: Supervisor 분류 결과, 기준 검색·필터, 후보 청크 ID·순서·본문 해시·메타데이터, 코퍼스 버전, 기본 답변 작성기, 검증기·기준, 재검색 상한, 입력 코드, 모델의 정확한 revision, 프롬프트 버전, 온도·출력 한도.
- 유일한 의도적 변경: `fix_plan` 답변 작성 전에 Deep Agent 구조화 메모를 추가하는 것.
- 짝지은 평가에서는 Supervisor·검색·근거 채점으로 만든 공통 상태를 한 번만 생성해 저장한 뒤 OFF/ON에 복제한다. 전체 E2E 비교는 별도 보조 결과로 표시한다.
- `retrieval_hash`는 안정적으로 정렬·직렬화한 후보의 ID, 순위, 본문 SHA-256, 인용 메타데이터, 코퍼스 버전과 검색 설정으로 계산한다. 해시가 다른 쌍은 주 비교에서 분리하고 원인을 기록한다.
- 모델 호출·재시도·캐시 적중·오류를 추적해 호출 시도 수와 성공 응답 수를 구분한다. Deep Agent 폴백 사례도 ON 배정 결과의 주 지표에 포함하며, 폴백 제외 분석은 보조 결과로만 제시한다.

### 상태와 추적

- State 후보: `task`, `code_snippet`, `retrieval_hits`, `retrieval_hash`, `corpus_version`, `rewrite_count`, `verification_retry_count`, `deep_agent_enabled`, `deep_agent_status`, `deep_agent_attempts`, `analysis_memo`, `draft`, `citations`, `verification_result`, `approved`.
- `user_id`와 `project_id`는 인증 정보에서 설정한다. 호출자가 임의로 제출한 사용자 ID를 신뢰하지 않는다.
- Langfuse에 최소한 다음을 기록한다: `case_id`, `experiment_arm`, 모델 ID와 revision, 프롬프트 버전/해시, `retrieval_hash`, 논리적 모델 단계 수, 실제 공급자 시도·성공 수, 입력·출력 토큰, 비용, 지연, 하위 에이전트 수(기대값 0), 폴백 여부·사유, 재작성·검증 재시도 횟수, 최종 평가 점수.
- 각 Deep Agent 모델 요청은 `backend/services/llm.py` 계측을 거쳐야 한다. 요청별 예산을 우회한 호출이 발견되면 구성 실패로 처리한다.
- 데모 모드 trace는 `demo=true`로 표시하며 실제 모델 평가·비용과 합산하지 않는다.

### 평가 설계

- 평가 시작 전에 `evals/PREREGISTER.md`에 주 지표, 기대 범위, 비용 상한, 상한 초과·폴백의 점수 처리, 반복 횟수를 등록한다.
- OFF/ON은 같은 동결 평가 문항의 같은 공통 상태를 사용한다. `evals/FROZEN.json`의 v1은 현재 30건이므로 예비 비교에는 쓸 수 있지만 G5의 50건 기준을 단독 충족하지 않는다. v1은 수정하지 않고, G5 공식 비교 전에 관련·비관련 균형을 맞춘 별도 v2를 동결한다.
- 주 결과는 배정된 전체 문항 기준으로 OFF와 ON을 짝지어 보고한다. ON 폴백·오류 문항을 제외하지 않고, 폴백 성공률 및 Deep Agent 정상 완료 문항만의 분석은 별도 보조 지표로 제시한다.
- 주요 품질 지표: 정답 근거 문서/항목 일치 인용 정확도, 인용 없는 사실 주장 수, 수정 제안의 근거 적합성, 재검사 항목 커버리지, 관련 질문 오거절률, 비관련 질문 거절률.
- 효율 지표: 실제 공급자 요청 시도·성공 수, 입력·출력 토큰, 비용, p50/p95 지연, 폴백·검증 실패 비율.
- 평가 실행은 승인 전 초안만 읽고 Store의 승인 이력에 쓰지 않는다. 배치 도구를 재실행해도 같은 case-arm 결과가 중복 저장되지 않도록 평가 결과 키를 멱등 처리한다.

## AC

**AC-01 · OFF는 Deep Agent를 호출하지 않는다**
- GIVEN: 근거가 충분한 `fix_plan` 요청과 서버 runtime `deep_agent_enabled=False`
- WHEN: 그래프를 실행
- THEN: Deep Agent 모델·도구 호출 수가 0이고 공통 답변 작성기와 검증기로 진행한다.

**AC-02 · ON은 동일 작성기와 검증기를 사용한다**
- GIVEN: 같은 입력·검색 상태와 서버 runtime `deep_agent_enabled=True`
- WHEN: 그래프를 실행
- THEN: 구조화 분석 메모가 같은 답변 작성기와 검증기에 전달된다.

**AC-03 · 검색 근거 스냅샷이 일치한다**
- GIVEN: 같은 `case_id`를 OFF와 ON으로 실행
- WHEN: 공통 검색 준비를 완료
- THEN: 본문 해시·순서·메타데이터·코퍼스 버전을 포함한 `retrieval_hash`가 일치한다.

**AC-04 · 기능 범위를 지킨다**
- GIVEN: `task`가 `map_standard` 또는 `recheck_items`, 근거 부족, 범위 밖 요청 중 하나
- WHEN: `deep_agent_enabled=True`로 실행
- THEN: Deep Agent 호출 수는 0이고 기존 종료 경로를 따른다.

**AC-05 · 실제 요청 시도 상한을 지킨다**
- GIVEN: Deep Agent 실행과 재시도 필요 상황
- WHEN: Deep Agent가 모델을 호출
- THEN: 해당 요청을 위한 모든 공급자 요청 시도와 재시도를 합쳐 최대 3회이며, 다음 시도 전에 `budget_exceeded`로 종료한다.

**AC-06 · SDK 도구를 허용 목록으로 제한한다**
- GIVEN: 실험용 Deep Agent를 생성
- WHEN: 모델에 등록된 도구를 검사
- THEN: `read_candidate_chunk`만 노출되고 파일 수정·경로 탐색·셸·웹·하위 에이전트 도구는 노출되지 않는다.

**AC-07 · 분석 출력과 인용을 검증한다**
- GIVEN: 잘못된 스키마, 후보 밖 ID 또는 주장을 뒷받침하지 않는 인용이 포함된 메모/답변
- WHEN: 검증기를 실행
- THEN: 해당 내용을 승인·응답 경로로 통과시키지 않고 실패 상태와 사유를 기록한다.

**AC-08 · 검증 재시도는 검색 재시도와 분리된다**
- GIVEN: 최초 답변 검증 실패
- WHEN: 수정·재검증을 수행
- THEN: 고정된 검색 근거를 유지하고 최대 1회만 수정하며, 재실패 시 `no_result`와 `verification_failed`로 종료한다.

**AC-09 · 승인 전 이력에 쓰지 않는다**
- GIVEN: 실험용 검증 초안 또는 실제 서비스의 승인 대기 초안
- WHEN: 담당자가 아직 승인하지 않음
- THEN: 승인 완료 이력에 저장되지 않는다. 실험 runner는 승인·저장 부작용을 호출하지 않는다.

**AC-10 · ON/OFF 상태가 섞이지 않는다**
- GIVEN: 같은 사용자의 같은 평가 문항을 OFF와 ON으로 실행
- WHEN: 각 분기의 그래프 상태를 저장
- THEN: 평가 모드별 `thread_id`가 분리되고 새 요청의 OFF 경로에는 이전 `analysis_memo`·검증 결과가 나타나지 않으며, 중단된 동일 요청 재개 상태는 보존된다.

**AC-11 · 폴백과 데모를 실제 ON 성공으로 숨기지 않는다**
- GIVEN: Deep Agent 오류·예산 초과 또는 `DEMO_MODE=1`
- WHEN: 결과를 집계
- THEN: 폴백은 ON 주 결과에 남고 별도 사유로 집계된다. 데모 호출은 `demo=true`, 공급자 요청·비용 0으로 실제 평가와 분리된다.

**AC-12 · 비용 상한에서 배치를 멈춘다**
- GIVEN: 다음 모델 요청의 예상 비용이 사전 등록한 평가 한도 또는 공용 키의 남은 $30 예산을 초과
- WHEN: 다음 모델 요청을 시작하려고 함
- THEN: 요청 전에 평가 실행을 중지하고 완료·미완료 case-arm을 기록하며, 공용 키의 $30 예산을 초과하지 않는다.

## 공식 문서

선택한 `deepagents 0.7.32` 버전에 맞춰 API를 확인했다. 의존성 버전 변경 시 도구·재시도 동작을 다시 검토한다.

- [Deep Agents SDK 개요](https://docs.langchain.com/oss/python/deepagents/overview)
- [Deep Agents 도구·미들웨어 구성](https://docs.langchain.com/oss/python/deepagents/customization)
- [하위 에이전트 기본 동작과 비활성화](https://docs.langchain.com/oss/python/deepagents/subagents)
- [LangGraph 재귀 제한](https://docs.langchain.com/oss/python/langgraph/graph-api#recursion-limit)
