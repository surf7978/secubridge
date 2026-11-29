# SecuBridge 포트폴리오 실행 가이드

| 실행 환경 | 확인할 내용 | 저장소 |
| --- | --- | --- |
| 로컬 Docker Compose | 기록된 응답을 사용하는 팀 업무 데모와 상태 API | 로컬 PostgreSQL 컨테이너와 데모 실행 상태 |
| 개인 공개 Modal | 비로그인 검색, 실제 에이전트의 조치안, 관리자 승인 | 공개 청크 파일과 브라우저별 Modal Dict |
| 개인 업무 화면 검증 | 합성 지적사항, 수정·재검사 증빙, 재승인과 결과서 | 개인 Supabase PostgreSQL |

팀 Cloud Run 배포와 당시 시연은 [팀 프로젝트 이력](TEAM_PROJECT_HISTORY.md)에서 확인합니다.

## 로컬 실행

Docker Desktop을 실행하고 저장소 루트에서 시작합니다. 새 작업 폴더의 Compose는 `DEMO_MODE=1`을 기본값으로 사용합니다. 기본 서비스는 로컬 pgvector/PostgreSQL과 FastAPI입니다.

```powershell
docker compose up -d --build
docker compose ps
curl.exe -fsS http://localhost:8000/health
curl.exe -fsS http://localhost:8000/scaffold/status
```

