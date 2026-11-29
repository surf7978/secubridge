# 계정 화면 파비콘

## Why
로그인과 회원가입 화면의 브라우저 탭에서 서비스 로고를 식별할 수 있어야 한다.

## Goal
계정 공통 레이아웃에서 기존 대시보드 파비콘을 표시한다. 로그인 기능이나 이미지 변경은 범위 밖이다.

## What
계정 화면의 문서 head에 기존 PNG 아이콘 경로와 올바른 MIME 형식을 제공한다.

## How
Sites 계정 공통 레이아웃에서 이미 제공되는 `/demo/assets/secubridge-favicon.png?v=3`을 참조한다.

## AC
- Given 로그인 또는 회원가입 화면 When HTML head를 읽으면 Then 기존 PNG 파비콘 링크가 제공된다.
- Given 기존 아이콘 자산 When 링크를 요청하면 Then 저장소에 해당 PNG 파일이 존재한다.
