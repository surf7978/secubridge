# Spec — LangGraph 실서비스 API·LLM·체크포인터 연결

## Why

- **페르소나**: 프로젝트에서 보안약점 조치 초안을 만들고 담당자 승인을 받는 개발자·검토자.
- **상황**: 4단계에서는 그래프 제어 흐름과 주입형 adapter만 준비됐다. HTTP 요청, 실제 공통 LLM adapter, 프로세스 수명주기형 PostgreSQL checkpointer가 연결되지 않았다.
- **문제**: 그래프를 앱에서 실행할 수 없고, interrupt 승인 뒤에도 안전하게 재개할 API 경계가 없다.
- **측정 지표**: API 상태·오류, LLM 공급자 요청 수, `retrieval_hash`, 승인 전/후 저장 여부, 체크포인트 재개 결과.

## Goal

- **해결 목표**: 인증된 요청이 동일한 OpenRouter ChatModel 기반 역할 adapter를 거쳐 그래프를 실행하고, PostgreSQL checkpoint로 담당자 승인 interrupt를 재개한다.
- **성공 기준**:
  - 허용된 `map_standard`, `fix_plan`, `recheck_items` 작업만 API에서 시작한다.
  - 요청 입력의 프로젝트 범위는 검증된 JWT claim과 일치해야 한다. 클라이언트가 사용자 ID나 Deep Agent 토글을 지정할 수 없다.
  - 기본 작성기·근거 판정·질의 재작성·검증은 `backend/services/llm.py`의 동일한 모델 설정을 사용한다. Deep Agent는 기존 요청당 최대 3회 상한을 지킨다.
  - 공통 LLM 노드 요청은 요청당 최대 9회로 제한한다. 상한 초과는 안전한 오류 응답으로 종료한다.
  - PostgreSQL checkpoint 설정은 프로젝트·실행별로 격리되고, 같은 프로젝트의 검토자 권한을 가진 사용자가 승인 대기 상태를 재개한다.
  - 승인 기록에는 요청자와 실제 검토자를 구분해 저장하며, 동일 초안 승인은 중복 기록하지 않는다.
- **Out of Scope**: JWT 발급/로그인 UI, 인증 공급자 운영·프로젝트 멤버십 DB, 배포·운영 시크릿 발급, 공식 평가 점수 산출, 새 검색 인덱스·코퍼스 작업.

## What

### Happy Path

1. 사용자가 Bearer JWT와 `project_id`, 작업 유형, 지적사항, 선택적 Java 코드 조각을 보낸다.
2. 서버가 JWT 서명·만료·주체·프로젝트 접근을 확인해 `Scope`를 구성한다.
3. FastAPI가 서버에서 실행 ID와 LLM 사용량 budget을 만들고 runtime context의 Deep Agent 토글을 설정한다(기본 OFF).
4. 그래프가 같은 `OPENROUTER_CHAT_MODEL` 설정으로 근거 채점·필요한 질의 재작성·역할별 답변·검증을 수행한다. LLM 호출은 서비스 어댑터를 통과한다.
5. 근거 부족은 `no_result`; 검증 실패 후 최대 한 번 수정하고 재실패하면 승인 interrupt에 가지 않는다.
6. 검증 초안은 PostgreSQL checkpoint에 저장되어 `pending_approval`과 실행 ID를 반환한다.
7. 프로젝트 검토자 JWT가 같은 실행을 승인하면 interrupt를 재개하고 승인 이력에 검토자·프로젝트·초안·시각을 멱등 기록한다.

### Edge Cases