- [로컬 데모](http://localhost:8000/demo)는 팀 업무 화면의 진입점입니다. [API 문서](http://localhost:8000/docs)에서 로컬 API를 확인합니다.
- `/health`의 `status`가 `ok`, `/scaffold/status`의 `model`이 `demo_replay`이면 키 없는 데모가 준비된 상태입니다.
- API가 준비 중이면 `docker compose logs --tail 60 api db`로 기동 상태를 확인합니다. 종료는 `docker compose stop`을 사용합니다. 데이터 Volume을 보존한 채 컨테이너를 정리하려면 `docker compose down`을 사용합니다. [Docker Compose 문서](https://docs.docker.com/reference/cli/docker/compose/down/)

### 로컬 테스트

Python 3.12로 저장소 루트에서 실행합니다. 테스트와 오프라인 점수 게이트에 필요한 패키지는 `backend/requirements-dev.txt`에서 설치합니다.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
$env:LANGFUSE_ENABLED = "0"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe evals/ci_eval_gate.py
```

`ci_eval_gate.py`는 동결 v2 해시와 BM25 표본 점수를 점검합니다. 유료 모델 비교의 수치와 조건은 [팀 평가 리포트](../EVAL_REPORT.md)와 [소개 페이지](https://secubridge-portfolio.vercel.app/portfolio#evaluation)에 기록했습니다.

## 개인 공개 Modal 배포

Modal의 인증된 로컬 프로필과 GPU 사용 권한이 필요합니다. PowerShell에서 `$env:MODAL_PROFILE = "YOUR_PROFILE"`을 실행하고 이후 명령을 같은 셸에서 실행합니다. `YOUR_PROFILE`에는 본인 워크스페이스 프로필을 넣습니다. 현재 배포의 모델 앱은 `secubridge-model`, 공개 웹과 워커는 `secubridge-portfolio`입니다. [Modal CLI 안내](https://modal.com/docs/guide/getting-started) · [프로필 설정](https://modal.com/docs/sdk/py/latest/config)

1. `data/chunks.jsonl`, `data/manifest.jsonl`, `evals/dataset_v2.jsonl`과 `frontend/ui/portfolio/` 자산을 준비합니다. 검색 인덱스와 동결 문항은 이 파일에서 읽습니다.
2. 가중치 Volume `secubridge-model-weights`에 고정 리비전의 모델을 준비하고 비공개 모델을 배포합니다.

   ```powershell
   modal run -m scripts.modal_secubridge_model::download_weights
   modal deploy -m scripts.modal_secubridge_model
   ```

3. 모델 앱과 같은 Modal 환경에 아래 시크릿을 등록합니다. 실제 값은 Modal 시크릿에 입력합니다. [Modal 시크릿 안내](https://modal.com/docs/guide/secrets) · [모델 프록시 토큰 방식](https://modal.com/docs/guide/webhook-proxy-auth)

   | Modal 시크릿 이름 | 입력할 변수 |
   | --- | --- |
   | `secubridge-model-client` | `MODAL_CHAT_MODEL`은 코드의 모델명인 `Qwen/Qwen3-8B`, `MODAL_LLM_BASE_URL`은 모델 배포 주소에 `/v1`을 붙인 HTTPS 주소, `MODAL_LLM_API_KEY`는 Modal 프록시 토큰의 ID와 시크릿을 점으로 연결한 값 |
   | `secubridge-langfuse-jp` | `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`에 Langfuse 일본 리전 프로젝트의 키와 URL `https://jp.cloud.langfuse.com` |

4. 공개 웹을 배포하고 CLI에 출력된 주소에서 `/health`, `/portfolio`, `/demo`를 엽니다.

   ```powershell
   modal deploy -m scripts.modal_secubridge
   ```

5. 로그인하지 않은 새 브라우저에서 XSS 또는 SBOM 예시로 검색합니다. 청크 본문을 확인하고, 실제 초안의 인용을 펼친 뒤 관리자 승인을 진행합니다. 승인 화면을 새로고침해 상태가 유지되는지 확인합니다. Langfuse에서는 실제 호출과 승인 재개가 같은 트레이스에 표시되는지 확인합니다.

공개판은 예시 질문으로 그래프를 새로 실행합니다. 검증된 초안이 없으면 상태 안내와 검색된 청크를 확인합니다. 브라우저별 진행 상태·초안·승인 결과는 `secubridge-portfolio-live-v1`에 저장합니다. 현재 안내는 첫 실행 약 2~3분이며 GPU는 유휴 상태에서 자동 종료됩니다. [현행 공개 동작](specs/modal-live-rag-langfuse.md) · [첫 실행 측정](specs/modal-cold-start.md)

### 포트폴리오 공개 주소

공유 주소는 [SecuBridge 포트폴리오](https://secubridge-portfolio.vercel.app/portfolio)입니다. Vercel의 `secubridge-portfolio` 프로젝트에서 공개 페이지, 자산, 체험 API를 기존 Modal 웹 앱으로 전달합니다. 라우팅을 수정할 때는 `deploy/portfolio-url/`만 배포합니다. 원본 점검에는 [Modal 직접 주소](https://surf7978--secubridge.us-east.modal.run/portfolio)를 사용합니다. [공개 주소 사양](specs/short-portfolio-url.md)

익명 승인 상태는 브라우저 쿠키로 조회합니다. 이전 주소에서 시작한 체험을 이어서 보려면 같은 주소를 다시 엽니다.

### 운영 확인과 중지

```powershell
modal app logs secubridge-portfolio --tail 30
modal app logs secubridge-model --tail 30
```

공개 주소를 내릴 때는 Modal에서 대상 환경의 `secubridge-portfolio`를 중지합니다. 모델 앱을 별도로 중지하면 해당 앱을 사용하는 작업도 종료되므로 배포에 사용 중인 환경을 확인합니다. [Modal 앱 CLI](https://modal.com/docs/cli/latest/app)

## 개인 업무 화면 검증

공개 시연의 승인 기록은 Modal Dict에 저장됩니다. 별도의 업무 화면 검증은 Supabase PostgreSQL의 세션 풀러로 그래프 체크포인트와 이력을 확인합니다. 현재 검증 도우미는 기존 개인 프로젝트의 Pooler 호스트와 프로젝트 참조를 사용합니다. 다른 프로젝트를 대상으로 할 때는 `backend/services/personal_database.py`의 연결 대상을 해당 프로젝트의 Connect 정보로 맞춘 뒤, Modal `secubridge-postgres` 시크릿에 `DATABASE_PASSWORD`를 등록합니다. [개인 DB 검증 기록](specs/modal-personal-persistence.md) · [Supabase 세션 풀러](https://supabase.com/docs/guides/database/connecting-to-postgres#shared-pooler-session-mode)

검증 환경이 준비되면, 아래 명령으로 합성 지적사항의 저장부터 새로고침 후 이력 복원까지 확인합니다.

```powershell
modal run -m scripts.modal_secubridge_workflow_browser::smoke
```

결과서에 포함되는 초안·재검사 증빙 범위와 기존 실측은 [업무 화면 검증 기록](specs/modal-workflow-browser.md)에 있습니다.
