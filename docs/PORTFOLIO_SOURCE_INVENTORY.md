# SecuBridge 포트폴리오 소스 검토

개인 포트폴리오의 소스 범위와 팀 작업본을 2026-11-29에 대조했다. 팀 저장소 기준은 `f58d60b`이며, 포트폴리오 변경은 로컬 `docs/portfolio-reproduction-and-history` 작업 폴더에 있다.

## 실행에 필요한 파일

| 역할 | 파일 | 공개 저장소 검토 사항 |
| --- | --- | --- |
| 소개와 비로그인 시연 | `frontend/ui/portfolio/`, `frontend/ui/asset-map.json`, `scripts/build_static_portfolio.py` | 현재 화면, 영상, 자막과 포스터를 묶는다. 초기 화면 캡처와 트레이스 이미지는 공개 자료에 포함할지 별도로 확인한다. |
| RAG 검색과 관리자 승인 | `backend/public_preview.py`, `backend/portfolio_jobs.py`, `backend/portfolio_retrieval.py`, `backend/rag/`, `backend/graph/`, `backend/workflow/`, `backend/services/` | 개인 진입점과 팀에서 만든 근거 검색·작성·검증·승인 구현을 함께 사용한다. 현재 승인 상태 저장에는 Modal Dict가 필요하다. |
| 공개 배포 | `scripts/modal_secubridge.py`, `scripts/modal_secubridge_model.py`, `backend/requirements.txt` | 공개 웹·워커와 비공개 모델 앱을 별도로 배포한다. 접속 정보는 실행 가이드의 시크릿 이름을 기준으로 구성한다. |
| 로컬·업무 화면 검증 | `Dockerfile`, `docker-compose.yml`, `.env.example`, `backend/requirements-dev.txt`, `tests/`, `scripts/modal_secubridge_workflow_browser.py` | 키 없이 팀 데모를 재현할 수 있다. 인증된 업무 화면을 검증할 때는 개인 DB 도우미에 있는 Pooler 호스트와 프로젝트 참조를 대상 환경에 맞춘다. |
| 검색 데이터와 동결 평가 | `data/chunks.jsonl`, `data/manifest.jsonl`, `evals/dataset_v2.jsonl`, `evals/FROZEN.json`, `evals/ci_eval_gate.py` | 검색 본문, 문서 출처와 평가 문항을 재현한다. 배포에 쓰인 청크와 원문을 재배포할 수 있는 범위는 출처별로 확인한다. |
| 팀 이력 | 팀 README 보관본, `docs/DEPLOYMENT.md`, `docs/ARCHITECTURE.md`, `EVAL_REPORT.md`, `docs/deliverables/` | Cloud Run 배포 기록, 원본 시연과 평가의 확인 시점을 보존한다. |

실행 절차와 코퍼스의 출처별 이용 조건은 아래 문서에 있다. [실행 가이드](PORTFOLIO_RUNBOOK.md) · [코퍼스 이용 조건 기록](topic_evidence/corpus_license.md)

변경된 텍스트를 대상으로 알려진 키·토큰과 내장 DB 비밀번호 형식을 점검했다. 일치한 한 곳은 `.env.example`의 로컬 연결 예시였다. 공개 저장소를 만들기 전에는 전체 소스와 Git 이력을 검사하고, 팀 코드·원본 시연·코퍼스의 재배포 범위를 확인해야 한다. 이번 변경은 로컬 작업에 반영했다.

## 중복 작업본 확인

현재 작업 폴더와 `proj3/3.작업_내역`의 복제 후보를 상대 경로와 SHA-256으로 대조했다. Git 메타데이터와 생성 캐시는 파일 수에서 제외하고, Git 커밋과 시크릿 파일 유형은 별도로 확인했다.

| 작업본 | 확인 결과 | 결정 |
| --- | --- | --- |
| `2.프로젝트_폴더/proj3-d` | 개인 Modal 배포, 데모·소개 페이지, 테스트와 문서가 들어 있다. | 현재 작업 폴더로 유지. |
| `20261116_ZDR 해결 전 준비` | 현행본에 없는 파일 3개와 같은 경로의 내용 차이 64개. 당시 커밋 `0e074f9`와 대조해도 접근 확인 스크립트·사양·테스트가 남아 있다. | 실험 이력으로 보존. |
| `20261117_프론트 개선` | 현행본에 없는 파일 3개와 같은 경로의 내용 차이 37개. 면접관용 화면, 라우트와 사양이 별도로 남아 있다. 당시 기준은 `4fda045`다. | 프론트 작업 이력으로 보존. |
| `20261113_임베딩_인덱싱` 하위 소스 스냅샷 12개 | 현행본에 없는 파일이 각 1~17개 있다. 같은 이름의 주장 보정과 판본 검사도 코드 실험본과 다른 파일이 있다. 최상위 `project_snapshot`과 `runs/deepinfra_qwen3_full_20261113/project_snapshot`은 캐시를 제외한 파일 869개가 서로 동일하지만, 두 실험의 스크립트가 각 위치의 소스 경로를 직접 참조한다. | 실험 재현을 위해 각 스냅샷을 현재 위치에 보존. |
| `20261111_Sites_프론트_원본소스.zip` | 현재와 동일한 소스 13개, 내용이 다른 소스 336개, 작업 인수인계 문서와 매니페스트 7개다. | 팀 전달본으로 보존. |
| OCR 작업본과 `_utf8` 사본 | 기존 10개가 UTF-8 작업본에 모두 그대로 들어 있다. UTF-8 작업본에는 청크, 매니페스트와 원본 페이지 이미지 3개가 추가됐다. | UTF-8본을 보존하고, 이전 폴더를 `4.폐기_파일/20261129_중복_정리대상/`으로 이동했다. |
| 두 위치의 `프로젝트시연2.mp4` | 파일 크기와 SHA-256이 일치한다. `프로젝트시연/`에는 발표 대본과 증빙도 있다. | 발표 폴더 안의 영상과 부속 자료를 보존했다. 루트의 중복 영상은 `4.폐기_파일/20261129_중복_정리대상/`에, `SecuBridge_영상제거.pptx`는 발표 폴더에 옮겼다. |

Git에 등록된 이전 경로 24개는 현재 PC에서 접근할 수 없다. 등록된 커밋 중 12개는 현재 브랜치에 포함돼 있지 않으며, 이 중 1개는 브랜치를 가리키지 않는 상태다. 당시 작업 폴더에만 남았던 변경도 검증할 수 없으므로 등록과 커밋을 보존한다.

임베딩 실험의 JSONL·벡터 파일, 폐기 폴더의 이전 실험 로그, 임시 프론트 작업본의 npm 의존성은 Windows 파일 시스템 압축을 적용했다. 기존 파일 경로에서 그대로 읽을 수 있다.