| # | 상황 | 처리 방식 |
|---|---|---|
| EC-01 | JWT 누락·만료·서명 오류 | 401, 그래프·DB 접근 없음 |
| EC-02 | 요청 프로젝트가 JWT 허용 프로젝트 밖 | 403, 체크포인트 조회 전에 종료 |
| EC-03 | `AUTH_SECRET`, 모델, DB 설정 누락 | 적절한 구성 요소 이름을 가진 503; 비밀·예외 원문은 응답에 넣지 않음 |
| EC-04 | 잘못된 task·입력 길이 초과 | 422, LLM 호출 없음 |
| EC-05 | 모델 호출 상한 소진 | 429, 추가 공급자 요청 없음 |
| EC-06 | Deep Agent OFF 또는 대상 외 task | Deep Agent 요청 0회, 공통 역할 경로 |
| EC-07 | 검토자 권한·프로젝트 범위 또는 draft ID가 맞지 않음 | 403/409, interrupt 재개·이력 저장 없음 |
| EC-08 | 이미 처리한 승인 요청 재전달 | 저장은 멱등 처리하고 현재 checkpoint 결과를 반환 |
| EC-09 | `DEMO_MODE=1` | 공급자 호출·승인 저장 없이 demo 모드로 명시; live 결과로 표시하지 않음 |

## How

- `POST /v1/remediation/answer`는 `project_id`, `task`, `finding_text`(최대 4,000자), `code_snippet`(선택, 최대 8,000자)를 받는다. 실행 ID는 서버가 생성한다.
- `POST /v1/remediation/answer/{execution_id}/approval`은 `project_id`, `draft_id`, strict boolean `approved`를 받는다. 실행 ID·현재 draft·JWT 범위를 대조한다.
- HS256만 허용하는 PyJWT 검증을 사용한다. `AUTH_SECRET`은 서버 환경에서만 읽고 최소 32바이트, JWT는 `sub`, `exp`, `project_ids`를 포함해야 한다. 승인 endpoint에는 `project_reviewer` role이 필요하다. JWT 발급은 외부 신뢰된 issuer의 책임이다.
- 모든 LLM adapter는 `create_chat_model()`과 `LLMRunUsage.callback_handler()`를 사용한다. OpenRouter SDK 재시도는 이미 비활성화되어 있으며 Deep Agent와 공통 모델 예산은 별도로 제한한다.
- 앱 lifespan에서 `DATABASE_URL`과 OpenRouter 설정을 확인한 뒤 `ConnectionPool`과 `PostgresSaver`를 만들고 `.setup()` 후 그래프를 컴파일한다. 종료 시 pool을 닫는다. checkpoint 직렬화는 허용된 기본 타입만 사용하도록 strict msgpack을 켠다.
- 승인 이력은 별도 테이블에 `draft_id` unique/primary key, 요청자 ID, 검토자 ID, 프로젝트 ID와 승인 초안을 기록한다. 원문·청크 본문·프롬프트는 Langfuse metadata에 기록하지 않고 `retrieval_hash`만 metadata에 남긴다. 실제 LLM 생성이 실행되면 generation observation에는 공급자에게 전달한 messages와 반환 메시지를 별도 input/output으로 저장하며, 여기에 원문이 포함될 수 있다.
- `.env`를 앱 시작 시 로드한다. `.env.example`의 값을 실제 설정으로 가정하지 않는다.

## AC

- **AC-01 · 권한 범위**: 유효 JWT의 `sub`와 허용된 프로젝트만 Scope로 사용하고, 요청이 다른 프로젝트면 403이며 검색·checkpoint 조회가 없다.
- **AC-02 · LLM 경계**: 모든 live model call은 OpenRouter ChatModel adapter와 usage callback을 통과하며, `DEMO_MODE`는 공급자 요청을 만들지 않는다.
- **AC-03 · Deep Agent 토글**: 서버 설정 OFF 또는 대상 외 task는 Deep Agent를 호출하지 않는다.
- **AC-04 · 체크포인트와 재개**: 승인 대기 초안은 프로젝트·실행 ID로 checkpoint에 저장되고, 같은 프로젝트의 검토자 권한 JWT로 재개할 수 있다.
- **AC-05 · 승인 경계**: 검증 통과 전·초안 ID 불일치·검토자 권한 부재 시 승인 이력 저장이 발생하지 않는다.
- **AC-06 · 요청 상한**: 공통 LLM 호출은 최대 9회, Deep Agent는 최대 3회이며 상한에서 다음 공급자 요청을 차단한다.
- **AC-07 · 구성 오류**: DB·모델·인증 설정이 없으면 health 응답은 유지되고 workflow API는 비밀을 드러내지 않는 503을 반환한다.
