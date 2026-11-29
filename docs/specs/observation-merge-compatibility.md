# 관측 동시 병합 후 호환성 보완

## Why
#79와 도구·그래프 관측 PR을 함께 병합한 main에서 generation_io 성공 반환값이 누락됐고, 입력 기록 테스트는 원문 기록 기본 차단 설정과 충돌한다.
## Goal
기존 테스트 assertion 삭제 없이 전체 회귀 통과. 기본 원문 차단·명시 활성화·도구/그래프 관측 유지.
Out of Scope: 정책 재변경, API/모델/배포/운영 설정/평가셋 변경.
## What
원문 기록 성공 시 True 반환을 복원한다. 실제 입력 기록을 검증하는 기존 테스트에 명시 활성화 설정만 추가한다. 기본 차단 검사는 그대로 유지한다.
## How
Observation.generation_io의 _update 뒤 return True 한 줄. 해당 테스트에 monkeypatch 인자와 LANGFUSE_CAPTURE_GENERATION_CONTENT=1 설정. 신규 도구/그래프 메서드는 수정하지 않는다.
## AC
- Given 기본 설정 When 원문 기록 Then 차단하며 기존 비노출 검사 통과.
- Given 명시 활성화 When 기록 Then True 반환, 입출력 검사 통과.
- Given 최신 main When 전체 회귀 Then 기존 도구·그래프·사용량 검사와 함께 통과.
