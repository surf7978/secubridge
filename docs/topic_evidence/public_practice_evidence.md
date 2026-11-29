# 공개 실무 사례로 본 공공 SI 개발보안 조치

조사일 2026-11-13 (KST). 공개 인터뷰 기사와 현장 게시글, QA 채용공고를 바탕으로 기존 [페르소나와 업무 여정](persona_journey.md)의 문제 가설을 보강했다. 팀 직접 인터뷰 기록은 0건이다.

| 업무 단계 | 공개 자료에서 확인한 사례 | 시큐브릿지에서 확인할 점 |
|---|---|---|
| 지적 해석과 기준 찾기 | Java 개발자가 SonarQube의 SQL 삽입 경고를 실제 코드 조건에서 어떻게 해석할지 질문했다. 게시글의 오탐 판단은 해당 사례의 논의다. [JDBC 분기 사례](https://stackoverflow.com/questions/74604538/sonarqube-false-positive-sql-injection) · [JdbcTemplate 사례](https://stackoverflow.com/questions/64205309/sonar-sql-injection-smell-for-jdbctemplate-queryforlistquery) | `map_standard` 결과에서 진단 경고, 적용 가능한 공식 기준, 판단에 더 필요한 코드 조건을 구분해 전달할 수 있는지 본다. |
| 수정 방안 검토 | SI·SM 경험 게시글에서 요구사항 누락과 인터넷이 차단된 업무 환경을 AI 사용의 제약으로 언급했다. [OKKY 현장 의견](https://okky.kr/articles/1529754) | `fix_plan`이 Java 조치 방향에 적용 전제와 미확인 조건을 함께 보여주는지 확인한다. 망분리는 도입 시 확인할 환경 조건이다. |
| 재검사와 인계 | QA 채용공고는 테스트케이스 작성, 결함 수정 확인, 보고를 업무로 명시한다. SI 경험 기고는 여러 이해관계자와의 협업을 다룬다. [QA 채용공고](https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=50226891) · [SI 경험 기고](https://yozm.wishket.com/magazine/detail/2525/) | `recheck_items`가 검토할 항목을 제시하는지 보고, 실제 검사를 수행하기 전에는 `NOT_PERFORMED` 상태를 표시한다. 검토자는 공식 근거와 재검사 결과를 바탕으로 승인 여부를 판단한다. |

[안영회 대표 공개 인터뷰](https://yozm.wishket.com/magazine/detail/2431/)는 SI에서 사업 관리와 기술의 균형을 다룬다. 구매 권한과 지불 의향은 [시장 근거 문서](market_evidence.md)에 있는 공개 가격·계약 사례를 참고해 별도로 확인할 항목이다.

실무자에게는 최근 보안 지적 한 건의 처리 순서, 가장 오래 걸린 단계, 오탐 검토에 쓴 근거, 재검사와 승인 방식부터 묻는다. 구매 결정에 관여한 사람에게는 실제 예산과 검토·결재 경로를 확인한다. 공개 사례만으로 프로젝트의 시간 절감, 구매 의향, 대체재 비교의 사람 판정을 확정할 수 없다.
