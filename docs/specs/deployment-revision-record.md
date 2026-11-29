# 운영 리비전 확인 절차

현재 운영 주소와 리비전은 PR #382에서 반영했습니다. 이 문서는 이후 배포에서 같은 정보를 확인하고 기록하는 절차입니다.

## Why

- **페르소나**: 배포 상태를 확인하는 팀원과 평가자
- **상황**: 재배포하거나 트래픽을 전환하면 운영 리비전과 문서 표기가 달라질 수 있다.
- **문제**: 이전 리비전을 현 운영 코드로 오인할 수 있다.
- **측정 지표**: 문서의 리비전·이미지·상태 API 기록과 확인 시점의 실측 불일치 0건.

## Goal

- **성공 기준**: Cloud Run 100% 트래픽 리비전과 이미지 digest를 실측값으로 기록하고, 공개 상태 API 2개 결과 및 미확인 항목을 구분한다.
- **Out of Scope**: 배포 변경, 검색 성능 개선, 인증 질문 실행, 지연 분포 측정.

## What

- **Happy Path**: Cloud Run 서비스·리비전 조회 → 공개 API 확인 → 배포 문서의 현재 운영 표와 README의 운영 리비전 요약 갱신.
- **Edge Case**: 조회 시점 뒤 트래픽이 바뀔 수 있으므로 확인 날짜와 확인 명령을 적는다. 상태 API의 `wired`는 실제 질의의 재정렬 성공 증거로 해석하지 않는다.

## How

- `gcloud run services describe proj3-d --project proj3-d --region asia-northeast3`로 트래픽을 조회한다.
- `gcloud run revisions describe <revision> --project proj3-d --region asia-northeast3`로 이미지 digest와 생성 시각을 조회한다.
- 공개 `/health`, `/scaffold/status`에 GET을 보내 HTTP 상태와 응답을 확인한다.
- `docs/DEPLOYMENT.md`의 현재 운영 절과 `README.md`의 운영 리비전 요약을 수정하고, 과거 스냅샷은 날짜를 유지한다.

## AC

- **Given** Cloud Run 트래픽 조회 결과 **When** 현재 운영 표를 읽으면 **Then** 100% 리비전이 조회 결과와 일치한다. 태그가 설정된 경우에만 기록한다.
- **Given** 리비전 조회 결과 **When** 이미지 행을 읽으면 **Then** digest가 조회 결과와 일치한다.
- **Given** 공개 API 응답 **When** 상태 행을 읽으면 **Then** 확인된 필드만 기록되고 실제 인증 질문의 `retrieval_method`는 미확인으로 남는다.
- **Given** README와 배포 문서 **When** 현재 운영 리비전을 비교하면 **Then** 두 문서의 리비전이 일치한다.
