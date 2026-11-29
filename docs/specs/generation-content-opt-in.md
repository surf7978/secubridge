# Generation 원문 관측의 명시적 활성화

## Why
최근 generation 입출력 기록이 항상 실행되면서 기존 원문 비노출 AC가 실패한다. 소스 코드·비공개 문서가 기본 설정에서 외부 관측으로 전송되지 않아야 한다.
## Goal
기존 실패 테스트를 그대로 통과. 기본/미설정/잘못된 설정에서는 generation 원문 기록 0건. 명시적 활성화 시 기존 입출력 기능 유지. 모델 호출 횟수·응답·사용량·비용·재시도 관측 유지.
Out of Scope: 실제 키/운영 환경변수/배포/평가셋/검색 품질 변경, 이미 기록된 trace 삭제, 모델 호출 경로 변경.
## What
기본적으로 generation input/output 원문을 기록하지 않는다. LANGFUSE_CAPTURE_GENERATION_CONTENT=1일 때만 기존 원문 관측을 실행한다. 비교 설정 metadata는 기존 허용 목록을 그대로 사용한다. HTTP·검색·예외 원문 비노출 정책 유지.
## How
Observation.generation_io 한 곳에서 환경변수의 정확한 값 1만 허용한다. complete와 LangChain callback의 공통 기록 경계에 적용되며 일반 metadata와 usage는 차단하지 않는다. 실제 .env는 변경하지 않고 .env.example과 기존 runtime Spec에 기본 차단·명시적 활성화 조건을 명시한다.
## AC
- Given 설정 없음/0/잘못된 값 When complete/공통 generation 기록 Then input/output 원문이 관측 업데이트에 없다.
- Given 설정 1 When generation 기록 Then 실제 입출력 기록 기능은 유지된다. metadata에는 원문을 복사하지 않는다.
- Given 재시도 후 성공 When 기본 설정으로 실행 Then 비교 식별자·시도·사용량·비용은 유지되고 원문은 없다.
- Given LangChain callback When 기본 설정/1 비교 Then 기본 차단/명시 활성화 동작이 동일하게 적용되며 사용량 집계가 같다.
