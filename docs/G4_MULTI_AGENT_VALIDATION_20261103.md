# G4 멀티에이전트 경로 검증 기록 (2026-11-03)

## 대상과 범위

- 대상 폴더: `2.프로젝트_폴더/proj3-d`
- 최초 통합 검증 스냅샷: `feat/eval-dataset-v2` (`3a65811` 기준)
- PR 검증 기준: `origin/main` (`6a6c027`)에서 분리한 `docs/g4-stage5-validation`, G4 두 번째 전문 에이전트의 Deep Agents SDK 통합 포함
- 반영한 G4 구현 기준: `feat/g4-budget-failure` 커밋 `791793e` (단계 0–4)
- 검증 범위: 서버 라우팅 설정, 전문 에이전트 순차 실행, 조치·재검사 전문 에이전트의 Deep Agents SDK 연결, 공통 검색 스냅샷·LLM 호출 예산, 읽은 후보만 인용하는 출력 검증, 실패 시 결과 폐기, 최종 workflow trace
- 이 검증은 모델 답변 품질이나 검색 성능을 측정하지 않는다. 실모델/API 호출과 평가셋 실행은 하지 않았다.

## 확인된 동작

- `MULTI_AGENT_ENABLED`는 서버 설정이며 기본값은 OFF다. 실제 모드에서 독립 실행 경로인 `DEEP_AGENT_ENABLED`와 동시에 설정하면 요청 경로를 구성 오류로 거부한다. G4 경로가 켜지면 조치·재검사 전문 에이전트는 별도 Deep Agent 플래그 없이 Deep Agents SDK를 내부에서 사용한다. 데모 모드는 독립 플래그를 무시하고 기록 응답을 재생한다.
- 근거가 충분한 `fix_plan` 요청만 G4 하위 그래프로 들어간다. 기준·근거 전문 에이전트와 조치·재검사 전문 에이전트는 순차 실행되며 같은 `retrieval_hash`를 쓴다.
- Deep Agent SDK는 기존 G4 read-only 후보 청크 도구만 받고, 각 수정안·재검사 인용이 실제로 읽은 후보 ID인지 확인한다. 원문 프롬프트 캡처는 끄고 SDK의 일반 목적 내부 하위 에이전트·파일·셸·웹 도구도 비활성화한다.
- 두 전문 에이전트, G4 내부 Deep Agent SDK 호출, 앞선 workflow 모델 호출은 같은 `workflow_run_usage` 예산을 공유한다. 예산이 이미 소진된 경우 공급자 모델을 초기화하지 않고, 부분 결과를 버린 뒤 `no_result`로 종료한다. 단일 작성기로 폴백하거나 승인 interrupt로 가지 않는다.
- `DEMO_MODE`에서는 실제 SDK를 실행하지 않고 기존 G4 recorded response를 재생한다. workflow root trace에는 멀티에이전트 상태·시도 수·allowlist 오류 코드가 추가되고, 전문 에이전트 노드 trace에는 역할별 상태와 실제 공급자 호출량이 기록된다. 사용자 입력·프롬프트·원문 청크는 이 요약에 포함하지 않는다.

## 검증 결과

| 검증 | 결과 |
|---|---|
| G4 통합·어댑터·흐름·API 설정·Langfuse·배포 설정 관련 테스트 6개 파일 | 81 passed |
| G4 Deep Agent SDK 하위 에이전트·G4 어댑터·흐름 테스트 | 15 passed |
| `git diff --check` | 통과 |
| 단계 4 PR #148 CI | 통과 |
| 단계 4 PR #148 비밀정보 검사 | 통과 |
| 최신 main 기반 전체 테스트 (`6a6c027` + G4 Deep Agent 통합) | 277 passed, 1 skipped |

처음에는 `tests/test_deep_agent_eval.py::test_paired_case_uses_server_context_and_resets_each_arm`가 `DEMO_MODE=0` 환경에서 데모 결과를 기대해 실패했다. 앱 설정은 변경하지 않고 테스트에서만 `DEMO_MODE=True`를 명시해 환경 의존성을 제거했다. 이 수정 후 해당 테스트와 전체 테스트가 통과했다. G4 통합은 모의 SDK로 검증했으며 실모델/API 호출은 하지 않았다. `origin/main`의 `6a6c027`에서 분리한 PR 후보에서 G4 관련 15개 테스트와 전체 277 passed, 1 skipped를 확인했다.

PR #148의 CI는 G4 단계 0–4 브랜치에서 통과했다. 이는 대상 폴더의 별도 미커밋 평가 변경까지 포함한 전체 테스트 결과를 대신하지 않는다.

## 동결 범위와 남은 확인

- `evals/FROZEN.json`, v1 평가셋, 코퍼스, 모델·프롬프트 설정은 변경하지 않았다.
- 전체 G4 제출 게이트는 이 경로 테스트 통과만으로 완료되지 않는다. 두 평가 계정의 대화·기억 분리와 단일·멀티 사용자 시연/비교 증거는 별도 확인이 필요하다.
- 전체 테스트 통과 후 요청된 세 로컬 작업폴더(`proj3-d-code-optional`, `proj3-d-g4-multi-agent`, `proj3-d-g4-subagent-config`)를 제거했다. Git 브랜치와 GitHub PR은 삭제하지 않았다.
