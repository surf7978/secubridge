# Java·MyBatis 조치·제출 준비 구현 기록

2026-10-30. Spec: [submission-workflow](specs/submission-workflow.md). 로컬 구현이며 공개 사이트·GCP 배포·운영 DB 변경은 하지 않았다.

## 사용 흐름

`/demo` → **조치 작업 공간**에서 업무 프로젝트를 만든다. 현재 승인 정책은 명시적 `OWNER_ONLY`: 생성자만 조회·수정·다운로드·승인할 수 있다. 기존 샘플 대시보드와 저장되는 업무 데이터는 구분된다.

환경·적용 기준 → 지적사항과 수정 전 버전·파라미터 위치/타입 → 조건 질문 → 기존 공식 코퍼스 검색 → 근거 선택·수정안 → 실제 코드 등록 → 재검사 증빙 → 담당자 검토·승인 → 제출 준비 검사 → Markdown 결과서 순서다. **조치결과서** 화면에서도 현재 업무 프로젝트의 검사·출력이 가능하다. 기존 샘플 다운로드는 그대로 샘플로 표시된다.

실제 모델 미연결 시 생성 결과를 제공하지 않는다. 담당자가 수정안을 직접 입력할 수 있다. 사용자 첨부는 성공으로 신고해도 `USER_PROVIDED_UNVERIFIED`이며 수행자 이름도 미검증 신고값이다. 시스템이 계산하는 코드 해시·버전 일치와 검사 실행·성공 여부는 별개다. 현재 자동 재검사 공급자가 없으므로 해당 항목은 미확인으로 유지된다. 승인도 보안 적합 판정이 아니다. 미완료 상태에서는 그 내용이 표시된 초안을 출력한다.

## 기존 구성에서 확인한 사실

- FastAPI는 안내·헬스·준비도·UI 제공만 구현되어 있었고 업무 라우터가 없었다. `backend/auth.py`의 신원 공급자는 미구현이었다.
- 공개 Sites는 ChatGPT 인증·D1 프로필을 사용한다. 팀 저장소에는 #114에서 추가한 입력 검증 handler만 있으며 Sites 인증 공급자·D1 저장 어댑터 전체는 포함하지 않았다. Sites 신원이 Python API까지 전달되는 신뢰 계약도 없다. 기존 계정·배포·D1 스키마를 교체하지 않았다.
- BM25 `backend/rag/retrieve.py`, 실제 OpenRouter 경로 `backend/services/llm.py`, 본문을 기록하지 않는 Langfuse 관측 계층을 재사용한다. LangGraph 업무 그래프는 연결 전이며 이번의 명확한 검사 판단은 LLM/그래프가 아닌 일반 서버 코드로 수행한다.
- 설정값을 출력하지 않고 유무만 확인했다. Langfuse/GCP 관련 설정과 `DATABASE_URL` 존재가 업무 인증·업무 데이터 연결을 뜻하지 않는다. 모델 API 키는 확인 시점에 없었다. 운영 DB에는 연결하지 않았다.

## 서버 경계·저장·규칙

