# 계정 PostgreSQL 스키마 준비

## Why
기존 ChatGPT 인증 계정의 표시 이름은 D1 profiles에 저장된다. Supabase 서버 저장 전환을 위해 신원과 프로필의 경계를 명시한다.

## Goal
계정 프로필 테이블 1개와 서버 전용 접근 정책을 준비한다. 서버 저장 어댑터를 Supabase Data API로 연결한다. 운영 적용, 인증 제공자 교체, 계정 자동 이전은 범위 밖이다.

## What
인증된 서버가 검증된 사용자 ID로 표시 이름을 조회·생성한다. 미인증 요청과 사용자 ID 위조는 기존 계정 API에서 거절한다. DB 장애는 503으로 처리한다.

## How
public.sb_account_profiles에 issuer와 subject 복합 기본키, display_name, created_at을 둔다. subject는 외부 인증 ID이므로 UUID를 강제하지 않는다. 비밀번호·토큰·관리자 코드는 저장하지 않는다. RLS 활성화 및 공개 역할 권한 회수로 서버만 접근한다. 기존 D1 마이그레이션은 보존한다. 기존 사용자 자동 복사는 하지 않는다.

## AC
- Given SQL 미적용 When 현재 서비스를 실행 Then 기존 인증 저장소가 유지된다.
- Given migration When 새 PostgreSQL에 적용 Then 프로필 테이블이 생성된다.
- Given anon/authenticated When 테이블 접근 Then 접근이 거절된다.
- Given 같은 issuer/subject When 중복 등록 Then 기본키가 중복을 차단한다.
- Given 표시 이름 When 공백 또는 40자 초과 Then DB 제약이 거절한다.