- `/api/workflow/projects`, 프로젝트 상세, `actions/{action}`, 권한 검사 `artifacts/{id}`, `sources/{citation_id}`, `sources/{citation_id}/pdf`를 추가했다.
- `environment/finding/retrieve/proposal/generate/actual/retest/citation_review/approve/inspect/report` 작업. 호출마다 `expected_version`, `request_id`, `data`를 받는다. 요청 본문의 사용자·승인자 ID는 허용하지 않는다.
- 인증은 서버가 주입한 `app.state.workflow_identity_provider(request) -> str | None`에서만 받는다. 서명·발급자·대상·유효기간 등을 확인한 신뢰 가능한 기존 인증 어댑터를 연결해야 한다. 클라이언트의 신원 헤더를 직접 사용하는 구현은 아니다. 공급자 미연결 503, 미인증 401, 다른 소유자 403, 오래된 버전/동일 키 다른 내용 409다.
- 로컬 개발 전용 스위치는 loopback 주소·클라이언트에 한하며 전달 프록시 헤더를 거절한다. 실제 배포에 이 모드를 켜지 않는다. CORS를 열지 않았고 같은 Origin의 JSON 쓰기, 본문 1.6MB 제한을 적용했다.
- SQLite는 `output/workflow/workflow.sqlite3`에만 저장하며 기존 `DATABASE_URL`을 읽지 않는다. `001_workflow.sql`은 새 접두사 테이블을 추가하는 로컬 마이그레이션이다. 기존 테이블·데이터를 삭제하거나 운영 DB에 적용하지 않았다. **Cloud Run의 다중 인스턴스·장기 저장용 운영 어댑터가 아니다.** 해당 운영 저장소 연결과 마이그레이션 검토는 남아 있다.
- `BEGIN IMMEDIATE`와 버전 비교로 수정·첨부·승인을 하나의 트랜잭션에 저장한다. 요청 키/본문 해시로 중복 적용을 방지한다. 버전 스냅샷, 승인, 재검사, 준비 검사, 보고서 파일은 이력으로 보존한다. 업무 내용 해시에 검사·출력 이력 자체를 넣지 않아 승인·검사가 스스로 무효화되지 않도록 했다.
- 실제 코드 SHA-256은 서버가 정확한 UTF-8 내용으로 계산한다. 이전 재검사 결과가 현재 코드에 자동 승계되지 않는다. 환경·지적사항·수정안 변경에 대한 적용 대상도 별도로 대조한다.
- 필수 필드·조건 질문·출처 형식별 위치·검사 항목은 `backend/workflow/rules/java_mybatis_sql_v1.json`에 모았다. 결과에는 네 상태, 이유, 보완 방법, 화면 이동 대상, 규칙 버전·해시, 수행자, 시각, 대상 버전·내용 해시가 있다. 규칙 변경 시 버전도 올려야 한다.
- 인용 ID는 현재 검색 회차의 실제 청크 집합에 속해야 한다. 청크 내용 해시도 확인한다. ID 존재와 주장 지지는 별도이며 후자는 현재 수정안에 연결된 담당자 검토를 기록한다. 판본이 없는 자료에 수집일을 판본처럼 채우지 않는다. 원문·판본·위치가 부족하면 미확인이다.
- 공개 출처는 HTTP(S)만 링크한다. 비공개 자료는 프로젝트 소유권 검사를 거쳐 읽으며 외부 주소를 노출하지 않는다. PDF는 안전한 corpus 하위 경로의 원본 존재·시그니처·파일 해시까지 맞을 때만 제공한다. 미연결 PDF에 가짜 페이지 버튼을 제공하지 않는다.
- 증빙은 최대 1MB, DB BLOB에 UUID로 저장한다. 파일명은 정리된 표시 텍스트로만 사용하며 다운로드 헤더는 서버 생성 이름이다. 코드를 실행하거나 첨부 내용을 검사 도구로 실행하지 않는다. 화면은 `textContent/value`, Markdown은 입력보다 긴 백틱 펜스로 안전하게 출력한다.
- 모델 호출은 명시적으로 활성화할 때만 기존 `llm.complete`를 사용한다. 원문·코드·프롬프트를 Langfuse에 넣지 않고 숫자 사용량만 기존 허용 경로로 보낸다. 모델 오류 본문을 사용자 응답이나 로그에 복사하지 않는다. 기존 호출의 총 3회 상한을 유지한다. 생성 중에는 로컬 쓰기 트랜잭션을 유지하므로 다른 쓰기가 대기할 수 있다. 운영 연결 시 작업 큐/예약 버전 방식의 별도 검토가 필요하다.

## 로컬 실행·검증

PowerShell, 저장소 루트에서 명시적으로 개발 신원을 설정한다. 이는 실제 로그인 검증을 대체하지 않는다.

```powershell
$env:WORKFLOW_LOCAL_AUTH='1'
$env:WORKFLOW_DEV_USER='local-reviewer'
$env:LANGFUSE_ENABLED='0'
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8767 --no-access-log
```

주소: `http://127.0.0.1:8767/demo`. 모델은 별도로 `WORKFLOW_LLM_ENABLED=1`, `WORKFLOW_LLM_MODEL`, 실제 키, 프로세스 시작 전 `DEMO_MODE=0`이 필요하다. 설정명만 기록하며 비밀값은 저장하지 않는다. 현재 실제 모델 실행은 검증하지 않았다.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pytest -q --basetemp=tmp/pytest-workflow
.\.venv\Scripts\python.exe -X utf8 evals/freeze.py --check
node --test tests/ui-theme.test.cjs tests/account-auth.test.mjs tests/bridge-interaction.test.mjs
```

브라우저 테스트는 `tests/workflow-browser.cjs`. Playwright 개발 의존성은 `tmp/browser-qa`, 다운로드·스크린샷·실행 결과는 `output/workflow-verification`에 있다. Chrome을 사용했으며 로컬 실제 코퍼스를 검색했다. 모델 호출은 미실행, 증빙은 사용자 등록이며 자동 코드 검사를 실행했다고 표시하지 않았다.

검증 결과: Python **81개**, 기존 Node **22개** 통과. 브라우저의 전체 입력→검색→수정→증빙→승인→준비 검사→실제 파일 다운로드, 새로고침 복원, 승인 후 변경, 라이트/다크·390px 레이아웃 확인. 페이지 JS 오류 0. 동결 해시 검사 통과. 모델 반환의 가짜 인용·오류 유출은 모의 모델 단위 테스트로 확인했다. 실제 인증·실제 모델·자동 재검사·운영 DB 검증을 통과했다고 주장하지 않는다.

동결 v1 전체 검색 평가도 실행했지만 `ModuleNotFoundError: sentence_transformers`로 중단되었다. 기존 Dense 평가기는 MPS 전용 설정이다. 이를 임의 교체하는 검색 실험은 하지 않았다. **검색 품질 재측정 미완료이며 점수 향상을 주장하지 않는다.** 기존 평가셋·해시는 수정하지 않았다.

## 바탕화면 파일과 남은 연결

세 대상은 읽기만 했다. `secubridge-auth-starter`는 기존 Sites 빌드 작업 공간이며, 두 tar 파일은 동일 Sites 프로젝트의 dist 스냅샷(99/101개 항목)이다. 현재 저장소에는 계정 소스 오버레이만 있고 전체 starter는 별도로 남아 있다. 이들은 Python 업무 인증·권한·저장 구현이 아니므로 통합하지 않았다. 외부 코드 복사, 추출, 파일 이동·삭제·수정이 없다. 읽기 전용 감사 결과는 `output/workflow-verification/desktop-audit.json`에 있다.

남은 연결은 기존 로그인→FastAPI 검증 신원 계약, 운영 영속 DB·협업 승인 정책, 실제 모델 키/모델 선택과 품질 평가, 자동 재검사 도구, 공식 문서 판본·위치 확인 및 필요한 원본 PDF다. 기존 공개 사이트에 반영하는 배포도 하지 않았다. Word는 기존 출력이 Markdown이어서 도입하지 않았으며 HWP 직접 생성을 지원하지 않는다.

작업 브랜치는 `feat/submission-workflow`. 최신 origin/main을 fetch했고 커밋 차이는 0인 상태에서 작업했다. 기존 UI·계정의 미추적 선행 작업이 다수 있어 이를 임의로 커밋에 포함하지 않았다. GitHub CLI·PR용 인증이 현재 환경에 없어 원격 PR은 생성하지 않았다. PR 전에는 선행 UI 기준선을 별도 정리하고 계약/저장·근거/수정 지원·검사/출력·API/권한·UI·검증으로 나누어 각 변경 400줄 이하로 순서대로 리뷰해야 한다. main push·병합·실제 배포는 없었다.
